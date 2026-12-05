from __future__ import annotations

import ast
import runpy
import subprocess
import sys

import pytest

from graphimo_web.project import Project
from graphimo_web.scopes import ScopeManager
from graphimo_web.source import GraphError


SOURCE = '''"""Small ordinary Python graph."""

# graphimo:node
def source() -> int:
    return 3

# graphimo:node
def add_one(value: int) -> int:
    return value + 1

# graphimo:node
def double(value: int) -> int:
    return value * 2

# graphimo:node
def sink(value: int) -> int:
    return value - 1

if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance a1111111
    g_source = source()
    # graphimo:instance b2222222
    g_add = add_one(value=g_source)
    # graphimo:instance c3333333
    g_double = double(value=g_add)
    # graphimo:instance d4444444
    g_sink = sink(value=g_double)
    pass
    # graphimo:end
'''


SOURCE_SEMANTIC_OUTPUTS = '''"""A selection with two meaningful public outputs."""

# graphimo:node
def vision_source() -> int:
    return 3

# graphimo:node
def language_source() -> int:
    return 5

# graphimo:node
def vision_sink(vision: int) -> int:
    return vision + 10

# graphimo:node
def language_sink(language: int) -> int:
    return language + 20

if __name__ == "__main__":
    # graphimo:run
    # graphimo:instance a1111111
    g_vision = vision_source()
    # graphimo:instance b2222222
    g_language = language_source()
    # graphimo:instance c3333333
    g_vision_sink = vision_sink(vision=g_vision)
    # graphimo:instance d4444444
    g_language_sink = language_sink(language=g_language)
    pass
    # graphimo:end
'''


def test_group_selection_preserves_python_graph_and_crossing_ports(tmp_path, monkeypatch):
    project_path = tmp_path / "pipeline.py"
    project_path.write_text(SOURCE)
    project = Project(project_path)
    try:
        result = ScopeManager(project).create_from_selection(
            "transform_pair", ["b2222222", "c3333333"]
        )
        root = project.parse(project_path.read_text())
        group_path = project.root / result["scope"]
        group_source = group_path.read_text()
        group_model = ScopeManager(project).get(result["scope"])[1]

        assert result["inputs"] == ["value"]
        assert result["outputs"] == 1
        assert project.layout[result["instance"]] == {"x": 325, "y": 0}
        assert set(root.instances) == {"a1111111", "d4444444", result["instance"]}
        assert root.instances[result["instance"]].bindings == {"value": "g_source"}
        assert root.instances["d4444444"].bindings == {
            "value": root.instances[result["instance"]].variable
        }
        assert [(e["source"], e["target"]) for e in root.edges()] == [
            ("a1111111", result["instance"]),
            (result["instance"], "d4444444"),
        ]
        assert [p.name for p in group_model.definition.inputs] == ["value"]
        assert group_model.return_expr == "g_double"
        compile(project_path.read_text(), str(project_path), "exec")
        compile(group_source, str(group_path), "exec")

        monkeypatch.syspath_prepend(str(tmp_path))
        for module_name in tuple(sys.modules):
            if module_name == "groups" or module_name.startswith("groups."):
                monkeypatch.delitem(sys.modules, module_name, raising=False)
        namespace = runpy.run_path(str(project_path), run_name="__main__")
        assert namespace["g_sink"] == 7
        assert ast.parse(group_source)
    finally:
        project.close()


def test_group_selection_persists_semantic_output_names_and_runs_as_python(tmp_path):
    project_path = tmp_path / "semantic_pipeline.py"
    project_path.write_text(SOURCE_SEMANTIC_OUTPUTS)
    project = Project(project_path)
    try:
        result = ScopeManager(project).create_from_selection(
            "prepare_faces", ["a1111111", "b2222222"]
        )
        group_path = project.root / result["scope"]
        group_source = group_path.read_text()
        group = ScopeManager(project).get(result["scope"])[1]

        assert result["outputs"] == 2
        assert '# graphimo:outputs prepare_faces ["vision", "language"]' in group_source
        assert [port.name for port in group.definition.outputs] == ["vision", "language"]
        assert '# graphimo:outputs prepare_faces ["vision", "language"]' in group.render()
        assert [port["name"] for port in group.view()["instances"][-1]["definition"]["inputs"]] == ["vision", "language"]
        assert project.model.definitions["prepare_faces"].kind == "group"
        assert [port.name for port in project.model.definitions["prepare_faces"].outputs] == ["vision", "language"]
        compile(project_path.read_text(), str(project_path), "exec")
        compile(group_source, str(group_path), "exec")

        check = subprocess.run(
            [
                sys.executable,
                "-c",
                "import runpy,sys; ns=runpy.run_path(sys.argv[1], run_name='__main__'); "
                "assert ns['g_vision_sink']==13; assert ns['g_language_sink']==25",
                str(project_path),
            ],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )
        assert check.returncode == 0, check.stderr
    finally:
        project.close()


def test_group_selection_disambiguates_repeated_consumer_port_names(tmp_path):
    source = (
        SOURCE_SEMANTIC_OUTPUTS.replace("vision: int", "value: int")
        .replace("language: int", "value: int")
        .replace("vision=g_vision", "value=g_vision")
        .replace("language=g_language", "value=g_language")
    )
    project_path = tmp_path / "duplicate_ports.py"
    project_path.write_text(source)
    project = Project(project_path)
    try:
        result = ScopeManager(project).create_from_selection(
            "prepare_faces", ["a1111111", "b2222222"]
        )
        group_source = (project.root / result["scope"]).read_text()
        group = ScopeManager(project).get(result["scope"])[1]

        assert '# graphimo:outputs prepare_faces ["value", "value_2"]' in group_source
        assert [port.name for port in group.definition.outputs] == ["value", "value_2"]
        assert [port.name for port in project.model.definitions["prepare_faces"].outputs] == [
            "value",
            "value_2",
        ]
    finally:
        project.close()


@pytest.mark.parametrize("ids", [[], ["a1111111"], ["missing1", "b2222222"]])
def test_group_selection_rejects_invalid_selection_without_changing_project(tmp_path, ids):
    project_path = tmp_path / "pipeline.py"
    project_path.write_text(SOURCE)
    project = Project(project_path)
    before = project_path.read_text()
    try:
        with pytest.raises(GraphError):
            ScopeManager(project).create_from_selection("invalid_group", ids)
        assert project_path.read_text() == before
        assert not (project.root / "groups").exists()
    finally:
        project.close()
