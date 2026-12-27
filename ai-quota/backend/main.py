import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

from backend.cache import QuotaCache
from backend.config import ConfigError, Settings, load_settings
from backend.models import utc_string
from backend.providers import chatgpt, gemini, workbuddy
from backend.usage_cache import UsageCache


DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
NO_STORE = {"Cache-Control": "no-store"}


class SPAFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        raw_path = scope["path"].removeprefix(scope.get("root_path", ""))
        if raw_path == "/api" or raw_path.startswith("/api/") or path.startswith("api\\"):
            raise HTTPException(status_code=404)
        try:
            return await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404:
                raise
            return await super().get_response("index.html", scope)


def create_app(settings: Settings | None = None, *, dist: Path = DIST, fetchers: dict | None = None,
               usage_fetchers: dict | None = None, now: Callable | None = None,
               elapsed: Callable | None = None) -> FastAPI:
    settings = settings or load_settings()
    if fetchers is None:
        fetchers = {
            "chatgpt": chatgpt.fetch,
            "gemini": lambda: gemini.fetch(settings.providers.gemini),
            "workbuddy": lambda: workbuddy.fetch_balance(settings.providers.workbuddy),
            "workbuddy_usage": workbuddy.fetch_usage,
        }
    if usage_fetchers is None:
        usage_fetchers = {
            "chatgpt": chatgpt.fetch_usage,
            "workbuddy": lambda existing, fetched_at: workbuddy.fetch_daily_usage(
                existing, fetched_at, days=365,
            ),
        }
    clock = now if now is not None else lambda: datetime.now(UTC)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        cache = QuotaCache(settings, fetchers, now=clock, **({"elapsed": elapsed} if elapsed else {}))
        cache.load()
        usage_cache = UsageCache(settings, usage_fetchers, now=clock, **({"elapsed": elapsed} if elapsed else {}))
        usage_cache.load()
        app.state.quota_cache = cache
        app.state.usage_cache = usage_cache
        try:
            yield
        finally:
            await asyncio.gather(cache.close(), usage_cache.close())

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.router.redirect_slashes = False
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["GET"])

    @app.get("/api/quota")
    async def quota(request: Request):
        return JSONResponse(request.app.state.quota_cache.quota(), headers=NO_STORE)

    @app.get("/api/usage")
    async def usage(request: Request):
        return JSONResponse(request.app.state.usage_cache.usage(), headers=NO_STORE)

    @app.get("/api/health")
    async def health():
        return JSONResponse({"status": "ok", "generated_at": utc_string(clock())}, headers=NO_STORE)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException):
        detail = "Not Found" if error.status_code == 404 else "Method Not Allowed"
        return JSONResponse({"detail": detail}, status_code=error.status_code, headers=error.headers)

    if dist.is_dir():
        app.mount("/", SPAFiles(directory=dist, html=True), name="spa")
    return app


def main() -> None:
    try:
        settings = load_settings()
    except ConfigError as error:
        raise SystemExit(str(error)) from None
    uvicorn.run(create_app(settings), host=settings.listen_host, port=settings.listen_port,
                workers=1, access_log=False, proxy_headers=False, timeout_graceful_shutdown=60)


if __name__ == "__main__":
    main()
