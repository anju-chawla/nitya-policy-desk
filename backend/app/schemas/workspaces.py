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
