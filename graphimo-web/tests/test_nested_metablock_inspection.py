"""Live nested MetaBlock runtime-reference tests using a real IPykernel."""

from pathlib import Path

import pytest

from graphimo_web.extensions import ExtensionManager
from graphimo_web.groups import GroupSource
from graphimo_web.project import Project
from graphimo_web.scopes import ScopeManager
from graphimo_web.source import GraphError
from graphimo_web.new import TEMPLATE


@pytest.fixture
def project(tmp_path):
    path = tmp_path / "experiment.py"
    path.write_text(TEMPLATE)
    project = Project(path)
    yield project
    project.close()


def run(project, target):
    project.run(target)
    project.worker.join(90)
    assert not project.worker.is_alive()
    assert not project.notice, project.notice
    assert all(value["status"] != "error" for value in project.state.values()), project.state


def make_nested_model(project):
    scopes = ScopeManager(project)
    extensions = ExtensionManager(project)
    outer = scopes.create("outer")
    inner = scopes.create("inner", outer["scope"])
    model = extensions.create(
        "pytorch.model",
        "NestedAttention",
        {"template": "self_attention"},
        parent=inner["scope"],
    )

    inner_view = scopes.view(inner["scope"])
    model_node = next(item for item in inner_view["instances"] if item["id"] == model["instance"])
    scopes.edit(inner["scope"], "return", {"expression": model_node["variable"]})

    outer_view = scopes.view(outer["scope"])
    inner_node = next(item for item in outer_view["instances"] if item["id"] == inner["instance"])
    scopes.edit(outer["scope"], "binding", {
        "id": inner_node["id"],
        "input": "value",
        "expression": "value",
    })
    scopes.edit(outer["scope"], "return", {"expression": inner_node["variable"]})
    project.edit("binding", {"id": outer["instance"], "input": "value", "expression": "33"})
    run(project, outer["instance"])
    return scopes, extensions, outer, inner, model


def nested_reference(outer, inner, model):
    return {
        "kind": "nested",
        "owner": outer["instance"],
        "groups": [inner["instance"]],
        "scope": inner["scope"],
        "instance": model["instance"],
    }


def add_failure_after_meta(project, scopes, inner, model):
    failure_source = project.root / "nested_failure.py"
    failure_source.write_text(
        "# graphimo:node\n"
        "def fail_after_meta(model):\n"
        "    raise RuntimeError('intentional nested inspection cleanup test')\n"
    )
    path, group = scopes.get(inner["scope"])
    lines = group.source.splitlines(keepends=True)
    lines.insert(group.fn.lineno - 2, "# graphimo:node\nfrom nested_failure import fail_after_meta\n\n")
    updated = GroupSource("".join(lines), project.root)
    fail_id = updated.model.add("fail_after_meta")
    scopes.save(path, updated)
    scopes.edit(inner["scope"], "connect", {
        "source": model["instance"],
        "target": fail_id,
        "input": "model",
        "output": 0,
    })
    return fail_id


def test_nested_group_runtime_inspection_uses_live_kernel_model(project):
    pytest.importorskip("torch")
    scopes, extensions, outer, inner, model = make_nested_model(project)
    outer_runtime = project.state[outer["instance"]]
    nested_runtime = outer_runtime["inner"][inner["instance"]]
    assert nested_runtime["status"] == "valid"
    assert nested_runtime["inner"][model["instance"]]["status"] == "valid"

    view = scopes.view(inner["scope"], outer["instance"] + "/" + inner["instance"])
    meta = next(item for item in view["instances"] if item["id"] == model["instance"])
    assert meta["runtime"]["status"] == "valid"
    expected_outer_ids = {
        item["id"] for item in scopes.view(outer["scope"])["instances"]
        if item["definition"]["kind"] != "boundary"
    }
    expected_inner_ids = {
        item["id"] for item in view["instances"]
        if item["definition"]["kind"] != "boundary"
    }
    assert set(outer_runtime["inner"]) == expected_outer_ids
    assert outer["instance"] not in outer_runtime["inner"]
    assert set(nested_runtime["inner"]) == expected_inner_ids

    reference = nested_reference(outer, inner, model)
    meta_function = meta["function"]
    group_module = ".".join(Path(inner["scope"]).with_suffix("").parts)
    project.kernel.execute(
        "import sys\n"
        f"assert getattr(__g_ns[{project.model.instances[outer['instance']].function!r}], '__graphimo_is_group__', False)\n"
        f"assert getattr(getattr(sys.modules[{group_module!r}], {meta_function!r}), '__graphimo_meta_scope__', None) == {model['id']!r}"
    )
    key = "__graphimo_nested__:" + "/".join([
        project.model.instances[outer["instance"]].variable,
        inner["instance"],
        model["instance"],
    ])
    project.kernel.execute(
        "from graphimo_web.kernel_support import _nested_results, _runtime_owner\n"
        "assert _runtime_owner.get() is None\n"
        f"assert {{key for key in _nested_results if key.startswith('__graphimo_nested__:{project.model.instances[outer['instance']].variable}/')}} == {{{key!r}}}"
    )
    before = extensions.inspect(model["id"], reference, {"shape": [2, 8, 32]})
    assert before["input"]["shape"] == [2, 8, 32]
    assert before["output"]["output"]["shape"] == [2, 8, 32]
    assert before["parameters"] > 0

    # Mutate the existing kernel object. The next inspection must observe this
    # exact object, rather than constructing or transferring a second model.
    project.kernel.execute(
        "from graphimo_web.kernel_support import nested_runtime_object\n"
        f"import torch\nmodel = nested_runtime_object({key!r})\n"
        "model.register_parameter('graphimo_runtime_probe', torch.nn.Parameter(torch.zeros(3)))"
    )
    after = extensions.inspect(model["id"], reference, {"shape": [2, 8, 32]})
    assert after["parameters"] == before["parameters"] + 3

    # The addon uses a temporary alias in __g_results; it must be removed even
    # after successful inspection and must not alter the published event tree.
    project.kernel.execute(
        "assert not any(str(key).startswith('__graphimo_nested_inspect__:') for key in __g_results)"
    )
    assert set(project.state[outer["instance"]]["inner"]) == expected_outer_ids

    # A dependent failure after the MetaBlock call must purge the already
    # captured object, and the next successful owner run must repopulate it.
    failure_id = add_failure_after_meta(project, scopes, inner, model)
    project.run(outer["instance"])
    project.worker.join(90)
    assert not project.worker.is_alive()
    assert project.state[outer["instance"]]["status"] == "error"
    project.kernel.execute(
        "from graphimo_web.kernel_support import _nested_results\n"
        f"assert {key!r} not in _nested_results"
    )
    with pytest.raises(GraphError, match="Run the containing Group"):
        extensions.inspect(model["id"], reference, {"shape": [2, 8, 32]})

    scopes.edit(inner["scope"], "delete", {"id": failure_id})
    run(project, outer["instance"])
    rerun = extensions.inspect(model["id"], reference, {"shape": [2, 8, 32]})
    assert rerun["parameters"] == before["parameters"]


def test_nested_inspection_rejects_wrong_scope_owner_or_leaf(project):
    pytest.importorskip("torch")
    _, extensions, outer, inner, model = make_nested_model(project)
    reference = nested_reference(outer, inner, model)

    wrong_owner = {**reference, "owner": inner["instance"]}
    with pytest.raises(GraphError, match="root Group"):
        extensions.inspect(model["id"], wrong_owner, {"shape": [2, 8, 32]})

    wrong_scope = {**reference, "scope": outer["scope"]}
    with pytest.raises(GraphError, match="scope does not match"):
        extensions.inspect(model["id"], wrong_scope, {"shape": [2, 8, 32]})

    wrong_path = {**reference, "groups": ["not-a-group"]}
    with pytest.raises(GraphError, match="does not traverse"):
        extensions.inspect(model["id"], wrong_path, {"shape": [2, 8, 32]})

    wrong_leaf = {**reference, "instance": inner["instance"]}
    with pytest.raises(GraphError, match="not this MetaBlock"):
        extensions.inspect(model["id"], wrong_leaf, {"shape": [2, 8, 32]})


def test_nested_inspection_rejects_unmaterialized_metablock(project):
    pytest.importorskip("torch")
    _, extensions, outer, inner, model = make_nested_model(project)
    current = extensions.view(model["id"])
    extensions.edit(model["id"], "apply", {
        "revision": current["revision"],
        "intent": {
            "type": "set_model_parameter",
            "name": "d_model",
            "value": 40,
        },
    })
    with pytest.raises(GraphError, match="source is stale"):
        extensions.inspect(
            model["id"], nested_reference(outer, inner, model), {"shape": [2, 8, 40]}
        )
