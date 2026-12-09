"""Request context. get_workspace_context is the ONLY way routes reach workspace data."""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import current_user_optional
from app.core.config import Settings
from app.core.errors import AppError
from app.db.session import get_session
from app.models import GuestSession, User, Workspace, WorkspaceMember
from app.services.embeddings import EmbeddingClient
from app.services.guest import get_live_guest
from app.services.ingestion.pipeline import IngestionRunner
from app.services.llm import LLMClient
from app.services.storage.factory import StorageRegistry
from app.services.workspaces import ROLE_RANK

NOT_FOUND = AppError("not_found", "Not found.", status=404)


@dataclass(frozen=True)
class WorkspaceContext:
    workspace_id: uuid.UUID
    kind: str
    is_guest: bool
    role: str
    user_id: uuid.UUID | None
    guest_session_id: uuid.UUID | None


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


def _parse_guest_id(raw: str | None) -> uuid.UUID | None:
    if raw is None:
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise AppError(
            "guest_session_expired", "Your guest session has ended. Start a new one.", status=401
        ) from None


async def optional_user(
    request: Request, user: Annotated[User | None, Depends(current_user_optional)]
) -> User | None:
    """The logged-in user, None for no token. A token that is present but invalid is a 401."""
    if user is None and request.headers.get("authorization"):
        raise AppError("unauthorized", "Your login has expired. Please log in again.", status=401)
    return user


OptionalUser = Annotated[User | None, Depends(optional_user)]


async def require_user(user: OptionalUser) -> User:
    if user is None:
        raise AppError("unauthorized", "Please log in.", status=401)
    return user


CurrentUser = Annotated[User, Depends(require_user)]


async def require_guest(
    session: SessionDep,
    settings: SettingsDep,
    x_guest_session_id: Annotated[str | None, Header()] = None,
) -> GuestSession:
    guest_id = _parse_guest_id(x_guest_session_id)
    if guest_id is None:
        raise AppError("unauthorized", "Missing guest session.", status=401)
    return await get_live_guest(session, guest_id, settings.guest_ttl_minutes)


CurrentGuest = Annotated[GuestSession, Depends(require_guest)]


async def get_workspace_context(
    workspace_id: uuid.UUID,
    session: SessionDep,
    settings: SettingsDep,
    user: OptionalUser,
    x_guest_session_id: Annotated[str | None, Header()] = None,
) -> WorkspaceContext:
    """Resolve who is asking and their role in {workspace_id}. Outsiders get 404."""
    if user is not None:  # a JWT wins over a guest header
        row = (
            await session.execute(
                select(Workspace.kind, WorkspaceMember.role)
                .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
                .where(Workspace.id == workspace_id, WorkspaceMember.user_id == user.id)
            )
        ).one_or_none()
        if row is None:
            raise NOT_FOUND
        kind, role = row
        return WorkspaceContext(workspace_id, kind, kind == "guest", role, user.id, None)

    guest_id = _parse_guest_id(x_guest_session_id)
    if guest_id is None:
        raise AppError("unauthorized", "Please log in or start a guest session.", status=401)
    guest = await get_live_guest(session, guest_id, settings.guest_ttl_minutes)
    if guest.workspace_id != workspace_id:
        raise NOT_FOUND
    return WorkspaceContext(workspace_id, "guest", True, "owner", None, guest.id)


WorkspaceCtx = Annotated[WorkspaceContext, Depends(get_workspace_context)]


def require_role(
    minimum: str, *, users_only: bool = False
) -> Callable[[WorkspaceContext], Awaitable[WorkspaceContext]]:
    """Dependency: the caller needs at least `minimum` in this workspace (403 otherwise)."""

    async def check(ctx: WorkspaceCtx) -> WorkspaceContext:
        if users_only and ctx.user_id is None:
            raise AppError("forbidden_role", "Guests can't do this.", status=403)
        if ROLE_RANK[ctx.role] < ROLE_RANK[minimum]:
            raise AppError(
                "forbidden_role", f"You need to be {minimum} of this workspace.", status=403
            )
        return ctx

    return check


def get_storage(request: Request) -> StorageRegistry:
    registry: StorageRegistry = request.app.state.storage
    return registry


StorageDep = Annotated[StorageRegistry, Depends(get_storage)]


def get_ingestion(request: Request) -> IngestionRunner:
    runner: IngestionRunner = request.app.state.ingestion
    return runner


IngestionDep = Annotated[IngestionRunner, Depends(get_ingestion)]


def get_llm(request: Request) -> LLMClient | None:
    llm: LLMClient | None = request.app.state.llm
    return llm


def get_embeddings(request: Request) -> EmbeddingClient | None:
    embeddings: EmbeddingClient | None = request.app.state.embeddings
    return embeddings


LLMDep = Annotated[LLMClient | None, Depends(get_llm)]
EmbeddingsDep = Annotated[EmbeddingClient | None, Depends(get_embeddings)]
