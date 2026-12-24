"""Application factory. Run with: uvicorn --factory today.app:from_env"""

import asyncio
import hashlib
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from today import auth, calendar_view, capture, i18n, nav, notes, notify, push_routes
from today.config import Settings, load_settings
from today.db import PerThreadConnection, migrate
from today.items import routes as item_routes
from today.jobs import routes as job_routes
from today.jobs.loop import run_jobs_loop, select_sources
from today.llm.analyst import make_analyst
from today.mcp_server import mount_mcp
from today.projects import routes as project_routes
from today.studies import routes as study_routes

PACKAGE_DIR = Path(__file__).parent
STATIC_DIR = PACKAGE_DIR / "static"


@cache
def asset_url(name: str) -> str:
    """The address of a style or script, new whenever its content changes. Otherwise browsers keep the old
    file for as long as they see fit, and a deploy shows new HTML with old CSS."""
    return f"/static/{name}?v={hashlib.sha256((STATIC_DIR / name).read_bytes()).hexdigest()[:12]}"


def create_app(settings: Settings) -> FastAPI:
    mcp = None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # The reminder loop (ADR 0001) runs only when push is configured.
        loop = asyncio.create_task(notify.run_loop(app)) if app.state.push_sender else None
        # Job collection (feature 07) runs only with JOBS_ENABLED=true.
        jobs = asyncio.create_task(run_jobs_loop(app)) if app.state.job_sources is not None else None
        try:
            # A mounted sub-app's lifespan never runs, so the MCP session manager is started here.
            if mcp is None:
                yield
            else:
                async with mcp.session_manager.run():
                    yield
        finally:
            for task in (loop, jobs):
                if task:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task

    app = FastAPI(title="today", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    conn = PerThreadConnection(settings.db_path)
    migrate(conn)
    app.state.settings = settings
    app.state.conn = conn
    app.state.clock = lambda: datetime.now(UTC)
    templates = Jinja2Templates(
        directory=PACKAGE_DIR / "templates", context_processors=[i18n.i18n_context, nav.nav_context]
    )
    # Job URLs come from scraped feeds: only http(s) becomes a link, never javascript: or data:.
    templates.env.filters["http_url"] = lambda url: (
        url if str(url).lower().startswith(("https://", "http://")) else None
    )
    templates.env.globals["asset"] = asset_url
    templates.env.filters["local_time"] = lambda dt: dt.astimezone(settings.tz).strftime("%H:%M")
    app.state.templates = templates
    app.state.login_limiter = auth.LoginLimiter()
    app.state.push_sender = (
        notify.make_sender(settings.vapid_private_key, settings.vapid_subject)
        if settings.vapid_private_key
        else None
    )
    # Unknown names in JOBS_SOURCES fail here, at boot, not silently inside the loop.
    app.state.job_sources = select_sources(settings.jobs_sources) if settings.jobs_enabled else None
    # Job pre-analysis (feature 08, ADR 0007) runs after each slot only with ANALYST set.
    app.state.analyst = make_analyst(settings)
    app.state.extractor = (
        capture.GeminiExtractor(settings.gemini_api_key, settings.gemini_model)
        if settings.gemini_api_key
        else None
    )

    @app.exception_handler(auth.LoginRequired)
    def _login_required(_request: Request, exc: auth.LoginRequired):
        return auth.login_required_response(exc)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def manifest() -> FileResponse:
        return FileResponse(STATIC_DIR / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get("/sw.js", include_in_schema=False)
    def service_worker() -> FileResponse:
        # Served from the root so its scope covers the whole app; no-cache so updates reach phones quickly.
        return FileResponse(
            STATIC_DIR / "sw.js",
            media_type="text/javascript",
            headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
        )

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(auth.router)
    app.include_router(i18n.router)
    app.include_router(item_routes.router)
    app.include_router(capture.router)
    app.include_router(calendar_view.router)
    app.include_router(notes.router)
    app.include_router(job_routes.router)
    app.include_router(project_routes.router)
    app.include_router(study_routes.router)
    app.include_router(push_routes.router)
    if settings.api_token:
        mcp = mount_mcp(app, settings.api_token)
    return app


def from_env() -> FastAPI:
    return create_app(load_settings())
