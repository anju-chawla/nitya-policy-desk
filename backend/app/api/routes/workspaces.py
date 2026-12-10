import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import (
    CurrentUser,
    SessionDep,
    SettingsDep,
    StorageDep,
    WorkspaceContext,
    WorkspaceCtx,
    require_role,
)
from app.core.errors import AppError
from app.models import Workspace
from app.schemas.workspaces import (
    InviteCreate,
    InviteCreated,
    InviteList,
    InviteOut,
    MemberList,
    MemberOut,
    RoleUpdate,
    TransferRequest,
    WorkspaceCreate,
    WorkspaceDetail,
    WorkspaceList,
    WorkspaceSummary,
    WorkspaceUpdate,
    WorkspaceUsage,
)
from app.services.members import (
    change_role,
    create_invite,
    invite_status,
    list_invites,
    list_members,
    remove_member,
    revoke_invite,
)
from app.services.workspaces import (
    create_team_workspace,
    delete_workspace,
    list_user_workspaces,
    member_count,
    transfer_ownership,
)

router = APIRouter(prefix="/workspaces", tags=["workspaces"])

AdminUser = Annotated[WorkspaceContext, Depends(require_role("admin", users_only=True))]
OwnerUser = Annotated[WorkspaceContext, Depends(require_role("owner", users_only=True))]


async def _load(session: SessionDep, ctx: WorkspaceContext) -> Workspace:
    ws = await session.get(Workspace, ctx.workspace_id)
    if ws is None:
        raise AppError("not_found", "Not found.", status=404)
    return ws


async def _detail(
    session: SessionDep, settings: SettingsDep, ctx: WorkspaceContext
) -> WorkspaceDetail:
    ws = await _load(session, ctx)
    return WorkspaceDetail(
        id=ws.id,
        name=ws.name,
        kind=ws.kind,
        role=ctx.role,
        created_at=ws.created_at,
        usage=WorkspaceUsage(
            members=await member_count(session, ws.id),
            members_limit=settings.workspace_max_members if ws.kind == "team" else 1,
        ),
    )


@router.get("", response_model=WorkspaceList)
async def list_workspaces(session: SessionDep, user: CurrentUser) -> WorkspaceList:
    rows = await list_user_workspaces(session, user.id)
    return WorkspaceList(
        items=[
            WorkspaceSummary(id=ws.id, name=ws.name, kind=ws.kind, role=role, member_count=n)
            for ws, role, n in rows
        ]
    )


@router.post("", response_model=WorkspaceDetail, status_code=status.HTTP_201_CREATED)
async def create_workspace(
    body: WorkspaceCreate, session: SessionDep, settings: SettingsDep, user: CurrentUser
) -> WorkspaceDetail:
    ws = await create_team_workspace(session, user, body.name, settings.user_max_team_workspaces)
    ctx = WorkspaceContext(ws.id, "team", False, "owner", user.id, None)
    return await _detail(session, settings, ctx)


@router.get("/{workspace_id}", response_model=WorkspaceDetail)
async def get_workspace(
    ctx: WorkspaceCtx, session: SessionDep, settings: SettingsDep
) -> WorkspaceDetail:
    return await _detail(session, settings, ctx)


@router.patch("/{workspace_id}", response_model=WorkspaceDetail)
async def rename_workspace(
    body: WorkspaceUpdate, ctx: AdminUser, session: SessionDep, settings: SettingsDep
) -> WorkspaceDetail:
    ws = await _load(session, ctx)
    ws.name = body.name
    await session.commit()
    return await _detail(session, settings, ctx)


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_workspace(ctx: OwnerUser, session: SessionDep, storage: StorageDep) -> None:
    if ctx.kind != "team":
        raise AppError("personal_workspace_locked", "Your personal workspace can't be deleted.")
    await delete_workspace(session, storage, ctx.workspace_id)
    await session.commit()


@router.post("/{workspace_id}/transfer", response_model=WorkspaceDetail)
async def transfer_workspace(
    body: TransferRequest, ctx: OwnerUser, session: SessionDep, settings: SettingsDep
) -> WorkspaceDetail:
    if ctx.kind != "team":
        raise AppError("personal_workspace_locked", "Personal workspaces can't be transferred.")
    assert ctx.user_id is not None
    await transfer_ownership(session, ctx.workspace_id, ctx.user_id, body.user_id)
    new_ctx = WorkspaceContext(ctx.workspace_id, ctx.kind, False, "admin", ctx.user_id, None)
    return await _detail(session, settings, new_ctx)


# ---- members and invites (team workspaces) ---------------------------------------------------


@router.get("/{workspace_id}/members", response_model=MemberList)
async def get_members(ctx: WorkspaceCtx, session: SessionDep) -> MemberList:
    rows = await list_members(session, ctx.workspace_id)
    return MemberList(
        items=[
            MemberOut(
                user_id=m.user_id,
                email=m.email,
                display_name=m.display_name,
                role=m.role,
                joined_at=m.joined_at,
            )
            for m in rows
        ]
    )


@router.patch("/{workspace_id}/members/{user_id}", response_model=MemberOut)
async def update_member_role(
    user_id: uuid.UUID, body: RoleUpdate, ctx: AdminUser, session: SessionDep
) -> MemberOut:
    await change_role(session, ctx.workspace_id, ctx.kind, user_id, body.role)
    member = next(m for m in await list_members(session, ctx.workspace_id) if m.user_id == user_id)
    return MemberOut(
        user_id=member.user_id,
        email=member.email,
        display_name=member.display_name,
        role=member.role,
        joined_at=member.joined_at,
    )


MemberUser = Annotated[WorkspaceContext, Depends(require_role("member", users_only=True))]


@router.delete("/{workspace_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_member(user_id: uuid.UUID, ctx: MemberUser, session: SessionDep) -> None:
    """Admins remove members; anyone removes themselves (leave)."""
    assert ctx.user_id is not None
    await remove_member(session, ctx.workspace_id, ctx.kind, ctx.user_id, ctx.role, user_id)


@router.post(
    "/{workspace_id}/invites", response_model=InviteCreated, status_code=status.HTTP_201_CREATED
)
async def post_invite(
    body: InviteCreate, ctx: AdminUser, session: SessionDep, settings: SettingsDep
) -> InviteCreated:
    assert ctx.user_id is not None
    invite, token = await create_invite(
        session,
        ctx.workspace_id,
        ctx.kind,
        ctx.user_id,
        body.role,
        body.email,
        settings.invite_ttl_hours,
    )
    return InviteCreated(
        id=invite.id,
        invite_url=f"{settings.frontend_base_url.rstrip('/')}/invite/{token}",
        role=body.role,
        email=invite.email,
        expires_at=invite.expires_at,
    )


@router.get("/{workspace_id}/invites", response_model=InviteList)
async def get_invites(ctx: AdminUser, session: SessionDep) -> InviteList:
    rows = await list_invites(session, ctx.workspace_id)
    return InviteList(
        items=[
            InviteOut(
                id=inv.id,
                role=inv.role,
                email=inv.email,
                created_by=creator,
                created_at=inv.created_at,
                expires_at=inv.expires_at,
                status=invite_status(inv),
            )
            for inv, creator in rows
        ]
    )


@router.delete("/{workspace_id}/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_invite(invite_id: uuid.UUID, ctx: AdminUser, session: SessionDep) -> None:
    await revoke_invite(session, ctx.workspace_id, invite_id)
