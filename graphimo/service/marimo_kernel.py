"""Bounded named Graphimo actions sent to an attached local marimo kernel."""

from __future__ import annotations

import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import threading
from pathlib import Path
from typing import Any

from .kernel_action_sources import metablock_action_source, notebook_action_source

_ADDON_ACTION = re.compile(r"^[a-z][a-z0-9_.-]{0,127}$")
_MAX_KERNEL_ACTION_BYTES = 1024 * 1024
_MAX_SESSIONS_RESPONSE_BYTES = 1024 * 1024
_MARIMO_SERVER_REGISTRY = Path.home() / ".local" / "state" / "marimo" / "servers"


def _canonical_file(value: Any) -> Path | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        path = Path(value).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return None
    return path if path.is_file() else None


def _loopback_base_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = urllib.parse.urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or port is None
        or parsed.path not in ("", "/")
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        return None
    # MarimoKernelPort deliberately only accepts the IPv4 loopback endpoint.
    return f"http://127.0.0.1:{port}"


def _session_entries(data: Any) -> list[tuple[str, str]]:
    if isinstance(data, dict):
        source = data.get("sessions", data)
        entries = (
            source.items()
            if isinstance(source, dict)
            else enumerate(source)
            if isinstance(source, list)
            else ()
        )
    elif isinstance(data, list):
        entries = enumerate(data)
    else:
        return []
    result = []
    for key, item in entries:
        if not isinstance(item, dict):
            continue
        session_id = key if isinstance(key, str) else item.get("session_id") or item.get("id")
        path = item.get("path") or item.get("filename")
        if isinstance(session_id, str) and session_id and isinstance(path, str) and path:
            result.append((session_id, path))
    return result


def _read_sessions(url: str, token: str = "") -> list[tuple[str, str]]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url + "/api/sessions", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=1) as response:
            raw = response.read(_MAX_SESSIONS_RESPONSE_BYTES + 1)
        if len(raw) > _MAX_SESSIONS_RESPONSE_BYTES:
            return []
        return _session_entries(json.loads(raw.decode("utf-8")))
    except (OSError, TimeoutError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
        return []


class MarimoKernelError(ValueError):
    """A named kernel action could not be delivered or completed."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


class MarimoSessionAttachment:
    """Own a local marimo SSE connection so a headless editor has a live kernel.

    Marimo creates edit-mode sessions when a client connects to its session
    transport. Graphimo has its own canvas, so it keeps a small server-to-host
    SSE connection instead of opening marimo's browser UI. The service owns
    this connection and closes it with the project session.
    """

    def __init__(self, *, url: str, token: str, project_path: str | Path, session_id: str):
        base = _loopback_base_url(url)
        path = _canonical_file(str(project_path))
        if base is None:
            raise ValueError("marimo session URL must be a local loopback endpoint")
        if path is None:
            raise ValueError("marimo project path must name an existing notebook file")
        if not isinstance(token, str) or "\r" in token or "\n" in token:
            raise ValueError("marimo token must be single-line text")
        if not isinstance(session_id, str) or not session_id or len(session_id) > 256:
            raise ValueError("marimo session_id must contain 1-256 characters")
        self.url = base
        self.token = token
        self.project_path = path
        self.session_id = session_id
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._response = None
        self._error: str | None = None
        self._thread = threading.Thread(
            target=self._run, name=f"graphimo-marimo-{session_id[:24]}", daemon=True
        )

    def start(self) -> MarimoSessionAttachment:
        self._thread.start()
        return self

    def wait_ready(self, timeout: float = 30.0) -> bool:
        if not self._ready.wait(timeout):
            detail = f": {self._error}" if self._error else ""
            raise MarimoKernelError(
                "marimo_session_start_failed",
                f"marimo did not create a live notebook session within {timeout:g}s{detail}",
            )
        return True

    def close(self) -> None:
        self._stop.set()
        with self._lock:
            response = self._response
        if response is not None:
            try:
                stream = response.fp
                sock = stream.raw._sock if stream is not None else None
                if sock is not None:
                    sock.shutdown(socket.SHUT_RDWR)
            except (AttributeError, OSError):
                pass
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)
        if response is not None:
            try:
                response.close()
            except OSError:
                pass
        with self._lock:
            self._response = None

    def _run(self) -> None:
        query = urllib.parse.urlencode(
            {"session_id": self.session_id, "file": str(self.project_path)}
        )
        request = urllib.request.Request(
            f"{self.url}/sse?{query}",
            headers={
                "Accept": "text/event-stream",
                **({"Authorization": f"Bearer {self.token}"} if self.token else {}),
            },
        )
        while not self._stop.is_set():
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    with self._lock:
                        self._response = response
                    for raw_line in response:
                        if self._stop.is_set():
                            return
                        line = raw_line.decode("utf-8", errors="replace").strip()
                        if not line.startswith("data:"):
                            continue
                        try:
                            message = json.loads(line[5:].strip())
                        except json.JSONDecodeError:
                            continue
                        # Marimo sends "reconnected" without a new "kernel-ready"
                        # when the existing session already owns a live kernel.
                        if isinstance(message, dict) and message.get("op") in (
                            "kernel-ready",
                            "reconnected",
                        ):
                            self._ready.set()
                    if not self._stop.is_set():
                        raise OSError("marimo SSE connection ended")
            except Exception as exc:
                if self._stop.is_set():
                    return
                with self._lock:
                    self._response = None
                    if not self._ready.is_set():
                        self._error = str(exc)[:500]
                self._stop.wait(0.5 if self._ready.is_set() else 1.0)


class MarimoKernelPort:
    """Ephemeral HTTP control port; kernel runtime objects never leave Python."""

    def __init__(self, *, url: str, token: str, session_id: str, project_path: str):
        parsed = urllib.parse.urlsplit(url)
        if (
            parsed.scheme != "http"
            or parsed.hostname != "127.0.0.1"
            or parsed.port is None
            or parsed.path not in ("", "/")
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("marimo kernel URL must be a 127.0.0.1 HTTP endpoint")
        if not isinstance(token, str) or "\r" in token or "\n" in token:
            raise ValueError("marimo kernel token must be single-line text")
        if not isinstance(session_id, str) or not session_id or len(session_id) > 256:
            raise ValueError("marimo session_id must contain 1-256 characters")
        self.url = url.rstrip("/")
        self.token = token
        self.session_id = session_id
        self.project_path = project_path

    def is_live_for_project(self, project_path: str | Path) -> bool:
        """Check that this port still names the active marimo session for the file."""
        target = _canonical_file(str(project_path))
        attached_path = _canonical_file(self.project_path)
        if target is None or attached_path != target:
            return False
        return any(
            session_id == self.session_id and _canonical_file(path) == target
            for session_id, path in _read_sessions(self.url, self.token)
        )

    @classmethod
    def discover_for_project(cls, project_path: str | Path) -> MarimoKernelPort | None:
        """Find the unique live local marimo session whose notebook is this file."""
        target = _canonical_file(str(project_path))
        if target is None:
            return None
        matches: dict[tuple[str, str], None] = {}
        try:
            registry_files = sorted(_MARIMO_SERVER_REGISTRY.glob("*.json"))
        except OSError:
            return None
        for registry_file in registry_files:
            try:
                info = json.loads(registry_file.read_text(encoding="utf-8"))
                if not isinstance(info, dict):
                    continue
                pid = int(info.get("pid") or 0)
                if pid:
                    try:
                        os.kill(pid, 0)
                    except (ProcessLookupError, PermissionError):
                        continue
                base_url = _loopback_base_url(
                    info.get("base_url")
                    or f"http://{info.get('host', '127.0.0.1')}:{info.get('port', '')}"
                )
                if base_url is None:
                    continue
                for session_id, notebook_path in _read_sessions(base_url):
                    if _canonical_file(notebook_path) == target:
                        matches[(base_url, session_id)] = None
            except (OSError, TypeError, ValueError, json.JSONDecodeError):
                continue
        if len(matches) > 1:
            raise MarimoKernelError(
                "marimo_session_ambiguous",
                "More than one active local marimo session matches this notebook. "
                "Close duplicate marimo sessions, then reopen the notebook in Graphimo.",
            )
        if not matches:
            return None
        url, session_id = next(iter(matches))
        return cls(url=url, token="", session_id=session_id, project_path=str(target))

    def invoke(self, metablock_id: str, action: str, args: dict[str, Any]) -> Any:
        if not isinstance(action, str) or not _ADDON_ACTION.fullmatch(action):
            raise MarimoKernelError(
                "kernel_action_unsupported", "addon action must be a bounded registered name"
            )
        if not isinstance(metablock_id, str) or not metablock_id:
            raise MarimoKernelError("invalid_request", "metablock_id is required")
        if not isinstance(args, dict):
            raise MarimoKernelError("invalid_request", "kernel action args must be an object")
        payload = {
            "project_path": self.project_path,
            "metablock_id": metablock_id,
            "action": action,
            "args": args,
        }
        try:
            encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError, UnicodeEncodeError) as exc:
            raise MarimoKernelError(
                "invalid_request", "kernel action must be bounded JSON"
            ) from exc
        if len(encoded.encode("utf-8")) > _MAX_KERNEL_ACTION_BYTES:
            raise MarimoKernelError("request_too_large", "kernel action exceeds the 1 MiB limit")
        source = _action_source(encoded)
        return self._execute(source)

    def invoke_notebook(self, action: str, args: dict[str, Any]) -> Any:
        """Invoke a bounded ordinary notebook operation in the live marimo kernel."""
        if action not in {
            "inspect",
            "add_cell",
            "restore_cells",
            "duplicate_cells",
            "connect",
            "run",
            "delete",
            "edit_guarded",
            "replace_group_selection",
            "disable_instance",
            "enable_instance",
            "replace_library",
            "set_literal",
            "disconnect",
            "refresh_component_hashes",
            "rename_component_function",
            "capture_output",
        }:
            raise MarimoKernelError(
                "notebook_action_unsupported", "notebook action is not supported"
            )
        if not isinstance(args, dict):
            raise MarimoKernelError("invalid_request", "notebook action args must be an object")
        if "_graphimo_project_path" in args:
            raise MarimoKernelError(
                "invalid_request", "notebook action uses a reserved internal argument"
            )
        payload = {**args, "_graphimo_project_path": self.project_path}
        try:
            encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError, UnicodeEncodeError) as exc:
            raise MarimoKernelError(
                "invalid_request", "notebook action must be bounded JSON"
            ) from exc
        if len(encoded.encode("utf-8")) > _MAX_KERNEL_ACTION_BYTES:
            raise MarimoKernelError("request_too_large", "notebook action exceeds the 1 MiB limit")
        return self._execute(_notebook_action_source(action, encoded))

    def stop_publisher(self) -> None:
        """Stop every installed addon kernel hook, discovered by entry point.

        The Core never imports an addon by name: any distribution exposing the
        ``graphimo.kernel_hooks`` entry-point group with a callable (or an
        object with a ``stop`` method) is stopped here.
        """
        source = "\n".join(
            (
                "import json",
                "from importlib.metadata import entry_points",
                "result = {}",
                "for ep in entry_points(group='graphimo.kernel_hooks'):",
                "    try:",
                "        hook = ep.load()",
                "        stop = getattr(hook, 'stop', None)",
                "        if not callable(stop) and callable(hook): stop = hook",
                "        if callable(stop): result[ep.name] = stop()",
                "    except Exception as exc:",
                "        result[ep.name] = {'error': str(exc)[:200]}",
                "print('GRAPHIMO_KERNEL_RESULT:' + json.dumps({'ok': True, 'result': result}, ensure_ascii=False, allow_nan=False, separators=(',', ':'))) ",
            )
        )
        self._execute(source, timeout=3)

    def _execute(self, source: str, *, timeout: float = 15.0) -> Any:
        body = json.dumps({"code": source}, ensure_ascii=False).encode("utf-8")
        headers = {
            "Marimo-Session-Id": self.session_id,
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(
            self.url + "/api/kernel/execute",
            data=body,
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read(4 * 1024 * 1024 + 1)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise MarimoKernelError("kernel_unavailable", "marimo kernel action failed") from exc
        if len(raw) > 4 * 1024 * 1024:
            raise MarimoKernelError("kernel_response_too_large", "marimo response exceeds 4 MiB")
        result = _parse_result(raw.decode("utf-8", errors="replace"))
        if not result.get("ok"):
            error = result.get("error", {})
            raise MarimoKernelError(
                str(error.get("code", "kernel_action_failed")),
                str(error.get("message", "marimo kernel action failed")),
            )
        return result.get("result")


def _action_source(encoded_payload: str) -> str:
    """Static kernel snippet for one MetaBlock addon action (see kernel_action_sources)."""
    return metablock_action_source(encoded_payload)


def _notebook_action_source(action: str, encoded_payload: str) -> str:
    """Static kernel snippet for one allowlisted notebook action."""
    return notebook_action_source(action, encoded_payload)


def _parse_result(text: str) -> dict[str, Any]:
    output = []
    event = None
    for line in text.splitlines():
        if line.startswith("event:"):
            event = line.partition(":")[2].strip()
        elif line.startswith("data:") and event == "stdout":
            try:
                record = json.loads(line.partition(":")[2].strip())
            except json.JSONDecodeError:
                continue
            if isinstance(record, dict) and isinstance(record.get("data"), str):
                output.append(record["data"])
    joined = "".join(output)
    marker = "GRAPHIMO_KERNEL_RESULT:"
    position = joined.find(marker)
    if position < 0:
        diagnostics: list[str] = []
        current_event = None
        for line in text.splitlines():
            if line.startswith("event:"):
                current_event = line.partition(":")[2].strip()
            elif line.startswith("data:") and current_event in {"stderr", "error"}:
                diagnostics.append(line.partition(":")[2].strip())
        detail = " ".join(diagnostics)[:500]
        raise MarimoKernelError(
            "kernel_action_failed",
            "marimo did not return a structured Graphimo action result"
            + (f": {detail}" if detail else ""),
        )
    line = joined[position + len(marker) :].splitlines()[0]
    try:
        result = json.loads(line)
    except json.JSONDecodeError as exc:
        raise MarimoKernelError(
            "kernel_invalid_response", "marimo returned invalid action JSON"
        ) from exc
    if not isinstance(result, dict):
        raise MarimoKernelError("kernel_invalid_response", "marimo returned a non-object result")
    return result
