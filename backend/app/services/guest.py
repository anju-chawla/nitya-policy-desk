"""Guest sessions: each one owns a temporary guest workspace."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import GuestSession, Workspace


async def create_guest_session(session: AsyncSession) -> GuestSession:
    ws = Workspace(kind="guest", name="Guest", created_by_user_id=None)
    session.add(ws)
    await session.flush()
    guest = GuestSession(workspace_id=ws.id)
    session.add(guest)
    await session.commit()
    await session.refresh(guest)
    return guest


async def get_live_guest(
    session: AsyncSession, guest_session_id: uuid.UUID, ttl_minutes: int
) -> GuestSession:
    """Return the guest session and mark it seen now, or raise guest_session_expired."""
    cutoff = datetime.now(UTC) - timedelta(minutes=ttl_minutes)
    guest = (
        await session.execute(
            update(GuestSession)
            .where(GuestSession.id == guest_session_id, GuestSession.last_seen_at >= cutoff)
            .values(last_seen_at=datetime.now(UTC))
            .returning(GuestSession)
        )
    ).scalar_one_or_none()
    if guest is None:
        await session.rollback()
        raise AppError(
            "guest_session_expired", "Your guest session has ended. Start a new one.", status=401
        )
    await session.commit()
    return guest


async def find_guest(session: AsyncSession, guest_session_id: uuid.UUID) -> GuestSession | None:
    return (
        await session.execute(select(GuestSession).where(GuestSession.id == guest_session_id))
    ).scalar_one_or_none()
