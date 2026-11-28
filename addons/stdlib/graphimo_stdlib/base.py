"""Shared base for parameter-driven stdlib MetaBlock dialects.

A dialect state is ``{"name": str, "params": {field_id: value}}``. The base
class implements validation, the declarative UI projection, parameter intents,
sidecar persistence from ``invoke`` actions and materialization plumbing; each
subclass only declares its fields, extra actions and the generated cell source.
"""

from __future__ import annotations

import re
from typing import Any

from graphimo.metablocks import GraphimoHostAPI, state_revision

_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
_MAX_TEXT = 4000


class ParameterDialect:
    """Minimal MetaBlock dialect whose state is a name plus typed parameters."""

    dialect_id = ""
    title = "MetaBlock"
    fields: tuple[dict[str, Any], ...] = ()
    extra_actions: tuple[dict[str, str], ...] = ()
    result_name = "result"
    output_type = "dict"

    def __init__(
        self, host: GraphimoHostAPI, *, addon_version: str = "0.1.0", api_version: int = 1
    ):
        self.host = host
        self._addon_version = addon_version
        self._api_version = api_version

    # -- parameters ------------------------------------------------------

    def _field(self, field_id: str) -> dict[str, Any]:
        for field in self.fields:
            if field["id"] == field_id:
                return field
        raise ValueError(f"unknown parameter {field_id!r} for dialect {self.dialect_id!r}")

    def _coerce(self, field_id: str, value: Any) -> Any:
        field = self._field(field_id)
        kind = field["type"]
        if kind == "string":
            if value is None:
                return ""
            if not isinstance(value, (str, int, float, bool)):
                raise ValueError(f"parameter {field_id!r} expects text")
            return str(value)
        if kind == "integer":
            if isinstance(value, bool) or not isinstance(value, (int, float, str)):
                raise ValueError(f"parameter {field_id!r} expects an integer")
            number = float(value) if isinstance(value, str) else value
            if number != int(number):
                raise ValueError(f"parameter {field_id!r} expects an integer")
            return int(number)
        if kind == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float, str)):
                raise ValueError(f"parameter {field_id!r} expects a number")
            return float(value)
        if kind == "boolean":
            return value is True or value == "true" or value == 1
        if kind == "enum":
            text = str(value)
            options = field.get("options") or []
            if options and text not in options:
                raise ValueError(f"parameter {field_id!r} must be one of: {', '.join(options)}")
            return text
        raise ValueError(f"unsupported field type {kind!r}")

    def defaults(self) -> dict[str, Any]:
        return {field["id"]: field.get("default") for field in self.fields}

    def _validate_result_name(self) -> None:
        if not _NAME_RE.fullmatch(self.result_name):
            raise ValueError(f"result_name {self.result_name!r} is not a valid identifier")

    # -- dialect protocol ------------------------------------------------

    def create_state(self, request: dict[str, Any], context: GraphimoHostAPI) -> dict[str, Any]:
        name = request.get("name")
        if name is None or not str(name).strip():
            name = self.title
        params = self.defaults()
        supplied = request.get("params")
        if supplied is not None:
            if not isinstance(supplied, dict):
                raise ValueError("params must be an object")
            for key, value in supplied.items():
                params[str(key)] = self._coerce(str(key), value)
        return {"name": str(name).strip()[:120], "params": params}

    def catalog(self, state: Any, scope: str, context: GraphimoHostAPI) -> dict[str, Any]:
        return {
            "scope": scope,
            "dialect_id": self.dialect_id,
            "name": state.get("name", ""),
            "items": [action["id"] for action in self._actions()],
        }

    def _actions(self) -> list[dict[str, str]]:
        actions = [
            {"id": "save", "label": "Save", "invoke": "fields.save"},
            {"id": "preview", "label": "Preview code", "invoke": "code.preview"},
        ]
        actions.extend(dict(action) for action in self.extra_actions)
        return actions

    def project(self, state: Any, scope: str, context: GraphimoHostAPI) -> dict[str, Any]:
        params = state.get("params") if isinstance(state.get("params"), dict) else {}
        fields = []
        for field in self.fields:
            spec: dict[str, Any] = {
                "id": field["id"],
                "type": field["type"],
                "label": field.get("label", field["id"]),
                "default": params.get(field["id"], field.get("default")),
            }
            if "options" in field:
                spec["options"] = list(field["options"])
            fields.append(spec)
        panels = [
            {
                "id": "settings",
                "title": self.title,
                "fields": fields,
                "actions": self._actions(),
            }
        ]
        return {
            "scope": scope,
            "dialect_id": self.dialect_id,
            "name": state.get("name", ""),
            "params": params,
            "ui": {"panels": panels},
        }

    def apply(self, state: Any, intent: dict[str, Any], context: GraphimoHostAPI) -> dict[str, Any]:
        intent_type = intent.get("type")
        if intent_type == "set_parameter":
            params = dict(state.get("params") or {})
            params[str(intent.get("name"))] = self._coerce(
                str(intent.get("name")), intent.get("value")
            )
            return {**state, "params": params}
        if intent_type == "rename":
            name = str(intent.get("name", "")).strip()
            if not name:
                raise ValueError("name must be non-empty")
            return {**state, "name": name[:120]}
        raise ValueError(f"unsupported {self.dialect_id} intent {intent_type!r}")

    def cell_source(self, state: dict[str, Any]) -> str:
        raise NotImplementedError

    def build_materialization(
        self, state: Any, bindings: dict[str, Any], context: GraphimoHostAPI
    ) -> dict[str, Any]:
        self._validate_result_name()
        return {
            "source": self.cell_source(state),
            "result_name": self.result_name,
            "output_type": self.output_type,
            "bindings": bindings,
            "revision": state_revision(state),
        }

    def _persist(self, context: GraphimoHostAPI, state: dict[str, Any]) -> None:
        metablock_id = getattr(context, "current_metablock_id", None)
        if not isinstance(metablock_id, str) or not metablock_id:
            raise ValueError("no active MetaBlock in this context")
        context.write_sidecar(
            metablock_id,
            {
                "format": 1,
                "metablock_id": metablock_id,
                "dialect_id": self.dialect_id,
                "addon_version": self._addon_version,
                "api_version": self._api_version,
                "state": state,
            },
        )

    def invoke(
        self, state: Any, action: str, args: dict[str, Any], context: GraphimoHostAPI
    ) -> Any:
        if action == "fields.save":
            params = dict(state.get("params") or {})
            for field in self.fields:
                if field["id"] in args:
                    params[field["id"]] = self._coerce(field["id"], args[field["id"]])
            new_state = {**state, "params": params}
            self._persist(context, new_state)
            return {"saved": True, "params": params}
        if action == "code.preview":
            return {
                "source": self.cell_source(state),
                "result_name": self.result_name,
                "output_type": self.output_type,
            }
        return self.invoke_action(state, action, args if isinstance(args, dict) else {}, context)

    def invoke_action(
        self, state: dict[str, Any], action: str, args: dict[str, Any], context: GraphimoHostAPI
    ) -> Any:
        raise ValueError(f"unknown action {action!r} for dialect {self.dialect_id!r}")

    def drain_events(
        self, cursor: str | None, limit: int, context: GraphimoHostAPI
    ) -> dict[str, Any]:
        return {"cursor": str(cursor) if cursor is not None else "0", "events": []}


def _truncate(text: Any, limit: int = _MAX_TEXT) -> str:
    value = text if isinstance(text, str) else str(text)
    return value if len(value) <= limit else value[: limit - 3] + "..."
