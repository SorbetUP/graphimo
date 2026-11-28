"""Contract tests for the graphimo-stdlib MetaBlock dialects.

These exercise the real registrations through MetaBlockAddonManager, the same
host the service uses, without touching PyTorch.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from graphimo.metablocks import GraphimoHostAPI, MetaBlockAddonManager
from graphimo_stdlib.registration import (
    MANIFEST,
    http_registration,
    shell_registration,
    ssh_registration,
)

ALL_REGISTRATIONS = (shell_registration, ssh_registration, http_registration)
DIALECT_IDS = tuple(reg.dialect_id for reg in ALL_REGISTRATIONS)


def make_manager(tmp_path: Path) -> MetaBlockAddonManager:
    host = GraphimoHostAPI(project_id="project-1", project_path=tmp_path / "notebook.py")
    host.update_materialization_cell = lambda spec: {"cell_id": "cell-1"}  # type: ignore[method-assign]

    def entry_points() -> list[Any]:
        entries = []
        for reg in ALL_REGISTRATIONS:
            entries.append(
                SimpleNamespace(
                    name=reg.dialect_id,
                    value=f"graphimo_stdlib.registration:{reg.dialect_id}",
                    dist=SimpleNamespace(name="graphimo-stdlib", version=reg.addon_version),
                    load=lambda reg=reg: reg,
                )
            )
        return entries

    return MetaBlockAddonManager(host, entry_points=entry_points)


def test_manifest_groups_all_three_dialects_under_one_addon() -> None:
    assert MANIFEST.id == "graphimo.stdlib"
    assert set(MANIFEST.dialects) == set(DIALECT_IDS)
    assert "metablock" in MANIFEST.capabilities


def test_addon_catalog_reports_one_addon_with_three_dialects(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    catalog = manager.addon_catalog()
    assert len(catalog["addons"]) == 1
    addon = catalog["addons"][0]
    assert addon["id"] == "graphimo.stdlib"
    assert addon["available"] is True
    assert set(addon["dialects"]) == set(DIALECT_IDS)


@pytest.mark.parametrize(
    "dialect_id,params",
    [
        ("stdlib.shell", {"command": "echo hi"}),
        ("remote.ssh", {"host": "example.internal", "command": "uptime"}),
        ("stdlib.http", {"url": "https://example.com"}),
    ],
)
def test_create_project_and_materialize_roundtrip(
    tmp_path: Path, dialect_id: str, params: dict[str, str]
) -> None:
    manager = make_manager(tmp_path)
    created = manager.create(dialect_id, "block_1", {"name": "My block", "params": params})
    assert created["available"] is True
    projection = created["projection"]
    assert projection["name"] == "My block"
    panels = projection["ui"]["panels"]
    assert panels and panels[0]["fields"], "each dialect must declare a declarative UI"
    action_ids = {action["id"] for action in panels[0]["actions"]}
    assert {"save", "preview"} <= action_ids

    materialized = manager.materialize("block_1", {})
    assert materialized["materialization_state"] == "current"
    assert materialized["cell_id"] == "cell-1"
    assert materialized["source"]
    assert materialized["result_name"]

    events = manager.drain_events("block_1", limit=8)
    assert events["events"] == []


def test_fields_save_persists_params_through_the_sidecar(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    manager.create("stdlib.shell", "block_shell", {"name": "Shell"})
    result = manager.invoke(
        "block_shell",
        "fields.save",
        {"command": "ls -la /tmp", "cwd": "/tmp", "timeout": 5},
    )
    assert result["saved"] is True
    reloaded = manager.load("block_shell")
    assert reloaded.state["params"]["command"] == "ls -la /tmp"
    assert reloaded.state["params"]["timeout"] == 5


def test_apply_set_parameter_validates_types(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    manager.create("stdlib.http", "block_http", {"name": "Fetch"})
    updated = manager.apply(
        "block_http", {"type": "set_parameter", "name": "method", "value": "POST"}
    )
    assert updated["projection"]["params"]["method"] == "POST"
    with pytest.raises(ValueError, match="must be one of"):
        manager.apply("block_http", {"type": "set_parameter", "name": "method", "value": "YEET"})
    with pytest.raises(ValueError, match="unknown parameter"):
        manager.apply("block_http", {"type": "set_parameter", "name": "nope", "value": 1})
    with pytest.raises(ValueError, match="unsupported"):
        manager.apply("block_http", {"type": "explode"})


def test_shell_cell_source_embeds_command_and_result(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    manager.create("stdlib.shell", "block_s", {"name": "S", "params": {"command": "echo hi"}})
    preview = manager.invoke("block_s", "code.preview", {})
    assert "echo hi" in preview["source"]
    assert preview["result_name"] == "shell_result"
    assert "shell_result = {" in preview["source"]


def test_shell_run_executes_locally_with_bounded_output(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    manager.create("stdlib.shell", "block_r", {"name": "R"})
    result = manager.invoke(
        "block_r", "shell.run", {"command": "printf 'hello-graphimo'", "timeout": 5}
    )
    assert result["returncode"] == 0
    assert result["stdout"] == "hello-graphimo"


def test_ssh_ping_reports_failure_for_a_closed_local_port(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    manager.create(
        "remote.ssh",
        "block_ssh",
        {"name": "SSH", "params": {"host": "127.0.0.1", "port": 1, "command": "true"}},
    )
    result = manager.invoke("block_ssh", "ssh.ping", {})
    assert result["ok"] is False
    assert result["target"] == "127.0.0.1"


def test_ssh_cell_source_builds_ssh_argv(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    manager.create(
        "remote.ssh",
        "block_ssh2",
        {
            "name": "SSH2",
            "params": {
                "host": "example.internal",
                "user": "deploy",
                "port": 2222,
                "key": "/home/me/.ssh/id_ed25519",
                "command": "uptime",
            },
        },
    )
    preview = manager.invoke("block_ssh2", "code.preview", {})
    argv = json.loads(preview["source"].split("_graphimo_argv = ", 1)[1].split("\n", 1)[0])
    assert argv[:2] == ["ssh", "-o"]
    assert "deploy@example.internal" in argv
    assert "2222" in argv
    assert "uptime" in argv
    assert preview["result_name"] == "ssh_result"


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        payload = b"graphimo-ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args: Any) -> None:
        return


def test_http_fetch_against_a_local_server(tmp_path: Path) -> None:
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/ping"
        manager = make_manager(tmp_path)
        manager.create(
            "stdlib.http", "block_h", {"name": "H", "params": {"url": url, "method": "GET"}}
        )
        result = manager.invoke("block_h", "http.fetch", {})
        assert result["status"] == 200
        assert result["body"] == "graphimo-ok"

        preview = manager.invoke("block_h", "code.preview", {})
        assert url in preview["source"]
        assert preview["result_name"] == "http_result"
    finally:
        server.shutdown()
        thread.join(timeout=5)


def test_http_rejects_malformed_headers_json(tmp_path: Path) -> None:
    manager = make_manager(tmp_path)
    manager.create("stdlib.http", "block_bad", {"name": "B"})
    manager.apply("block_bad", {"type": "set_parameter", "name": "headers", "value": "not json"})
    with pytest.raises(ValueError, match="headers must be a JSON object"):
        manager.invoke("block_bad", "code.preview", {})
