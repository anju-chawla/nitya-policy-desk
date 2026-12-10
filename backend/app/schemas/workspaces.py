import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Kind = Literal["personal", "team", "guest"]
RoleName = Literal["owner", "admin", "member"]


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v


class WorkspaceUpdate(WorkspaceCreate):
    pass


class WorkspaceSummary(BaseModel):
    id: uuid.UUID
    name: str
    kind: Kind
    role: RoleName
    member_count: int


class WorkspaceList(BaseModel):
    items: list[WorkspaceSummary]


class WorkspaceUsage(BaseModel):
    members: int
    members_limit: int


class WorkspaceDetail(BaseModel):
    id: uuid.UUID
    name: str
    kind: Kind
    role: RoleName
    created_at: datetime
    usage: WorkspaceUsage


class TransferRequest(BaseModel):
    user_id: uuid.UUID


class MemberOut(BaseModel):
    user_id: uuid.UUID
    email: str
    display_name: str | None
    role: RoleName
    joined_at: datetime


class MemberList(BaseModel):
    items: list[MemberOut]


class RoleUpdate(BaseModel):
    role: Literal["admin", "member"]


InviteRole = Literal["admin", "member"]
InviteStatus = Literal["pending", "accepted", "revoked", "expired"]


class InviteCreate(BaseModel):
    role: InviteRole = "member"
    email: str | None = Field(default=None, max_length=320)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip().lower()
        if not v:
            return None
        local, _, domain = v.partition("@")
        if not local or "." not in domain or " " in v:
            raise ValueError("not a valid email address")
        return v


class InviteCreated(BaseModel):
    id: uuid.UUID
    invite_url: str
    role: InviteRole
    email: str | None
    expires_at: datetime


class InviteOut(BaseModel):
    id: uuid.UUID
    role: InviteRole
    email: str | None
    created_by: str | None
    created_at: datetime
    expires_at: datetime
    status: InviteStatus


class InviteList(BaseModel):
    items: list[InviteOut]


class InvitePreviewOut(BaseModel):
    workspace_name: str
    role: InviteRole
    inviter_name: str | None
    expires_at: datetime
    email_locked: bool


class InviteAccepted(BaseModel):
    workspace_id: uuid.UUID
    role: InviteRole
