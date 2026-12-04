from __future__ import annotations

import ast
import runpy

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
        assert project.layout[result["instance"]] == {"x": 487.5, "y": 0}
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
        namespace = runpy.run_path(str(project_path), run_name="__main__")
        assert namespace["g_sink"] == 7
        assert ast.parse(group_source)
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
