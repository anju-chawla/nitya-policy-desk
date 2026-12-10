"""Team workspace members and link invites.

Rules (docs/planning/02 "Roles", 03 "Members and invites"):
- Only team workspaces have invites and other members.
- Owner and admins invite, change roles and remove members; admins can't touch the owner.
- Anyone can leave, except the owner, who must transfer ownership first.
- Removing or leaving deletes that person's chats in the workspace (chats are private).
- Invite tokens are shown once; only their sha256 is stored. Invites are single use.
"""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import Conversation, User, Workspace, WorkspaceInvite, WorkspaceMember
from app.services.workspaces import ROLE_RANK, member_count

NOT_FOUND = AppError("not_found", "Not found.", status=404)
INVITE_NOT_FOUND = AppError("not_found", "This invite link isn't valid.", status=404)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def team_only(kind: str) -> None:
    if kind != "team":
        raise AppError("personal_workspace_locked", "Only team workspaces can have other members.")


def invite_status(invite: WorkspaceInvite, now: datetime | None = None) -> str:
    if invite.revoked_at is not None:
        return "revoked"
    if invite.accepted_at is not None:
        return "accepted"
    if invite.expires_at <= (now or _now()):
        return "expired"
    return "pending"


def _check_usable(invite: WorkspaceInvite) -> None:
    status = invite_status(invite)
    if status == "revoked":
        raise AppError("invite_revoked", "This invite was cancelled.", status=410)
    if status == "accepted":
        raise AppError("invite_used", "This invite has already been used.", status=410)
    if status == "expired":
        raise AppError("invite_expired", "This invite has expired.", status=410)


# ---- members ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class MemberRow:
    user_id: uuid.UUID
    email: str
    display_name: str | None
    role: str
    joined_at: datetime


async def list_members(session: AsyncSession, workspace_id: uuid.UUID) -> list[MemberRow]:
    rows = await session.execute(
        select(User, WorkspaceMember.role, WorkspaceMember.created_at)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(WorkspaceMember.workspace_id == workspace_id)
    )
    members = [
        MemberRow(u.id, u.email, u.display_name, role, joined) for u, role, joined in rows.all()
    ]
    members.sort(key=lambda m: (-ROLE_RANK[m.role], m.joined_at))
    return members


async def _membership(
    session: AsyncSession, workspace_id: uuid.UUID, user_id: uuid.UUID
) -> WorkspaceMember | None:
    return (
        await session.execute(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user_id
            )
        )
    ).scalar_one_or_none()


async def change_role(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    kind: str,
    target_user: uuid.UUID,
    new_role: str,
) -> WorkspaceMember:
    """Make a member an admin or an admin a member. The owner's role only changes by transfer."""
    team_only(kind)
    target = await _membership(session, workspace_id, target_user)
    if target is None:
        raise AppError("not_found", "That person isn't a member of this workspace.", status=404)
    if target.role == "owner":
        raise AppError(
            "forbidden_role",
            "The owner's role can't be changed. The owner can transfer ownership instead.",
            status=403,
        )
    target.role = new_role
    await session.commit()
    await session.refresh(target)
    return target


async def remove_member(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    kind: str,
    caller_id: uuid.UUID,
    caller_role: str,
    target_user: uuid.UUID,
) -> None:
    """Remove someone (owner/admin), or leave (anyone but the owner). Their chats go too."""
    leaving = target_user == caller_id
    if leaving and caller_role == "owner":
        raise AppError(
            "last_owner",
            "Transfer ownership to another member before leaving."
            if kind == "team"
            else "You can't leave your personal workspace.",
        )
    team_only(kind)
    if not leaving and ROLE_RANK[caller_role] < ROLE_RANK["admin"]:
        raise AppError("forbidden_role", "You need to be admin of this workspace.", status=403)
    target = await _membership(session, workspace_id, target_user)
    if target is None:
        raise AppError("not_found", "That person isn't a member of this workspace.", status=404)
    if target.role == "owner":
        raise AppError("forbidden_role", "The owner can't be removed.", status=403)
    # Chats are private to their creator: they leave with the person. Messages cascade.
    await session.execute(
        delete(Conversation).where(
            Conversation.workspace_id == workspace_id,
            Conversation.is_guest.is_(False),
            Conversation.user_id == target_user,
        )
    )
    await session.delete(target)
    await session.commit()


# ---- invites ---------------------------------------------------------------------------------


async def create_invite(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    kind: str,
    created_by: uuid.UUID,
    role: str,
    email: str | None,
    ttl_hours: int,
) -> tuple[WorkspaceInvite, str]:
    """Create an invite. Returns it with the plain token, which is never stored."""
    team_only(kind)
    token = secrets.token_urlsafe(32)
    invite = WorkspaceInvite(
        workspace_id=workspace_id,
        email=email.strip().lower() if email else None,
        role=role,
        token_hash=hash_token(token),
        created_by_user_id=created_by,
        expires_at=_now() + timedelta(hours=ttl_hours),
    )
    session.add(invite)
    await session.commit()
    await session.refresh(invite)
    return invite, token


async def list_invites(
    session: AsyncSession, workspace_id: uuid.UUID
) -> list[tuple[WorkspaceInvite, str | None]]:
    """Invites (newest first) with the creator's display name or email."""
    rows = await session.execute(
        select(WorkspaceInvite, User)
        .outerjoin(User, WorkspaceInvite.created_by_user_id == User.id)
        .where(WorkspaceInvite.workspace_id == workspace_id)
        .order_by(WorkspaceInvite.created_at.desc())
    )
    return [(inv, (u.display_name or u.email) if u else None) for inv, u in rows.all()]


async def revoke_invite(
    session: AsyncSession, workspace_id: uuid.UUID, invite_id: uuid.UUID
) -> None:
    invite = (
        await session.execute(
            select(WorkspaceInvite).where(
                WorkspaceInvite.id == invite_id, WorkspaceInvite.workspace_id == workspace_id
            )
        )
    ).scalar_one_or_none()
    if invite is None:
        raise NOT_FOUND
    if invite.accepted_at is not None:
        raise AppError("invite_used", "This invite has already been used.", status=410)
    if invite.revoked_at is None:
        invite.revoked_at = _now()
        await session.commit()


@dataclass(frozen=True)
class InvitePreview:
    workspace_name: str
    role: str
    inviter_name: str | None
    expires_at: datetime
    email_locked: bool


async def _by_token(
    session: AsyncSession, token: str, *, for_update: bool = False
) -> WorkspaceInvite:
    query = select(WorkspaceInvite).where(WorkspaceInvite.token_hash == hash_token(token))
    if for_update:
        query = query.with_for_update()
    invite = (await session.execute(query)).scalar_one_or_none()
    if invite is None:
        raise INVITE_NOT_FOUND
    return invite


async def preview_invite(session: AsyncSession, token: str) -> InvitePreview:
    """What the public "You've been invited" page shows. Unusable invites say why."""
    invite = await _by_token(session, token)
    _check_usable(invite)
    ws = await session.get(Workspace, invite.workspace_id)
    if ws is None:
        raise INVITE_NOT_FOUND
    inviter = (
        await session.get(User, invite.created_by_user_id) if invite.created_by_user_id else None
    )
    return InvitePreview(
        workspace_name=ws.name,
        role=invite.role,
        inviter_name=(inviter.display_name or inviter.email.split("@")[0]) if inviter else None,
        expires_at=invite.expires_at,
        email_locked=invite.email is not None,
    )


async def accept_invite(
    session: AsyncSession, user: User, token: str, max_members: int
) -> WorkspaceInvite:
    """Join the invite's workspace with its role. Single use (row locked while accepting)."""
    invite = await _by_token(session, token, for_update=True)
    _check_usable(invite)
    if invite.email is not None and invite.email != user.email.lower():
        raise AppError(
            "invite_wrong_email",
            "This invite is for a different email address. Log in with that account.",
            status=403,
        )
    if await _membership(session, invite.workspace_id, user.id) is not None:
        raise AppError("already_member", "You're already a member of this workspace.", status=409)
    if await member_count(session, invite.workspace_id) >= max_members:
        raise AppError(
            "workspace_member_limit",
            f"This workspace already has the maximum of {max_members} members.",
            status=429,
        )
    session.add(
        WorkspaceMember(workspace_id=invite.workspace_id, user_id=user.id, role=invite.role)
    )
    invite.accepted_at = _now()
    invite.accepted_by_user_id = user.id
    await session.commit()
    return invite
