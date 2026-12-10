import uuid
from datetime import datetime

from pydantic import BaseModel


class GuestLimits(BaseModel):
    files: int
    questions: int


class GuestSessionCreated(BaseModel):
    guest_session_id: uuid.UUID
    workspace_id: uuid.UUID
    limits: GuestLimits
    ttl_minutes: int


class GuestSessionInfo(BaseModel):
    guest_session_id: uuid.UUID
    workspace_id: uuid.UUID
    files_used: int
    questions_used: int
    limits: GuestLimits
    last_seen_at: datetime


class GuestClaimRequest(BaseModel):
    target_workspace_id: uuid.UUID | None = None  # default: the user's personal workspace


class GuestClaimResult(BaseModel):
    workspace_id: uuid.UUID
    documents_moved: int
    conversations_moved: int
