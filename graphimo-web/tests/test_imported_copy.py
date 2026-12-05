from __future__ import annotations

import runpy
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright
from graphimo_web.project import Project
from graphimo_web.scopes import ScopeManager

ROOT = Path(__file__).parents[1]


def make_project(root):
    package = root / "components" / "blocks"
    package.mkdir(parents=True)
    (root / "components" / "__init__.py").write_text("")
    (package / "__init__.py").write_text("")
    original = package / "math_nodes.py"
    original.write_text("# graphimo:node\ndef twice(value: int) -> int:\n    return value * 2\n")
    project_file = root / "pipeline.py"
    project_file.write_text(
        '"""An imported block stays ordinary Python."""\n\n'
        "# graphimo:node\n"
        "from components.blocks.math_nodes import twice\n\n"
        "if __name__ == '__main__':\n"
        "    # graphimo:run\n"
        "    # graphimo:instance a1111111\n"
        "    g_twice = twice(value=3)\n"
        "    pass\n"
        "    # graphimo:end\n"
    )
    return project_file, original


def run_plain_python(project_file, variable, expected):
    code = (
        "import runpy; "
        f"values = runpy.run_path({str(project_file)!r}, run_name='__main__'); "
        f"assert values[{variable!r}] == {expected!r}"
    )
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(project_file.parent) + os.pathsep + environment.get("PYTHONPATH", "")
    subprocess.run([sys.executable, "-c", code], check=True, env=environment)


def test_imported_block_forks_and_edits_without_touching_original(tmp_path, monkeypatch):
    project_file, original = make_project(tmp_path)
    project = Project(project_file)
    try:
        before = original.read_text()
        definition = project.model.definitions["twice"]
        assert definition.imported
        assert definition.source_path == "components/blocks/math_nodes.py"
        fork = project.edit("fork", {"id": "a1111111"})
        copied_name = fork["function"]
        copied = tmp_path / fork["source_path"]
        assert copied.is_file()
        assert "# graphimo:editable-copy" in copied.read_text()
        assert original.read_text() == before
        assert project.model.instances["a1111111"].function == copied_name
        assert project.model.definitions[copied_name].editable_copy

        source = project.model.definitions[copied_name].source
        edited = "# graphimo:node\n" + source.replace("return value * 2", "return value * 2 + 5")
        project.edit("function", {"name": copied_name, "instance_id": "a1111111", "source": edited})
        assert original.read_text() == before
        assert "return value * 2 + 5" in copied.read_text()

        monkeypatch.syspath_prepend(str(tmp_path))
        namespace = runpy.run_path(str(project_file), run_name="__main__")
        assert namespace[project.model.instances["a1111111"].variable] == 11

        project.edit("undo", {})
        assert "return value * 2\n" in copied.read_text()
    finally:
        project.close()


def test_undoing_imported_block_copy_removes_only_the_fork(tmp_path):
    project_file, original = make_project(tmp_path)
    project = Project(project_file)
    try:
        before = project_file.read_text()
        fork = project.edit("fork", {"id": "a1111111"})
        copied = tmp_path / fork["source_path"]
        assert copied.exists()
        project.edit("undo", {})
        assert project_file.read_text() == before
        assert original.exists()
        assert not copied.exists()
        project.edit("redo", {})
        assert copied.exists()
        assert project.model.instances["a1111111"].function == fork["function"]
    finally:
        project.close()


def test_imported_group_can_be_copied_without_changing_original(tmp_path):
    project_file, original_block = make_project(tmp_path)
    groups = tmp_path / "groups"
    groups.mkdir()
    (groups / "__init__.py").write_text("")
    original_group = groups / "demo.py"
    original_group.write_text(
        "# graphimo:node\nfrom components.blocks.math_nodes import twice\n\n"
        "# graphimo:group\ndef demo(value: int) -> int:\n"
        "    # graphimo:run\n    # graphimo:instance b1111111\n"
        "    g_twice = twice(value=value)\n    pass\n"
        "    # graphimo:end\n    return g_twice\n"
    )
    project_file.write_text(
        "# graphimo:node\nfrom groups.demo import demo\n\n"
        "if __name__ == '__main__':\n    # graphimo:run\n"
        "    # graphimo:instance c1111111\n    g_demo = demo(value=3)\n"
        "    pass\n    # graphimo:end\n"
    )
    project = Project(project_file)
    try:
        original_source = original_group.read_text()
        result = project.edit("fork", {"id": "c1111111"})
        copy_path = tmp_path / result["source_path"]
        assert copy_path.is_file()
        assert original_group.read_text() == original_source
        assert "# graphimo:group" in copy_path.read_text()
        assert "# graphimo:editable-copy" in copy_path.read_text()
        copied_definition = project.model.definitions[result["function"]]
        assert copied_definition.kind == "group"
        assert copied_definition.editable_copy
        assert copied_definition.source_path == result["source_path"]

        scope = copied_definition.scope
        manager = ScopeManager(project)
        view = manager.view(scope)
        assert view["group"]["inputs"][0]["name"] == "value"
        assert any(node["function"] == "twice" for node in view["instances"])

        run_plain_python(project_file, "g_demo", 6)
        project.edit("undo", {})
        assert not copy_path.exists()
        assert original_group.read_text() == original_source
        project.edit("redo", {})
        assert copy_path.exists()
        run_plain_python(project_file, "g_demo", 6)
        assert original_block.read_text() == "# graphimo:node\ndef twice(value: int) -> int:\n    return value * 2\n"
    finally:
        project.close()


def test_invalid_edit_to_imported_copy_rolls_back_file(tmp_path):
    project_file, _ = make_project(tmp_path)
    project = Project(project_file)
    try:
        fork = project.edit("fork", {"id": "a1111111"})
        copied = tmp_path / fork["source_path"]
        before = copied.read_text()
        try:
            project.edit(
                "function",
                {
                    "name": fork["function"],
                    "instance_id": "a1111111",
                    "source": "# graphimo:node\ndef wrong(value):\n    return value\n",
                },
            )
        except Exception:
            pass
        else:
            raise AssertionError("edited function name mismatch must be rejected")
        assert copied.read_text() == before
    finally:
        project.close()


def test_fork_preserves_module_docstring_and_future_imports(tmp_path):
    project_file, original = make_project(tmp_path)
    original.write_text(
        '"""Keep this module docstring."""\n'
        "from __future__ import annotations\n\n"
        "# graphimo:node\ndef twice(value: int) -> int:\n    return value * 2\n"
    )
    project = Project(project_file)
    try:
        result = project.edit("fork", {"id": "a1111111"})
        copied = tmp_path / result["source_path"]
        text = copied.read_text()
        assert text.index('"""Keep this module docstring."""') < text.index("from __future__ import annotations")
        assert text.index("from __future__ import annotations") < text.index("# graphimo:editable-copy")
        run_plain_python(project_file, project.model.instances["a1111111"].variable, 6)
    finally:
        project.close()


def test_imported_block_inside_group_can_be_copied_and_edited(tmp_path):
    project_file, original = make_project(tmp_path)
    groups = tmp_path / "groups"
    groups.mkdir()
    (groups / "__init__.py").write_text("")
    group_path = groups / "demo.py"
    group_path.write_text(
        "# graphimo:node\nfrom components.blocks.math_nodes import twice\n\n"
        "# graphimo:group\ndef demo(value: int) -> int:\n"
        "    # graphimo:run\n    # graphimo:instance b1111111\n"
        "    g_twice = twice(value=value)\n    pass\n"
        "    # graphimo:end\n    return g_twice\n"
    )
    project_file.write_text(
        "# graphimo:node\nfrom groups.demo import demo\n\n"
        "if __name__ == '__main__':\n    # graphimo:run\n"
        "    # graphimo:instance c1111111\n    g_demo = demo(value=3)\n"
        "    pass\n    # graphimo:end\n"
    )
    project = Project(project_file)
    try:
        manager = ScopeManager(project)
        result = manager.edit("groups/demo.py", "fork", {"id": "b1111111"})
        copied = tmp_path / result["source_path"]
        assert copied.exists()
        assert manager.view("groups/demo.py")["can_undo"]
        manager.edit("groups/demo.py", "undo", {})
        assert not copied.exists()
        manager.edit("groups/demo.py", "redo", {})
        assert copied.exists()
        definition = manager.get("groups/demo.py")[1].model.definitions[result["function"]]
        edited = "# graphimo:node\n" + definition.source.replace(
            "return value * 2", "return value * 2 + 5"
        )
        manager.edit(
            "groups/demo.py",
            "function",
            {"name": result["function"], "instance_id": "b1111111", "source": edited},
        )
        assert "return value * 2 + 5" in (tmp_path / result["source_path"]).read_text()
        assert "return value * 2\n" in original.read_text()
        assert manager.view("groups/demo.py")["can_undo"]
        manager.edit("groups/demo.py", "undo", {})
        assert "return value * 2\n" in copied.read_text()
        manager.edit("groups/demo.py", "redo", {})
        assert "return value * 2 + 5" in copied.read_text()
        run_plain_python(project_file, "g_demo", 11)
    finally:
        project.close()


def test_imported_copy_edit_and_run_in_real_browser(tmp_path, monkeypatch):
    project_file, original = make_project(tmp_path)
    original_source = original.read_text()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "graphimo_web",
            str(project_file),
            "--port",
            str(port),
            "--no-browser",
        ],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=0.5).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("Graphimo server did not start")
        with sync_playwright() as playwright:
            binary = os.environ.get("CHROMIUM_PATH") or shutil.which("chromium")
            browser = playwright.chromium.launch(
                executable_path=binary,
                headless=True,
                args=["--no-sandbox"] if binary else [],
            )
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                try:
                    page.goto(url)
                except PlaywrightError as exc:
                    if "ERR_BLOCKED_BY_ADMINISTRATOR" in str(exc):
                        pytest.skip("Browser environment policy blocks localhost navigation")
                    raise
                block = page.locator("#node-a1111111")
                block.hover()
                page.get_by_role("button", name="Run twice", exact=True).click()
                expect(block.locator(".port.output .port-value")).to_have_text("6", timeout=20000)
                page.get_by_role("button", name="Open code for twice", exact=True).click()
                editor = page.get_by_role("textbox", name="Python code for twice_copy_a11111")
                expect(editor).to_be_visible(timeout=10000)
                expect(page.get_by_role("button", name="Create editable copy", exact=True)).to_have_count(0)
                editor.fill(
                    "# graphimo:node\ndef twice(value: int) -> int:\n    return value * 2 + 5\n"
                )
                expect(page.locator("#code-status")).to_have_text("Saved", timeout=10000)
                page.locator("#code-run").click()
                expect(block.locator(".port.output .port-value")).to_have_text("11", timeout=20000)
                assert original.read_text() == original_source
                copies = list(original.parent.glob("*_graphimo_copy_a1111111_*.py"))
                assert len(copies) == 1
                run_plain_python(project_file, "g_twice", 11)
            finally:
                browser.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def test_group_scope_default_layout_keeps_inner_block_visible(tmp_path):
    project_file, _ = make_project(tmp_path)
    groups = tmp_path / "groups"
    groups.mkdir()
    (groups / "__init__.py").write_text("")
    (groups / "demo.py").write_text(
        "# graphimo:node\nfrom components.blocks.math_nodes import twice\n\n"
        "# graphimo:group\ndef demo(value: int) -> int:\n"
        "    # graphimo:run\n    # graphimo:instance b1111111\n"
        "    g_twice = twice(value=value)\n    pass\n"
        "    # graphimo:end\n    return g_twice\n"
    )
    project_file.write_text(
        "# graphimo:node\nfrom groups.demo import demo\n\n"
        "if __name__ == '__main__':\n    # graphimo:run\n"
        "    # graphimo:instance c1111111\n    g_demo = demo(value=3)\n"
        "    pass\n    # graphimo:end\n"
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "graphimo_web", str(project_file), "--port", str(port), "--no-browser"],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(url, timeout=0.5).close()
                break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("Graphimo server did not start")
        with sync_playwright() as playwright:
            binary = os.environ.get("CHROMIUM_PATH") or shutil.which("chromium")
            browser = playwright.chromium.launch(
                executable_path=binary,
                headless=True,
                args=["--no-sandbox"] if binary else [],
            )
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                try:
                    page.goto(url)
                except PlaywrightError as exc:
                    if "ERR_BLOCKED_BY_ADMINISTRATOR" in str(exc):
                        pytest.skip("Browser environment policy blocks localhost navigation")
                    raise
                page.locator("#node-c1111111").hover()
                page.get_by_role("button", name="Open group", exact=True).click()
                inner = page.locator("#node-b1111111")
                expect(inner).to_be_visible()
                boxes = page.evaluate("""() => Object.fromEntries(['group_inputs','b1111111','group_outputs'].map(id => {
                    const r = document.querySelector('#node-' + id).getBoundingClientRect();
                    return [id, {left:r.left, right:r.right, top:r.top, bottom:r.bottom}];
                }))""")
                assert boxes["b1111111"]["left"] > boxes["group_inputs"]["right"]
                assert boxes["group_outputs"]["left"] > boxes["b1111111"]["right"]
                canvas = page.locator("#canvas").bounding_box()
                assert canvas and boxes["b1111111"]["left"] >= canvas["x"]
                assert boxes["b1111111"]["right"] <= canvas["x"] + canvas["width"]
            finally:
                browser.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
