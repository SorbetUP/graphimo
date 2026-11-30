"""Block-level @node source editing preserves the containing module."""

from __future__ import annotations

import pytest

from graphimo.application import GraphimoApplication
from graphimo.instance import build_instance_source
from graphimo.metablocks import GraphimoHostAPI
from graphimo.components import ComponentError, ComponentLibrary


MODULE_SOURCE = (
    "from graphimo import node\n\n"
    "SCALE = 2\n\n"
    "def helper(value):\n"
    "    return value * SCALE\n\n\n"
    "@node\n"
    "def pablo(a: int, b: float) -> float:\n"
    "    result = helper(a) + b\n"
    "    return result\n\n\n"
    "@node\n"
    "def marie(value: int) -> int:\n"
    "    return helper(value)\n"
)

PABLO_UPDATED = (
    "@node\n"
    "def pablo(a: int, b: float) -> float:\n"
    "    score = helper(a) - b\n"
    "    return score\n"
)


def test_component_function_read_and_write_only_edit_the_selected_node(tmp_path):
    notebook = tmp_path / "research.py"
    notebook.write_text("# notebook\n", encoding="utf-8")
    library = ComponentLibrary(notebook)
    assert library.write("models.py", MODULE_SOURCE)["valid"] is True

    loaded = library.read_function("models.py", "pablo")
    assert loaded["source"] == (
        "@node\n"
        "def pablo(a: int, b: float) -> float:\n"
        "    result = helper(a) + b\n"
        "    return result\n"
    )
    assert loaded["source"].count("@node") == 1
    assert "def marie" not in loaded["source"]
    assert loaded["contract"]["inputs"] == [
        {
            "name": "a",
            "required": True,
            "annotation": "int",
            "has_default": False,
            "positional_only": False,
        },
        {
            "name": "b",
            "required": True,
            "annotation": "float",
            "has_default": False,
            "positional_only": False,
        },
    ]
    assert loaded["contract"]["outputs"][0]["expressions"] == ["result"]

    result = library.write_function(
        "models.py",
        "pablo",
        PABLO_UPDATED,
        expected_function_sha256=loaded["function_sha256"],
    )

    assert result["valid"] is True
    assert result["contract"]["outputs"][0]["expressions"] == ["score"]
    updated_module = (tmp_path / "components" / "models.py").read_text(encoding="utf-8")
    assert "from graphimo import node" in updated_module
    assert "SCALE = 2" in updated_module
    assert "def helper(value):\n    return value * SCALE" in updated_module
    assert "def marie(value: int) -> int:\n    return helper(value)" in updated_module
    assert PABLO_UPDATED in updated_module
    assert loaded["source_mode"] == "function"


@pytest.mark.parametrize(
    "invalid_source",
    [
        "@node\n@node\ndef pablo(a, b):\n    return a + b\n",
        "@node\ndef renamed(a, b):\n    return a + b\n",
        "@node\ndef pablo(a, b):\n    return (\n",
        "@node\ndef pablo(a, b):\n    return a + b\n\n@node\ndef extra():\n    return 1\n",
    ],
)
def test_invalid_function_edits_do_not_change_the_module(tmp_path, invalid_source):
    notebook = tmp_path / "research.py"
    notebook.write_text("# notebook\n", encoding="utf-8")
    library = ComponentLibrary(notebook)
    library.write("models.py", MODULE_SOURCE)
    before = (tmp_path / "components" / "models.py").read_bytes()
    loaded = library.read_function("models.py", "pablo")

    with pytest.raises(ComponentError):
        library.write_function(
            "models.py",
            "pablo",
            invalid_source,
            expected_function_sha256=loaded["function_sha256"],
        )

    assert (tmp_path / "components" / "models.py").read_bytes() == before


def test_function_write_uses_compare_and_swap_for_the_selected_callable(tmp_path):
    notebook = tmp_path / "research.py"
    notebook.write_text("# notebook\n", encoding="utf-8")
    library = ComponentLibrary(notebook)
    library.write("models.py", MODULE_SOURCE)
    loaded = library.read_function("models.py", "pablo")
    library.write_function(
        "models.py",
        "pablo",
        PABLO_UPDATED,
        expected_function_sha256=loaded["function_sha256"],
    )
    before_stale_write = (tmp_path / "components" / "models.py").read_bytes()

    with pytest.raises(ComponentError, match="changed since it was opened"):
        library.write_function(
            "models.py",
            "pablo",
            loaded["source"],
            expected_function_sha256=loaded["function_sha256"],
        )

    assert (tmp_path / "components" / "models.py").read_bytes() == before_stale_write


def test_invalid_node_contract_is_rejected_without_replacing_the_file(tmp_path):
    notebook = tmp_path / "research.py"
    notebook.write_text("# notebook\n", encoding="utf-8")
    library = ComponentLibrary(notebook)
    library.write("models.py", MODULE_SOURCE)
    loaded = library.read_function("models.py", "pablo")
    before = (tmp_path / "components" / "models.py").read_bytes()
    invalid_contract = (
        "@node\n"
        "def pablo(a, b=make_default()):\n"
        "    return a + b\n"
    )

    result = library.write_function(
        "models.py",
        "pablo",
        invalid_contract,
        expected_function_sha256=loaded["function_sha256"],
    )

    assert result["valid"] is False
    assert (tmp_path / "components" / "models.py").read_bytes() == before


def test_application_function_write_does_not_touch_marimo_instance_cells(tmp_path):
    notebook = tmp_path / "research.py"
    notebook.write_text("# notebook\n", encoding="utf-8")
    ComponentLibrary(notebook).write("models.py", MODULE_SOURCE)
    notebook_actions = []
    application = GraphimoApplication(
        GraphimoHostAPI(
            "project",
            notebook,
            invoke_notebook=lambda action, args: notebook_actions.append((action, args)),
        )
    )
    read = application.execute("component.function.read", {"path": "models.py", "callable": "pablo"})
    before_call, _ = build_instance_source(
        "pablo", {"a": "input_value", "b": "0.25"}, instance_id="4f82b12a", component_path="models.py"
    )

    written = application.execute(
        "component.function.write",
        {
            "path": "models.py",
            "callable": "pablo",
            "source": PABLO_UPDATED,
            "expected_function_sha256": read["function_sha256"],
        },
    )
    after_read = application.execute(
        "component.function.read", {"path": "models.py", "callable": "pablo"}
    )
    after_call, _ = build_instance_source(
        "pablo", {"a": "input_value", "b": "0.25"}, instance_id="4f82b12a", component_path="models.py"
    )

    assert written["valid"] is True
    assert after_read["source"] == PABLO_UPDATED
    assert after_call == before_call
    assert notebook_actions == []


def test_single_node_file_uses_module_source_mode_and_allows_import_edits(tmp_path):
    notebook = tmp_path / "research.py"
    notebook.write_text("# notebook\n", encoding="utf-8")
    library = ComponentLibrary(notebook)
    source = "from graphimo import node\n\n@node\ndef function(value):\n    return value\n"
    library.write("single.py", source)
    source = library.read_source("single.py")
    loaded = library.read_function("single.py", "function")
    assert loaded["source_mode"] == "module"
    assert loaded["source"] == source
    replacement = "import math\nfrom graphimo import node\n\n@node\ndef function(value):\n    return math.ceil(value)\n"
    result = library.write_function(
        "single.py",
        "function",
        replacement,
        expected_source_sha256=loaded["source_sha256"],
        source_mode="module",
    )
    assert result["valid"] is True
    updated = library.read_function("single.py", "function")["source"]
    assert "import math" in updated
    assert "return math.ceil(value)" in updated


def test_function_rename_replaces_node_name_and_exposes_new_display_hash(tmp_path):
    notebook = tmp_path / "research.py"
    notebook.write_text("# notebook\n", encoding="utf-8")
    library = ComponentLibrary(notebook)
    source = "from graphimo import node\n\n@node\ndef function(value: int) -> int:\n    return value + 1\n"
    library.write("single.py", source)
    opened = library.read_function("single.py", "function")
    edited = opened["source"].replace("def function(", "def load_lfw(")
    renamed = library.rename_function(
        "single.py",
        "function",
        edited,
        expected_source_sha256=opened["source_sha256"],
        source_mode=opened["source_mode"],
    )
    assert renamed["valid"] is True
    assert renamed["previous_callable"] == "function"
    assert renamed["callable"] == "load_lfw"
    assert library.read_function("single.py", "load_lfw")["source"] == edited
    assert library.list()["items"][0]["nodes"] == ["load_lfw"]


def test_multi_node_function_rename_preserves_sibling_nodes(tmp_path):
    notebook = tmp_path / "research.py"
    notebook.write_text("# notebook\n", encoding="utf-8")
    library = ComponentLibrary(notebook)
    library.write("models.py", MODULE_SOURCE)
    opened = library.read_function("models.py", "pablo")
    edited = opened["source"].replace("def pablo(", "def load_lfw(")
    renamed = library.rename_function(
        "models.py",
        "pablo",
        edited,
        expected_source_sha256=opened["source_sha256"],
        source_mode="function",
    )
    assert renamed["valid"] is True
    updated = library.read_source("models.py")
    assert "def load_lfw(a: int, b: float)" in updated
    assert "def pablo(" not in updated
    assert "def marie(value: int)" in updated
    assert library.read_function("models.py", "marie")["source_mode"] == "function"


def test_function_rename_rejects_stale_display_hash_without_mutation(tmp_path):
    notebook = tmp_path / "research.py"
    notebook.write_text("# notebook\n", encoding="utf-8")
    library = ComponentLibrary(notebook)
    library.write("models.py", MODULE_SOURCE)
    opened = library.read_function("models.py", "pablo")
    before = library.read_source("models.py")
    with pytest.raises(ComponentError, match="changed since it was opened"):
        library.rename_function(
            "models.py",
            "pablo",
            opened["source"].replace("def pablo(", "def load_lfw("),
            expected_source_sha256="0" * 64,
            source_mode=opened["source_mode"],
        )
    assert library.read_source("models.py") == before


def test_application_rename_rolls_component_source_back_when_kernel_migration_fails(tmp_path):
    notebook = tmp_path / "research.py"
    notebook.write_text("# notebook\n", encoding="utf-8")
    library = ComponentLibrary(notebook)
    source = "from graphimo import node\n\n@node\ndef function(value):\n    return value\n"
    library.write("single.py", source)
    original = library.read_source("single.py")
    opened = library.read_function("single.py", "function")
    edited = opened["source"].replace("def function(", "def load_lfw(")

    def fail_kernel(action, args):
        assert action == "rename_component_function"
        assert args["old_callable"] == "function"
        assert args["new_callable"] == "load_lfw"
        raise RuntimeError("kernel rejected rename batch")

    application = GraphimoApplication(
        GraphimoHostAPI("project", notebook, invoke_notebook=fail_kernel)
    )
    with pytest.raises(ValueError, match="source was restored"):
        application.execute(
            "component.function.rename",
            {
                "path": "single.py",
                "callable": "function",
                "source": edited,
                "source_mode": "module",
                "expected_source_sha256": opened["source_sha256"],
            },
        )
    assert library.read_source("single.py") == original

