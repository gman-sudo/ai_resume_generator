from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.database import db_manager
from app.core.rate_limit import limiter


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add baseline HTTP security headers to every API response."""

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    if db_manager.db is None:
        await db_manager.connect()
    try:
        yield
    finally:
        await db_manager.disconnect()


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description=(
            "Unified Python (FastAPI) backend for AI Resume Generator: "
            "JWT auth, MongoDB master profiles & tailored resumes, PII-safe LLM workflows "
            "(Gemini / OpenAI / Mock), hybrid ATS scoring, SSE streaming auto-improve, and "
            "WeasyPrint ATS PDF export."
        ),
        lifespan=lifespan,
    )

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(SlowAPIMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition", "X-Template-Id"],
    )

    app.include_router(api_router, prefix=settings.api_v1_prefix)

    @app.get("/health", tags=["System"])
    async def health_check() -> dict[str, str | bool]:
        db_ok = await db_manager.ping()
        return {
            "status": "ok" if db_ok else "degraded",
            "database": db_ok,
            "llmProvider": settings.llm_provider,
            "storageBackend": settings.storage_backend,
        }

    return app


app = create_app()
