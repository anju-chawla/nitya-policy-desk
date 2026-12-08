from fastapi import APIRouter, status

from app.api.deps import CurrentGuest, SessionDep, SettingsDep
from app.schemas.guest import GuestLimits, GuestSessionCreated, GuestSessionInfo
from app.services.guest import create_guest_session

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
