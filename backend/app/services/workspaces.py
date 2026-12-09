"""Workspace rules: personal workspace on register, team workspaces, roles, transfer, delete."""

import uuid

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import User, Workspace, WorkspaceMember
from app.services.documents import delete_workspace_files
from app.services.storage.factory import StorageRegistry

ROLE_RANK = {"member": 1, "admin": 2, "owner": 3}


def personal_workspace_name(user: User) -> str:
    who = user.display_name or user.email.split("@")[0]
    return f"{who}'s workspace"


async def create_personal_workspace(session: AsyncSession, user: User) -> Workspace:
    """Add (not commit) the user's personal workspace and owner membership."""
    ws = Workspace(kind="personal", name=personal_workspace_name(user), created_by_user_id=user.id)
    session.add(ws)
    await session.flush()
    session.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id, role="owner"))
    await session.flush()
    return ws


async def personal_workspace_id(session: AsyncSession, user_id: uuid.UUID) -> uuid.UUID | None:
    return (
        await session.execute(
            select(Workspace.id).where(
                Workspace.kind == "personal", Workspace.created_by_user_id == user_id
            )
        )
    ).scalar_one_or_none()


async def member_count(session: AsyncSession, workspace_id: uuid.UUID) -> int:
    return (
        await session.execute(
            select(func.count())
            .select_from(WorkspaceMember)
            .where(WorkspaceMember.workspace_id == workspace_id)
        )
    ).scalar_one()


async def list_user_workspaces(
    session: AsyncSession, user_id: uuid.UUID
) -> list[tuple[Workspace, str, int]]:
    counts = (
        select(WorkspaceMember.workspace_id, func.count().label("n"))
        .group_by(WorkspaceMember.workspace_id)
        .subquery()
    )
    rows = await session.execute(
        select(Workspace, WorkspaceMember.role, counts.c.n)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .join(counts, counts.c.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user_id)
        .order_by((Workspace.kind != "personal"), func.lower(Workspace.name))
    )
    return [(ws, role, n) for ws, role, n in rows.all()]


async def create_team_workspace(
    session: AsyncSession, user: User, name: str, max_team_workspaces: int
) -> Workspace:
    owned = (
        await session.execute(
            select(func.count())
            .select_from(Workspace)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .where(
                Workspace.kind == "team",
                WorkspaceMember.user_id == user.id,
                WorkspaceMember.role == "owner",
            )
        )
    ).scalar_one()
    if owned >= max_team_workspaces:
        raise AppError(
            "team_workspace_limit",
            f"You can own up to {max_team_workspaces} team workspaces.",
            status=429,
        )
    ws = Workspace(kind="team", name=name, created_by_user_id=user.id)
    session.add(ws)
    await session.flush()
    session.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id, role="owner"))
    await session.commit()
    await session.refresh(ws)
    return ws


async def delete_workspace(
    session: AsyncSession, storage: StorageRegistry, workspace_id: uuid.UUID
) -> None:
    """Delete a workspace and (by cascade) everything in it. Does not commit.

    Stored files go first (each from its own backend): FK cascades don't touch storage.
    """
    await delete_workspace_files(session, storage, workspace_id)
    await session.execute(delete(Workspace).where(Workspace.id == workspace_id))


async def transfer_ownership(
    session: AsyncSession, workspace_id: uuid.UUID, from_user: uuid.UUID, to_user: uuid.UUID
) -> None:
    if to_user == from_user:
        raise AppError("bad_request", "You already own this workspace.")
    target = (
        await session.execute(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == to_user
            )
        )
    ).scalar_one_or_none()
    if target is None:
        raise AppError("not_found", "That person isn't a member of this workspace.", status=404)
    # Demote first: only one owner row may exist at any moment (uq_members_one_owner).
    await session.execute(
        update(WorkspaceMember)
        .where(WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == from_user)
        .values(role="admin")
    )
    await session.execute(
        update(WorkspaceMember)
        .where(WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == to_user)
        .values(role="owner")
    )
    await session.commit()


async def delete_account(
    session: AsyncSession, storage: StorageRegistry, user_id: uuid.UUID
) -> None:
    """Delete the user's personal and solely-owned workspaces, then the user.

    Refuses while the user owns a team workspace that has other members.
    """
    owned = (
        await session.execute(
            select(Workspace.id, Workspace.kind)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .where(WorkspaceMember.user_id == user_id, WorkspaceMember.role == "owner")
        )
    ).all()
    for ws_id, kind in owned:
        if kind == "team" and await member_count(session, ws_id) > 1:
            raise AppError(
                "last_owner",
                "Transfer or delete the team workspaces you own before deleting your account.",
            )
    for ws_id, _ in owned:
        await delete_workspace(session, storage, ws_id)
    await session.execute(delete(User).where(User.id == user_id))  # type: ignore[arg-type]
    await session.commit()
