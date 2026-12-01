"""Persistent per-project GraphimoApplication sessions for the local service."""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections import OrderedDict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from graphimo import artifacts
from graphimo.application import GraphimoApplication
from graphimo.metablocks import GraphimoHostAPI, MetaBlockError

from .events import MAX_EVENT_BYTES, EventJournal
from .marimo_kernel import MarimoKernelError, MarimoKernelPort, MarimoSessionAttachment
from .protocol import execute_batch

_OPERATION_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_MAX_OPERATION_JOURNAL = 256
_NOTEBOOK_KERNEL_ACTIONS = frozenset(
    {
        # Direct notebook actions all cross the MarimoKernelPort boundary.
        # Keep this list complete: omitting even one action leaves that UI
        # path vulnerable after the service session has lost/restarted its
        # ephemeral kernel attachment (for example, deleting a selected cell).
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
        # Materialization reports a current result only after its cell runs in
        # the live notebook kernel.
        "metablock.materialize",
        # Composite Graphimo operations that create/update/delete Marimo cells.
        "block.add",
        "component.add",
        "component.function.rename",
        "component.function.save",
        "component.refresh_instances",
        "control.add",
        "group.create_from_selection",
    }
)


class OperationIdConflict(ValueError):
    """An operation_id was replayed with a different action or arguments."""

    code = "operation_id_conflict"


def _args_fingerprint(action: str, args: dict[str, Any]) -> str:
    try:
        encoded = json.dumps(
            {"action": action, "args": args},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise ValueError("operation arguments must be finite JSON data") from exc
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


_READ_ONLY_ACTIONS = {
    "notebook.inspect",
    "component.list",
    "component.function.read",
    "component.validate",
    "component.instance_source",
    "control.catalog",
    "group.list",
    "group.inspect",
    "metablock.list",
    "metablock.catalog",
    "metablock.project",
    "metablock.events",
    "artifact.inspect",
    "artifact.stats",
    "artifact.list",
    "addon.list",
    "addon.describe",
    "run.list",
    "scope.current",
    "layout.get",
}


class HostArtifactStore:
    """Renderer-neutral facade over Graphimo's standard local ArtifactStore."""

    def put_bytes(
        self,
        data: bytes,
        *,
        kind: str = "blob",
        parent_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ):
        return artifacts.put_bytes(data, kind=kind, parent_id=parent_id, metadata=metadata)

    def put_file(
        self,
        path: str | Path,
        *,
        kind: str = "file",
        parent_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ):
        return artifacts.put(path, kind=kind, parent_id=parent_id, metadata=metadata)

    def put_directory(
        self,
        path: str | Path,
        *,
        kind: str = "dataset",
        parent_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ):
        return artifacts.put(path, kind=kind, parent_id=parent_id, metadata=metadata)

    def get(self, artifact: str):
        return artifacts.get(artifact)

    def describe(self, artifact: str) -> dict[str, Any]:
        return artifacts.describe(artifact)

    def list(self, **kwargs: Any) -> dict[str, Any]:
        return artifacts.list(**kwargs)

    def materialize(self, artifact: str, destination: str | Path):
        return artifacts.materialize(artifact, destination)

    def stats(self) -> dict[str, int]:
        return artifacts.stats()

    def pin(self, artifact: str, *, owner: str) -> None:
        artifacts.pin(artifact, owner=owner)

    def unpin(self, artifact: str, *, owner: str) -> None:
        artifacts.unpin(artifact, owner=owner)

    def gc(self, *, referenced: Iterable[str] = ()) -> dict[str, int]:
        return artifacts.gc(referenced=referenced)


class ProjectSession:
    """One persistent application/event context for a canonical project file."""

    def __init__(self, path: Path):
        self.path = path
        self.project_id = hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:24]
        self.events = EventJournal()
        # State reads (especially the kernel event publisher) must never wait
        # behind an application action that is blocked on a live kernel call.
        self._state_lock = threading.RLock()
        # Application mutations are serialized independently from the short
        # state lock. This keeps actions coherent without stalling telemetry.
        self._action_lock = threading.RLock()
        self._addon_cursors: dict[str, str] = {}
        self._subscriptions: set[tuple[str, str, str]] = set()
        self._operation_journal: OrderedDict[str, tuple[str, str, Any]] = OrderedDict()
        self._closed = False
        self._kernel_port: MarimoKernelPort | None = None
        self._marimo_attachment: MarimoSessionAttachment | None = None
        host = GraphimoHostAPI(
            project_id=self.project_id,
            project_path=path,
            artifact_store=HostArtifactStore(),
            emit_event=self._emit_host_event,
            diagnose=self._emit_diagnostic,
            update_materialization_cell=self._materialization_requested,
            invoke_kernel=self._invoke_kernel,
            invoke_notebook=self._invoke_notebook,
            read_kernel_events=self._read_kernel_events,
            current_scope=lambda: "root",
        )
        self.application = GraphimoApplication(host)

    def execute(self, action: str, args: dict[str, Any]) -> Any:
        with self._action_lock:
            return self._execute_locked(action, args)

    def execute_batch(self, operations: Any, *, continue_on_error: bool = False) -> dict[str, Any]:
        """Run a whole batch under one action lock so no other client interleaves."""
        with self._action_lock:
            return execute_batch(
                self._execute_locked, operations, continue_on_error=continue_on_error
            )

    def _execute_locked(self, action: str, args: dict[str, Any]) -> Any:
        """Execute one action; the caller must already hold ``_action_lock``."""
        with self._state_lock:
            self._ensure_open()
        operation_id: str | None = None
        if isinstance(args, dict) and "operation_id" in args:
            candidate = args["operation_id"]
            if not isinstance(candidate, str) or _OPERATION_ID.fullmatch(candidate) is None:
                raise ValueError("operation_id must be 1-128 letters, digits, '_' or '-'")
            operation_id = candidate
            args = {key: value for key, value in args.items() if key != "operation_id"}
        fingerprint = _args_fingerprint(action, args)
        if operation_id is not None and action not in _READ_ONLY_ACTIONS:
            with self._state_lock:
                entry = self._operation_journal.get(operation_id)
            if entry is not None:
                recorded_action, recorded_fingerprint, recorded_result = entry
                if (recorded_action, recorded_fingerprint) != (action, fingerprint):
                    raise OperationIdConflict(
                        f"operation_id {operation_id!r} was already used for a different "
                        f"action or arguments"
                    )
                return {"replayed": True, "operation_id": operation_id, "result": recorded_result}
        if action in _NOTEBOOK_KERNEL_ACTIONS:
            self._ensure_kernel_for_notebook_action()
        try:
            result = self.application.execute(action, args)
        except Exception as exc:
            # Marimo can reject an edit while validating the complete reactive
            # graph, after the request has crossed the service boundary. Keep
            # that failure structured for the editor instead of letting a
            # validation exception become an unparseable/HTTP-level failure.
            if action != "notebook.edit_guarded":
                raise
            return {
                "ok": False,
                "error": {
                    "code": getattr(exc, "code", "marimo_edit_failed"),
                    "message": str(exc)[:4000],
                },
            }
        self._track_runtime_action(action, args, result)
        self.events.publish(
            {
                "kind": "application.action.completed",
                "project_id": self.project_id,
                "action": action,
            }
        )
        if operation_id is not None and action not in _READ_ONLY_ACTIONS:
            with self._state_lock:
                self._operation_journal[operation_id] = (action, fingerprint, result)
                self._operation_journal.move_to_end(operation_id)
                while len(self._operation_journal) > _MAX_OPERATION_JOURNAL:
                    self._operation_journal.popitem(last=False)
        return result

    def _ensure_kernel_for_notebook_action(self) -> None:
        """Validate or rediscover the marimo port before a notebook action."""
        with self._state_lock:
            self._ensure_open()
            port = self._kernel_port
        if isinstance(port, MarimoKernelPort) and port.is_live_for_project(self.path):
            return
        recovered = MarimoKernelPort.discover_for_project(self.path)
        if recovered is None:
            raise MarimoKernelError(
                "marimo_session_unavailable",
                "No active local marimo session matches this notebook. "
                "Reopen the file with More → Open notebook, then save again.",
            )
        self.attach_kernel(
            url=recovered.url,
            token=recovered.token,
            session_id=recovered.session_id,
        )

    def attach_kernel(self, *, url: str, token: str, session_id: str) -> dict[str, Any]:
        port = MarimoKernelPort(
            url=url, token=token, session_id=session_id, project_path=str(self.path)
        )
        with self._action_lock:
            self._use_kernel(port)
        return {"attached": True, "session_id": session_id}

    def open_kernel(self, *, url: str, token: str = "") -> dict[str, Any]:
        """Create and own a live marimo session without opening its editor UI."""
        session_id = "graphimo-" + self.project_id
        attachment = MarimoSessionAttachment(
            url=url,
            token=token,
            project_path=self.path,
            session_id=session_id,
        )
        port = MarimoKernelPort(
            url=attachment.url, token=token, session_id=session_id, project_path=str(self.path)
        )
        with self._action_lock:
            with self._state_lock:
                self._ensure_open()
                current = self._marimo_attachment
            if current is not None and current.url == port.url and current.token == token:
                # Restore the credentials used by the owned stream if another
                # client refreshed the control port for the same session.
                self._use_kernel(port)
                return {"attached": True, "session_id": session_id, "reused": True}
            try:
                attachment.start()
                attachment.wait_ready()
            except Exception:
                attachment.close()
                raise
            self._use_kernel(port, attachment)
            return {"attached": True, "session_id": session_id, "reused": False}

    def _use_kernel(
        self, port: MarimoKernelPort, attachment: MarimoSessionAttachment | None = None
    ) -> None:
        """Switch control port and owned stream together under ``_action_lock``."""
        with self._state_lock:
            self._ensure_open()
            previous_port = self._kernel_port
            previous_attachment = self._marimo_attachment
            switched = previous_port is not None and (
                previous_port.url != port.url or previous_port.session_id != port.session_id
            )
            if attachment is None and not switched:
                attachment = previous_attachment
        if switched:
            # Runtime cleanup still uses the previous port through the host.
            self._stop_kernel_runtime(previous_port)
        with self._state_lock:
            self._kernel_port = port
            self._marimo_attachment = attachment
        if previous_attachment is not None and previous_attachment is not attachment:
            previous_attachment.close()

    def _stop_kernel_runtime(self, port: MarimoKernelPort | None) -> None:
        """Release runtime subscriptions and the publisher under ``_action_lock``."""
        with self._state_lock:
            metablock_ids = {item[0] for item in self._subscriptions}
            self._subscriptions.clear()
        for metablock_id in metablock_ids:
            try:
                self.application.execute(
                    "metablock.invoke",
                    {
                        "metablock_id": metablock_id,
                        "action": "runtime.unsubscribe_all",
                        "args": {},
                    },
                )
            except Exception:
                continue
        if port is not None:
            try:
                port.stop_publisher()
            except Exception:
                pass

    def poll_events(
        self, cursor: str | None = None, *, limit: int = 128, wait_ms: int = 750
    ) -> dict[str, Any]:
        self._poll_addon_events()
        return self.events.read(cursor, limit=limit, wait_ms=wait_ms)

    def publish_kernel_events(self, batch: Any) -> dict[str, Any]:
        """Ingest bounded JSON events pushed by the attached marimo kernel."""
        if not isinstance(batch, list) or not 1 <= len(batch) <= 128:
            raise ValueError("events must be an array containing 1-128 event objects")
        service_events: list[dict[str, Any]] = []
        session_ids: set[str] = set()
        for event in batch:
            if not isinstance(event, dict):
                raise ValueError("each kernel event must be an object")
            required = (
                "kind",
                "project_id",
                "session_id",
                "metablock_id",
                "graph_revision",
                "runtime_instance_id",
            )
            if any(not isinstance(event.get(key), str) or not event[key] for key in required):
                raise ValueError("kernel event is missing runtime identity fields")
            if event.get("project_id") != self.project_id:
                raise ValueError("kernel event project_id does not match the open project")
            if "module" in event or "model" in event or "nn_module" in event:
                raise ValueError("kernel event must not contain live model objects")
            kind = event["kind"]
            if kind == "telemetry.dropped":
                count = event.get("count")
                if type(count) is not int or count < 0:
                    raise ValueError("telemetry drop count must be a non-negative integer")
            session_ids.add(event["session_id"])
            service_event = {
                "kind": "addon.event",
                "source": "marimo_kernel",
                "project_id": self.project_id,
                "session_id": event["session_id"],
                "metablock_id": event["metablock_id"],
                "addon_event": event,
            }
            try:
                encoded = json.dumps(service_event, ensure_ascii=False, allow_nan=False).encode(
                    "utf-8"
                )
                if len(encoded) > MAX_EVENT_BYTES:
                    raise ValueError(f"service event exceeds the {MAX_EVENT_BYTES}-byte limit")
                service_events.append(json.loads(encoded))
            except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as exc:
                raise ValueError(f"kernel event must be bounded JSON data: {exc}") from exc

        if len(session_ids) != 1:
            raise ValueError("kernel event batch must contain one marimo session")

        # Serialize first, then hold the short-lived state lock across the
        # identity check and the bounded journal writes. A concurrent kernel
        # switch either happens before this section (reject the whole batch) or
        # after it (accept the whole batch); it cannot split one batch.
        with self._state_lock:
            attached_kernel = self._kernel_port
            if (
                attached_kernel is not None
                and next(iter(session_ids)) != attached_kernel.session_id
            ):
                raise ValueError(
                    "kernel event session_id does not match the attached marimo session"
                )
            for service_event in service_events:
                self.events.publish(service_event)
        return {"accepted": len(service_events)}

    def close(self) -> None:
        with self._action_lock:
            with self._state_lock:
                if self._closed:
                    return
                port = self._kernel_port
                attachment = self._marimo_attachment
            self._stop_kernel_runtime(port)
            if attachment is not None:
                attachment.close()
            with self._state_lock:
                self._kernel_port = None
                self._marimo_attachment = None
                self._closed = True
            self.events.close()

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("Graphimo project session is closed")

    def _emit_host_event(self, event: dict[str, Any]) -> None:
        self._publish_with_project(event, default_kind="host.event")

    def _emit_diagnostic(self, diagnostic: dict[str, Any]) -> None:
        self._publish_with_project(diagnostic, default_kind="diagnostic")

    def _materialization_requested(self, specification: dict[str, Any]) -> dict[str, Any]:
        """Insert and run the materialization cell in the attached kernel.

        Materialization is atomic: the service owns the notebook edit (not the
        renderer), so ``metablock.materialize`` can only report "current" once
        the cell really exists and has run.
        """
        source = specification.get("source")
        with self._state_lock:
            port = self._kernel_port
        cell_id = None
        if port is not None and isinstance(source, str) and source.strip():
            added = port.invoke_notebook("add_cell", {"source": source})
            if isinstance(added, dict) and isinstance(added.get("cell_id"), str):
                cell_id = added["cell_id"]
                port.invoke_notebook("run", {"cell_id": cell_id})
        self.events.publish(
            {
                "kind": "metablock.materialization.requested",
                "project_id": self.project_id,
                "metablock_id": specification.get("metablock_id"),
                "dialect_id": specification.get("dialect_id"),
                "cell_id": cell_id,
            }
        )
        return {"cell_id": cell_id, "inserted": cell_id is not None}

    def _publish_with_project(self, value: dict[str, Any], *, default_kind: str) -> None:
        event = dict(value)
        event.setdefault("kind", default_kind)
        event["project_id"] = self.project_id
        try:
            self.events.publish(event)
        except ValueError:
            self.events.publish(
                {
                    "kind": "diagnostic",
                    "code": "service_event_invalid",
                    "message": "A host event could not be represented as bounded JSON.",
                    "project_id": self.project_id,
                }
            )

    def _invoke_kernel(self, metablock_id: str, action: str, args: dict[str, Any]) -> Any:
        with self._state_lock:
            self._ensure_open()
            port = self._kernel_port
        if port is None:
            return None
        return port.invoke(metablock_id, action, args)

    def _invoke_notebook(self, action: str, args: dict[str, Any]) -> Any:
        with self._state_lock:
            self._ensure_open()
            port = self._kernel_port
        if port is None:
            raise ValueError("no live marimo kernel is attached to this project")
        return port.invoke_notebook(action, args)

    def _read_kernel_events(
        self, metablock_id: str, cursor: str | None, limit: int
    ) -> dict[str, Any]:
        with self._state_lock:
            if self._closed or self._kernel_port is None:
                return None
        result = self.events.read_matching(
            cursor, limit=limit, metablock_id=metablock_id, source="marimo_kernel"
        )
        events = []
        for item in result["events"]:
            event = item.get("addon_event")
            if isinstance(event, dict):
                events.append({**event, "sequence": item["sequence"]})
        return {**result, "events": events}

    def _track_runtime_action(self, action: str, args: dict[str, Any], result: Any) -> None:
        if action != "metablock.invoke" or not isinstance(result, dict):
            return
        metablock_id = args.get("metablock_id")
        addon_action = args.get("action")
        addon_args = args.get("args", {})
        if not isinstance(metablock_id, str) or not isinstance(addon_args, dict):
            return
        runtime_id = addon_args.get("runtime_instance_id")
        subscription_id = result.get("subscription_id")
        with self._state_lock:
            if (
                addon_action == "runtime.subscribe"
                and isinstance(runtime_id, str)
                and isinstance(subscription_id, str)
            ):
                self._subscriptions.add((metablock_id, runtime_id, subscription_id))
            elif addon_action == "runtime.unsubscribe" and isinstance(runtime_id, str):
                requested = addon_args.get("subscription_id")
                self._subscriptions = {
                    item
                    for item in self._subscriptions
                    if not (
                        item[0] == metablock_id
                        and item[1] == runtime_id
                        and (requested is None or item[2] == requested)
                    )
                }
            elif addon_action == "runtime.release" and isinstance(runtime_id, str):
                self._subscriptions = {
                    item
                    for item in self._subscriptions
                    if not (item[0] == metablock_id and item[1] == runtime_id)
                }

    def _poll_addon_events(self) -> None:
        with self._action_lock:
            with self._state_lock:
                if self._closed:
                    return
            try:
                listing = self.application.execute("metablock.list", {})
            except Exception:
                return
            for item in listing.get("items", []):
                metablock_id = item.get("metablock_id")
                if not isinstance(metablock_id, str):
                    continue
                with self._state_lock:
                    cursor = self._addon_cursors.get(metablock_id, "0")
                try:
                    response = self.application.execute(
                        "metablock.events",
                        {"metablock_id": metablock_id, "cursor": cursor, "limit": 256},
                    )
                except (MetaBlockError, ValueError, FileNotFoundError):
                    continue
                next_cursor = response.get("cursor")
                if isinstance(next_cursor, str):
                    with self._state_lock:
                        self._addon_cursors[metablock_id] = next_cursor
                dropped = response.get("dropped", 0)
                if type(dropped) is int and dropped > 0:
                    self.events.publish(
                        {
                            "kind": "addon.events.dropped",
                            "project_id": self.project_id,
                            "metablock_id": metablock_id,
                            "count": dropped,
                        }
                    )
                for event in response.get("events", []):
                    self.events.publish(
                        {
                            "kind": "addon.event",
                            "project_id": self.project_id,
                            "metablock_id": metablock_id,
                            "addon_event": event,
                        }
                    )


class ProjectSessionManager:
    """Create/reuse one Graphimo application for each canonical project path."""

    def __init__(self):
        self._lock = threading.RLock()
        self._by_id: dict[str, ProjectSession] = {}
        self._by_path: dict[Path, str] = {}

    def open_project(self, project_path: str | Path) -> tuple[ProjectSession, bool]:
        try:
            path = Path(project_path).expanduser().resolve(strict=True)
        except OSError as exc:
            raise FileNotFoundError(f"Graphimo project does not exist: {project_path}") from exc
        if not path.is_file():
            raise ValueError("Graphimo project path must name an existing file")
        with self._lock:
            existing_id = self._by_path.get(path)
            if existing_id is not None:
                return self._by_id[existing_id], True
            session = ProjectSession(path)
            self._by_id[session.project_id] = session
            self._by_path[path] = session.project_id
            return session, False

    def get(self, project_id: str) -> ProjectSession:
        with self._lock:
            session = self._by_id.get(project_id)
        if session is None:
            raise KeyError(f"Graphimo project session '{project_id}' is not open")
        return session

    def close_project(self, project_id: str) -> bool:
        with self._lock:
            session = self._by_id.pop(project_id, None)
            if session is None:
                return False
            self._by_path.pop(session.path, None)
        session.close()
        return True

    def list(self) -> list[dict[str, str]]:
        with self._lock:
            return [
                {"project_id": session.project_id, "path": str(session.path)}
                for session in self._by_id.values()
            ]

    def close(self) -> None:
        with self._lock:
            sessions = list(self._by_id.values())
            self._by_id.clear()
            self._by_path.clear()
        for session in sessions:
            session.close()
