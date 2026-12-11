from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.routes import app_open, chat, documents, guest, health, invites, users, workspaces
from app.core.auth import auth_backend, fastapi_users
from app.core.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.rate_limit import RateLimiter, RateLimitMiddleware
from app.core.request_context import RequestContextMiddleware, Usage
from app.db.session import create_engine
from app.schemas.users import UserCreate, UserRead
from app.services.embeddings import build_embeddings
from app.services.guest_cleanup import CleanupTrigger
from app.services.ingestion.pipeline import IngestionRunner
from app.services.llm import build_llm
from app.services.scheduler import build_scheduler
from app.services.storage.factory import build_storage


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    engine = create_engine(settings.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        runner: IngestionRunner = app.state.ingestion
        await runner.recover()  # documents a restart left half-processed
        scheduler = build_scheduler(app.state.cleanup, settings.guest_cleanup_interval_minutes)
        if scheduler is not None:
            scheduler.start()
        yield
        if scheduler is not None:
            scheduler.shutdown(wait=False)
        await runner.drain()
        if app.state.embeddings is not None:
            await app.state.embeddings.aclose()
        if app.state.llm is not None:
            await app.state.llm.aclose()
        await engine.dispose()

    app = FastAPI(
        title="Nitya Policy Docs API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=f"{settings.api_prefix}/docs",
        openapi_url=f"{settings.api_prefix}/openapi.json",
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    app.state.storage = build_storage(settings)
    app.state.embeddings = build_embeddings(settings)
    app.state.llm = build_llm(settings)
    app.state.ingestion = IngestionRunner(
        app.state.sessionmaker, app.state.storage, app.state.embeddings, settings
    )
    app.state.cleanup = CleanupTrigger(app.state, settings.guest_ttl_minutes)

    # Added before CORS, so CORS wraps it and 429 answers still carry CORS headers.
    app.state.rate_limiter = RateLimiter(settings.jwt_secret)
    if settings.rate_limit_enabled:
        app.add_middleware(
            RateLimitMiddleware, limiter=app.state.rate_limiter, api_prefix=settings.api_prefix
        )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,  # JWT bearer in a header, no cookies
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Guest-Session-Id"],
        expose_headers=["Retry-After", "X-Request-Id"],
    )
    # Outermost: every response (429s and CORS answers too) carries a request id and is counted.
    app.state.usage = Usage()
    app.add_middleware(RequestContextMiddleware, usage=app.state.usage)
    register_error_handlers(app)
    prefix = settings.api_prefix
    app.include_router(health.router, prefix=prefix)
    app.include_router(app_open.router, prefix=prefix)
    app.include_router(
        fastapi_users.get_auth_router(auth_backend), prefix=f"{prefix}/auth/jwt", tags=["auth"]
    )
    app.include_router(
        fastapi_users.get_register_router(UserRead, UserCreate),
        prefix=f"{prefix}/auth",
        tags=["auth"],
    )
    app.include_router(users.router, prefix=prefix)
    app.include_router(workspaces.router, prefix=prefix)
    app.include_router(documents.router, prefix=prefix)
    app.include_router(chat.router, prefix=prefix)
    app.include_router(guest.router, prefix=prefix)
    app.include_router(invites.router, prefix=prefix)
    return app


def app_factory() -> FastAPI:
    """Entry point for uvicorn: `uvicorn app.main:app_factory --factory`."""
    return create_app()
