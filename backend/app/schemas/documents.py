import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class UploadedBy(BaseModel):
    id: uuid.UUID
    display_name: str | None


class DocumentOut(BaseModel):
    id: uuid.UUID
    filename: str
    mime_type: str
    size_bytes: int
    page_count: int | None
    status: Literal["pending", "processing", "ready", "failed"]
    error_code: str | None
    error_message: str | None
    chunk_count: int
    uploaded_by: UploadedBy | None
    created_at: datetime
    processed_at: datetime | None
    duplicate_of: uuid.UUID | None = None  # set on upload when the same file is already here


class DocumentUsage(BaseModel):
    files_used: int
    files_limit: int


class DocumentList(BaseModel):
    items: list[DocumentOut]
    usage: DocumentUsage
