from __future__ import annotations

import re

import pytest

from graphimo import (
    Binding,
    binding_kind,
    build_instance_source,
    disconnect_instance_source,
    disable_instance_source,
    duplicate_instance_sources,
    enable_instance_source,
    new_instance_id,
    output_expression,
    parse_disabled_instance_source,
    parse_instance_source,
    reconnect_instance_source,
    result_variable,
    runtime_symbol,
    set_instance_binding,
)


def test_build_instance_source_matches_canonical_snapshot() -> None:
    source, spec = build_instance_source(
        "normalize",
        {"dataset": "g_load_a19d0c21", "mean": "0.0", "std": "1.0"},
        instance_id="4f2a7c91",
    )
    assert source == (
        "# Graphimo node: normalize\n"
        "# Graphimo instance: 4f2a7c91\n"
        "g_normalize_4f2a7c91 = normalize(\n"
        "    dataset=g_load_a19d0c21,\n"
        "    mean=0.0,\n"
        "    std=1.0,\n"
        ")"
    )
    assert spec.instance_id == "4f2a7c91"
    assert spec.result_var == "g_normalize_4f2a7c91"
    assert spec.bindings == (
        Binding("dataset", "g_load_a19d0c21"),
        Binding("mean", "0.0"),
        Binding("std", "1.0"),
    )


def test_ids_and_result_variables_are_valid_and_unique() -> None:
    ids = {new_instance_id() for _ in range(100)}
    assert len(ids) == 100
    assert all(re.fullmatch(r"[0-9a-f]{8}", value) for value in ids)
    assert result_variable("123 normalize", "aabbccdd") == "g_node_123_normalize_aabbccdd"
    assert result_variable("class", "aabbccdd") == "g_class_aabbccdd"
    first, first_spec = build_instance_source("normalize", {})
    second, second_spec = build_instance_source("normalize", {})
    assert first != second
    assert first_spec.instance_id != second_spec.instance_id


def test_build_parse_round_trip_and_safe_rejection() -> None:
    source, _ = build_instance_source(
        "scale", {"x": "g_source_aabbccdd[0]", "factor": "0.5"}, instance_id="0123abcd"
    )
    parsed = parse_instance_source(source)
    assert parsed is not None
    assert parsed.bindings == (Binding("x", "g_source_aabbccdd[0]"), Binding("factor", "0.5"))

    assert parse_instance_source("g_scale_0123abcd = scale(x=1)") is None
    assert parse_instance_source(source + "\nprint('extra statement')") is None
    assert parse_instance_source(source.replace("g_scale_0123abcd", "other")) is None
    assert parse_instance_source(source.replace("scale(\n", "scale(*values,\n")) is None


def test_duplicate_instance_sources_get_fresh_ids_and_remap_selected_edges() -> None:
    upstream, upstream_spec = build_instance_source("load_data", {}, instance_id="a1b2c3d4")
    downstream, downstream_spec = build_instance_source(
        "normalize",
        {"dataset": upstream_spec.result_var},
        instance_id="b2c3d4e5",
    )
    follower = f"preview = {upstream_spec.result_var}[0]\n"

    cloned = duplicate_instance_sources([upstream, downstream, follower])
    cloned_upstream = parse_instance_source(cloned[0])
    cloned_downstream = parse_instance_source(cloned[1])
    assert cloned_upstream is not None and cloned_downstream is not None
    assert cloned_upstream.instance_id not in {
        upstream_spec.instance_id,
        downstream_spec.instance_id,
    }
    assert cloned_downstream.instance_id not in {
        upstream_spec.instance_id,
        downstream_spec.instance_id,
    }
    assert cloned_downstream.bindings[0].expression == cloned_upstream.result_var
    assert cloned[2] == f"preview = {cloned_upstream.result_var}[0]\n"
    assert cloned[0] != upstream and cloned[1] != downstream


def test_reconnect_changes_only_the_requested_binding() -> None:
    source, _ = build_instance_source(
        "combine", {"left": "left_source", "right": "right_source"}, instance_id="12345678"
    )
    changed = reconnect_instance_source(source, input_name="right", expression="new_right[1]")
    parsed = parse_instance_source(changed)
    assert parsed is not None
    assert parsed.bindings == (Binding("left", "left_source"), Binding("right", "new_right[1]"))

    with pytest.raises(ValueError, match="no input named"):
        reconnect_instance_source(source, input_name="missing", expression="x")
    with pytest.raises(ValueError, match="valid Python"):
        reconnect_instance_source(source, input_name="right", expression="not valid !")
    with pytest.raises(ValueError, match="canonical"):
        reconnect_instance_source("result = combine()", input_name="right", expression="x")


def test_disconnect_removes_only_the_requested_binding() -> None:
    source, _ = build_instance_source(
        "combine", {"left": "left_source", "right": "right_source"}, instance_id="12345678"
    )
    disconnected = disconnect_instance_source(source, input_name="right")
    parsed = parse_instance_source(disconnected)
    assert parsed is not None
    assert parsed.bindings == (Binding("left", "left_source"),)
    assert parsed.instance_id == "12345678"
    with pytest.raises(ValueError, match="no bound input"):
        disconnect_instance_source(disconnected, input_name="right")


def test_output_expression_uses_result_or_tuple_index() -> None:
    _, instance = build_instance_source("split", {}, instance_id="f00dbabe")
    assert output_expression(instance, 0, 1) == "g_split_f00dbabe"
    assert output_expression(instance, 2, 3) == "g_split_f00dbabe[2]"
    with pytest.raises(IndexError):
        output_expression(instance, 3, 3)


def test_disable_and_enable_are_lossless_and_refuse_unowned_source() -> None:
    source, _ = build_instance_source(
        "normalize", {"dataset": "dataset_a", "scale": "1.0"}, instance_id="4f2a7c91"
    )
    disabled = disable_instance_source(source)
    assert disabled.startswith("# graphimo:disabled-begin\n")
    assert "# Graphimo node: normalize" in disabled
    assert enable_instance_source(disabled) == source

    with pytest.raises(ValueError, match="valid Graphimo"):
        disable_instance_source("result = normalize(dataset_a)")
    with pytest.raises(ValueError, match="duplicated"):
        enable_instance_source(disabled + "\n# graphimo:disabled-end")
    with pytest.raises(ValueError, match="commented line"):
        enable_instance_source(disabled.replace("#     scale=1.0,", "    scale=1.0,"))


def test_component_instances_carry_a_namespaced_runtime_symbol() -> None:
    source, spec = build_instance_source(
        "normalize",
        {"value": "data"},
        instance_id="4f2a7c91",
        component_path="images/normalize.py",
    )
    symbol = runtime_symbol("images/normalize.py", "normalize")
    assert symbol.startswith("__graphimo_c_")
    assert symbol.endswith("_normalize")
    assert source == (
        "# Graphimo node: normalize\n"
        "# Graphimo component: images/normalize.py\n"
        "# Graphimo instance: 4f2a7c91\n"
        f"g_normalize_4f2a7c91 = {symbol}(\n"
        "    value=data,\n"
        ")"
    )
    parsed = parse_instance_source(source)
    assert parsed is not None
    assert parsed.component_path == "images/normalize.py"
    assert parsed.bindings == (Binding("value", "data"),)

    reconnected = reconnect_instance_source(source, input_name="value", expression="other")
    assert parse_instance_source(reconnected).component_path == "images/normalize.py"
    assert symbol in reconnected
    disconnected = disconnect_instance_source(source, input_name="value")
    assert parse_instance_source(disconnected).component_path == "images/normalize.py"
    disabled = disable_instance_source(source)
    assert enable_instance_source(disabled) == source
    assert parse_disabled_instance_source(disabled).component_path == "images/normalize.py"

    assert runtime_symbol("images/normalize.py", "normalize") != runtime_symbol(
        "tables/normalize.py", "normalize"
    )
    assert runtime_symbol("images/normalize.py", "normalize") == symbol
    assert binding_kind("__import__('json').loads('2')") == "literal"
    assert binding_kind("data") == "variable"
    assert binding_kind("10") == "literal"
    assert binding_kind("g_source_4f2a7c91[1]") == "expression"
    assert binding_kind("g_source_4f2a7c91[1]", {"g_source_4f2a7c91"}) == "output_reference"
    assert binding_kind("x + y") == "expression"
    assert binding_kind("dataset[0]") == "expression"

    with pytest.raises(ValueError, match="component_path"):
        build_instance_source("normalize", {}, component_path="../escape.py")
    assert parse_instance_source(source.replace(symbol, "normalize")) is None


def test_set_instance_binding_adds_or_replaces_one_binding() -> None:
    source, _ = build_instance_source(
        "multiply", {"x": "data"}, instance_id="abcd1234", component_path="math/ops.py"
    )
    added = set_instance_binding(source, input_name="factor", expression="5")
    parsed = parse_instance_source(added)
    assert parsed is not None
    assert parsed.component_path == "math/ops.py"
    assert parsed.bindings == (Binding("x", "data"), Binding("factor", "5"))
    replaced = set_instance_binding(added, input_name="x", expression="other[2]")
    parsed = parse_instance_source(replaced)
    assert parsed is not None
    assert parsed.bindings == (Binding("x", "other[2]"), Binding("factor", "5"))
    with pytest.raises(ValueError, match="input_name"):
        set_instance_binding(added, input_name="bad-name", expression="1")
    with pytest.raises(ValueError, match="canonical"):
        set_instance_binding("result = multiply()", input_name="x", expression="1")
