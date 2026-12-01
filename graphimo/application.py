"""Host-independent application intents for Graphimo semantic scopes."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from .components import ComponentLibrary
from .block_creation import create_empty_block
from .controls import control_catalog, create_control_source
from .groups import GroupLibrary, create_group_from_selection
from .instance import duplicate_instance_sources
from .metablocks import GraphimoHostAPI, MetaBlockAddonManager


class GraphimoApplication:
    """Route renderer and agent intents through one semantic application seam.

    The application owns no canvas state and does not schedule notebook
    execution. Host adapters call :meth:`execute`; the MetaBlock manager keeps
    addon-specific state and persistence behind the same operation boundary.
    """

    def __init__(self, host: GraphimoHostAPI, metablocks: MetaBlockAddonManager | None = None):
        self.host = host
        self.metablocks = metablocks or MetaBlockAddonManager(host)
        self.groups = GroupLibrary(host.project_path)
        self.components = ComponentLibrary(host.project_path)
        project_name = Path(host.project_path).stem or host.project_id
        self._scope_stack = [
            {
                "scope_id": "root",
                "container_id": None,
                "name": project_name,
                "kind": "project",
                "dialect_id": "python",
            }
        ]

    def execute(self, action: str, args: dict[str, Any]) -> Any:
        if not isinstance(action, str) or not action:
            raise ValueError("action must be a non-empty string")
        if not isinstance(args, dict):
            raise TypeError("action args must be an object")
        if len(json.dumps(args, allow_nan=False).encode("utf-8")) > 4 * 1024 * 1024:
            raise ValueError("action args exceed the 4 MiB limit")

        operations = {
            "addon.list": lambda _args: self.metablocks.addon_catalog(),
            "addon.describe": self._describe_addon,
            "metablock.list": self._list_metablocks,
            "metablock.create": self._create_metablock,
            "metablock.catalog": self._catalog,
            "metablock.project": self._project,
            "metablock.apply": self._apply,
            "metablock.undo": self._undo_metablock,
            "metablock.redo": self._redo_metablock,
            "metablock.materialize": self._materialize,
            "metablock.invoke": self._invoke,
            "metablock.events": self._events,
            "group.list": self._list_groups,
            "group.create": self._create_group,
            "group.create_from_selection": self._create_group_from_selection,
            "group.delete": self._delete_group,
            "group.inspect": self._inspect_group,
            "group.set_contract": self._set_group_contract,
            "control.catalog": self._control_catalog,
            "control.create": self._create_control,
            "control.add": self._add_control,
            "component.list": self._list_components,
            "component.function.read": self._read_component_function,
            "component.function.write": self._write_component_function,
            "component.function.save": self._save_component_function,
            "component.function.rename": self._rename_component_function,
            "component.write": self._write_component,
            "component.validate": self._validate_component,
            "component.instance_source": self._component_instance_source,
            "component.add": self._add_component,
            "block.add": self._add_empty_block,
            "component.delete": self._delete_component,
            "component.refresh_instances": self._refresh_component_instances,
            "artifact.inspect": self._inspect_artifact,
            "artifact.stats": self._artifact_stats,
            "artifact.list": self._list_artifacts,
            "artifact.pin": self._pin_artifact,
            "artifact.unpin": self._unpin_artifact,
            "artifact.gc": self._gc_artifacts,
            "run.create": self._create_run,
            "run.append": self._append_run_metrics,
            "run.list": self._list_runs,
            "notebook.capture_output": lambda value: self._invoke_notebook("capture_output", value),
            "notebook.inspect": lambda value: self._invoke_notebook("inspect", value),
            "notebook.add_cell": lambda value: self._invoke_notebook("add_cell", value),
            "notebook.restore_cells": lambda value: self._invoke_notebook("restore_cells", value),
            "notebook.duplicate_cells": self._duplicate_cells,
            "notebook.connect": lambda value: self._invoke_notebook("connect", value),
            "notebook.run": lambda value: self._invoke_notebook("run", value),
            "notebook.delete": lambda value: self._invoke_notebook("delete", value),
            "notebook.edit_guarded": lambda value: self._invoke_notebook("edit_guarded", value),
            "notebook.replace_group_selection": lambda value: self._invoke_notebook(
                "replace_group_selection", value
            ),
            "notebook.refresh_component_hashes": lambda value: self._invoke_notebook(
                "refresh_component_hashes", value
            ),
            "notebook.disable_instance": lambda value: self._invoke_notebook(
                "disable_instance", value
            ),
            "notebook.enable_instance": lambda value: self._invoke_notebook(
                "enable_instance", value
            ),
            "notebook.set_literal": lambda value: self._invoke_notebook("set_literal", value),
            "notebook.disconnect": lambda value: self._invoke_notebook("disconnect", value),
            "scope.enter": self._enter_group,
            "scope.leave": self._leave_scope,
            "scope.current": self._current_scope,
            "layout.get": self._get_layout,
            "layout.set": self._set_layout,
        }
        operation = operations.get(action)
        if operation is None:
            raise ValueError(f"unknown Graphimo action: {action}")
        result = operation(args)
        return _bounded_json(result)

    @staticmethod
    def _required(args: dict[str, Any], name: str) -> Any:
        if name not in args:
            raise ValueError(f"missing required action argument: {name}")
        return args[name]

    def _create_metablock(self, args: dict[str, Any]) -> Any:
        return self.metablocks.create(
            self._required(args, "dialect_id"),
            self._required(args, "metablock_id"),
            args.get("request", {}),
        )

    def _list_metablocks(self, _args: dict[str, Any]) -> Any:
        return self.metablocks.list()

    def _describe_addon(self, args: dict[str, Any]) -> Any:
        return self.metablocks.addon_describe(self._required(args, "addon_id"))

    def _catalog(self, args: dict[str, Any]) -> Any:
        return self.metablocks.catalog(
            self._required(args, "metablock_id"), args.get("scope", "root")
        )

    def _project(self, args: dict[str, Any]) -> Any:
        return self.metablocks.project(
            self._required(args, "metablock_id"), args.get("scope", "root")
        )

    def _apply(self, args: dict[str, Any]) -> Any:
        return self.metablocks.apply(
            self._required(args, "metablock_id"),
            self._required(args, "intent"),
            scope=args.get("scope", "root"),
            expected_revision=args.get("expected_revision"),
        )

    def _undo_metablock(self, args: dict[str, Any]) -> Any:
        return self.metablocks.undo(self._required(args, "metablock_id"), args.get("scope", "root"))

    def _redo_metablock(self, args: dict[str, Any]) -> Any:
        return self.metablocks.redo(self._required(args, "metablock_id"), args.get("scope", "root"))

    def _materialize(self, args: dict[str, Any]) -> Any:
        return self.metablocks.materialize(
            self._required(args, "metablock_id"), args.get("bindings", {})
        )

    def _invoke(self, args: dict[str, Any]) -> Any:
        return self.metablocks.invoke(
            self._required(args, "metablock_id"),
            self._required(args, "action"),
            args.get("args", {}),
        )

    def _events(self, args: dict[str, Any]) -> Any:
        return self.metablocks.drain_events(
            self._required(args, "metablock_id"),
            args.get("cursor"),
            args.get("limit", 128),
        )

    def _list_groups(self, _args: dict[str, Any]) -> Any:
        return self.groups.list()

    def _create_group(self, args: dict[str, Any]) -> Any:
        request = args.get("request", args)
        return self.groups.create(request).to_catalog_item()

    def _create_group_from_selection(self, args: dict[str, Any]) -> Any:
        return create_group_from_selection(
            self.host.project_path,
            name=self._required(args, "name"),
            module=self._required(args, "module"),
            cells=self._required(args, "cells"),
            selected_ids=self._required(args, "selected_ids"),
        )

    def _delete_group(self, args: dict[str, Any]) -> Any:
        return self.groups.delete(
            self._required(args, "group_id"),
            expected_source_sha256=self._required(args, "expected_source_sha256"),
        )

    def _inspect_group(self, args: dict[str, Any]) -> Any:
        return self.groups.get(self._required(args, "group_id")).to_catalog_item()

    def _set_group_contract(self, args: dict[str, Any]) -> Any:
        group_id = self._required(args, "group_id")
        request = args.get("contract", {})
        return self.groups.update_contract(group_id, request).to_catalog_item()

    @staticmethod
    def _control_catalog(_args: dict[str, Any]) -> Any:
        return control_catalog()

    @staticmethod
    def _create_control(args: dict[str, Any]) -> Any:
        return create_control_source(args)

    def _compensate(self, created_cell_ids: list[str]) -> dict[str, Any]:
        """Best-effort deletion of cells created by a failed composed operation."""
        rollback: dict[str, Any] = {"deleted": [], "errors": []}
        for cell_id in created_cell_ids:
            try:
                self._invoke_notebook("delete", {"cell_id": cell_id})
                rollback["deleted"].append(cell_id)
            except Exception as exc:
                rollback["errors"].append({"cell_id": cell_id, "error": str(exc)[:500]})
        return rollback

    def _add_control(self, args: dict[str, Any]) -> Any:
        built = create_control_source(args)
        snapshot = self._invoke_notebook("inspect", {})
        cells = snapshot.get("cells", []) if isinstance(snapshot, dict) else []
        instance_marker = f"# Graphimo instance: {built['identity']}"
        if any(
            isinstance(cell, dict)
            and "# Graphimo control:" in cell.get("source", "")
            and instance_marker in cell.get("source", "")
            for cell in cells
        ):
            raise FileExistsError(f"Graphimo control '{built['identity']}' already exists")
        created: list[str] = []
        try:
            control_cell = self._invoke_notebook("add_cell", {"source": built["control_source"]})
            created.append(control_cell["cell_id"])
            value_cell = self._invoke_notebook("add_cell", {"source": built["value_source"]})
            created.append(value_cell["cell_id"])
            self._invoke_notebook("run", {"cell_id": control_cell["cell_id"]})
            self._invoke_notebook("run", {"cell_id": value_cell["cell_id"]})
        except Exception as exc:
            rollback = self._compensate(created)
            raise ValueError(f"control.add failed; rollback: {rollback}") from exc
        return {
            **built,
            "control_cell_id": control_cell["cell_id"],
            "value_cell_id": value_cell["cell_id"],
        }

    def _list_components(self, _args: dict[str, Any]) -> Any:
        return self.components.list()

    def _read_component_function(self, args: dict[str, Any]) -> Any:
        return self.components.read_function(
            self._required(args, "path"), self._required(args, "callable")
        )

    def _write_component_function(self, args: dict[str, Any]) -> Any:
        return self.components.write_function(
            self._required(args, "path"),
            self._required(args, "callable"),
            self._required(args, "source"),
            expected_function_sha256=args.get("expected_function_sha256"),
            expected_source_sha256=args.get("expected_source_sha256"),
            expected_component_sha256=args.get("expected_component_sha256"),
            source_mode=args.get("source_mode"),
        )

    def _save_component_function(self, args: dict[str, Any]) -> Any:
        """Persist an edited block and synchronize its live marimo library.

        ``component.function.write`` intentionally remains an offline-capable
        file operation. The editor uses this composed action so a successful
        save cannot race a subsequent Run against the old imported callable.
        The service serializes this complete action with other project actions.
        """
        saved = self._write_component_function(args)
        if not saved.get("valid"):
            return saved
        try:
            kernel_sync = self._refresh_component_instances({})
        except Exception as exc:
            # The source has already been durably saved. Report that fact
            # separately so the editor can offer a safe retry without claiming
            # the live marimo namespace was updated.
            return {**saved, "kernel_sync": {"ok": False, "error": str(exc)[:1000]}}
        if not isinstance(kernel_sync, dict) or kernel_sync.get("ok") is not True:
            return {
                **saved,
                "kernel_sync": {
                    "ok": False,
                    "error": "marimo did not confirm component synchronization",
                    "result": kernel_sync,
                },
            }
        return {**saved, "kernel_sync": kernel_sync}

    def _rename_component_function(self, args: dict[str, Any]) -> Any:
        path = self._required(args, "path")
        callable_name = self._required(args, "callable")
        original_source = self.components.read_source(path)
        renamed = self.components.rename_function(
            path,
            callable_name,
            self._required(args, "source"),
            expected_source_sha256=self._required(args, "expected_source_sha256"),
            source_mode=self._required(args, "source_mode"),
            expected_component_sha256=args.get("expected_component_sha256"),
        )
        if not renamed.get("valid"):
            return renamed
        new_callable = str(renamed["callable"])
        component_items = self.components.list().get("items", [])
        digest = next(
            (str(item["sha256"]) for item in component_items if item.get("path") == path),
            None,
        )
        if digest is None:
            self.components.write(path, original_source)
            raise ValueError("renamed component disappeared before notebook migration")
        library_cell = self.components.library_cell(path, new_callable, digest)
        try:
            migration = self._invoke_notebook(
                "rename_component_function",
                {
                    "path": path,
                    "old_callable": callable_name,
                    "new_callable": new_callable,
                    "library_marker": library_cell["marker"],
                    "library_source": library_cell["source"],
                },
            )
            if not isinstance(migration, dict) or migration.get("ok") is not True:
                raise ValueError("marimo did not confirm the component rename")
        except Exception as exc:
            rollback = self.components.write(path, original_source)
            if not rollback.get("valid"):
                raise ValueError(
                    f"component rename failed and source rollback was invalid: {rollback.get('diagnostics')}"
                ) from exc
            raise ValueError(f"component rename failed; source was restored: {exc}") from exc
        return {**renamed, "migration": migration}

    def _write_component(self, args: dict[str, Any]) -> Any:
        return self.components.write(self._required(args, "path"), self._required(args, "source"))

    def _validate_component(self, args: dict[str, Any]) -> Any:
        return self.components.validate(self._required(args, "path"))

    def _component_instance_source(self, args: dict[str, Any]) -> Any:
        return self.components.instance_source(
            self._required(args, "path"),
            self._required(args, "callable"),
            self._required(args, "output_name"),
            args.get("bindings", {}),
        )

    def _add_component(self, args: dict[str, Any]) -> Any:
        built = self._component_instance_source(args)
        library_cell_id = None
        library_source = built.get("library_source")
        library_marker = built.get("library_marker")
        created: list[str] = []
        replaced: tuple[str, str, str] | None = None
        try:
            if isinstance(library_source, str) and isinstance(library_marker, str):
                snapshot = self._invoke_notebook("inspect", {})
                cells = snapshot.get("cells", []) if isinstance(snapshot, dict) else []
                library_cell = next(
                    (
                        cell
                        for cell in cells
                        if isinstance(cell, dict) and library_marker in cell.get("source", "")
                    ),
                    None,
                )
                if library_cell is None:
                    library_cell = self._invoke_notebook("add_cell", {"source": library_source})
                    library_cell_id = library_cell.get("cell_id")
                    if isinstance(library_cell_id, str):
                        created.append(library_cell_id)
                else:
                    library_cell_id = library_cell.get("id")
                    if library_cell.get("source") != library_source:
                        replaced = (
                            library_cell_id,
                            library_marker,
                            library_cell.get("source", ""),
                        )
                        self._invoke_notebook(
                            "replace_library",
                            {
                                "cell_id": library_cell_id,
                                "marker": library_marker,
                                "source": library_source,
                            },
                        )
                if isinstance(library_cell_id, str):
                    self._invoke_notebook("run", {"cell_id": library_cell_id})
            inserted = self._invoke_notebook("add_cell", {"source": built["source"]})
            if isinstance(inserted.get("cell_id"), str):
                created.append(inserted["cell_id"])
        except Exception as exc:
            rollback = self._compensate(created)
            if replaced is not None:
                try:
                    self._invoke_notebook(
                        "replace_library",
                        {"cell_id": replaced[0], "marker": replaced[1], "source": replaced[2]},
                    )
                    rollback["restored_library"] = replaced[0]
                except Exception as restore_exc:
                    rollback["errors"].append(
                        {"cell_id": replaced[0], "error": str(restore_exc)[:500]}
                    )
            raise ValueError(f"component.add failed; rollback: {rollback}") from exc
        return {**built, **inserted, "library_cell_id": library_cell_id}

    def _add_empty_block(self, args: dict[str, Any]) -> Any:
        """Create a component-backed block and its generated marimo instance."""
        callable_name = args.get("callable")
        component_path = args.get("component_path")
        output_name = args.get("output_name")
        return create_empty_block(
            self.components,
            self._invoke_notebook,
            callable_name=callable_name,
            component_path=component_path,
            output_name=output_name,
        )

    def _delete_component(self, args: dict[str, Any]) -> Any:
        return self.components.delete(self._required(args, "path"))

    def _refresh_component_instances(self, _args: dict[str, Any]) -> Any:
        listing = self.components.list().get("items", [])
        hashes = {str(item["path"]): str(item["sha256"]) for item in listing}
        libraries = self.components.library_updates()
        return self._invoke_notebook(
            "refresh_component_hashes", {"hashes": hashes, "libraries": libraries}
        )

    def _artifact_store(self) -> Any:
        store = self.host.artifact_store
        if store is None:
            raise ValueError("ArtifactStore is unavailable for this host")
        return store

    def _inspect_artifact(self, args: dict[str, Any]) -> Any:
        artifact_id = self._required(args, "artifact_id")
        if not isinstance(artifact_id, str) or not artifact_id:
            raise ValueError("artifact_id must be a non-empty string")
        store = self._artifact_store()
        if not callable(getattr(store, "get", None)):
            raise ValueError("ArtifactStore inspection is unavailable for this host")
        reference = store.get(artifact_id)
        result = {"id": getattr(reference, "id", None), "kind": getattr(reference, "kind", None)}
        if not isinstance(result["id"], str) or not isinstance(result["kind"], str):
            raise TypeError("ArtifactStore get() must return an ArtifactRef with id and kind")
        describe = getattr(store, "describe", None)
        if callable(describe):
            details = describe(result["id"])
            if isinstance(details, dict):
                result.update(
                    {
                        "size_bytes": details.get("size_bytes"),
                        "files": details.get("files"),
                        "parents": details.get("parents"),
                        "pins": details.get("pins"),
                        "metadata": details.get("metadata"),
                    }
                )
        return result

    def _list_artifacts(self, args: dict[str, Any]) -> Any:
        store = self._artifact_store()
        list_fn = getattr(store, "list", None)
        if not callable(list_fn):
            raise ValueError("ArtifactStore catalogue is unavailable for this host")
        kwargs: dict[str, Any] = {}
        for key in ("kind", "parent_id", "cursor"):
            if key in args:
                kwargs[key] = args[key]
        if "pinned" in args:
            if not isinstance(args["pinned"], bool):
                raise ValueError("pinned filter must be a boolean")
            kwargs["pinned"] = args["pinned"]
        if "limit" in args:
            kwargs["limit"] = args["limit"]
        result = list_fn(**kwargs)
        if not isinstance(result, dict) or not isinstance(result.get("items"), list):
            raise TypeError("ArtifactStore list() must return an object with an items list")
        return result

    def _pin_artifact(self, args: dict[str, Any]) -> Any:
        store = self._artifact_store()
        pin = getattr(store, "pin", None)
        if not callable(pin):
            raise ValueError("ArtifactStore pinning is unavailable for this host")
        artifact_id = self._required(args, "artifact_id")
        owner = self._required(args, "owner")
        if not isinstance(artifact_id, str) or not artifact_id:
            raise ValueError("artifact_id must be a non-empty string")
        if not isinstance(owner, str) or not owner or len(owner) > 200:
            raise ValueError("owner must be a non-empty string of at most 200 characters")
        pin(artifact_id, owner=owner)
        return {"artifact_id": artifact_id, "owner": owner, "pinned": True}

    def _unpin_artifact(self, args: dict[str, Any]) -> Any:
        store = self._artifact_store()
        unpin = getattr(store, "unpin", None)
        if not callable(unpin):
            raise ValueError("ArtifactStore pinning is unavailable for this host")
        artifact_id = self._required(args, "artifact_id")
        owner = self._required(args, "owner")
        if not isinstance(artifact_id, str) or not artifact_id:
            raise ValueError("artifact_id must be a non-empty string")
        if not isinstance(owner, str) or not owner or len(owner) > 200:
            raise ValueError("owner must be a non-empty string of at most 200 characters")
        unpin(artifact_id, owner=owner)
        return {"artifact_id": artifact_id, "owner": owner, "pinned": False}

    def _gc_artifacts(self, args: dict[str, Any]) -> Any:
        store = self._artifact_store()
        gc = getattr(store, "gc", None)
        if not callable(gc):
            raise ValueError("ArtifactStore garbage collection is unavailable for this host")
        referenced = args.get("referenced", [])
        if not isinstance(referenced, list) or not all(
            isinstance(item, str) for item in referenced
        ):
            raise ValueError("referenced must be a list of artifact ids")
        if len(referenced) > 4096:
            raise ValueError("referenced root list exceeds 4096 entries")
        result = gc(referenced=referenced)
        if not isinstance(result, dict):
            raise TypeError("ArtifactStore gc() must return an object")
        return result

    def _create_run(self, args: dict[str, Any]) -> Any:
        store = self._artifact_store()
        put_bytes = getattr(store, "put_bytes", None)
        if not callable(put_bytes):
            raise ValueError("ArtifactStore is unavailable for this host")
        run_id = args.get("run_id")
        if run_id is None:
            run_id = hashlib.sha256(os.urandom(16)).hexdigest()
        if not isinstance(run_id, str) or not run_id or len(run_id) > 128:
            raise ValueError("run_id must be a non-empty string of at most 128 characters")
        metadata = args.get("metadata", {})
        if not isinstance(metadata, dict):
            raise ValueError("run metadata must be an object")
        body = {
            "format": 1,
            "run_id": run_id,
            "created_unix": time.time(),
            "metrics": [],
        }
        encoded = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(encoded) > 64 * 1024:
            raise ValueError("run manifest exceeds the 64 KiB limit")
        ref = put_bytes(
            encoded,
            kind="run-manifest",
            metadata={"run_id": run_id, **{str(k): v for k, v in metadata.items()}},
        )
        return {"run_id": run_id, "artifact_id": getattr(ref, "id", None), "metrics": []}

    def _append_run_metrics(self, args: dict[str, Any]) -> Any:
        store = self._artifact_store()
        if not callable(getattr(store, "get", None)) or not callable(
            getattr(store, "put_bytes", None)
        ):
            raise ValueError("ArtifactStore is unavailable for this host")
        artifact_id = self._required(args, "artifact_id")
        if not isinstance(artifact_id, str) or not artifact_id:
            raise ValueError("artifact_id must be a non-empty string")
        metrics = self._required(args, "metrics")
        if not isinstance(metrics, list) or not 1 <= len(metrics) <= 64:
            raise ValueError("metrics must be a list of 1 to 64 entries")
        normalized = []
        for entry in metrics:
            if not isinstance(entry, dict):
                raise ValueError("each metric must be an object")
            name = entry.get("name")
            if not isinstance(name, str) or not name or len(name) > 128:
                raise ValueError("metric name must be a non-empty string of at most 128 characters")
            value = entry.get("value")
            if isinstance(value, (dict, list)) or not isinstance(
                value, (str, int, float, bool, type(None))
            ):
                raise ValueError("metric value must be a JSON scalar")
            if isinstance(value, float) and value != value:
                raise ValueError("metric value must not be NaN")
            record = {"name": name, "value": value, "ts": entry.get("ts", time.time())}
            step = entry.get("step")
            if step is not None and (type(step) is not int or step < 0):
                raise ValueError("metric step must be a non-negative integer")
            if step is not None:
                record["step"] = step
            normalized.append(record)
        current = store.get(artifact_id)
        if getattr(current, "kind", None) != "run-manifest":
            raise ValueError("artifact_id must reference a run manifest")
        scratch = Path(tempfile.mkdtemp(prefix="graphimo-run-"))
        try:
            previous = store.materialize(artifact_id, scratch / "run.json")
            body = json.loads(previous.read_text(encoding="utf-8"))
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        if not isinstance(body, dict) or body.get("format") != 1:
            raise ValueError("corrupt run manifest")
        body["metrics"] = body.get("metrics", []) + normalized
        encoded = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(encoded) > 64 * 1024:
            raise ValueError("run manifest exceeds the 64 KiB limit after append")
        ref = store.put_bytes(
            encoded,
            kind="run-manifest",
            parent_id=artifact_id,
            metadata={"run_id": body.get("run_id", ""), "metrics": len(body["metrics"])},
        )
        return {
            "run_id": body.get("run_id"),
            "artifact_id": getattr(ref, "id", None),
            "parent_id": artifact_id,
            "metrics": len(body["metrics"]),
            "appended": len(normalized),
        }

    def _list_runs(self, args: dict[str, Any]) -> Any:
        limit = args.get("limit", 64)
        cursor = args.get("cursor")
        return self._list_artifacts({"kind": "run-manifest", "limit": limit, "cursor": cursor})

    def _artifact_stats(self, _args: dict[str, Any]) -> Any:
        store = self.host.artifact_store
        if store is None or not callable(getattr(store, "stats", None)):
            raise ValueError("ArtifactStore statistics are unavailable for this host")
        stats = store.stats()
        if not isinstance(stats, dict):
            raise TypeError("ArtifactStore stats() must return an object")
        return {"stats": stats}

    def _duplicate_cells(self, args: dict[str, Any]) -> Any:
        records = args.get("records")
        if not isinstance(records, list) or not 1 <= len(records) <= 128:
            raise ValueError("records must contain 1-128 notebook cells")
        sources: list[str] = []
        for record in records:
            if not isinstance(record, dict) or not isinstance(record.get("source"), str):
                raise ValueError("each duplicated cell must contain source text")
            sources.append(record["source"])
        cloned_sources = duplicate_instance_sources(sources)
        cloned_records = [
            {**record, "source": source} for record, source in zip(records, cloned_sources)
        ]
        result = self._invoke_notebook("duplicate_cells", {"records": cloned_records})
        if isinstance(result, dict) and result.get("ok") is True:
            return {**result, "records": cloned_records}
        return result

    def _invoke_notebook(self, action: str, args: dict[str, Any]) -> Any:
        invoke = self.host.invoke_notebook
        if invoke is None:
            raise ValueError("no live marimo kernel is attached to this project")
        return invoke(action, args)

    def _enter_group(self, args: dict[str, Any]) -> Any:
        group_id = self._required(args, "container_id")
        definition = self.groups.get(group_id)
        if definition.contract.dialect_id != self._scope_stack[-1]["dialect_id"]:
            raise ValueError("Group Blocks must inherit their parent scope dialect")
        if any(item.get("container_id") == group_id for item in self._scope_stack):
            raise ValueError(f"Group nesting cycle detected for '{group_id}'")
        scope_id = "group_" + hashlib.sha256(group_id.encode("utf-8")).hexdigest()[:32]
        self._scope_stack.append(
            {
                "scope_id": scope_id,
                "container_id": group_id,
                "name": definition.contract.name,
                "kind": "group",
                "dialect_id": definition.contract.dialect_id,
                "path": definition.relative_path,
            }
        )
        return self._current_scope({})

    def _leave_scope(self, _args: dict[str, Any]) -> Any:
        if len(self._scope_stack) == 1:
            raise ValueError("cannot leave the root Graphimo project scope")
        self._scope_stack.pop()
        return self._current_scope({})

    def _current_scope(self, _args: dict[str, Any]) -> Any:
        return {
            "scope": dict(self._scope_stack[-1]),
            "breadcrumbs": [dict(item) for item in self._scope_stack],
        }

    def _get_layout(self, args: dict[str, Any]) -> Any:
        return {"layout": self.host.read_layout(self._required(args, "scope_id"))}

    def _set_layout(self, args: dict[str, Any]) -> Any:
        self.host.write_layout(self._required(args, "scope_id"), self._required(args, "layout"))
        return {"saved": True}


def _bounded_json(value: Any, *, max_bytes: int = 4 * 1024 * 1024) -> Any:
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(encoded) > max_bytes:
            raise ValueError(f"Graphimo action result exceeds the {max_bytes}-byte limit")
        return json.loads(encoded)
    except (TypeError, UnicodeEncodeError) as exc:
        raise TypeError("Graphimo application results must be bounded JSON values") from exc
