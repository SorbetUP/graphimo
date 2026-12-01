"""Bounded, JSON-safe runtime previews for Graphimo node results."""

from __future__ import annotations

import base64
import itertools
import json
import re
from typing import Any

from .node import NodeSpec


def _safe_repr(value: object, max_chars: int) -> str:
    if isinstance(value, (str, bytes)):
        # Truncate before repr: repr of a huge string would materialize it whole.
        if len(value) > max_chars:
            value = value[: max(0, max_chars - 1)] + "…"
    try:
        rendered = repr(value)
    except Exception:  # noqa: BLE001 - user object repr must not break inspection
        rendered = f"<{type(value).__name__} repr unavailable>"
    if len(rendered) > max_chars:
        return rendered[: max(0, max_chars - 1)] + "…"
    return rendered


def _runtime_type(value: object) -> str:
    try:
        return type.__getattribute__(type(value), "__name__")
    except (AttributeError, TypeError):
        return "object"


def _safe_attr(value: object, name: str) -> object | None:
    try:
        return getattr(value, name)
    except Exception:  # noqa: BLE001 - optional framework objects may expose failing properties
        return None


def _shape_text(shape: object) -> str | None:
    if isinstance(shape, (tuple, list)) and all(type(item) is int for item in shape):
        return str(tuple(shape))
    try:
        dims = tuple(int(item) for item in shape)  # supports tensor.Size without importing torch
    except (TypeError, ValueError):
        return None
    return str(dims)


def preview_value(value: Any, *, max_chars: int = 80, max_items: int = 6) -> dict[str, str]:
    """Return a bounded preview without invoking arbitrary serialization hooks."""
    if max_chars < 1 or max_items < 0:
        raise ValueError("max_chars must be positive and max_items must be non-negative")

    runtime_type = _runtime_type(value)
    cls = type(value)
    module = getattr(cls, "__module__", "")

    if isinstance(value, str):
        preview = _safe_repr(value, max_chars)
    elif isinstance(value, (list, tuple)):
        sample = ", ".join(
            _safe_repr(item, max(8, max_chars // max(1, max_items))) for item in value[:max_items]
        )
        if len(value) > max_items:
            sample = f"{sample}, …" if sample else "…"
        opening, closing = ("[", "]") if isinstance(value, list) else ("(", ")")
        preview = _safe_repr(f"{opening}{sample}{closing} (len={len(value)})", max_chars)
    elif isinstance(value, dict):
        # islice: never materialize the full item list of a large mapping.
        items = list(itertools.islice(value.items(), max_items))
        sample = ", ".join(
            f"{_safe_repr(key, 16)}: {_safe_repr(item, max(8, max_chars // max(1, max_items)))}"
            for key, item in items
        )
        if len(value) > max_items:
            sample = f"{sample}, …" if sample else "…"
        preview = _safe_repr(f"{{{sample}}} (len={len(value)})", max_chars)
    elif module == "torch" and runtime_type == "Tensor":
        shape = _shape_text(_safe_attr(value, "shape"))
        dtype = _safe_attr(value, "dtype")
        device = _safe_attr(value, "device")
        fields = [f"shape={shape}" if shape is not None else None]
        fields += [f"dtype={dtype}" if dtype is not None else None]
        fields += [f"device={device}" if device is not None else None]
        preview = _safe_repr(", ".join(field for field in fields if field) or "Tensor", max_chars)
    elif module == "numpy" and runtime_type == "ndarray":
        shape = _shape_text(_safe_attr(value, "shape"))
        dtype = _safe_attr(value, "dtype")
        fields = [f"shape={shape}" if shape is not None else None]
        fields += [f"dtype={dtype}" if dtype is not None else None]
        preview = _safe_repr(", ".join(field for field in fields if field) or "ndarray", max_chars)
    elif module.startswith("pandas") and runtime_type == "DataFrame":
        shape = _safe_attr(value, "shape")
        if isinstance(shape, (tuple, list)) and len(shape) == 2:
            preview = f"rows={shape[0]}, columns={shape[1]}"
        else:
            preview = "DataFrame"
        preview = _safe_repr(preview, max_chars)
    elif value is None or type(value) in (bool, int, float, complex, bytes):
        preview = _safe_repr(value, max_chars)
    else:
        preview = _safe_repr(f"<{runtime_type}> {_safe_repr(value, max_chars)}", max_chars)
    return {"runtime_type": runtime_type, "preview": preview}


MAX_IMAGE_BYTES = 393216  # raw image bytes before base64 (~512 KiB data URL)
MAX_IMAGE_DATA_URL = 1048576
MAX_JSON_CHARS = 8000
MAX_TABLE_ROWS = 12
MAX_TABLE_COLS = 12
MAX_PREVIEW_CHARS = 500

_IMAGE_MIMES = ("image/png", "image/jpeg", "image/gif", "image/webp", "image/svg+xml")
_JSON_BUNDLE_KEYS = (
    "application/json",
    "application/vnd.plotly.v1+json",
    "application/vnd.vega.v5+json",
    "application/vnd.vegalite.v5+json",
    "application/vnd.vega.v4+json",
    "application/vnd.vegalite.v4+json",
)


def _data_url_from_payload(mime: str, payload: Any) -> str | None:
    """Normalize a mime payload (bytes, base64 str or data URL) into a data URL."""
    if not isinstance(mime, str) or not mime.startswith("image/"):
        return None
    if isinstance(payload, bytes):
        if len(payload) == 0 or len(payload) > MAX_IMAGE_BYTES:
            return None
        url = "data:" + mime + ";base64," + base64.b64encode(payload).decode("ascii")
        return url if len(url) <= MAX_IMAGE_DATA_URL else None
    if not isinstance(payload, str) or not payload:
        return None
    if payload.startswith("data:image/"):
        return payload if len(payload) <= MAX_IMAGE_DATA_URL else None
    if (
        mime in ("image/png", "image/jpeg", "image/gif", "image/webp")
        and len(payload) <= MAX_IMAGE_BYTES + 4096
    ):
        try:
            base64.b64decode(payload, validate=True)
        except Exception:  # noqa: BLE001 - malformed base64 must not break inspection
            return None
        url = "data:" + mime + ";base64," + payload
        return url if len(url) <= MAX_IMAGE_DATA_URL else None
    if mime == "image/svg+xml":
        text = payload if payload.lstrip().startswith("<") else None
        if text is None:
            try:
                text = base64.b64decode(payload, validate=True).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                return None
        if "<svg" not in text[:2048]:
            return None
        url = "data:image/svg+xml;base64," + base64.b64encode(text.encode("utf-8")).decode("ascii")
        return url if len(url) <= MAX_IMAGE_DATA_URL else None
    return None


def _mimebundle(raw: Any) -> dict[str, Any] | None:
    """marimo mimebundle data is either a dict or a JSON string of a dict."""
    data = raw
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except Exception:  # noqa: BLE001
            return None
    if isinstance(data, dict):
        return data
    return None


def _namespace_get(namespace: Any, name: str) -> Any:
    if namespace is None or not isinstance(name, str):
        return None
    try:
        return namespace.get(name)
    except Exception:  # noqa: BLE001 - ctx.globals may be any Mapping
        return None


def _cell_text(value: Any, max_chars: int = 48) -> str:
    try:
        text = str(value)
    except Exception:  # noqa: BLE001
        text = f"<{type(value).__name__}>"
    if len(text) > max_chars:
        return text[: max(0, max_chars - 1)] + "…"
    return text


def _is_tabular(value: Any) -> bool:
    module = getattr(type(value), "__module__", "") or ""
    return module.startswith("pandas") and type(value).__name__ in ("DataFrame", "Series")


def _pick_tabular(defs: Any, namespace: Any, code: Any = None) -> Any:
    """Choose which def holds the DataFrame/Series the cell displayed.

    marimo 0.25 renders DataFrames as a `marimo-ui-element` HTML table, so the
    HTML alone does not identify the value: prefer the bare name on the last
    code line, then a single candidate, then a deterministic fallback.
    """
    candidates: dict[str, Any] = {}
    for name in defs or []:
        value = _namespace_get(namespace, name)
        if value is not None and _is_tabular(value):
            candidates[str(name)] = value
    if not candidates:
        return None
    if isinstance(code, str):
        lines = [
            line.strip()
            for line in code.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        if lines:
            match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)", lines[-1])
            if match is not None and match.group(1) in candidates:
                return candidates[match.group(1)]
    if len(candidates) == 1:
        return next(iter(candidates.values()))
    return candidates[sorted(candidates)[0]]


def _table_preview(value: Any) -> dict[str, Any]:
    if type(value).__name__ == "Series":
        value = value.to_frame()
    all_columns = list(value.columns)
    columns = [_cell_text(column, 32) for column in all_columns[:MAX_TABLE_COLS]]
    frame = value.head(MAX_TABLE_ROWS)
    rows = [
        [_cell_text(cell) for cell in list(record)[:MAX_TABLE_COLS]]
        for record in frame.itertuples(index=False, name=None)
    ]
    try:
        shape = [int(value.shape[0]), int(value.shape[1])]
    except Exception:  # noqa: BLE001
        shape = [len(value), len(all_columns)]
    return {
        "columns": columns,
        "rows": rows,
        "shape": shape,
        "truncated_rows": bool(len(value) > MAX_TABLE_ROWS),
        "truncated_cols": bool(len(all_columns) > MAX_TABLE_COLS),
    }


def _render_figure_png(defs: Any, namespace: Any) -> str | None:
    figure = None
    for name in defs or []:
        value = _namespace_get(namespace, name)
        if value is None:
            continue
        module = getattr(type(value), "__module__", "") or ""
        if module.startswith("matplotlib") and type(value).__name__ == "Figure":
            figure = value
            break
    if figure is None:
        return None
    try:
        import io

        buffer = io.BytesIO()
        figure.savefig(buffer, format="png", dpi=110, bbox_inches="tight")
        return _data_url_from_payload("image/png", buffer.getvalue())
    except Exception:  # noqa: BLE001 - rendering must never break inspection
        return None


def _render_plotly_png(defs: Any, namespace: Any) -> str | None:
    figure = None
    for name in defs or []:
        value = _namespace_get(namespace, name)
        if (
            value is not None
            and getattr(type(value), "__module__", "").startswith("plotly")
            and hasattr(value, "to_image")
        ):
            figure = value
            break
    if figure is None:
        return None
    try:
        import plotly.io as pio

        raw = pio.to_image(figure, format="png", width=900, height=520)
        return _data_url_from_payload("image/png", raw)
    except Exception:  # noqa: BLE001 - kaleido may be missing; keep the JSON preview
        return None


def rich_cell_output(
    rendered: Any,
    defs: Any = None,
    namespace: Any = None,
    code: Any = None,
    *,
    max_preview_chars: int = MAX_PREVIEW_CHARS,
) -> dict[str, Any]:
    """Normalize a marimo cell output into a bounded, JSON-safe dict for the plugin.

    Keeps the legacy fields (mimetype/preview/truncated/bytes/image_data_url) and adds
    optional rich fields: image_data_url/image_mime, table, json_text. Never raises.
    """
    mime = str(
        getattr(rendered, "mimetype", None) or getattr(rendered, "mime_type", None) or "text/plain"
    )
    raw = getattr(rendered, "data", rendered)
    if isinstance(raw, str):
        preview = raw
        size = len(raw.encode("utf-8", errors="replace"))
    elif isinstance(raw, bytes):
        preview = f"Binary output ({len(raw)} bytes)"
        size = len(raw)
    elif isinstance(raw, (list, tuple)):
        preview = repr(raw[:6]) + (f" … ({len(raw)} items)" if len(raw) > 6 else "")
        size = len(preview.encode("utf-8"))
    elif raw is None or type(raw) in (bool, int, float):
        preview = repr(raw)
        size = len(preview.encode("utf-8"))
    else:
        preview = f"<{type(raw).__name__} output>"
        size = 0
    bundle = _mimebundle(raw) if mime.endswith("mimebundle") else None
    if mime.startswith("image/"):
        preview = f"Image output ({mime}, {size} bytes)"
    elif bundle is not None:
        keys = sorted(
            str(key)
            for key in bundle
            if not str(key).endswith("+metadata")
            and not str(key).startswith("__")
            and key != "text/plain"
        )
        preview = "Rich output (" + ", ".join(keys)[:120] + ")" if keys else "Rich output"
    output: dict[str, Any] = {
        "mimetype": mime,
        "preview": preview[:max_preview_chars],
        "truncated": len(preview) > max_preview_chars,
        "bytes": size,
    }

    candidates: list[tuple[str, Any]] = []
    if bundle is not None:
        for key in _IMAGE_MIMES:
            if key in bundle:
                candidates.append((key, bundle[key]))
    if mime.startswith("image/"):
        candidates.append((mime, raw))
    for key, payload in candidates:
        url = _data_url_from_payload(key, payload)
        if url is not None:
            output["image_data_url"] = url
            output["image_mime"] = key
            break

    html = None
    if bundle is not None and isinstance(bundle.get("text/html"), str):
        html = bundle["text/html"]
    elif mime == "text/html" and isinstance(raw, str):
        html = raw
    if html is not None and ("<table" in html or "marimo-ui-element" in html):
        frame = _pick_tabular(defs, namespace, code)
        if frame is not None:
            try:
                output["table"] = _table_preview(frame)
            except Exception:  # noqa: BLE001
                pass

    if bundle is not None:
        for key in _JSON_BUNDLE_KEYS:
            if key in bundle:
                try:
                    output["json_text"] = json.dumps(
                        bundle[key], ensure_ascii=False, indent=1, default=str
                    )[:MAX_JSON_CHARS]
                    output["json_mime"] = key
                except Exception:  # noqa: BLE001
                    pass
                break

    if "image_data_url" not in output and bundle is not None:
        keys = {str(key) for key in bundle}
        if any(key.startswith("application/vnd.matplotlib") for key in keys):
            url = _render_figure_png(defs, namespace)
            if url is not None:
                output["image_data_url"] = url
                output["image_mime"] = "image/png"
                output["image_source"] = "figure"
        elif any("plotly" in key for key in keys):
            url = _render_plotly_png(defs, namespace)
            if url is not None:
                output["image_data_url"] = url
                output["image_mime"] = "image/png"
                output["image_source"] = "plotly"

    if (
        "json_text" not in output
        and defs
        and namespace is not None
        and output["preview"][:1] in ("{", "[")
    ):
        for name in defs:
            value = _namespace_get(namespace, name)
            if isinstance(value, (dict, list)):
                try:
                    output["json_text"] = json.dumps(
                        value, ensure_ascii=False, indent=1, default=str
                    )[:MAX_JSON_CHARS]
                    output["json_var"] = name
                except Exception:  # noqa: BLE001
                    pass
                break

    return output


def describe_result(value: Any, spec: NodeSpec) -> list[dict[str, Any]]:
    """Preview the runtime value against the statically described node outputs."""
    if spec.diagnostic is not None:
        raise ValueError(spec.diagnostic)
    outputs = spec.outputs
    if not outputs:
        return []
    if len(outputs) == 1:
        values = (value,)
    else:
        if not isinstance(value, tuple) or len(value) != len(outputs):
            actual = len(value) if isinstance(value, tuple) else 1
            raise ValueError(
                f"node_output_arity_mismatch: expected {len(outputs)} outputs, got {actual}"
            )
        values = value
    result: list[dict[str, Any]] = []
    for port, item in zip(outputs, values, strict=True):
        preview = preview_value(item)
        result.append(
            {
                "index": port.index,
                "declared_type": port.declared_type,
                **preview,
                "expressions": list(port.expressions),
                "active_expression": None,
            }
        )
    return result
