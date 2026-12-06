from __future__ import annotations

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
from test_group_selection import SOURCE


ROOT = Path(__file__).parents[1]


def test_canvas_marquee_creates_group_and_explains_nested_scope(tmp_path):
    project_file = tmp_path / "pipeline.py"
    project_file.write_text(SOURCE, encoding="utf-8")
    project = Project(project_file)
    try:
        for ident, x in (
            ("a1111111", 0),
            ("b2222222", 500),
            ("c3333333", 1000),
            ("d4444444", 1500),
        ):
            project.set_layout(ident, x, 120)
    finally:
        project.close()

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

                first = page.locator("#node-b2222222")
                second = page.locator("#node-c3333333")
                expect(first).to_be_visible()
                expect(second).to_be_visible()
                a, b = first.bounding_box(), second.bounding_box()
                assert a and b
                start = (min(a["x"], b["x"]) - 12, min(a["y"], b["y"]) - 12)
                end = (max(a["x"] + a["width"], b["x"] + b["width"]) + 12,
                       max(a["y"] + a["height"], b["y"] + b["height"]) + 12)
                page.mouse.move(*start)
                page.mouse.down()
                page.mouse.move(*end, steps=8)
                page.mouse.up()

                expect(first).to_have_class("node selected")
                expect(second).to_have_class("node selected")
                page.locator("#more-btn").click()
                group_action = page.get_by_role("button", name="Create Group from selection", exact=True)
                expect(group_action).to_be_enabled()
                page.once("dialog", lambda dialog: dialog.accept("transform_pair"))
                group_action.click()
                expect(page.locator("#nodes")).to_contain_text("transform_pair", timeout=15000)

                group_files = [path for path in (tmp_path / "groups").glob("*.py") if path.name != "__init__.py"]
                assert len(group_files) == 1
                group_source = group_files[0].read_text(encoding="utf-8")
                assert "# graphimo:group" in group_source
                assert "def transform_pair" in group_source
                assert "add_one(value=value)" in group_source
                assert "double(value=g_add)" in group_source
                compile(project_file.read_text(encoding="utf-8"), str(project_file), "exec")
                compile(group_source, str(group_files[0]), "exec")

                group_card = page.locator("#nodes .node").filter(has_text="transform_pair").first
                group_card.click()
                page.keyboard.press("Enter")
                expect(page.locator("#scope-back")).to_be_visible()
                group_port = page.locator("#nodes .port-name[title='value']").first
                expect(group_port).to_have_attribute("aria-label", "Input value")
                page.locator("#scope-back").click()
                expect(page.locator("#scope-back")).to_be_hidden()

                group_card = page.locator("#nodes .node").filter(has_text="transform_pair").first
                group_card.click()
                group_card.hover()
                open_group = group_card.get_by_role("button", name="Open group", exact=True)
                open_group.focus()
                open_group.press("Enter")
                group_port = page.locator("#nodes .port-name[title='value']").first
                expect(group_port).to_have_attribute("aria-label", "Input value")
                page.locator("#more-btn").click()
                expect(page.locator("#group-selection")).to_be_disabled()
                expect(page.locator("#group-selection-hint")).to_have_text(
                    "Return to the root graph to create a Group from a selection."
                )
            finally:
                browser.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
