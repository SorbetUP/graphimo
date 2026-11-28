"""``stdlib.http`` — perform an HTTP request inside the notebook kernel."""

from __future__ import annotations

import json
from typing import Any

from .base import ParameterDialect, _truncate

_SERVICE_PROBE_TIMEOUT = 15
_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD")


class HttpDialect(ParameterDialect):
    dialect_id = "stdlib.http"
    title = "HTTP request"
    result_name = "http_result"
    output_type = "dict"
    fields = (
        {
            "id": "method",
            "type": "enum",
            "label": "Method",
            "options": list(_METHODS),
            "default": "GET",
        },
        {"id": "url", "type": "string", "label": "URL", "default": "https://example.com"},
        {
            "id": "headers",
            "type": "string",
            "label": "Headers (JSON object, optional)",
            "default": "{}",
        },
        {"id": "body", "type": "string", "label": "Body (optional)", "default": ""},
        {"id": "timeout", "type": "integer", "label": "Timeout (seconds)", "default": 30},
    )
    extra_actions = ({"id": "fetch", "label": "Fetch now", "invoke": "http.fetch"},)

    def _request_parts(self, params: dict[str, Any]) -> tuple[str, str, dict[str, str], str, int]:
        method = str(params.get("method") or "GET").upper()
        if method not in _METHODS:
            raise ValueError(f"method must be one of {', '.join(_METHODS)}")
        url = str(params.get("url") or "").strip()
        if not url:
            raise ValueError("url must be non-empty")
        raw_headers = str(params.get("headers") or "").strip() or "{}"
        try:
            headers = json.loads(raw_headers)
        except json.JSONDecodeError as exc:
            raise ValueError(f"headers must be a JSON object: {exc}") from exc
        if not isinstance(headers, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in headers.items()
        ):
            raise ValueError("headers must be a JSON object of string keys and values")
        body = str(params.get("body") or "")
        timeout = self._coerce("timeout", params.get("timeout", 30))
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        return method, url, headers, body, timeout

    def cell_source(self, state: dict[str, Any]) -> str:
        params = state.get("params") or {}
        method, url, headers, body, timeout = self._request_parts(params)
        data = f"{json.dumps(body)}.encode('utf-8')" if body else "None"
        return (
            "import urllib.request as _graphimo_request\n"
            "import urllib.error as _graphimo_error\n"
            f"_graphimo_req = _graphimo_request.Request({json.dumps(url)}, data={data}, "
            f"headers={json.dumps(headers)}, method={json.dumps(method)})\n"
            "try:\n"
            f"    with _graphimo_request.urlopen(_graphimo_req, timeout={timeout}) as _graphimo_resp:\n"
            "        _graphimo_body = _graphimo_resp.read().decode('utf-8', 'replace')\n"
            "        http_result = {'status': _graphimo_resp.status, 'body': _graphimo_body, "
            "'headers': dict(_graphimo_resp.headers)}\n"
            "except _graphimo_error.HTTPError as _graphimo_exc:\n"
            "    http_result = {'status': _graphimo_exc.code, "
            "'body': _graphimo_exc.read().decode('utf-8', 'replace'), 'headers': dict(_graphimo_exc.headers)}\n"
        )

    def invoke_action(
        self, state: dict[str, Any], action: str, args: dict[str, Any], context: Any
    ) -> Any:
        if action != "http.fetch":
            return super().invoke_action(state, action, args, context)
        import urllib.error
        import urllib.request

        params = {**self.defaults(), **(state.get("params") or {})}
        for field in self.fields:
            if field["id"] in args:
                params[field["id"]] = args[field["id"]]
        method, url, headers, body, timeout = self._request_parts(params)
        timeout = min(timeout, _SERVICE_PROBE_TIMEOUT)
        data = body.encode("utf-8") if body else None
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return {
                    "status": response.status,
                    "body": _truncate(response.read().decode("utf-8", "replace"), 2000),
                    "headers": dict(response.headers),
                }
        except urllib.error.HTTPError as exc:
            return {
                "status": exc.code,
                "body": _truncate(exc.read().decode("utf-8", "replace"), 2000),
                "headers": dict(exc.headers),
            }
