"""Public invite links: preview (no login) and accept (logged-in user)."""

from fastapi import APIRouter

from app.api.deps import CurrentUser, SessionDep, SettingsDep
from app.schemas.workspaces import InviteAccepted, InvitePreviewOut
from app.services.members import accept_invite, preview_invite

router = APIRouter(prefix="/invites", tags=["invites"])


@router.get("/{token}", response_model=InvitePreviewOut)
async def get_invite(token: str, session: SessionDep) -> InvitePreviewOut:
    p = await preview_invite(session, token)
    return InvitePreviewOut(
        workspace_name=p.workspace_name,
        role=p.role,
        inviter_name=p.inviter_name,
        expires_at=p.expires_at,
        email_locked=p.email_locked,
    )


@router.post("/{token}/accept", response_model=InviteAccepted)
async def post_accept(
    token: str, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> InviteAccepted:
    invite = await accept_invite(session, user, token, settings.workspace_max_members)
    return InviteAccepted(workspace_id=invite.workspace_id, role=invite.role)
