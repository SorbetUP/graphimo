"""``stdlib.shell`` — run a local shell command inside the notebook kernel."""

from __future__ import annotations

import json
import subprocess
from typing import Any

from .base import ParameterDialect, _truncate

_SERVICE_PROBE_TIMEOUT = 30


class ShellDialect(ParameterDialect):
    dialect_id = "stdlib.shell"
    title = "Shell command"
    result_name = "shell_result"
    output_type = "dict"
    fields = (
        {"id": "command", "type": "string", "label": "Command", "default": "echo hello"},
        {"id": "cwd", "type": "string", "label": "Working directory (optional)", "default": ""},
        {"id": "timeout", "type": "integer", "label": "Timeout (seconds)", "default": 60},
    )
    extra_actions = ({"id": "run", "label": "Run now", "invoke": "shell.run"},)

    def cell_source(self, state: dict[str, Any]) -> str:
        params = state.get("params") or {}
        command = str(params.get("command") or "")
        if not command.strip():
            raise ValueError("command must be non-empty")
        timeout = self._coerce("timeout", params.get("timeout", 60))
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        cwd = str(params.get("cwd") or "") or None
        return (
            "import subprocess as _graphimo_subprocess\n"
            f"_graphimo_command = {json.dumps(command)}\n"
            f"_graphimo_proc = _graphimo_subprocess.run(_graphimo_command, shell=True, "
            f"capture_output=True, text=True, timeout={timeout}, cwd={cwd!r})\n"
            "shell_result = {\n"
            "    'returncode': _graphimo_proc.returncode,\n"
            "    'stdout': _graphimo_proc.stdout,\n"
            "    'stderr': _graphimo_proc.stderr,\n"
            "}\n"
        )

    def invoke_action(
        self, state: dict[str, Any], action: str, args: dict[str, Any], context: Any
    ) -> Any:
        if action != "shell.run":
            return super().invoke_action(state, action, args, context)
        params = {**self.defaults(), **(state.get("params") or {})}
        command = str(args.get("command") or params.get("command") or "")
        if not command.strip():
            raise ValueError("command must be non-empty")
        timeout = min(
            self._coerce("timeout", args.get("timeout", params.get("timeout", 60))),
            _SERVICE_PROBE_TIMEOUT,
        )
        cwd = str(args.get("cwd") or params.get("cwd") or "") or None
        proc = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
        )
        return {
            "returncode": proc.returncode,
            "stdout": _truncate(proc.stdout),
            "stderr": _truncate(proc.stderr),
            "timeout": timeout,
        }
