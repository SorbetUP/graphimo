"""Unit tests for graphimo.preview.rich_cell_output (rich marimo output capture)."""

from __future__ import annotations

import base64
import json

import pytest

from graphimo.preview import rich_cell_output


class FakeRendered:
    def __init__(self, mimetype: str, data):
        self.mimetype = mimetype
        self.data = data


def test_matplotlib_mimebundle_json_string_yields_image_data_url():
    png = base64.b64encode(b"\x89PNG-fake").decode("ascii")
    bundle = {"image/png": "data:image/png;base64," + png, "application/vnd.marimo+metadata": {}}
    out = rich_cell_output(FakeRendered("application/vnd.marimo+mimebundle", json.dumps(bundle)))
    assert out["image_data_url"] == "data:image/png;base64," + png
    assert out["image_mime"] == "image/png"
    assert "image/png" in out["preview"]
    assert out["mimetype"] == "application/vnd.marimo+mimebundle"


def test_mimebundle_dict_payload_yields_image():
    png = base64.b64encode(b"png-bytes").decode("ascii")
    out = rich_cell_output(
        FakeRendered(
            "application/vnd.marimo+mimebundle", {"image/png": "data:image/png;base64," + png}
        )
    )
    assert out["image_data_url"].startswith("data:image/png;base64,")


def test_direct_image_bytes_become_data_url():
    out = rich_cell_output(FakeRendered("image/png", b"\x89PNG-raw"))
    assert out["image_data_url"] == "data:image/png;base64," + base64.b64encode(
        b"\x89PNG-raw"
    ).decode("ascii")
    assert out["preview"].startswith("Image output (image/png")


def test_base64_string_without_prefix_is_wrapped():
    payload = base64.b64encode(b"jpeg-bytes").decode("ascii")
    out = rich_cell_output(FakeRendered("image/jpeg", payload))
    assert out["image_data_url"] == "data:image/jpeg;base64," + payload


def test_invalid_base64_is_not_wrapped():
    out = rich_cell_output(FakeRendered("image/png", "!!!not-base64!!!"))
    assert "image_data_url" not in out


def test_oversized_image_is_dropped():
    out = rich_cell_output(FakeRendered("image/png", b"x" * (400 * 1024)))
    assert "image_data_url" not in out


def test_svg_payload_is_accepted_only_when_it_looks_like_svg():
    svg = "<svg xmlns='http://www.w3.org/2000/svg'></svg>"
    out = rich_cell_output(FakeRendered("image/svg+xml", svg))
    assert out["image_data_url"].startswith("data:image/svg+xml;base64,")
    bad = rich_cell_output(FakeRendered("image/svg+xml", "<html>no</html>"))
    assert "image_data_url" not in bad


def test_dataframe_html_output_produces_structured_table():
    pd = pytest.importorskip("pandas")
    df = pd.DataFrame({"name": ["alice", "bob"], "score": [0.91, 0.7]})
    out = rich_cell_output(
        FakeRendered("text/html", "<table><tr><td>alice</td></tr></table>"),
        defs=["df"],
        namespace={"df": df},
    )
    assert out["table"]["columns"] == ["name", "score"]
    assert out["table"]["rows"] == [["alice", "0.91"], ["bob", "0.7"]]
    assert out["table"]["shape"] == [2, 2]
    assert out["table"]["truncated_rows"] is False


def test_dataframe_table_is_bounded():
    pd = pytest.importorskip("pandas")
    df = pd.DataFrame({f"c{i}": range(100) for i in range(30)})
    out = rich_cell_output(
        FakeRendered("text/html", "<table>x</table>"), defs=["df"], namespace={"df": df}
    )
    table = out["table"]
    assert len(table["columns"]) == 12
    assert len(table["rows"]) == 12
    assert table["shape"] == [100, 30]
    assert table["truncated_rows"] is True
    assert table["truncated_cols"] is True


def test_html_table_without_dataframe_in_namespace_has_no_table():
    out = rich_cell_output(
        FakeRendered("text/html", "<table>x</table>"), defs=["x"], namespace={"x": 42}
    )
    assert "table" not in out


def test_json_mimebundle_produces_pretty_json_text():
    bundle = {"application/json": {"a": 1, "b": [1, 2]}, "text/plain": "x"}
    out = rich_cell_output(FakeRendered("application/vnd.marimo+mimebundle", json.dumps(bundle)))
    assert out["json_mime"] == "application/json"
    assert '"a": 1' in out["json_text"]


def test_plotly_bundle_keeps_json_even_without_kaleido():
    bundle = {"application/vnd.plotly.v1+json": {"data": [], "layout": {}}, "text/plain": "plot"}
    out = rich_cell_output(
        FakeRendered("application/vnd.marimo+mimebundle", json.dumps(bundle)),
        defs=[],
        namespace={},
    )
    assert out["json_mime"] == "application/vnd.plotly.v1+json"
    assert '"data"' in out["json_text"]


def test_dict_def_with_container_preview_gets_json_text():
    out = rich_cell_output(
        FakeRendered("text/plain", "{'k': 1}"),
        defs=["result"],
        namespace={"result": {"k": 1}},
    )
    assert out["json_text"] is not None and '"k": 1' in out["json_text"]
    assert out["json_var"] == "result"


def test_legacy_fields_are_preserved():
    out = rich_cell_output(FakeRendered("text/plain", "hello world"))
    assert out == {
        "mimetype": "text/plain",
        "preview": "hello world",
        "truncated": False,
        "bytes": 11,
    }
    binary = rich_cell_output(FakeRendered("application/octet-stream", b"\x00\x01"))
    assert binary["preview"] == "Binary output (2 bytes)"
    listed = rich_cell_output(FakeRendered("text/plain", [1, 2, 3, 4, 5, 6, 7, 8]))
    assert "…" in listed["preview"] and "8 items" in listed["preview"]


def test_preview_is_truncated_at_500_chars():
    out = rich_cell_output(FakeRendered("text/plain", "x" * 5000))
    assert len(out["preview"]) == 500
    assert out["truncated"] is True


def test_marimo_ui_element_html_picks_dataframe_from_last_code_line():
    pd = pytest.importorskip("pandas")
    df = pd.DataFrame({"a": [1]})
    other = pd.DataFrame({"b": [2]})
    html = "<marimo-ui-element object-id='x'></marimo-ui-element>"
    out = rich_cell_output(
        FakeRendered("text/html", html),
        defs=["other", "df"],
        namespace={"other": other, "df": df},
        code="other = ...\ndf",
    )
    assert out["table"]["columns"] == ["a"]


def test_marimo_ui_element_without_tabular_def_has_no_table():
    html = "<marimo-ui-element object-id='x'></marimo-ui-element>"
    out = rich_cell_output(
        FakeRendered("text/html", html), defs=["x"], namespace={"x": 1}, code="x"
    )
    assert "table" not in out


def test_real_marimo_formatters_figure_dataframe_dict():
    """Feed outputs produced by marimo 0.25.2's own formatters into rich_cell_output."""
    pytest.importorskip("marimo")
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd
    from marimo._output.formatting import try_format

    fig, ax = plt.subplots()
    ax.plot([1, 2, 3])
    figure_out = rich_cell_output(try_format(fig), ["fig"], {"fig": fig}, "fig")
    assert figure_out["image_data_url"].startswith("data:image/png;base64,")
    assert figure_out["image_mime"] == "image/png"
    assert "__metadata__" not in figure_out["preview"]

    df = pd.DataFrame({"name": ["alice", "bob"], "score": [0.91, 0.7]})
    df_out = rich_cell_output(try_format(df), ["df"], {"df": df}, "df")
    assert df_out["table"]["columns"] == ["name", "score"]
    assert df_out["table"]["rows"] == [["alice", "0.91"], ["bob", "0.7"]]
    assert df_out["table"]["shape"] == [2, 2]

    metrics = {"acc": 0.81, "f1": 0.74}
    dict_out = rich_cell_output(try_format(metrics), ["metrics"], {"metrics": metrics}, "metrics")
    assert '"acc": 0.81' in dict_out["json_text"]


def test_never_raises_on_hostile_payload():
    class Evil:
        def __str__(self):
            raise RuntimeError("boom")

    out = rich_cell_output(FakeRendered("text/plain", Evil()))
    assert out["mimetype"] == "text/plain"
    assert isinstance(out["preview"], str)
    broken_bundle = rich_cell_output(FakeRendered("application/vnd.marimo+mimebundle", "{not json"))
    assert broken_bundle["preview"] == "{not json"[:500]
