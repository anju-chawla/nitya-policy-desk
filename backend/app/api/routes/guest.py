from typing import Annotated

from fastapi import APIRouter, Header, status

from app.api.deps import CurrentGuest, CurrentUser, SessionDep, SettingsDep, parse_guest_id
from app.core.errors import AppError
from app.schemas.guest import (
    GuestClaimRequest,
    GuestClaimResult,
    GuestLimits,
    GuestSessionCreated,
    GuestSessionInfo,
)
from app.services.guest import claim_guest_data, create_guest_session

router = APIRouter(prefix="/guest", tags=["guest"])


@router.post("/sessions", response_model=GuestSessionCreated, status_code=status.HTTP_201_CREATED)
async def start_guest_session(session: SessionDep, settings: SettingsDep) -> GuestSessionCreated:
    guest = await create_guest_session(session)
    return GuestSessionCreated(
        guest_session_id=guest.id,
        workspace_id=guest.workspace_id,
        limits=GuestLimits(files=settings.guest_max_files, questions=settings.guest_max_questions),
        ttl_minutes=settings.guest_ttl_minutes,
    )


@router.get("/sessions/me", response_model=GuestSessionInfo)
async def guest_session_info(guest: CurrentGuest, settings: SettingsDep) -> GuestSessionInfo:
    return GuestSessionInfo(
        guest_session_id=guest.id,
        workspace_id=guest.workspace_id,
        files_used=guest.upload_count,
        questions_used=guest.question_count,
        limits=GuestLimits(files=settings.guest_max_files, questions=settings.guest_max_questions),
        last_seen_at=guest.last_seen_at,
    )


@router.post("/heartbeat", status_code=status.HTTP_204_NO_CONTENT)
async def heartbeat(guest: CurrentGuest) -> None:
    """Marks the guest session as alive (the dependency already updated last_seen_at)."""


@router.post("/claim", response_model=GuestClaimResult)
async def claim(
    body: GuestClaimRequest,
    user: CurrentUser,
    session: SessionDep,
    settings: SettingsDep,
    x_guest_session_id: Annotated[str | None, Header()] = None,
) -> GuestClaimResult:
    """After login/register: move this tab's guest files and chats into the user's workspace."""
    guest_id = parse_guest_id(x_guest_session_id)
    if guest_id is None:
        raise AppError("unauthorized", "Missing guest session.", status=401)
    result = await claim_guest_data(
        session,
        user,
        guest_id,
        body.target_workspace_id,
        settings.guest_ttl_minutes,
        settings.workspace_max_files,
    )
    return GuestClaimResult(
        workspace_id=result.workspace_id,
        documents_moved=result.documents_moved,
        conversations_moved=result.conversations_moved,
    )
