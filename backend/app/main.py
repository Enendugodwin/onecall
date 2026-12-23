"""ONECALL FastAPI application factory."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections import deque
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import __version__
from .api import (
    auth,
    caller,
    demo as demo_api,
    government,
    health,
    ops,
    provider,
    relay,
    sms,
    voice,
)
from .config import Settings, get_settings
from .context import build_context
from .services.dispatch import DispatchError
from .sweeper import sweeper_loop

logger = logging.getLogger("onecall")


class SlidingWindowLimiter:
    """Tiny in-memory per-key rate limiter (single process)."""

    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: tuple[str, str], limit: int, window_seconds: float = 60.0) -> bool:
        now = time.monotonic()
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            cutoff = now - window_seconds
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(now)
            # Opportunistic cleanup to bound memory.
            if len(self._hits) > 5000:
                stale = [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]
                for k in stale:
                    self._hits.pop(k, None)
            return True


def _configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def create_app(
    settings: Settings | None = None,
    *,
    llm_client=None,
    sender=None,
    hub=None,
    telephony_client=None,
) -> FastAPI:
    settings = settings or get_settings()
    _configure_logging(settings.log_level)
    ctx = build_context(
        settings,
        llm_client=llm_client,
        sender=sender,
        hub=hub,
        telephony_client=telephony_client,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        sweeper_task: asyncio.Task | None = None
        if settings.sweeper_enabled:
            sweeper_task = asyncio.create_task(sweeper_loop(ctx))
        try:
            yield
        finally:
            if sweeper_task is not None:
                sweeper_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await sweeper_task
            ctx.engine.dispose()

    app = FastAPI(
        title="ONECALL",
        description="One Number. One Call. Help Comes to You. — voice AI service dispatcher",
        version=settings.app_version or __version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.ctx = ctx
    app.state.limiter = SlidingWindowLimiter()

    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
        )

    @app.middleware("http")
    async def security_and_rate_limit(request: Request, call_next):
        path = request.url.path
        # CORS preflight and health probes are never counted against the limit.
        counted = (
            settings.rate_limit_enabled
            and request.method != "OPTIONS"
            and path.startswith(("/api/", "/twiml"))
            and path not in ("/api/health", "/healthz")
        )
        if counted:
            bucket = "login" if path == "/api/auth/login" else "general"
            limit = (
                settings.login_rate_limit_per_minute
                if bucket == "login"
                else settings.rate_limit_per_minute
            )
            if not app.state.limiter.allow((_client_ip(request), bucket), limit):
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Too many requests. Please slow down."},
                    headers={"Retry-After": "60"},
                )
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    @app.exception_handler(DispatchError)
    async def dispatch_error_handler(request: Request, exc: DispatchError):
        return JSONResponse(status_code=exc.http_status, content={"detail": exc.message, "code": exc.code})

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(provider.router)
    app.include_router(ops.router)
    app.include_router(caller.router)
    app.include_router(government.router)
    app.include_router(sms.router)
    app.include_router(voice.router)
    app.include_router(relay.router)
    if settings.demo_mode:
        app.include_router(demo_api.router)

    @app.get("/")
    async def root() -> dict:
        return {
            "name": "ONECALL API",
            "tagline": "One Number. One Call. Help Comes to You.",
            "version": __version__,
            "docs": "/api/docs",
            "health": "/api/health",
        }

    return app


# Run with:  uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000
