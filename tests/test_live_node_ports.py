"""Live marimo-kernel coverage for the formal @node port projection.

These tests start a real marimo 0.25.2 kernel and drive it through the same
Graphimo service the Zeron plugin and agents use, so the projection, the
multi-output wiring, the component collision handling and the canonical
refresh are all verified against the execution engine that owns them.
"""

from __future__ import annotations

import importlib.util
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

import pytest

from graphimo.client import GraphimoClient, GraphimoServiceError
from graphimo.instance import result_variable
from graphimo.service.server import GraphimoService

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("marimo") is None, reason="marimo is not installed"
)

ROOT = Path(__file__).resolve().parents[1]

NORMALIZE_SOURCE = (
    "from graphimo import node\n\n"
    "@node\n"
    "def normalize(value: int, scale: int = 2) -> int:\n"
    "    return value * scale\n"
)
NORMALIZE_SOURCE_V2 = NORMALIZE_SOURCE.replace(
    "return value * scale", "return value * (scale + 10)"
)
TABLES_SOURCE = (
    "from graphimo import node\n\n"
    "SCALE = 2\n\n"
    "def helper(value):\n"
    "    return value * SCALE\n\n\n"
    "@node\n"
    "def normalize(value: int, scale: int = 2) -> int:\n"
    "    return value * scale\n\n\n"
    "@node\n"
    "def auxiliary(value: int) -> int:\n"
    "    return helper(value)\n"
)
SPLIT_SOURCE = (
    "from graphimo import node\n\n"
    "@node\n"
    "def split(value: int) -> tuple[int, int, int]:\n"
    "    return value, value + 1, value * 2\n"
)

RENAME_SOURCE = (
    "from graphimo import node\n\n@node\ndef function(value: int) -> int:\n    return value * 2\n"
)

CONSUMER_SOURCE = (
    "from graphimo import node\n\n@node\ndef consume(value: int) -> int:\n    return value + 1\n"
)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_output(
    project, cell_id: str, name: str, timeout: float = 8.0, expected_preview: str | None = None
):
    deadline = time.monotonic() + timeout
    snapshot = None
    while time.monotonic() < deadline:
        snapshot = project.inspect_notebook()
        cell = next((item for item in snapshot["cells"] if item["id"] == cell_id), None)
        if cell is not None:
            output = next((item for item in cell.get("outputs", []) if item["name"] == name), None)
            if output is not None and (
                expected_preview is None or output.get("preview") == expected_preview
            ):
                return output, snapshot
        time.sleep(0.1)
    raise AssertionError(
        "timed out waiting for output "
        + json.dumps(
            [
                {
                    "id": cell.get("id"),
                    "source": cell.get("source", "")[:200],
                    "errors": cell.get("errors"),
                    "status": cell.get("status"),
                    "outputs": cell.get("outputs"),
                }
                for cell in (snapshot or {}).get("cells", [])
            ],
            ensure_ascii=False,
        )
    )


@pytest.fixture
def live_kernel(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from websockets.sync.client import connect

    monkeypatch.setenv("GRAPHIMO_ARTIFACT_STORE", str(tmp_path / "artifact-store"))
    notebook = tmp_path / "ports-live.py"
    notebook.write_text(
        "import marimo\n__generated_with = '0.25.2'\napp = marimo.App()\n"
        "if __name__ == '__main__': app.run()\n",
        encoding="utf-8",
    )
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    pythonpath = [str(ROOT)]
    if env.get("PYTHONPATH"):
        pythonpath.append(env["PYTHONPATH"])
    env["PYTHONPATH"] = os.pathsep.join(pythonpath)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    log_path = tmp_path / "marimo.log"
    process = None
    service = GraphimoService(manifest_path=tmp_path / "service.json").start()
    try:
        with log_path.open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "marimo",
                    "edit",
                    str(notebook),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--headless",
                    "--no-token",
                    "--no-sandbox",
                    "--skip-update-check",
                ],
                cwd=tmp_path,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        deadline = time.monotonic() + 25
        session = None
        while time.monotonic() < deadline:
            if process.poll() is not None:
                log_path.flush()
                raise AssertionError(log_path.read_text(encoding="utf-8"))
            try:
                with urlopen(base + "/api/sessions", timeout=1):
                    break
            except OSError:
                time.sleep(0.1)
        with connect(f"ws://127.0.0.1:{port}/ws?session_id=graphimo-ports-live") as websocket:
            while time.monotonic() < deadline:
                message = json.loads(websocket.recv(timeout=max(0.1, deadline - time.monotonic())))
                if message.get("op") == "kernel-ready":
                    break
            else:
                raise AssertionError("marimo kernel did not become ready")
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    log_path.flush()
                    raise AssertionError(log_path.read_text(encoding="utf-8"))
                try:
                    with urlopen(base + "/api/sessions", timeout=1) as response:
                        sessions = json.loads(response.read().decode())
                    if sessions:
                        session = next(iter(sessions))
                        break
                except Exception:
                    time.sleep(0.1)
            assert session, log_path.read_text(encoding="utf-8")

        client = GraphimoClient(service.url, service.token)
        project = client.open_project(notebook)
        client.attach_kernel(project, url=base, token="", session_id=session)
        yield project
        project.close()
    finally:
        if process is not None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
        service.close()


def test_live_kernel_projects_formal_ports_collisions_and_refresh(live_kernel) -> None:
    project = live_kernel

    # The Graphimo Add action creates a reusable @node definition and a
    # separate canonical marimo invocation. It must never submit an empty
    # scratch cell to marimo.
    empty_block = project.execute("block.add", {})
    assert empty_block["kind"] == "block"
    assert "@node" not in empty_block["source"]
    assert "# Graphimo instance:" in empty_block["source"]
    definition = project.execute(
        "component.function.read",
        {"path": empty_block["component_id"], "callable": empty_block["callable"]},
    )
    assert definition["source"].count("@node") == 1
    assert f"def {empty_block['callable']}():" in definition["source"]
    empty_snapshot = project.inspect_notebook()
    empty_cell = next(
        cell for cell in empty_snapshot["cells"] if cell["id"] == empty_block["cell_id"]
    )
    assert empty_cell["graphimo_instance"]["inputs"] == []
    assert empty_cell["graphimo_instance"]["outputs"] == []
    with pytest.raises(GraphimoServiceError, match="does not create empty marimo cells"):
        project.execute("notebook.add_cell", {"source": ""})

    data_cell = project.execute("notebook.add_cell", {"source": "data = 21"})
    assert project.run(data_cell["cell_id"])["status"] == "queued"
    data_output, _ = _wait_for_output(project, data_cell["cell_id"], "data")
    assert data_output["preview"] == "21"

    # Two components exporting the same callable name must not collide in the
    # marimo globals: each library cell binds a path-derived symbol.
    for path in ("images.py", "tables.py"):
        assert (
            project.execute(
                "component.write",
                {
                    "path": path,
                    "source": NORMALIZE_SOURCE if path == "images.py" else TABLES_SOURCE,
                },
            )["valid"]
            is True
        )
    from_images = project.add_component(
        "images.py",
        "normalize",
        output_name="from_images",
        bindings={"value": {"variable": "data"}},
    )
    from_tables = project.add_component(
        "tables.py", "normalize", output_name="from_tables", bindings={"value": {"literal": 1}}
    )
    assert from_images["runtime_symbol"] != from_tables["runtime_symbol"]
    assert from_images["library_cell_id"] != from_tables["library_cell_id"]

    snapshot = project.inspect_notebook()
    cells = {cell["id"]: cell for cell in snapshot["cells"]}
    assert "graphimo_instance" not in cells[data_cell["cell_id"]]
    for built, expected_path in ((from_images, "images.py"), (from_tables, "tables.py")):
        cell = cells[built["cell_id"]]
        # Canonical component identity is projected by the real service inspect.
        assert cell["graphimo_component"]["component_id"] == expected_path
        assert cell["graphimo_component"]["callable"] == "normalize"
        assert cell["graphimo_component"]["source_sha256"] is not None
        instance = cell["graphimo_instance"]
        assert instance["component_id"] == expected_path
        assert instance["runtime_symbol"] == built["runtime_symbol"]
        inputs = {item["name"]: item for item in instance["inputs"]}
        assert inputs["value"]["required"] is True
        assert inputs["scale"]["has_default"] is True
        # The optional input stays a formal port even while on its default.
        assert inputs["scale"]["binding"]["kind"] == "default"
        assert instance["outputs"][0]["index"] == 0
    assert cells[from_images["cell_id"]]["graphimo_instance"]["inputs"][0]["binding"] == {
        "kind": "variable",
        "expression": "data",
    }
    assert cells[from_tables["cell_id"]]["graphimo_instance"]["inputs"][0]["binding"]["kind"] == (
        "literal"
    )

    # No implicit bindings: adding a component with an unbound required input
    # never invents `value=value`-style kwargs, and run refuses cleanly.
    sink = project.add_component("images.py", "normalize", output_name="scaled", bindings={})
    assert "value=" not in sink["source"]
    with pytest.raises(GraphimoServiceError, match="Required node input") as missing:
        project.run(sink["cell_id"])
    assert getattr(missing.value, "code", None) == "missing_required_binding"

    # Multi-output node: each output is its own connectable port.
    assert (
        project.execute("component.write", {"path": "split.py", "source": SPLIT_SOURCE})["valid"]
        is True
    )
    split_cell = project.add_component(
        "split.py", "split", output_name="parts", bindings={"value": {"variable": "data"}}
    )
    assert project.run(split_cell["cell_id"])["status"] == "queued"
    split_output, _ = _wait_for_output(project, split_cell["cell_id"], split_cell["result_var"])
    assert split_output["runtime_type"] == "tuple"
    split_instance = next(
        cell for cell in project.inspect_notebook()["cells"] if cell["id"] == split_cell["cell_id"]
    )["graphimo_instance"]
    assert [output["index"] for output in split_instance["outputs"]] == [0, 1, 2]

    connected = project.connect(
        split_cell["cell_id"], split_cell["result_var"], sink["cell_id"], "value", output_index=2
    )
    assert f"value={split_cell['result_var']}[2]," in connected["source"]
    with pytest.raises(GraphimoServiceError, match="output_index_required"):
        project.connect(split_cell["cell_id"], split_cell["result_var"], sink["cell_id"], "scale")
    snapshot = project.inspect_notebook()
    edge = next(
        item
        for item in snapshot["edges"]
        if item["source_cell_id"] == split_cell["cell_id"]
        and item["target_cell_id"] == sink["cell_id"]
    )
    assert edge["output_index"] == 2
    assert edge["input_ref"] == "value"

    assert project.run(sink["cell_id"])["status"] == "queued"
    sink_output, _ = _wait_for_output(project, sink["cell_id"], sink["result_var"])
    # split(21)[2] == 42, default scale 2 -> 84
    assert sink_output["preview"] == "84"

    # An optional input can be connected later; single-output sources need no
    # explicit output_index.
    reconnected = project.connect(data_cell["cell_id"], "data", sink["cell_id"], "scale")
    assert "scale=data," in reconnected["source"]
    assert project.run(sink["cell_id"])["status"] == "queued"
    sink_output, _ = _wait_for_output(project, sink["cell_id"], sink["result_var"])
    assert sink_output["preview"] == str(42 * 21)

    # Editing the component file and refreshing must reload the callable used
    # by existing instances, without adding a new instance.
    library_cell_id = from_images["library_cell_id"]
    before = next(
        cell for cell in project.inspect_notebook()["cells"] if cell["id"] == library_cell_id
    )
    updated = project.execute(
        "component.write", {"path": "images.py", "source": NORMALIZE_SOURCE_V2}
    )
    assert updated["valid"] is True
    refresh = project.execute("component.refresh_instances", {})
    assert refresh["ok"] is True
    assert library_cell_id in refresh["changed_cells"]
    after = next(
        cell for cell in project.inspect_notebook()["cells"] if cell["id"] == library_cell_id
    )
    assert after["source"] != before["source"]
    assert updated["sha256"] in after["source"]

    assert project.run(sink["cell_id"])["status"] == "queued"
    sink_output, snapshot = _wait_for_output(project, sink["cell_id"], sink["result_var"])
    # New implementation: value * (scale + 10) with value=42, scale=21 -> 1302
    assert sink_output["preview"] == "1302"

    # Block editing exposes imports, helpers, and the selected @node from a
    # multi-node module. Saving preserves its sibling @node and the generated
    # marimo instance while refreshing the selected block's port projection.
    table_instance_before = next(
        cell for cell in project.inspect_notebook()["cells"] if cell["id"] == from_tables["cell_id"]
    )
    function = project.execute(
        "component.function.read", {"path": "tables.py", "callable": "normalize"}
    )
    assert function["source"].count("@node") == 1
    assert "def normalize" in function["source"]
    assert "def helper" in function["source"]
    assert "SCALE = 2" in function["source"]
    assert "def auxiliary" not in function["source"]
    edited_block = (
        "from graphimo import node\n\n"
        "SCALE = 3\n\n"
        "def helper(value):\n"
        "    return value * SCALE\n\n\n"
        "@node\n"
        "def normalize(value: int, scale: int = 2) -> int:\n"
        "    scaled = helper(value) * scale\n"
        "    return scaled\n"
    )
    function_write = project.execute(
        "component.function.write",
        {
            "path": "tables.py",
            "callable": "normalize",
            "source": edited_block,
            "expected_function_sha256": function["function_sha256"],
            "expected_source_sha256": function["source_sha256"],
            "expected_component_sha256": function["component_sha256"],
            "source_mode": function["source_mode"],
        },
    )
    assert function_write["valid"] is True
    refresh_functions = project.execute("component.refresh_instances", {})
    assert refresh_functions["ok"] is True
    assert project.run(from_tables["cell_id"])["status"] == "queued"
    edited_output, _ = _wait_for_output(project, from_tables["cell_id"], from_tables["result_var"])
    assert edited_output["preview"] == "6"
    table_instance_after = next(
        cell for cell in project.inspect_notebook()["cells"] if cell["id"] == from_tables["cell_id"]
    )
    assert table_instance_after["source"] == table_instance_before["source"]
    assert table_instance_after["graphimo_instance"]["outputs"][0]["name"] == "scaled"
    saved_module = project.execute(
        "component.function.read", {"path": "tables.py", "callable": "normalize"}
    )
    assert saved_module["source"].count("@node") == 1
    assert "def helper(value):" in saved_module["source"]
    assert "def auxiliary(value: int) -> int:" not in saved_module["source"]
    saved_sibling = project.execute(
        "component.function.read", {"path": "tables.py", "callable": "auxiliary"}
    )
    assert "def auxiliary(value: int) -> int:" in saved_sibling["source"]

    # The whole notebook stays healthy: no marimo multiple-definition or
    # execution errors anywhere after all of the above.
    assert all(not cell["errors"] for cell in snapshot["cells"]), [
        {"id": cell["id"], "errors": cell["errors"]} for cell in snapshot["cells"] if cell["errors"]
    ]


def test_live_kernel_edge_projection_mutation_guards_and_migration(live_kernel) -> None:
    project = live_kernel
    root = Path(project.path).resolve().parent

    data_cell = project.execute("notebook.add_cell", {"source": "data = 21"})
    assert project.run(data_cell["cell_id"])["status"] == "queued"
    _wait_for_output(project, data_cell["cell_id"], "data")

    for path, source in (("split.py", SPLIT_SOURCE), ("norm.py", NORMALIZE_SOURCE)):
        assert project.execute("component.write", {"path": path, "source": source})["valid"] is True

    split_cell = project.add_component(
        "split.py", "split", output_name="parts", bindings={"value": {"variable": "data"}}
    )
    assert project.run(split_cell["cell_id"])["status"] == "queued"
    _wait_for_output(project, split_cell["cell_id"], split_cell["result_var"])

    sink = project.add_component("norm.py", "normalize", output_name="scaled", bindings={})

    # P0.4: a literal can be assigned to an input that was never bound.
    literal = project.set_literal(sink["instance_id"], "value", 10)
    assert "value=__import__('json').loads('10')," in literal["source"]
    assert project.run(sink["cell_id"])["status"] == "queued"
    sink_output, _ = _wait_for_output(project, sink["cell_id"], sink["result_var"])
    assert sink_output["preview"] == "20"  # 10 * default scale 2

    # P0.1/P0.2: several bindings may consume the same source variable, and a
    # plain marimo cell still resolves the formal input port of the target.
    first = project.connect(
        split_cell["cell_id"], split_cell["result_var"], sink["cell_id"], "value", output_index=0
    )
    assert f"value={split_cell['result_var']}[0]," in first["source"]
    second = project.connect(
        split_cell["cell_id"], split_cell["result_var"], sink["cell_id"], "scale", output_index=2
    )
    assert f"scale={split_cell['result_var']}[2]," in second["source"]
    plain = project.add_component("norm.py", "normalize", output_name="plain_sink", bindings={})
    project.connect(data_cell["cell_id"], "data", plain["cell_id"], "value")

    snapshot = project.inspect_notebook()
    edges = [
        edge
        for edge in snapshot["edges"]
        if edge["source_cell_id"] == split_cell["cell_id"]
        and edge["target_cell_id"] == sink["cell_id"]
    ]
    assert len(edges) == 2, edges
    assert {(edge.get("input_ref"), edge.get("output_index")) for edge in edges} == {
        ("value", 0),
        ("scale", 2),
    }
    plain_edge = next(
        edge
        for edge in snapshot["edges"]
        if edge["source_cell_id"] == data_cell["cell_id"]
        and edge["target_cell_id"] == plain["cell_id"]
    )
    assert plain_edge.get("input_ref") == "value"
    assert "output_index" not in plain_edge

    assert project.run(sink["cell_id"])["status"] == "queued"
    sink_output, _ = _wait_for_output(project, sink["cell_id"], sink["result_var"])
    # split(21) = (21, 22, 42): value=21, scale=42 -> 882
    assert sink_output["preview"] == "882"

    # P0.7: fresh results are available; nothing stale is ever "available".
    snapshot = project.inspect_notebook()
    sink_view = next(cell for cell in snapshot["cells"] if cell["id"] == sink["cell_id"])[
        "graphimo_instance"
    ]
    assert sink_view["state"] == "ok"
    assert sink_view["outputs"][0]["available"] is True
    assert sink_view["outputs"][0]["stale"] is False

    # P0.3: disabling the source keeps the port identity on the stale edges.
    project.disable_instance(split_cell["cell_id"])
    snapshot = project.inspect_notebook()
    split_view = next(cell for cell in snapshot["cells"] if cell["id"] == split_cell["cell_id"])[
        "graphimo_instance"
    ]
    assert split_view["disabled"] is True
    assert split_view["state"] == "disabled"
    assert split_view["outputs"][0]["available"] is False
    stale_edges = [
        edge
        for edge in snapshot["edges"]
        if edge["source_cell_id"] == split_cell["cell_id"]
        and edge["target_cell_id"] == sink["cell_id"]
    ]
    assert len(stale_edges) == 2
    assert all(edge.get("status") == "stale" for edge in stale_edges)
    assert {(edge.get("input_ref"), edge.get("output_index")) for edge in stale_edges} == {
        ("value", 0),
        ("scale", 2),
    }
    sink_view = next(cell for cell in snapshot["cells"] if cell["id"] == sink["cell_id"])[
        "graphimo_instance"
    ]
    assert sink_view["state"] == "blocked"
    assert sink_view["outputs"][0]["available"] is False

    # P0.9: connecting back would create a cycle and must be refused without
    # changing the target source.
    project.enable_instance(split_cell["cell_id"])
    before = next(
        cell for cell in project.inspect_notebook()["cells"] if cell["id"] == split_cell["cell_id"]
    )["source"]
    with pytest.raises(GraphimoServiceError, match="cycle_detected"):
        project.connect(
            sink["cell_id"], sink["result_var"], split_cell["cell_id"], "value", output_index=0
        )
    after = next(
        cell for cell in project.inspect_notebook()["cells"] if cell["id"] == split_cell["cell_id"]
    )["source"]
    assert after == before

    # P1.1: formal ports come from the static contract even before any run.
    assert (
        project.execute(
            "component.write",
            {"path": "fresh.py", "source": SPLIT_SOURCE.replace("split", "fresh")},
        )["valid"]
        is True
    )
    built = project.execute(
        "component.instance_source",
        {
            "path": "fresh.py",
            "callable": "fresh",
            "output_name": "fresh_out",
            "bindings": {"value": {"variable": "data"}},
        },
    )
    unrun_cell = project.execute("notebook.add_cell", {"source": built["source"]})
    snapshot = project.inspect_notebook()
    unrun = next(cell for cell in snapshot["cells"] if cell["id"] == unrun_cell["cell_id"])
    assert unrun["graphimo_instance"]["inputs"][0]["name"] == "value"
    assert [output["index"] for output in unrun["graphimo_instance"]["outputs"]] == [0, 1, 2]
    assert unrun["graphimo_instance"]["state"] == "idle"

    # P0.5: a pre-69658b4 notebook (plain symbol, no component marker) is
    # migrated explicitly by the refresh and keeps running afterwards.
    legacy_source = NORMALIZE_SOURCE.replace("def normalize", "def legacy_norm")
    assert (
        project.execute("component.write", {"path": "legacy.py", "source": legacy_source})["valid"]
        is True
    )
    legacy_library = "\n".join(
        [
            "# Graphimo node library: legacy.py:legacy_norm",
            "import sys as _graphimo_sys",
            f"_graphimo_root = {str(root)!r}",
            "if _graphimo_root not in _graphimo_sys.path:",
            "    _graphimo_sys.path.insert(0, _graphimo_root)",
            "import importlib as _graphimo_importlib",
            "_graphimo_module = _graphimo_importlib.reload(_graphimo_importlib.import_module('components.legacy'))",
            "legacy_norm = _graphimo_module.legacy_norm",
            "",
        ]
    )
    legacy_instance = (
        "# Graphimo node: legacy_norm\n"
        "# Graphimo instance: 1e9a0001\n"
        "g_legacy_norm_1e9a0001 = legacy_norm(\n"
        "    value=data,\n"
        ")"
    )
    lib_cell = project.execute("notebook.add_cell", {"source": legacy_library})
    inst_cell = project.execute("notebook.add_cell", {"source": legacy_instance})
    assert project.run(lib_cell["cell_id"])["status"] == "queued"
    assert project.run(inst_cell["cell_id"])["status"] == "queued"
    legacy_output, _ = _wait_for_output(project, inst_cell["cell_id"], "g_legacy_norm_1e9a0001")
    assert legacy_output["preview"] == "42"  # 21 * 2

    refresh = project.execute("component.refresh_instances", {})
    assert refresh["ok"] is True
    assert lib_cell["cell_id"] in refresh["changed_cells"]
    assert inst_cell["cell_id"] in refresh["migrated_instances"]
    assert refresh["conflicts"] == []
    snapshot = project.inspect_notebook()
    migrated = next(cell for cell in snapshot["cells"] if cell["id"] == inst_cell["cell_id"])
    assert migrated["graphimo_instance"]["component_id"] == "legacy.py"
    assert migrated["graphimo_component"]["callable"] == "legacy_norm"
    assert "# Graphimo component: legacy.py" in migrated["source"]
    assert migrated["graphimo_instance"]["runtime_symbol"] in migrated["source"]
    assert project.run(inst_cell["cell_id"])["status"] == "queued"
    legacy_output, _ = _wait_for_output(project, inst_cell["cell_id"], "g_legacy_norm_1e9a0001")
    assert legacy_output["preview"] == "42"

    # P0.6: a deleted component is explicitly unavailable; its instances are
    # blocked, keep their source, and run refuses with component_unavailable.
    assert (
        project.execute("component.write", {"path": "doomed.py", "source": NORMALIZE_SOURCE})[
            "valid"
        ]
        is True
    )
    doomed = project.add_component(
        "doomed.py", "normalize", output_name="doomed_out", bindings={"value": {"literal": 5}}
    )
    assert project.run(doomed["cell_id"])["status"] == "queued"
    _wait_for_output(project, doomed["cell_id"], doomed["result_var"])
    assert project.execute("component.delete", {"path": "doomed.py"})["deleted"] is True
    project.execute("component.refresh_instances", {})
    snapshot = project.inspect_notebook()
    doomed_view = next(cell for cell in snapshot["cells"] if cell["id"] == doomed["cell_id"])
    assert doomed_view["graphimo_instance"]["state"] == "component_unavailable"
    assert doomed_view["graphimo_component"]["available"] is False
    assert "# Graphimo component: doomed.py" in doomed_view["source"]
    with pytest.raises(GraphimoServiceError, match="no longer exists") as unavailable:
        project.run(doomed["cell_id"])
    assert getattr(unavailable.value, "code", None) == "component_unavailable"


def test_rerunning_upstream_refreshes_downstream_value_and_freshness(live_kernel) -> None:
    """A marimo cell may be idle while its cached result is stale.

    Graphimo must not advertise that cached value as current, and running the
    upstream cell must let marimo recompute the dependent @node instance.
    """
    project = live_kernel
    source = project.execute("notebook.add_cell", {"source": "value = 1\n"})
    assert project.run(source["cell_id"])["status"] == "queued"
    _wait_for_output(project, source["cell_id"], "value")

    assert project.execute("component.write", {"path": "consumer.py", "source": CONSUMER_SOURCE})[
        "valid"
    ]
    sink = project.add_component(
        "consumer.py", "consume", output_name="result", bindings={"value": {"variable": "value"}}
    )
    assert project.run(sink["cell_id"])["status"] == "queued"
    first_output, _ = _wait_for_output(project, sink["cell_id"], sink["result_var"])
    assert first_output["preview"] == "2"

    # Change the upstream code without running it, then explicitly run that
    # source cell. marimo owns and recomputes the dependent cell.
    before = next(
        cell for cell in project.inspect_notebook()["cells"] if cell["id"] == source["cell_id"]
    )
    edited = project.execute(
        "notebook.edit_guarded",
        {
            "cell_id": source["cell_id"],
            "expected_source": before["source"],
            "source": "value = 2\n",
        },
    )
    assert edited["ok"] is True
    # Running the upstream cell follows marimo's normal reactive graph and
    # updates the descendant result, which Graphimo then projects as fresh.
    run_result = project.run(source["cell_id"])
    assert run_result["status"] == "queued"
    final_snapshot = project.inspect_notebook()
    final_sink = next(cell for cell in final_snapshot["cells"] if cell["id"] == sink["cell_id"])
    final_output = next(
        item for item in final_sink["outputs"] if item["name"] == sink["result_var"]
    )
    assert final_output["preview"] == "3"
    projected = final_sink["graphimo_instance"]["outputs"][0]
    assert projected["available"] is True
    assert projected["stale"] is False


@pytest.mark.parametrize("run_target", ["upstream", "downstream"])
def test_saved_node_code_recomputes_connected_values_immediately(
    live_kernel, run_target: str
) -> None:
    """Saving an @node and running either end of its edge must refresh values.

    This exercises the actual Graphimo block editor path: component function
    write, live library refresh, notebook run, and final canvas projection.
    """
    project = live_kernel
    seed_source = (
        "from graphimo import node\n\n"
        "@node\n"
        "def seed() -> int:\n"
        "    return 45\n"
    )
    increment_source = (
        "from graphimo import node\n\n"
        "@node\n"
        "def increment(value: int) -> int:\n"
        "    return value + 1\n"
    )
    assert project.execute("component.write", {"path": "seed.py", "source": seed_source})[
        "valid"
    ]
    assert project.execute(
        "component.write", {"path": "increment.py", "source": increment_source}
    )["valid"]
    seed = project.add_component("seed.py", "seed", output_name="seed_value", bindings={})
    increment = project.add_component(
        "increment.py",
        "increment",
        output_name="incremented",
        bindings={"value": {"variable": seed["result_var"]}},
    )

    assert project.run(increment["cell_id"])["status"] == "queued"
    initial = project.inspect_notebook()
    initial_seed = next(cell for cell in initial["cells"] if cell["id"] == seed["cell_id"])
    initial_increment = next(
        cell for cell in initial["cells"] if cell["id"] == increment["cell_id"]
    )
    assert next(item for item in initial_seed["outputs"] if item["name"] == seed["result_var"])[
        "preview"
    ] == "45"
    assert next(
        item for item in initial_increment["outputs"] if item["name"] == increment["result_var"]
    )["preview"] == "46"

    opened = project.execute("component.function.read", {"path": "seed.py", "callable": "seed"})
    edited_source = seed_source.replace("return 45", "return 36")
    saved = project.execute(
        "component.function.save",
        {
            "path": "seed.py",
            "callable": "seed",
            "source": edited_source,
            "expected_function_sha256": opened["function_sha256"],
            "expected_source_sha256": opened["source_sha256"],
            "expected_component_sha256": opened["component_sha256"],
            "source_mode": opened["source_mode"],
        },
    )
    assert saved["valid"] is True, saved
    assert saved["kernel_sync"]["ok"] is True, saved
    assert seed["library_cell_id"] in saved["kernel_sync"]["changed_cells"]

    target_id = seed["cell_id"] if run_target == "upstream" else increment["cell_id"]
    run_result = project.run(target_id)
    assert run_result["status"] == "queued", run_result
    _wait_for_output(project, seed["cell_id"], seed["result_var"], expected_preview="36")
    _wait_for_output(project, increment["cell_id"], increment["result_var"], expected_preview="37")
    final = project.inspect_notebook()
    final_seed = next(cell for cell in final["cells"] if cell["id"] == seed["cell_id"])
    final_increment = next(
        cell for cell in final["cells"] if cell["id"] == increment["cell_id"]
    )
    seed_output = next(
        item for item in final_seed["outputs"] if item["name"] == seed["result_var"]
    )
    increment_output = next(
        item for item in final_increment["outputs"] if item["name"] == increment["result_var"]
    )
    assert seed_output["preview"] == "36", {"run": run_result, "cell": final_seed}
    assert increment_output["preview"] == "37", {"run": run_result, "cell": final_increment}
    assert final_increment["graphimo_instance"]["outputs"][0]["available"] is True
    assert final_increment["graphimo_instance"]["outputs"][0]["stale"] is False
    assert final_increment["graphimo_instance"]["inputs"][0]["name"] == "value"
    assert final_increment["graphimo_instance"]["inputs"][0]["binding"] == {
        "kind": "variable",
        "expression": seed["result_var"],
    }
    assert final_increment["graphimo_instance"]["outputs"][0]["runtime_preview"]["preview"] == "37"
    assert final_seed["graphimo_instance"]["outputs"][0]["runtime_preview"]["preview"] == "36"


def test_repeated_block_saves_never_reuse_the_previous_live_callable(live_kernel) -> None:
    project = live_kernel
    source_v1 = (
        "from graphimo import node\n\n"
        "@node\n"
        "def seed() -> int:\n"
        "    return 10\n"
    )
    assert project.execute("component.write", {"path": "repeated.py", "source": source_v1})[
        "valid"
    ]
    seed = project.add_component("repeated.py", "seed", output_name="seed_value", bindings={})
    assert project.run(seed["cell_id"])["status"] == "queued"
    assert _wait_for_output(project, seed["cell_id"], seed["result_var"], expected_preview="10")

    for next_value in (20, 30, 40):
        opened = project.execute(
            "component.function.read", {"path": "repeated.py", "callable": "seed"}
        )
        # Use the current canonical source instead of assuming editor formatting
        # or a stable number of source lines across saves.
        current_source = opened["source"]
        old_value = int(current_source.split("return ")[-1].strip())
        edited = current_source.replace(f"return {old_value}", f"return {next_value}")
        saved = project.execute(
            "component.function.save",
            {
                "path": "repeated.py",
                "callable": "seed",
                "source": edited,
                "expected_function_sha256": opened["function_sha256"],
                "expected_source_sha256": opened["source_sha256"],
                "expected_component_sha256": opened["component_sha256"],
                "source_mode": opened["source_mode"],
            },
        )
        assert saved["valid"] is True and saved["kernel_sync"]["ok"] is True, saved
        assert project.run(seed["cell_id"])["status"] == "queued"
        output, snapshot = _wait_for_output(
            project, seed["cell_id"], seed["result_var"], expected_preview=str(next_value)
        )
        assert output["preview"] == str(next_value)
        cell = next(cell for cell in snapshot["cells"] if cell["id"] == seed["cell_id"])
        assert cell["graphimo_instance"]["outputs"][0]["runtime_preview"]["preview"] == str(
            next_value
        )
        assert cell["graphimo_instance"]["outputs"][0]["stale"] is False


def test_live_edit_guarded_returns_structured_error_when_marimo_rejects_duplicate_definitions(
    live_kernel,
) -> None:
    project = live_kernel
    first = project.execute(
        "notebook.add_cell",
        {"source": "from graphimo import node\n\n@node\ndef collision() -> int:\n    return 1\n"},
    )
    second = project.execute("notebook.add_cell", {"source": "placeholder = 1\n"})
    before = project.inspect_notebook()
    second_before = next(cell for cell in before["cells"] if cell["id"] == second["cell_id"])
    assert first["cell_id"] != second["cell_id"]

    rejected = project.execute(
        "notebook.edit_guarded",
        {
            "cell_id": second["cell_id"],
            "expected_source": "placeholder = 1\n",
            "source": "from graphimo import node\n\n@node\ndef collision() -> int:\n    return 2\n",
        },
    )
    assert rejected["ok"] is False
    assert rejected["error"]["code"] == "marimo_action_failed"
    assert "defined" in rejected["error"]["message"].lower()
    after = project.inspect_notebook()
    second_after = next(cell for cell in after["cells"] if cell["id"] == second["cell_id"])
    assert second_after["source"] == second_before["source"]


def test_live_component_callable_rename_preserves_instances_and_downstream_references(live_kernel):
    project = live_kernel
    seed = project.execute("notebook.add_cell", {"source": "seed = 10"})
    assert project.run(seed["cell_id"])["status"] == "queued"
    _wait_for_output(project, seed["cell_id"], "seed")
    assert project.execute("component.write", {"path": "model.py", "source": RENAME_SOURCE})[
        "valid"
    ]
    assert project.execute("component.write", {"path": "consumer.py", "source": CONSUMER_SOURCE})[
        "valid"
    ]
    source = project.add_component(
        "model.py", "function", output_name="model_output", bindings={"value": {"variable": "seed"}}
    )
    sink = project.add_component(
        "consumer.py",
        "consume",
        output_name="consumer_output",
        bindings={"value": {"literal": 0}},
    )
    project.connect(source["cell_id"], source["result_var"], sink["cell_id"], "value")

    opened = project.execute(
        "component.function.read", {"path": "model.py", "callable": "function"}
    )
    assert opened["source_mode"] == "module"
    edited = opened["source"].replace("def function(", "def load_lfw(")
    renamed = project.execute(
        "component.function.rename",
        {
            "path": "model.py",
            "callable": "function",
            "source": edited,
            "source_mode": opened["source_mode"],
            "expected_source_sha256": opened["source_sha256"],
        },
    )
    assert renamed["valid"] is True
    assert renamed["callable"] == "load_lfw"
    assert source["cell_id"] in renamed["migration"]["changed_cell_ids"]
    assert sink["cell_id"] in renamed["migration"]["changed_cell_ids"]

    snapshot = project.inspect_notebook()
    cells = {cell["id"]: cell for cell in snapshot["cells"]}
    assert cells[source["cell_id"]]["source"].startswith("# Graphimo node: load_lfw\n")
    assert (
        "# Graphimo node library: model.py:load_lfw" in cells[source["library_cell_id"]]["source"]
    )
    new_result = result_variable("load_lfw", source["instance_id"])
    assert f"value={new_result}" in cells[sink["cell_id"]]["source"]
    assert source["instance_id"] == renamed["migration"]["instance_ids"][0]
    assert project.run(sink["cell_id"])["status"] == "queued"
    sink_output, _ = _wait_for_output(project, sink["cell_id"], sink["result_var"])
    assert sink_output["preview"] == "21"
