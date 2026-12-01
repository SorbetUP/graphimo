from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from graphimo.service.marimo_kernel import MarimoKernelError
from graphimo.service.sessions import ProjectSessionManager
import graphimo.service.marimo_kernel as marimo_kernel


class _SessionsResponse:
    def __init__(self, body: bytes):
        self.body = body

    def __enter__(self) -> _SessionsResponse:
        return self

    def __exit__(self, *_args) -> None:
        return None

    def read(self, _limit: int) -> bytes:
        return self.body


@pytest.mark.parametrize(
    "action",
    [
        "notebook.capture_output",
        "notebook.inspect",
        "notebook.add_cell",
        "notebook.restore_cells",
        "notebook.duplicate_cells",
        "notebook.connect",
        "notebook.run",
        "notebook.delete",
        "notebook.edit_guarded",
        "notebook.replace_group_selection",
        "notebook.refresh_component_hashes",
        "notebook.disable_instance",
        "notebook.enable_instance",
        "notebook.set_literal",
        "notebook.disconnect",
        "metablock.materialize",
        "block.add",
        "component.add",
        "component.function.rename",
        "component.function.save",
        "component.refresh_instances",
        "control.add",
        "group.create_from_selection",
    ],
)
def test_kernel_backed_action_rediscovers_and_attaches_matching_marimo_session(
    action: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    notebook = tmp_path / "notebook.py"
    notebook.write_text("# active notebook\n", encoding="utf-8")
    other_notebook = tmp_path / "other.py"
    other_notebook.write_text("# another notebook\n", encoding="utf-8")
    registry = tmp_path / "servers"
    registry.mkdir()
    (registry / "server.json").write_text(
        json.dumps({"pid": os.getpid(), "base_url": "http://127.0.0.1:2718"}),
        encoding="utf-8",
    )
    response = _SessionsResponse(
        json.dumps(
            {
                "sessions": {
                    "other-session": {"path": str(other_notebook)},
                    "matching-session": {"filename": str(notebook)},
                }
            }
        ).encode("utf-8")
    )
    monkeypatch.setattr(marimo_kernel, "_MARIMO_SERVER_REGISTRY", registry)
    monkeypatch.setattr(marimo_kernel.urllib.request, "urlopen", lambda *_a, **_k: response)
    monkeypatch.setattr(marimo_kernel.MarimoKernelPort, "stop_publisher", lambda _self: None)

    session, _ = ProjectSessionManager().open_project(notebook)
    executed = []
    session.application.execute = lambda action, args: executed.append((action, args)) or {
        "ok": True,
        "changed": True,
    }

    args = {"action_payload": action}
    result = session.execute(action, args)

    assert result == {"ok": True, "changed": True}
    assert session._kernel_port is not None
    assert session._kernel_port.url == "http://127.0.0.1:2718"
    assert session._kernel_port.session_id == "matching-session"
    assert executed == [
        (
            action,
            args,
        )
    ]
    session.close()


def test_attached_port_validation_checks_session_and_canonical_notebook_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    notebook = tmp_path / "notebook.py"
    notebook.write_text("# active notebook\n", encoding="utf-8")
    alias = tmp_path / "alias.py"
    alias.symlink_to(notebook)
    port = marimo_kernel.MarimoKernelPort(
        url="http://127.0.0.1:2718",
        token="",
        session_id="active-session",
        project_path=str(notebook),
    )
    monkeypatch.setattr(
        marimo_kernel,
        "_read_sessions",
        lambda _url, _token: [("active-session", str(notebook))],
    )

    assert port.is_live_for_project(alias)
    port.session_id = "stale-session"
    assert not port.is_live_for_project(notebook)


def test_delete_reconnects_project_kernel_before_deleting_a_cell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reproduce the canvas failure after the service lost its ephemeral port."""
    notebook = tmp_path / "notebook.py"
    notebook.write_text("# active notebook\n", encoding="utf-8")
    registry = tmp_path / "servers"
    registry.mkdir()
    (registry / "server.json").write_text(
        json.dumps({"pid": os.getpid(), "base_url": "http://127.0.0.1:2718"}),
        encoding="utf-8",
    )
    response = _SessionsResponse(
        json.dumps(
            {"sessions": {"matching-session": {"path": str(notebook)}}}
        ).encode("utf-8")
    )
    monkeypatch.setattr(marimo_kernel, "_MARIMO_SERVER_REGISTRY", registry)
    monkeypatch.setattr(marimo_kernel.urllib.request, "urlopen", lambda *_a, **_k: response)
    monkeypatch.setattr(marimo_kernel.MarimoKernelPort, "stop_publisher", lambda _self: None)

    calls: list[tuple[str, str, dict[str, object]]] = []

    def invoke_notebook(self, action: str, args: dict[str, object]) -> dict[str, object]:
        calls.append((self.session_id, action, args))
        return {"ok": True, "status": "deleted", "cell_id": args["cell_id"]}

    monkeypatch.setattr(marimo_kernel.MarimoKernelPort, "invoke_notebook", invoke_notebook)

    session, _ = ProjectSessionManager().open_project(notebook)
    # This is the state behind “no live marimo kernel is attached”: Graphimo
    # still knows the project path, but its process-local kernel port is gone.
    assert session._kernel_port is None
    result = session.execute("notebook.delete", {"cell_id": "cell-1"})

    assert result == {"ok": True, "status": "deleted", "cell_id": "cell-1"}
    assert session._kernel_port is not None
    assert session._kernel_port.session_id == "matching-session"
    assert calls == [("matching-session", "delete", {"cell_id": "cell-1"})]
    session._stop_kernel_runtime = lambda _port: None
    session.close()


@pytest.mark.parametrize(
    "action",
    [
        "notebook.capture_output",
        "notebook.inspect",
        "notebook.add_cell",
        "notebook.restore_cells",
        "notebook.duplicate_cells",
        "notebook.connect",
        "notebook.run",
        "notebook.delete",
        "notebook.edit_guarded",
        "notebook.replace_group_selection",
        "notebook.refresh_component_hashes",
        "notebook.disable_instance",
        "notebook.enable_instance",
        "notebook.set_literal",
        "notebook.disconnect",
        "metablock.materialize",
        "block.add",
        "component.add",
        "component.function.rename",
        "component.function.save",
        "component.refresh_instances",
        "control.add",
        "group.create_from_selection",
    ],
)
def test_kernel_backed_action_without_matching_session_returns_actionable_error(
    action: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    notebook = tmp_path / "notebook.py"
    notebook.write_text("# notebook without active marimo\n", encoding="utf-8")
    registry = tmp_path / "servers"
    registry.mkdir()
    monkeypatch.setattr(marimo_kernel, "_MARIMO_SERVER_REGISTRY", registry)

    session, _ = ProjectSessionManager().open_project(notebook)
    executed = []
    session.application.execute = lambda action, args: executed.append((action, args))

    with pytest.raises(MarimoKernelError) as failure:
        session.execute(action, {"action_payload": action})

    assert failure.value.code == "marimo_session_unavailable"
    assert "More → Open notebook" in str(failure.value)
    assert executed == []
    session.close()


def test_component_function_write_does_not_require_marimo_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    notebook = tmp_path / "notebook.py"
    notebook.write_text("# notebook without active marimo\n", encoding="utf-8")
    session, _ = ProjectSessionManager().open_project(notebook)
    executed = []
    session.application.execute = lambda action, args: executed.append((action, args)) or {
        "valid": True
    }
    monkeypatch.setattr(
        marimo_kernel.MarimoKernelPort,
        "discover_for_project",
        lambda *_args: pytest.fail("component.function.write must not rediscover marimo"),
    )

    result = session.execute("component.function.write", {"path": "nodes.py"})

    assert result == {"valid": True}
    assert executed == [("component.function.write", {"path": "nodes.py"})]
    session.close()
