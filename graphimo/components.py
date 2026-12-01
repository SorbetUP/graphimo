"""Validated project-local ``@node`` component source operations."""

from __future__ import annotations

import ast
import hashlib
import json
import keyword
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

from .instance import (
    MAX_LITERAL_JSON_BYTES,
    build_instance_source,
    runtime_symbol,
)

MAX_COMPONENT_SOURCE_BYTES = 2 * 1024 * 1024
MAX_VALIDATION_OUTPUT_BYTES = 64 * 1024
_COMPONENT_ID = re.compile(r"^[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.py$")


class ComponentError(ValueError):
    """Raised when a component path or validation request is invalid."""


class ComponentLibrary:
    """Write and validate reusable Python component files under ``components/``."""

    def __init__(self, project_path: str | Path):
        self.project_path = Path(project_path).expanduser().resolve()
        self.root = self.project_path.parent / "components"

    def write(self, path: str, source: str) -> dict[str, Any]:
        """Validate new source and atomically create or replace its component file."""
        target = self._target(path)
        if not isinstance(source, str):
            raise ComponentError("component source must be text")
        encoded = source.encode("utf-8")
        if not encoded.strip():
            raise ComponentError("component source must not be empty")
        if len(encoded) > MAX_COMPONENT_SOURCE_BYTES:
            raise ComponentError(
                f"component source exceeds the {MAX_COMPONENT_SOURCE_BYTES}-byte limit"
            )

        self.root.mkdir(parents=True, exist_ok=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{target.stem}.graphimo-", suffix=".py", dir=target.parent
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(source)
                stream.flush()
                os.fsync(stream.fileno())
            validation = self._validate_file(temporary, path)
            if not validation["valid"]:
                return {
                    "valid": False,
                    "path": path,
                    "diagnostics": validation["diagnostics"],
                    "nodes": validation.get("nodes", []),
                }
            if target.is_symlink():
                raise ComponentError("component target cannot be a symbolic link")
            created = not target.exists()
            os.replace(temporary, target)
            return {
                "valid": True,
                "created": created,
                "path": path,
                "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                "nodes": validation["nodes"],
                "diagnostics": validation["diagnostics"],
            }
        finally:
            temporary.unlink(missing_ok=True)

    def validate(self, path: str) -> dict[str, Any]:
        """Validate an existing component without changing its source."""
        target = self._target(path)
        if not target.is_file():
            raise FileNotFoundError(f"component '{path}' does not exist")
        return self._validate_file(target, path)

    def read_function(self, path: str, callable_name: str) -> dict[str, Any]:
        """Read the complete source surface for one block.

        Imports, helpers, constants, and other ordinary module code belong to
        the block's editable source. When a component file exports several
        blocks, sibling ``@node`` definitions are omitted from this surface so
        opening one block never exposes or accidentally edits another block.
        They are preserved transactionally when the selected block is saved.
        """
        target = self._target(path)
        if not target.is_file():
            raise FileNotFoundError(f"component '{path}' does not exist")
        source = target.read_text(encoding="utf-8")
        function, function_source = _component_function_source(source, callable_name, path)
        node_functions = _component_node_functions(source, path)
        source_mode = "module" if len(node_functions) == 1 else "block"
        displayed_source = (
            source
            if source_mode == "module"
            else _component_block_source(source, callable_name, path)
        )
        displayed_digest = hashlib.sha256(displayed_source.encode("utf-8")).hexdigest()
        return {
            "path": path,
            "callable": callable_name,
            "source": displayed_source,
            "source_mode": source_mode,
            "source_sha256": displayed_digest,
            "function_sha256": hashlib.sha256(function_source.encode("utf-8")).hexdigest(),
            "component_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
            "contract": _static_node_contract(source, function),
        }

    def read_source(self, path: str) -> str:
        """Read the complete module source for transactional rollback."""
        target = self._target(path)
        if not target.is_file():
            raise FileNotFoundError(f"component '{path}' does not exist")
        return target.read_text(encoding="utf-8")

    def write_function(
        self,
        path: str,
        callable_name: str,
        function_source: str,
        *,
        expected_function_sha256: str | None = None,
        expected_source_sha256: str | None = None,
        expected_component_sha256: str | None = None,
        source_mode: str | None = None,
    ) -> dict[str, Any]:
        """Replace only one ``@node`` function and preserve the rest of its module."""
        target = self._target(path)
        if not target.is_file():
            raise FileNotFoundError(f"component '{path}' does not exist")
        if not isinstance(function_source, str):
            raise ComponentError("component function source must be text")
        if len(function_source.encode("utf-8")) > MAX_COMPONENT_SOURCE_BYTES:
            raise ComponentError(
                f"component function source exceeds the {MAX_COMPONENT_SOURCE_BYTES}-byte limit"
            )
        original = target.read_text(encoding="utf-8")
        old_function, old_source = _component_function_source(original, callable_name, path)
        current_mode = "module" if len(_component_node_functions(original, path)) == 1 else "block"
        legacy_function_edit = (
            source_mode is None
            and expected_source_sha256 is None
            and isinstance(expected_function_sha256, str)
            and hashlib.sha256(old_source.encode("utf-8")).hexdigest() == expected_function_sha256
        )
        requested_mode = "function" if legacy_function_edit else (source_mode or current_mode)
        if requested_mode != current_mode:
            if not legacy_function_edit:
                raise ComponentError("component source mode changed since it was opened")
        write_mode = "function" if legacy_function_edit else current_mode
        current_display = (
            old_source
            if legacy_function_edit
            else (
                original
                if current_mode == "module"
                else _component_block_source(original, callable_name, path)
            )
        )
        expected_digest = expected_source_sha256 or expected_function_sha256
        if (
            not isinstance(expected_digest, str)
            or re.fullmatch(r"[0-9a-f]{64}", expected_digest) is None
            or hashlib.sha256(current_display.encode("utf-8")).hexdigest() != expected_digest
        ):
            raise ComponentError("component source changed since it was opened")

        if current_mode == "block" and not legacy_function_edit:
            if (
                not isinstance(expected_component_sha256, str)
                or re.fullmatch(r"[0-9a-f]{64}", expected_component_sha256) is None
                or hashlib.sha256(original.encode("utf-8")).hexdigest() != expected_component_sha256
            ):
                raise ComponentError("component source changed since it was opened")

        if write_mode == "module":
            _parse_module_replacement(
                function_source, callable_name=callable_name, component_path=path
            )
            updated_source = function_source
        elif write_mode == "block":
            _parse_module_replacement(
                function_source, callable_name=callable_name, component_path=path
            )
            updated_source = _merge_block_source(
                function_source, original, callable_name, path, allow_rename=False
            )
        else:
            _parse_replacement_function(
                function_source,
                callable_name=callable_name,
                original_source=original,
                component_path=path,
            )
            lines = original.splitlines(keepends=True)
            start_line = min(
                [decorator.lineno for decorator in old_function.decorator_list]
                or [old_function.lineno]
            )
            end_line = old_function.end_lineno
            if end_line is None:
                raise ComponentError("component function source has no complete AST location")
            replacement_text = function_source.strip("\r\n") + "\n"
            updated_source = "".join(
                [*lines[: start_line - 1], replacement_text, *lines[end_line:]]
            )

        result = self.write(path, updated_source)
        if not result.get("valid"):
            return {**result, "callable": callable_name}
        written = self.read_function(path, callable_name)
        return {
            **result,
            "callable": callable_name,
            "source_mode": written["source_mode"],
            "source_sha256": written["source_sha256"],
            "function_sha256": written["function_sha256"],
            "component_sha256": written["component_sha256"],
            "contract": written["contract"],
        }

    def rename_function(
        self,
        path: str,
        callable_name: str,
        edited_source: str,
        *,
        expected_source_sha256: str,
        source_mode: str,
        expected_component_sha256: str | None = None,
    ) -> dict[str, Any]:
        """Validate and persist an edited source that renames its target node."""
        target = self._target(path)
        if not target.is_file():
            raise FileNotFoundError(f"component '{path}' does not exist")
        original = target.read_text(encoding="utf-8")
        old_function, old_function_source = _component_function_source(
            original, callable_name, path
        )
        actual_mode = "module" if len(_component_node_functions(original, path)) == 1 else "block"
        if source_mode != actual_mode:
            raise ComponentError("component source mode changed since it was opened")
        displayed = (
            original
            if actual_mode == "module"
            else _component_block_source(original, callable_name, path)
        )
        if hashlib.sha256(displayed.encode("utf-8")).hexdigest() != expected_source_sha256:
            raise ComponentError("component source changed since it was opened")

        if actual_mode == "block" and (
            not isinstance(expected_component_sha256, str)
            or re.fullmatch(r"[0-9a-f]{64}", expected_component_sha256) is None
            or hashlib.sha256(original.encode("utf-8")).hexdigest() != expected_component_sha256
        ):
            raise ComponentError("component source changed since it was opened")

        if actual_mode == "module":
            new_function = _parse_module_replacement(
                edited_source, callable_name=None, component_path=path
            )
            updated_source = edited_source
        elif actual_mode == "block":
            new_function = _parse_module_replacement(
                edited_source, callable_name=None, component_path=path
            )
            updated_source = _merge_block_source(
                edited_source, original, callable_name, path, allow_rename=True
            )
        else:
            new_function = _parse_replacement_function(
                edited_source,
                callable_name=None,
                original_source=original,
                component_path=path,
            )
            lines = original.splitlines(keepends=True)
            start_line = min(
                [decorator.lineno for decorator in old_function.decorator_list]
                or [old_function.lineno]
            )
            end_line = old_function.end_lineno
            if end_line is None:
                raise ComponentError("component function source has no complete source span")
            updated_source = "".join(
                [*lines[: start_line - 1], edited_source.strip("\r\n") + "\n", *lines[end_line:]]
            )
        new_callable = new_function.name
        if new_callable == callable_name:
            raise ComponentError("edited function keeps the existing callable name")
        result = self.write(path, updated_source)
        if not result.get("valid"):
            return {**result, "callable": new_callable, "previous_callable": callable_name}
        written = self.read_function(path, new_callable)
        return {
            **result,
            "callable": new_callable,
            "previous_callable": callable_name,
            "source_mode": written["source_mode"],
            "source": written["source"],
            "source_sha256": written["source_sha256"],
            "function_sha256": written["function_sha256"],
            "component_sha256": written["component_sha256"],
            "contract": written["contract"],
        }

    def instance_source(
        self,
        path: str,
        callable_name: str,
        output_name: str,
        bindings: dict[str, Any],
    ) -> dict[str, Any]:
        """Build one readable component-call cell after checking its ``@node`` contract."""
        target = self._target(path)
        validation = self.validate(path)
        if not validation.get("valid"):
            raise ComponentError("component must pass validation before creating an instance")
        if (
            not isinstance(callable_name, str)
            or not callable_name.isidentifier()
            or keyword.iskeyword(callable_name)
        ):
            raise ComponentError("callable must be a Python identifier")
        if (
            not isinstance(output_name, str)
            or not output_name.isidentifier()
            or keyword.iskeyword(output_name)
        ):
            raise ComponentError("output_name must be a Python identifier")
        if not isinstance(bindings, dict):
            raise ComponentError("bindings must be an object")
        node = next((item for item in validation["nodes"] if item["name"] == callable_name), None)
        if node is None:
            raise ComponentError(f"component does not export Graphimo node {callable_name!r}")
        inputs = node["inputs"]
        input_names = [item["name"] for item in inputs]
        unknown = set(bindings) - set(input_names)
        if unknown:
            raise ComponentError(f"unknown component input(s): {', '.join(sorted(unknown))}")
        # Required inputs may stay unbound: they remain formal ports and the
        # run gate refuses execution with missing_required_binding until the
        # user or an agent connects them.

        expressions: dict[str, str] = {}
        for name in input_names:
            if name not in bindings:
                continue
            value = bindings[name]
            if not isinstance(value, dict) or set(value) not in ({"variable"}, {"literal"}):
                raise ComponentError(f"input {name!r} needs exactly one variable or literal")
            if "variable" in value:
                variable = value["variable"]
                if (
                    not isinstance(variable, str)
                    or not variable.isidentifier()
                    or keyword.iskeyword(variable)
                ):
                    raise ComponentError(f"input {name!r} variable must be a Python identifier")
                expressions[name] = variable
            else:
                literal = json.dumps(value["literal"], ensure_ascii=False, allow_nan=False)
                if len(literal.encode("utf-8")) > MAX_LITERAL_JSON_BYTES:
                    raise ComponentError(
                        f"input {name!r} literal exceeds {MAX_LITERAL_JSON_BYTES} bytes of JSON"
                    )
                expression = f"__import__('json').loads({literal!r})"
                if len(expression.encode("utf-8")) > 20_000:
                    raise ComponentError(f"input {name!r} binding expression exceeds 20000 chars")
                expressions[name] = expression

        positional_only_indexes = [
            index for index, item in enumerate(inputs) if item.get("positional_only")
        ]
        last_positional_only = max(
            (index for index in positional_only_indexes if inputs[index]["name"] in expressions),
            default=-1,
        )
        positional: list[str] = []
        keywords: list[str] = []
        if last_positional_only >= 0:
            for item in inputs[: last_positional_only + 1]:
                name = item["name"]
                if name not in expressions:
                    raise ComponentError(
                        f"bind positional-only inputs before {inputs[last_positional_only]['name']!r}"
                    )
                positional.append(expressions[name])
        for index, item in enumerate(inputs):
            name = item["name"]
            if name not in expressions or index <= last_positional_only:
                continue
            if item.get("positional_only"):
                raise ComponentError(f"positional-only input {name!r} must be bound")
            keywords.append(f"{name}={expressions[name]}")
        rendered = positional + keywords

        relative = Path(path)
        digest = _component_digest(target, relative)
        if positional_only_indexes:
            # Python cannot call positional-only parameters through the
            # canonical keyword-binding instance format. Preserve the valid
            # Python call and report that this is not a canonical instance.
            module_path = (
                relative.parent if relative.name == "__init__.py" else relative.with_suffix("")
            )
            module_parts = [
                "components",
                *(part for part in module_path.parts if part not in ("", ".")),
            ]
            module_name = ".".join(module_parts)
            called = (
                "__import__('importlib').reload("
                f"__import__('importlib').import_module({module_name!r})).{callable_name}"
            )
            source = (
                f"# Graphimo component: {path}\n"
                f"# Graphimo source sha256: {digest}\n"
                f"# Graphimo callable: {callable_name}\n"
                f"{output_name} = {called}({', '.join(rendered)})\n"
            )
            compile(source, "<graphimo-component-instance>", "exec")
            return {
                "source": source,
                "library_source": None,
                "library_marker": None,
                "source_sha256": digest,
                "output_name": output_name,
                "result_var": output_name,
                "instance_id": None,
                "canonical_instance": False,
            }
        source, instance = build_instance_source(callable_name, expressions, component_path=path)
        library_marker, library_source = self._library_source(path, callable_name, digest)
        compile(source, "<graphimo-component-instance>", "exec")
        return {
            "source": source,
            "library_source": library_source,
            "library_marker": library_marker,
            "source_sha256": digest,
            "component_id": path,
            "callable": callable_name,
            "runtime_symbol": runtime_symbol(path, callable_name),
            "output_name": output_name,
            "result_var": instance.result_var,
            "instance_id": instance.instance_id,
            "canonical_instance": True,
        }

    def library_updates(self, *, limit: int = 512) -> dict[str, str]:
        """Map every current valid library marker to its canonical source.

        Invalid or unavailable component definitions are never refreshed
        automatically; their instances keep their source and are projected as
        ``component_unavailable`` instead of silently running stale code.
        """
        updates: dict[str, str] = {}
        symbols: dict[str, str] = {}
        for item in self.list().get("items", []):
            if item.get("state") != "valid":
                continue
            path = str(item["path"])
            digest = _component_digest(self._target(path), Path(path))
            broken = {
                callable_item.get("name")
                for callable_item in item.get("callables", [])
                if callable_item.get("diagnostic")
            }
            for callable_name in item.get("nodes", []):
                if not isinstance(callable_name, str) or callable_name in broken:
                    continue
                marker, source = self._library_source(path, callable_name, digest)
                symbol = runtime_symbol(path, callable_name)
                owner = symbols.get(symbol)
                if owner is not None and owner != f"{path}:{callable_name}":
                    raise ComponentError(
                        f"runtime symbol collision between '{owner}' and '{path}:{callable_name}'"
                    )
                symbols[symbol] = f"{path}:{callable_name}"
                updates[marker] = source
        if len(updates) > limit:
            raise ComponentError(f"component library exceeds the {limit}-entry refresh limit")
        return updates

    def canonical_library_source(
        self, path: str, callable_name: str, digest: str | None = None
    ) -> str:
        """Return the canonical library cell source, for CAS checks in the kernel."""
        if digest is None:
            digest = _component_digest(self._target(path), Path(path))
        return self._library_source(path, callable_name, digest)[1]

    def library_cell(self, path: str, callable_name: str, digest: str) -> dict[str, str]:
        """Build the marker and source for the component's marimo library cell."""
        marker, source = self._library_source(path, callable_name, digest)
        return {"marker": marker, "source": source}

    def static_node_contract(self, path: str, callable_name: str) -> dict[str, Any] | None:
        """Read one node's static contract from disk without importing it."""
        target = self._target(path)
        if not target.is_file():
            return None
        try:
            source = target.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=path)
        except (OSError, UnicodeDecodeError, SyntaxError):
            return None
        aliases, modules = _node_import_aliases(tree)
        for item in tree.body:
            if (
                isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                and item.name == callable_name
                and any(
                    _is_node_decorator(decorator, aliases, modules)
                    for decorator in item.decorator_list
                )
            ):
                return _static_node_contract(source, item)
        return None

    def _library_source(self, path: str, callable_name: str, digest: str) -> tuple[str, str]:
        """Build the canonical library cell binding one namespaced runtime symbol."""
        target = self._target(path)
        if not target.is_file():
            raise FileNotFoundError(f"component '{path}' does not exist")
        relative = Path(path)
        module_path = (
            relative.parent if relative.name == "__init__.py" else relative.with_suffix("")
        )
        module_parts = [
            "components",
            *(part for part in module_path.parts if part not in ("", ".")),
        ]
        module_name = ".".join(module_parts)
        symbol = runtime_symbol(path, callable_name)
        marker = f"# Graphimo node library: {path}:{callable_name}"
        source = (
            f"{marker}\n"
            f"# Graphimo node source sha256: {digest}\n"
            f"# Graphimo node symbol: {symbol}\n"
            "import sys as _graphimo_sys\n"
            f"_graphimo_root = {str(self.root.resolve().parent)!r}\n"
            "if _graphimo_root not in _graphimo_sys.path:\n"
            "    _graphimo_sys.path.insert(0, _graphimo_root)\n"
            "import importlib as _graphimo_importlib\n"
            f"_graphimo_module = _graphimo_importlib.reload(_graphimo_importlib.import_module({module_name!r}))\n"
            f"{symbol} = _graphimo_module.{callable_name}\n"
        )
        return marker, source

    def list(self) -> dict[str, Any]:
        """List Python files with public ``@node`` declarations without importing them."""
        items: list[dict[str, Any]] = []
        diagnostics: list[dict[str, str]] = []
        if not self.root.is_dir():
            return {"items": items, "diagnostics": diagnostics}
        for target in sorted(self.root.rglob("*.py")):
            relative = target.relative_to(self.root)
            if any(part.startswith(".") or part == "__pycache__" for part in relative.parts):
                continue
            if target.is_symlink():
                continue
            try:
                source = target.read_text(encoding="utf-8")
                tree = ast.parse(source, filename=str(relative))
                aliases, qualified_aliases = _node_import_aliases(tree)
                nodes = [
                    item.name
                    for item in tree.body
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and not item.name.startswith("_")
                    and any(
                        _is_node_decorator(decorator, aliases, qualified_aliases)
                        for decorator in item.decorator_list
                    )
                ]
                if nodes:
                    callable_items = [
                        _static_callable(source, item)
                        for item in tree.body
                        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and item.name in nodes
                    ]
                    policy_error = _validate_component_module(tree)
                    broken = [item for item in callable_items if item.get("diagnostic")]
                    item_diagnostics: list[dict[str, str]] = []
                    if policy_error:
                        item_diagnostics = [
                            {
                                "code": "component_top_level_execution",
                                "severity": "error",
                                "message": f"{relative.as_posix()}: {policy_error}",
                            }
                        ]
                    elif broken:
                        item_diagnostics = [
                            {
                                "code": "component_node_contract_invalid",
                                "severity": "error",
                                "message": f"{relative.as_posix()}: "
                                + ", ".join(
                                    f"{item['name']}: {item['diagnostic']}" for item in broken
                                ),
                            }
                        ]
                    digest = _component_digest(target, relative)
                    items.append(
                        {
                            "path": relative.as_posix(),
                            "id": relative.as_posix(),
                            "category": list(relative.parts[:-1]),
                            "kind": "file",
                            "state": "valid" if not item_diagnostics else "invalid",
                            "nodes": nodes,
                            "callables": callable_items,
                            "diagnostics": item_diagnostics,
                            "sha256": digest,
                            "source_sha256": digest,
                        }
                    )
            except (OSError, UnicodeDecodeError, SyntaxError) as exc:
                diagnostics.append(
                    {
                        "code": "component_definition_invalid",
                        "severity": "warning",
                        "message": f"{relative.as_posix()}: {exc}",
                    }
                )
        return {"items": items, "diagnostics": diagnostics}

    def delete(self, path: str) -> dict[str, Any]:
        """Move a component to project trash so the operation can be reversed."""
        target = self._target(path)
        if not target.is_file():
            raise FileNotFoundError(f"component '{path}' does not exist")
        trash_id = uuid.uuid4().hex
        trash_root = self.project_path.parent / ".graphimo" / "component-trash" / trash_id
        destination = trash_root.joinpath(*path.split("/"))
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.replace(target, destination)
        return {"deleted": True, "path": path, "trash_path": str(destination)}

    def _target(self, path: str) -> Path:
        if not isinstance(path, str) or not _COMPONENT_ID.fullmatch(path):
            raise ComponentError("component path must be a relative .py path under components/")
        parts = path.split("/")
        if any(part in {".", ".."} or part.startswith(".") for part in parts):
            raise ComponentError("component path cannot contain hidden or traversal segments")
        if any(part == "__pycache__" for part in parts):
            raise ComponentError("component path cannot target a Python cache directory")

        root = self.root.resolve()
        target = root.joinpath(*parts)
        current = root
        for part in parts[:-1]:
            current = current / part
            if current.is_symlink():
                raise ComponentError("component path cannot traverse a symbolic link")
        if not target.resolve(strict=False).is_relative_to(root):
            raise ComponentError("component path escapes the project components/ directory")
        if target.exists() and not target.is_file():
            raise ComponentError("component path must name a regular Python file")
        if target.is_symlink():
            raise ComponentError("component target cannot be a symbolic link")
        return target

    def _validate_file(self, candidate: Path, relative_path: str) -> dict[str, Any]:
        diagnostics: list[dict[str, str]] = []
        try:
            source = candidate.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return _invalid("component source must be UTF-8")
        try:
            tree = ast.parse(source, filename=relative_path)
        except SyntaxError as exc:
            return _invalid(f"Python syntax error at line {exc.lineno}: {exc.msg}")

        ruff = shutil.which("ruff")
        if ruff:
            for command in ([ruff, "format", str(candidate)], [ruff, "check", str(candidate)]):
                result = _run_bounded(command, cwd=self.project_path.parent, timeout=8)
                if result["returncode"] != 0:
                    message = result["output"].strip() or f"{Path(command[1]).name} failed"
                    return _invalid(message, code="component_ruff_failed")
            # ruff format may have rewritten the file: re-read and reparse so the
            # returned contract always matches the source that will be stored.
            try:
                source = candidate.read_text(encoding="utf-8")
                tree = ast.parse(source, filename=relative_path)
            except UnicodeDecodeError:
                return _invalid("component source must be UTF-8 after formatting")
            except SyntaxError as exc:
                return _invalid(
                    f"Python syntax error after formatting at line {exc.lineno}: {exc.msg}"
                )
        else:
            diagnostics.append(
                {
                    "code": "ruff_unavailable",
                    "severity": "warning",
                    "message": "ruff was not found; formatting and lint checks were skipped",
                }
            )

        policy_error = _validate_component_module(tree)
        if policy_error:
            return _invalid(policy_error, code="component_top_level_execution")

        aliases, modules = _node_import_aliases(tree)
        nodes = [
            _static_node_contract(source, item)
            for item in tree.body
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
            and not item.name.startswith("_")
            and any(
                _is_node_decorator(decorator, aliases, modules) for decorator in item.decorator_list
            )
        ]
        if not nodes:
            return _invalid(
                "component must export at least one public function decorated with @graphimo.node",
                code="component_node_missing",
            )
        broken = [item for item in nodes if item.get("diagnostic")]
        if broken:
            return _invalid(
                "Graphimo node contract error: "
                + ", ".join(f"{item['name']}: {item['diagnostic']}" for item in broken),
                code="component_node_contract_invalid",
                nodes=nodes,
            )
        return {"valid": True, "nodes": nodes, "diagnostics": diagnostics}


def _component_digest(target: Path, relative: Path) -> str:
    """Hash a component file, or every file of a package, deterministically."""
    digest_builder = hashlib.sha256()
    if relative.name == "__init__.py":
        package_root = target.parent
        for source_file in sorted(package_root.rglob("*.py")):
            relative_source = source_file.relative_to(package_root).as_posix()
            digest_builder.update(relative_source.encode("utf-8"))
            digest_builder.update(source_file.read_bytes())
    else:
        digest_builder.update(target.read_bytes())
    return digest_builder.hexdigest()


def _run_bounded(command: list[str], *, cwd: Path, timeout: float) -> dict[str, Any]:
    """Run validation with a time bound and file-backed output capture."""
    with tempfile.TemporaryFile() as output:
        try:
            result = subprocess.run(
                command,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                check=False,
                env={"PATH": os.environ.get("PATH", ""), "PYTHONPATH": os.pathsep.join(sys.path)},
            )
        except subprocess.TimeoutExpired:
            return {"returncode": 124, "output": "component validation timed out"}
        output.seek(0)
        raw = output.read(MAX_VALIDATION_OUTPUT_BYTES + 1)
        text = raw[:MAX_VALIDATION_OUTPUT_BYTES].decode("utf-8", errors="replace")
        if len(raw) > MAX_VALIDATION_OUTPUT_BYTES:
            text += "\n[validation output truncated]"
        return {"returncode": result.returncode, "output": text}


def _invalid(
    message: str,
    *,
    code: str = "component_validation_failed",
    nodes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "valid": False,
        "nodes": nodes or [],
        "diagnostics": [{"code": code, "severity": "error", "message": message[:2000]}],
    }


class _YieldFinder(ast.NodeVisitor):
    """Detect yield/yield-from in a node body, ignoring nested scopes."""

    def __init__(self) -> None:
        self.found = False

    def visit_Yield(self, node: ast.Yield) -> None:
        self.found = True

    def visit_YieldFrom(self, node: ast.YieldFrom) -> None:
        self.found = True

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        return

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        return

    def visit_Lambda(self, node: ast.Lambda) -> None:
        return


def _contains_yield(function: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    finder = _YieldFinder()
    for statement in function.body:
        finder.visit(statement)
    return finder.found


def _component_function_source(
    source: str, callable_name: str, component_path: str
) -> tuple[ast.FunctionDef, str]:
    if (
        not isinstance(callable_name, str)
        or not callable_name.isidentifier()
        or keyword.iskeyword(callable_name)
    ):
        raise ComponentError("callable must be a Python identifier")
    try:
        tree = ast.parse(source, filename=component_path)
    except SyntaxError as exc:
        raise ComponentError(f"component source is not valid Python: {exc}") from exc
    aliases, modules = _node_import_aliases(tree)
    matches = [
        item
        for item in tree.body
        if isinstance(item, ast.FunctionDef)
        and item.name == callable_name
        and len(item.decorator_list) == 1
        and _is_node_decorator(item.decorator_list[0], aliases, modules)
    ]
    if len(matches) != 1:
        raise ComponentError(
            f"component '{component_path}' must contain exactly one top-level @node function named '{callable_name}'"
        )
    function = matches[0]
    start_line = min(
        [decorator.lineno for decorator in function.decorator_list] or [function.lineno]
    )
    end_line = function.end_lineno
    if end_line is None:
        raise ComponentError(f"component function '{callable_name}' has no complete source span")
    lines = source.splitlines(keepends=True)
    function_source = "".join(lines[start_line - 1 : end_line])
    return function, function_source


def _node_function_span(function: ast.FunctionDef) -> tuple[int, int]:
    start = min([decorator.lineno for decorator in function.decorator_list] or [function.lineno])
    end = function.end_lineno
    if end is None:
        raise ComponentError(f"component function '{function.name}' has no complete source span")
    return start, end


def _component_block_source(source: str, callable_name: str, component_path: str) -> str:
    """Return the whole module except sibling ``@node`` definitions."""
    _component_function_source(source, callable_name, component_path)
    functions = _component_node_functions(source, component_path)
    lines = source.splitlines(keepends=True)
    sibling_spans = [
        _node_function_span(function) for function in functions if function.name != callable_name
    ]
    for start, end in sorted(sibling_spans, reverse=True):
        del lines[start - 1 : end]
    return "".join(lines)


def _merge_block_source(
    edited_source: str,
    original_source: str,
    old_callable: str,
    component_path: str,
    *,
    allow_rename: bool,
) -> str:
    """Merge one edited block module with untouched sibling ``@node`` functions."""
    edited_function = _parse_module_replacement(
        edited_source, callable_name=None, component_path=component_path
    )
    siblings = [
        function
        for function in _component_node_functions(original_source, component_path)
        if function.name != old_callable
    ]
    if not allow_rename and edited_function.name != old_callable:
        raise ComponentError(
            "block source cannot rename the callable; use component.function.rename"
        )
    if any(function.name == edited_function.name for function in siblings):
        raise ComponentError(f"component already exports Graphimo node {edited_function.name!r}")
    if not siblings:
        return edited_source

    original_lines = original_source.splitlines(keepends=True)
    sibling_sources = []
    for function in siblings:
        start, end = _node_function_span(function)
        sibling_sources.append("".join(original_lines[start - 1 : end]).strip("\r\n"))

    merged = edited_source.rstrip("\r\n")
    for sibling_source in sibling_sources:
        merged += "\n\n\n" + sibling_source
    return merged + "\n"


def _component_node_functions(source: str, component_path: str) -> list[ast.FunctionDef]:
    try:
        tree = ast.parse(source, filename=component_path)
    except SyntaxError as exc:
        raise ComponentError(f"component source is not valid Python: {exc}") from exc
    aliases, modules = _node_import_aliases(tree)
    return [
        item
        for item in tree.body
        if isinstance(item, ast.FunctionDef)
        and len(item.decorator_list) == 1
        and _is_node_decorator(item.decorator_list[0], aliases, modules)
    ]


def _parse_module_replacement(
    source: str, *, callable_name: str | None, component_path: str
) -> ast.FunctionDef:
    if not isinstance(source, str) or len(source.encode("utf-8")) > MAX_COMPONENT_SOURCE_BYTES:
        raise ComponentError("component module source is invalid or too large")
    functions = _component_node_functions(source, component_path)
    if len(functions) != 1:
        raise ComponentError("module editor source must contain exactly one @node function")
    if callable_name is not None and functions[0].name != callable_name:
        raise ComponentError(
            "module editor cannot rename the callable; use component.function.rename"
        )
    return functions[0]


def _parse_replacement_function(
    source: str,
    *,
    callable_name: str | None,
    original_source: str,
    component_path: str,
) -> ast.FunctionDef:
    try:
        tree = ast.parse(source, filename=f"{component_path}:{callable_name}")
    except SyntaxError as exc:
        raise ComponentError(f"replacement function is not valid Python: {exc}") from exc
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise ComponentError("replacement source must contain exactly one @node function")
    function = tree.body[0]
    if callable_name is not None and function.name != callable_name:
        raise ComponentError(
            f"replacement function must be named '{callable_name}', got '{function.name}'"
        )
    original_tree = ast.parse(original_source, filename=component_path)
    aliases, modules = _node_import_aliases(original_tree)
    if len(function.decorator_list) != 1 or not _is_node_decorator(
        function.decorator_list[0], aliases, modules
    ):
        raise ComponentError("replacement source must use exactly one bare @node decorator")
    return function


def _node_import_aliases(tree: ast.Module) -> tuple[set[str], set[str]]:
    names: set[str] = set()
    modules: set[str] = set()
    for item in tree.body:
        if isinstance(item, ast.ImportFrom) and item.module == "graphimo":
            for alias in item.names:
                if alias.name == "node":
                    names.add(alias.asname or alias.name)
        elif isinstance(item, ast.Import):
            for alias in item.names:
                if alias.name == "graphimo":
                    modules.add(alias.asname or alias.name)
    return names, modules


def _static_node_contract(
    source: str, function: ast.FunctionDef | ast.AsyncFunctionDef
) -> dict[str, Any]:
    static = _static_callable(source, function)
    inputs = [
        {
            "name": item["name"],
            "required": item["required"],
            "annotation": item.get("annotation"),
            "has_default": item["has_default"],
            "positional_only": item["positional_only"],
        }
        for item in static["parameters"]
    ]
    outputs = [
        {
            "index": item["index"] - 1,
            "declared_type": item["declared_type"],
            "expressions": item["expressions"],
        }
        for item in static["outputs"]
    ]
    return {
        "name": static["name"],
        "inputs": inputs,
        "outputs": outputs,
        "diagnostic": static["diagnostic"],
    }


def _is_node_decorator(
    value: ast.expr, aliases: set[str] | None = None, module_aliases: set[str] | None = None
) -> bool:
    aliases = {"node"} if aliases is None else aliases
    module_aliases = {"graphimo"} if module_aliases is None else module_aliases
    if isinstance(value, ast.Name):
        return value.id in aliases
    return (
        isinstance(value, ast.Attribute)
        and value.attr == "node"
        and isinstance(value.value, ast.Name)
        and value.value.id in module_aliases
    )


def _safe_annotation_expression(value: ast.expr) -> bool:
    if isinstance(value, ast.Name):
        return True
    if isinstance(value, ast.Constant):
        return value.value is None or type(value.value) in (bool, int, float, str)
    if isinstance(value, ast.Attribute):
        return _safe_annotation_expression(value.value)
    if isinstance(value, ast.Subscript):
        return _safe_annotation_expression(value.value) and _safe_annotation_expression(value.slice)
    if isinstance(value, (ast.Tuple, ast.List)):
        return all(_safe_annotation_expression(item) for item in value.elts)
    if isinstance(value, ast.BinOp) and isinstance(value.op, ast.BitOr):
        return _safe_annotation_expression(value.left) and _safe_annotation_expression(value.right)
    return False


def _literal_default(value: ast.expr) -> tuple[bool, Any]:
    try:
        result = ast.literal_eval(value)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return False, None
    if isinstance(result, float) and not math.isfinite(result):
        return False, None
    return True, result


def _validate_component_module(tree: ast.Module) -> str | None:
    aliases, modules = _node_import_aliases(tree)
    for index, item in enumerate(tree.body):
        if isinstance(item, (ast.Import, ast.ImportFrom)):
            continue
        if (
            isinstance(item, ast.Expr)
            and index == 0
            and isinstance(item.value, ast.Constant)
            and isinstance(item.value.value, str)
        ):
            continue
        if isinstance(item, (ast.Assign, ast.AnnAssign)):
            value = item.value
            if value is None:
                continue
            try:
                ast.literal_eval(value)
            except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
                return "module-level assignments must use literal constants; executable expressions are not allowed"
            continue
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            is_node = any(
                _is_node_decorator(decorator, aliases, modules) for decorator in item.decorator_list
            )
            if any(
                isinstance(decorator, ast.Call)
                or not _is_node_decorator(decorator, aliases, modules)
                for decorator in item.decorator_list
            ):
                return f"function '{item.name}' uses an executable decorator; only bare @node is allowed"
            if is_node and isinstance(item, ast.AsyncFunctionDef):
                return f"async function '{item.name}' cannot be a Graphimo node; async @node is not supported"
            if is_node and _contains_yield(item):
                return f"generator function '{item.name}' cannot be a Graphimo node; yield is not supported"
            if item.args.vararg or item.args.kwarg:
                return (
                    f"function '{item.name}' cannot use *args or **kwargs as a Graphimo component"
                )
            for default in [
                *item.args.defaults,
                *[value for value in item.args.kw_defaults if value is not None],
            ]:
                safe, _ = _literal_default(default)
                if not safe:
                    return f"function '{item.name}' defaults must be literal values"
            annotations = [
                arg.annotation
                for arg in [*item.args.posonlyargs, *item.args.args, *item.args.kwonlyargs]
                if arg.annotation is not None
            ]
            if item.returns is not None:
                annotations.append(item.returns)
            if any(not _safe_annotation_expression(annotation) for annotation in annotations):
                return f"function '{item.name}' uses an executable annotation expression"
            if is_node and not item.name.startswith("_"):
                continue
            continue
        return (
            f"module-level {type(item).__name__} statements are not allowed in a Graphimo component"
        )
    return None


def _static_callable(
    source: str, function: ast.FunctionDef | ast.AsyncFunctionDef
) -> dict[str, Any]:
    positional = [*function.args.posonlyargs, *function.args.args]
    defaults = [None] * (len(positional) - len(function.args.defaults)) + list(
        function.args.defaults
    )
    parameters: list[dict[str, Any]] = []
    for arg, default in zip(positional, defaults, strict=True):
        has_default = default is not None
        parameter: dict[str, Any] = {
            "name": arg.arg,
            "required": not has_default,
            "positional": arg not in function.args.posonlyargs,
            "positional_only": arg in function.args.posonlyargs,
            "has_default": has_default,
        }
        if arg.annotation is not None:
            parameter["annotation"] = ast.unparse(arg.annotation)
        if has_default:
            safe, value = _literal_default(default)
            if safe and (value is None or type(value) in (bool, int, float, str)):
                parameter["default"] = value
        parameters.append(parameter)
    for arg, default in zip(function.args.kwonlyargs, function.args.kw_defaults, strict=True):
        has_default = default is not None
        parameter = {
            "name": arg.arg,
            "required": not has_default,
            "positional": False,
            "positional_only": False,
            "has_default": has_default,
        }
        if arg.annotation is not None:
            parameter["annotation"] = ast.unparse(arg.annotation)
        if has_default:
            safe, value = _literal_default(default)
            if safe and (value is None or type(value) in (bool, int, float, str)):
                parameter["default"] = value
        parameters.append(parameter)

    class ReturnCollector(ast.NodeVisitor):
        def __init__(self) -> None:
            self.values: list[ast.expr | None] = []

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            if node is function:
                for statement in node.body:
                    self.visit(statement)

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            return

        def visit_Return(self, node: ast.Return) -> None:
            self.values.append(node.value)

    returns = ReturnCollector()
    returns.visit(function)
    rows: list[tuple[ast.expr, ...]] = []
    for value in returns.values:
        if value is None or isinstance(value, ast.Constant) and value.value is None:
            rows.append(())
        elif isinstance(value, ast.Tuple):
            rows.append(tuple(value.elts))
        else:
            rows.append((value,))
    arities = {len(row) for row in rows}
    outputs: list[dict[str, Any]] = []
    diagnostic = None
    if len(arities) > 1:
        diagnostic = "node_output_arity_inconsistent"
    elif arities and next(iter(arities)):
        arity = next(iter(arities))
        annotation = function.returns
        tuple_types = None
        if isinstance(annotation, ast.Subscript):
            target = annotation.value
            if (isinstance(target, ast.Name) and target.id in {"tuple", "Tuple"}) or (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == "typing"
                and target.attr == "Tuple"
            ):
                tuple_types = (
                    annotation.slice.elts
                    if isinstance(annotation.slice, ast.Tuple)
                    else [annotation.slice]
                )
        if tuple_types is not None and len(tuple_types) != arity:
            diagnostic = "node_return_annotation_arity_mismatch"
        for index in range(arity):
            expressions = list(
                dict.fromkeys(
                    ast.get_source_segment(source, row[index]) or ast.unparse(row[index])
                    for row in rows
                )
            )
            declared = (
                ast.unparse(tuple_types[index])
                if tuple_types is not None and len(tuple_types) == arity
                else ast.unparse(annotation)
                if annotation is not None
                else None
            )
            outputs.append(
                {
                    "index": index + 1,
                    "name": f"output_{index + 1}",
                    "declared_type": declared,
                    "annotation": declared,
                    "expressions": expressions,
                    **({"expression": expressions[0]} if len(expressions) == 1 else {}),
                }
            )
    doc = ast.get_docstring(function) or ""
    positional_defaults = {
        arg.arg: default
        for arg, default in zip(positional, defaults, strict=True)
        if default is not None
    }
    signature_parts = []
    for index, arg in enumerate(positional):
        part = arg.arg
        if arg.annotation is not None:
            part += ": " + ast.unparse(arg.annotation)
        if arg.arg in positional_defaults:
            part += " = " + ast.unparse(positional_defaults[arg.arg])
        signature_parts.append(part)
        if arg in function.args.posonlyargs and (index + 1 == len(function.args.posonlyargs)):
            signature_parts.append("/")
    if function.args.kwonlyargs:
        signature_parts.append("*")
        for arg, default in zip(function.args.kwonlyargs, function.args.kw_defaults, strict=True):
            part = arg.arg
            if arg.annotation is not None:
                part += ": " + ast.unparse(arg.annotation)
            if default is not None:
                part += " = " + ast.unparse(default)
            signature_parts.append(part)
    signature = f"{function.name}({', '.join(signature_parts)})"
    if function.returns is not None:
        signature += " -> " + ast.unparse(function.returns)
    return {
        "name": function.name,
        "signature": signature,
        "description": doc.splitlines()[0] if doc else "",
        "parameters": parameters,
        "base_block": {
            "inputs": parameters,
            "outputs": outputs,
            "output_mode": "tuple"
            if outputs and len(outputs) > 1
            else "single"
            if outputs
            else "empty",
        },
        "outputs": outputs,
        "diagnostic": diagnostic,
    }
