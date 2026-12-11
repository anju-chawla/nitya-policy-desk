import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session

router = APIRouter(tags=["health"])
logger = logging.getLogger(__name__)


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    db: Literal["ok", "error"]
    pgvector: str | None
    storage_backend: str
    storage_configured: list[str]  # backends the server can reach (gdrive needs GDRIVE_*)
    embeddings_configured: bool  # GEMINI_API_KEY is set, so uploads can become searchable
    llm_providers: list[str]  # LLM providers with an API key, in the order they're tried
    # Since the last restart: uptime_seconds, requests, questions, uploads, rate_limited,
    # guests_cleaned_up (in memory, reset on every deploy).
    usage: dict[str, int]


@router.get("/health", response_model=HealthResponse)
async def health(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> HealthResponse:
    """Liveness + readiness: the database answers and the pgvector extension is installed.

    Returns 503 when either check fails, so Railway's healthcheck holds back a bad deploy.
    """
    db_state: Literal["ok", "error"] = "ok"
    pgvector: str | None = None
    try:
        await session.execute(text("SELECT 1"))
        pgvector = (
            await session.execute(
                text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
            )
        ).scalar_one_or_none()
    except Exception:
        logger.exception("Health check: database unreachable")
        db_state = "error"

    healthy = db_state == "ok" and pgvector is not None
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(
        status="ok" if healthy else "degraded",
        db=db_state,
        pgvector=pgvector,
        storage_backend=request.app.state.settings.storage_backend,
        storage_configured=sorted(request.app.state.storage.backends),
        embeddings_configured=request.app.state.embeddings is not None,
        llm_providers=(
            [p.name for p in request.app.state.llm.providers] if request.app.state.llm else []
        ),
        usage=request.app.state.usage.snapshot(),
    )
