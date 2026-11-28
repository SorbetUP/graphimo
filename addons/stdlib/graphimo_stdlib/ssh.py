"""``remote.ssh`` — run a command on a remote host through the ``ssh`` CLI."""

from __future__ import annotations

import json
import subprocess
from typing import Any

from .base import ParameterDialect, _truncate

_PROBE_CONNECT_TIMEOUT = 5
_PROBE_TIMEOUT = 12


def _target(params: dict[str, Any]) -> str:
    host = str(params.get("host") or "").strip()
    if not host:
        raise ValueError("host must be non-empty")
    user = str(params.get("user") or "").strip()
    return f"{user}@{host}" if user else host


def _argv(params: dict[str, Any], command: str) -> list[str]:
    argv = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={_PROBE_CONNECT_TIMEOUT}",
        "-p",
        str(int(params.get("port") or 22)),
    ]
    key = str(params.get("key") or "").strip()
    if key:
        argv += ["-i", key]
    argv += [_target(params), command]
    return argv


class SshDialect(ParameterDialect):
    dialect_id = "remote.ssh"
    title = "SSH command"
    result_name = "ssh_result"
    output_type = "dict"
    fields = (
        {"id": "host", "type": "string", "label": "Host", "default": ""},
        {"id": "user", "type": "string", "label": "User (optional)", "default": ""},
        {"id": "port", "type": "integer", "label": "Port", "default": 22},
        {"id": "key", "type": "string", "label": "Private key path (optional)", "default": ""},
        {"id": "command", "type": "string", "label": "Remote command", "default": "uname -a"},
        {"id": "timeout", "type": "integer", "label": "Timeout (seconds)", "default": 60},
    )
    extra_actions = ({"id": "ping", "label": "Test connection", "invoke": "ssh.ping"},)

    def cell_source(self, state: dict[str, Any]) -> str:
        params = state.get("params") or {}
        command = str(params.get("command") or "")
        if not command.strip():
            raise ValueError("remote command must be non-empty")
        timeout = self._coerce("timeout", params.get("timeout", 60))
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        argv = _argv(params, command)
        return (
            "import subprocess as _graphimo_subprocess\n"
            f"_graphimo_argv = {json.dumps(argv)}\n"
            f"_graphimo_proc = _graphimo_subprocess.run(_graphimo_argv, "
            f"capture_output=True, text=True, timeout={timeout})\n"
            "ssh_result = {\n"
            "    'returncode': _graphimo_proc.returncode,\n"
            "    'stdout': _graphimo_proc.stdout,\n"
            "    'stderr': _graphimo_proc.stderr,\n"
            "}\n"
        )

    def invoke_action(
        self, state: dict[str, Any], action: str, args: dict[str, Any], context: Any
    ) -> Any:
        if action != "ssh.ping":
            return super().invoke_action(state, action, args, context)
        params = {**self.defaults(), **(state.get("params") or {})}
        for key in ("host", "user", "port", "key"):
            if key in args:
                params[key] = args[key]
        argv = _argv(params, "true")
        try:
            proc = subprocess.run(argv, capture_output=True, text=True, timeout=_PROBE_TIMEOUT)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "connection timed out"}
        except FileNotFoundError:
            return {"ok": False, "error": "ssh client is not installed on this machine"}
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stderr": _truncate(proc.stderr, 1000),
            "target": _target(params),
        }
