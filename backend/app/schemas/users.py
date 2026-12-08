import uuid
from datetime import datetime

from fastapi_users import schemas
from pydantic import BaseModel, Field


class UserRead(schemas.BaseUser[uuid.UUID]):
    display_name: str | None = None
    created_at: datetime
    personal_workspace_id: uuid.UUID | None = None


class UserCreate(schemas.BaseUserCreate):
    display_name: str | None = Field(default=None, max_length=100)


class UserMe(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str | None
    personal_workspace_id: uuid.UUID | None
    created_at: datetime


class UserUpdateMe(BaseModel):
    display_name: str | None = Field(default=None, max_length=100)
    password: str | None = Field(default=None, min_length=8, max_length=128)
