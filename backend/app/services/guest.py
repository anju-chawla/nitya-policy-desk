"""Guest sessions: each one owns a temporary guest workspace."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import (
    Chunk,
    Conversation,
    Document,
    GuestSession,
    Message,
    User,
    Workspace,
    WorkspaceMember,
)
from app.services.workspaces import ROLE_RANK, personal_workspace_id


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


@dataclass(frozen=True)
class ClaimResult:
    workspace_id: uuid.UUID
    documents_moved: int
    conversations_moved: int


async def claim_guest_data(
    session: AsyncSession,
    user: User,
    guest_session_id: uuid.UUID,
    target_workspace_id: uuid.UUID | None,
    ttl_minutes: int,
    workspace_max_files: int,
) -> ClaimResult:
    """Move a live guest's documents and conversations into one of the user's workspaces.

    One transaction (decision D1): documents and conversations get the target workspace and
    is_guest = false; updating the partition key moves their chunks and messages into the
    registered partitions. Then the guest workspace (and its session) is deleted. Stored files
    stay where they are: their keys don't depend on the workspace.
    """
    cutoff = datetime.now(UTC) - timedelta(minutes=ttl_minutes)
    guest = (
        await session.execute(
            select(GuestSession).where(GuestSession.id == guest_session_id).with_for_update()
        )
    ).scalar_one_or_none()
    if guest is None or guest.last_seen_at < cutoff:
        raise AppError(
            "guest_session_expired",
            "Your guest session has ended, so there's nothing to keep.",
            status=410,
        )
    guest_ws = guest.workspace_id

    if target_workspace_id is None:
        target_workspace_id = await personal_workspace_id(session, user.id)
        if target_workspace_id is None:
            raise AppError("not_found", "Not found.", status=404)
    role = (
        await session.execute(
            select(WorkspaceMember.role)
            .join(Workspace, Workspace.id == WorkspaceMember.workspace_id)
            .where(
                WorkspaceMember.workspace_id == target_workspace_id,
                WorkspaceMember.user_id == user.id,
                Workspace.kind != "guest",
            )
        )
    ).scalar_one_or_none()
    if role is None:
        raise AppError("not_found", "Not found.", status=404)
    if ROLE_RANK[role] < ROLE_RANK["admin"]:
        raise AppError("forbidden_role", "You need to be admin of this workspace.", status=403)

    doc_ids = list(
        (
            await session.execute(
                select(Document.id)
                .where(Document.workspace_id == guest_ws, Document.is_guest.is_(True))
                .with_for_update()
            )
        ).scalars()
    )
    in_flight = (
        await session.execute(
            select(func.count())
            .select_from(Document)
            .where(
                Document.workspace_id == guest_ws,
                Document.is_guest.is_(True),
                Document.status.in_(("pending", "processing")),
            )
        )
    ).scalar_one()
    if in_flight:
        # Ingestion copies is_guest onto each chunk; moving mid-way would split the document.
        raise AppError(
            "claim_processing",
            "Your files are still being processed. Trying again in a moment.",
            status=409,
            retry_after=5,
        )
    existing = (
        await session.execute(
            select(func.count())
            .select_from(Document)
            .where(Document.workspace_id == target_workspace_id, Document.is_guest.is_(False))
        )
    ).scalar_one()
    if existing + len(doc_ids) > workspace_max_files:
        raise AppError(
            "workspace_file_limit",
            f"That workspace has room for {workspace_max_files} files, so your guest files "
            "couldn't be moved.",
            status=429,
        )

    conv_ids = list(
        (
            await session.execute(
                select(Conversation.id).where(
                    Conversation.workspace_id == guest_ws, Conversation.is_guest.is_(True)
                )
            )
        ).scalars()
    )
    if doc_ids:
        await session.execute(
            update(Chunk)
            .where(Chunk.is_guest.is_(True), Chunk.document_id.in_(doc_ids))
            .values(is_guest=False, workspace_id=target_workspace_id)
        )
        await session.execute(
            update(Document)
            .where(Document.is_guest.is_(True), Document.id.in_(doc_ids))
            .values(is_guest=False, workspace_id=target_workspace_id, uploaded_by_user_id=user.id)
        )
    if conv_ids:
        await session.execute(
            update(Message)
            .where(Message.is_guest.is_(True), Message.conversation_id.in_(conv_ids))
            .values(is_guest=False)
        )
        await session.execute(
            update(Conversation)
            .where(Conversation.is_guest.is_(True), Conversation.id.in_(conv_ids))
            .values(is_guest=False, workspace_id=target_workspace_id, user_id=user.id)
        )
    await session.execute(
        delete(Workspace).where(Workspace.id == guest_ws, Workspace.kind == "guest")
    )
    await session.commit()
    return ClaimResult(target_workspace_id, len(doc_ids), len(conv_ids))
