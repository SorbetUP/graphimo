"""Local-first HTTP API and static web app, without public network exposure."""

from __future__ import annotations
import argparse
import secrets
import threading
import webbrowser
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from .project import Project
from .source import GraphError
from .scopes import ScopeManager
from .extensions import ExtensionManager
from . import presets
from .python_export import python_project_archive


def artifact_roles(history):
    """Recover semantic roles for legacy artifact manifests stored as generic files."""
    roles = {}
    for records in history.values():
        for record in records:
            if record.get("artifact"):
                roles.setdefault(record["artifact"], "checkpoint")
            if record.get("output_artifact"):
                roles.setdefault(record["output_artifact"], "run-output")
    return roles


def create_app(project: Project, token=None):
    token = token or secrets.token_urlsafe(32)

    @asynccontextmanager
    async def lifespan(app):
        yield
        project.close()

    app = FastAPI(
        title="Graphimo", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    web = Path(__file__).parent / "web"
    scopes = ScopeManager(project)
    extensions = ExtensionManager(project)

    @app.middleware("http")
    async def security(request: Request, call_next):
        host = request.headers.get("host", "").split(":")[0]
        if host not in ("127.0.0.1", "localhost", "testserver"):
            return JSONResponse({"detail": "Invalid host"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and origin != f"http://{request.headers.get('host')}":
            return JSONResponse({"detail": "Invalid origin"}, status_code=403)
        if (
            request.url.path.startswith("/api/")
            and request.url.path != "/api/bootstrap"
            and not secrets.compare_digest(request.headers.get("x-graphimo-token", ""), token)
        ):
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        if "Content-Security-Policy" not in response.headers:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-src 'self'; frame-ancestors 'none'"
            )
        return response

    @app.exception_handler(GraphError)
    @app.exception_handler(RuntimeError)
    @app.exception_handler(ValueError)
    @app.exception_handler(KeyError)
    @app.exception_handler(SyntaxError)
    async def bad(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.get("/")
    def index():
        return FileResponse(web / "index.html")

    @app.get("/api/bootstrap")
    def bootstrap():
        return {"token": token}

    @app.get("/widget-frame/{mode}")
    def widget_frame(mode: str):
        if mode not in ("local", "network"):
            raise HTTPException(404)
        script = (web / "widget-frame.js").read_text(encoding="utf-8")
        nonce = secrets.token_urlsafe(18)
        remote = " https:" if mode == "network" else ""
        policy = (
            f"default-src 'none'; script-src 'nonce-{nonce}' blob:{remote}; "
            f"style-src 'unsafe-inline'{remote}; img-src data: blob:{remote}; "
            f"font-src data:{remote}; media-src data: blob:{remote}; "
            f"connect-src {'https:' if mode == 'network' else chr(39) + 'none' + chr(39)}; "
            "object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'; sandbox allow-scripts"
        )
        html = f'<!doctype html><meta charset="utf-8"><style>html,body{{margin:0;padding:0;background:transparent;color:#89929d;font:13px system-ui}}#widget-root{{padding:6px;overflow-wrap:anywhere;box-sizing:border-box}}button,input,select{{font:inherit}}</style><div id="widget-root"></div><script nonce="{nonce}">{script}</script>'
        return HTMLResponse(
            html, headers={"Content-Security-Policy": policy, "Referrer-Policy": "no-referrer"}
        )

    @app.get("/vendor/plotly.js")
    def plotly_js():
        try:
            import importlib.util

            spec = importlib.util.find_spec("plotly")
            p = Path(spec.origin).parent / "package_data" / "plotly.min.js"
            if not p.is_file():
                raise FileNotFoundError()
            return FileResponse(p, media_type="application/javascript")
        except Exception:
            raise HTTPException(404, "Install the optional plotly package")

    @app.post("/api/group/create")
    def group_create(data: dict):
        with project.lock:
            return scopes.create(data["name"], data.get("parent"))

    @app.post("/api/group/from-selection")
    def group_from_selection(data: dict):
        with project.lock:
            return scopes.create_from_selection(data["name"], data.get("ids"), data.get("parent"))

    @app.post("/api/group/view")
    def group_view(data: dict):
        with project.lock:
            return scopes.view(data["scope"], data.get("owner"))

    @app.post("/api/group/edit/{op}")
    def group_edit(op: str, data: dict):
        with project.lock:
            return scopes.edit(data["scope"], op, data)

    @app.post("/api/group/layout")
    def group_layout(data: dict):
        with project.lock:
            scopes.layout(
                data["scope"],
                data["id"],
                float(data["x"]),
                float(data["y"]),
                data.get("width"),
                data.get("height"),
            )
            return {"ok": True}

    @app.get("/api/presets")
    def presets_catalog():
        return presets.catalog()

    @app.post("/api/presets/install")
    def preset_install(data: dict):
        return presets.install(project, data["id"])

    @app.get("/api/addons")
    def addons():
        return extensions.catalog()

    @app.post("/api/meta/create")
    def meta_create(data: dict):
        with project.lock:
            return extensions.create(
                data["dialect"], data["name"], data.get("options", {}), data.get("parent")
            )

    @app.post("/api/meta/view")
    def meta_view(data: dict):
        with project.lock:
            return extensions.view(data["id"], data.get("scope", "forward"))

    @app.post("/api/meta/edit/{op}")
    def meta_edit(op: str, data: dict):
        with project.lock:
            return extensions.edit(data["id"], op, data)

    @app.post("/api/meta/layout")
    def meta_layout(data: dict):
        with project.lock:
            extensions.layout(
                data["id"], data["scope"], data["element"], float(data["x"]), float(data["y"])
            )
            return {"ok": True}

    @app.post("/api/meta/inspect")
    def meta_inspect(data: dict):
        return extensions.inspect(data["id"], data["instance"], data.get("options", {}))

    @app.post("/api/widget")
    def widget(data: dict):
        project.widget_action(
            data["id"],
            data.get("state"),
            bool(data.get("click")),
            data.get("custom"),
            data.get("buffer_paths"),
            data.get("buffers"),
        )
        return {"ok": True}

    @app.get("/api/state")
    def state():
        return project.view()

    @app.post("/api/source/module")
    def imported_module_source(data: dict):
        with project.lock:
            return project.imported_module_source(data["id"], data.get("scope"))

    @app.get("/api/export/python")
    def export_python():
        with project.lock:
            archive = python_project_archive(project)
        return Response(
            archive,
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="graphimo-python-project.zip"'},
        )

    @app.post("/api/edit/{op}")
    def edit(op: str, data: dict):
        return project.edit(op, data)

    @app.post("/api/run")
    def run(data: dict):
        project.run(
            data.get("id"), bool(data.get("force", False)), bool(data.get("parallel", False))
        )
        return {"ok": True}

    @app.post("/api/restore")
    def restore(data: dict):
        project.restore(data["id"], data["version"])
        return {"ok": True}

    @app.post("/api/snapshot")
    def snapshot(data: dict):
        return project.snapshot_preview(data["id"], data["version"])

    @app.post("/api/artifacts")
    def artifacts(data: dict):
        with project.lock:
            page = project.store.list(
                kind=data.get("kind"),
                parent_id=data.get("parent_id"),
                pinned=data.get("pinned"),
                cursor=data.get("cursor"),
                limit=data.get("limit", 64),
            )
            roles = artifact_roles(project.history)
            for item in page["items"]:
                if item.get("kind") == "file":
                    item["kind"] = roles.get(item.get("artifact_id"), "file")
            return page

    @app.post("/api/layout")
    def layout(data: dict):
        project.set_layout(
            data["id"],
            float(data["x"]),
            float(data["y"]),
            width=data.get("width"),
            height=data.get("height"),
        )
        return {"ok": True}

    @app.post("/api/reload")
    def reload():
        project.reload()
        return {"ok": True}

    @app.post("/api/reset")
    def reset():
        project.reset()
        return {"ok": True}

    @app.post("/api/interrupt")
    def interrupt():
        project.interrupt()
        return {"ok": True}

    app.mount("/assets", StaticFiles(directory=web), name="assets")
    return app


def main():
    parser = argparse.ArgumentParser(description="Graphimo local web app")
    parser.add_argument("project", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--snapshot-mib", type=int, default=64)
    args = parser.parse_args()
    if not 0 <= args.snapshot_mib <= 4096:
        parser.error("snapshot-mib must be between 0 and 4096")
    p = Project(args.project, args.snapshot_mib * 1024 * 1024)
    url = f"http://127.0.0.1:{args.port}"
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    import uvicorn

    uvicorn.run(create_app(p), host="127.0.0.1", port=args.port)
