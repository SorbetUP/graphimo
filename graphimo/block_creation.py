"""Create a new, component-backed Graphimo block and its marimo instance."""

from __future__ import annotations

import keyword
import uuid
from collections.abc import Callable
from typing import Any

from .components import ComponentLibrary


def build_empty_block_source(callable_name: str = "block") -> str:
    """Return the readable Python definition for a new, zero-port block.

    The function is deliberately non-empty so it can be stored by marimo and
    edited in Graphimo's code panel. It carries exactly one Graphimo decorator;
    the generated invocation is a separate implementation detail.
    """
    if (
        not isinstance(callable_name, str)
        or not callable_name.isidentifier()
        or callable_name.startswith("_")
        or keyword.iskeyword(callable_name)
    ):
        raise ValueError("block callable must be a public Python identifier")
    return (
        "from graphimo import node\n\n\n"
        "@node\n"
        f"def {callable_name}():\n"
        '    """New Graphimo block."""\n'
        "    pass\n"
    )


def _cell_index(snapshot: Any) -> dict[str, str]:
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("cells"), list):
        raise TypeError("marimo inspect did not return a cell list")
    return {
        str(cell["id"]): cell.get("source", "")
        for cell in snapshot["cells"]
        if isinstance(cell, dict) and isinstance(cell.get("id"), str)
    }


def create_empty_block(
    components: ComponentLibrary,
    invoke_notebook: Callable[[str, dict[str, Any]], Any],
    *,
    callable_name: str | None = None,
    component_path: str | None = None,
    output_name: str | None = None,
) -> dict[str, Any]:
    """Write one ``@node`` block and insert its generated call into marimo.

    ``invoke_notebook`` is the application's existing marimo port, usually
    ``GraphimoApplication._invoke_notebook``. The definition is persisted in a
    unique project component file; the marimo notebook receives a hidden
    library binding cell and the canonical, unique instance-call cell. No empty
    cell is sent to marimo.

    If insertion fails after the file or any cells were created, created cells
    are removed in reverse dependency order and the newly created component is
    moved to the component trash. Cleanup failures are included in the raised
    error without hiding the original failure.
    """
    identity = uuid.uuid4().hex[:12]
    if callable_name is None:
        callable_name = f"block_{identity}"
    path = component_path if component_path is not None else f"blocks/block_{identity}.py"
    result_name = output_name if output_name is not None else f"block_result_{identity}"
    source = build_empty_block_source(callable_name)

    existing = components.list().get("items", [])
    if any(isinstance(item, dict) and item.get("path") == path for item in existing):
        raise FileExistsError(f"Graphimo block component already exists: {path}")

    written = components.write(path, source)
    if written.get("valid") is not True:
        diagnostics = written.get("diagnostics", [])
        first = diagnostics[0] if diagnostics and isinstance(diagnostics[0], dict) else {}
        message = first.get("message", "component source did not satisfy the @node contract")
        raise ValueError(f"Graphimo block definition rejected: {message}")

    created_cells: list[str] = []
    component_created = written.get("created") is True
    before_cells: dict[str, str] = {}
    built: dict[str, Any] = {}
    try:
        built = components.instance_source(path, callable_name, result_name, {})
        library_source = built.get("library_source")
        if not isinstance(library_source, str) or not library_source:
            raise ValueError("Graphimo block did not produce a library binding cell")

        before_cells = _cell_index(invoke_notebook("inspect", {}))

        library = invoke_notebook("add_cell", {"source": library_source})
        library_id = library.get("cell_id") if isinstance(library, dict) else None
        if not isinstance(library_id, str) or not library_id:
            raise ValueError("marimo did not return a library cell ID for the new block")
        created_cells.append(library_id)

        run_result = invoke_notebook("run", {"cell_id": library_id})
        if isinstance(run_result, dict) and run_result.get("ok") is False:
            raise ValueError(str(run_result.get("error", "could not load the new block")))

        instance = invoke_notebook("add_cell", {"source": built["source"]})
        instance_id = instance.get("cell_id") if isinstance(instance, dict) else None
        if not isinstance(instance_id, str) or not instance_id:
            raise ValueError("marimo did not return an instance cell ID for the new block")
        created_cells.append(instance_id)
    except Exception as exc:
        cleanup: dict[str, Any] = {"deleted_cells": [], "errors": []}
        # A host can report a failed/malformed response after marimo already
        # applied add_cell. Re-inspect and recover only new cells carrying our
        # unique component markers before attempting compensation.
        try:
            current_cells = _cell_index(invoke_notebook("inspect", {}))
            markers = [
                built.get("library_marker") if isinstance(built, dict) else None,
                f"# Graphimo component: {path}",
                f"# Graphimo instance: {built.get('instance_id')}"
                if isinstance(built, dict) and built.get("instance_id")
                else None,
            ]
            for cell_id, cell_source in current_cells.items():
                if cell_id in before_cells:
                    continue
                if isinstance(cell_source, str) and any(
                    isinstance(marker, str) and marker in cell_source for marker in markers
                ):
                    if cell_id not in created_cells:
                        created_cells.append(cell_id)
        except Exception as inspect_error:
            cleanup["errors"].append({"inspect_partial_state": str(inspect_error)[:500]})

        # Instance cells depend on the library cell, so delete them first.
        instance_marker = (
            f"# Graphimo instance: {built.get('instance_id')}"
            if isinstance(built, dict) and built.get("instance_id")
            else ""
        )
        try:
            current_cells = _cell_index(invoke_notebook("inspect", {}))
        except Exception:
            current_cells = {}
        created_cells.sort(
            key=lambda cell_id: 0
            if instance_marker and instance_marker in current_cells.get(cell_id, "")
            else 1
        )
        for cell_id in created_cells:
            try:
                result = invoke_notebook("delete", {"cell_id": cell_id})
                if isinstance(result, dict) and result.get("ok") is False:
                    raise ValueError(str(result.get("error", "marimo refused to delete the cell")))
                cleanup["deleted_cells"].append(cell_id)
            except Exception as cleanup_error:  # keep the original insertion failure
                cleanup["errors"].append({"cell_id": cell_id, "error": str(cleanup_error)[:500]})
        if component_created:
            try:
                components.delete(path)
                cleanup["component_trashed"] = path
            except Exception as cleanup_error:
                cleanup["errors"].append(
                    {"component_path": path, "error": str(cleanup_error)[:500]}
                )
        raise ValueError(f"Graphimo block creation failed: {exc}; cleanup: {cleanup}") from exc

    return {
        "ok": True,
        "kind": "block",
        "component_id": path,
        "callable": callable_name,
        "definition_source": written.get("source", source),
        "source_sha256": written.get("sha256"),
        "source": built["source"],
        "result_var": built.get("result_var"),
        "instance_id": built.get("instance_id"),
        "cell_id": instance_id,
        "library_cell_id": library_id,
    }
