"""Documents: upload, list, get, delete. Always scoped to one workspace (and its is_guest)."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import ColumnElement, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models import Document, GuestSession, User, Workspace
from app.schemas.documents import DocumentOut, UploadedBy
from app.services.ingestion.validate import detect, sanitize_filename
from app.services.storage.base import StorageError
from app.services.storage.factory import StorageRegistry

if TYPE_CHECKING:  # deps imports services; avoid the import cycle at runtime
    from app.api.deps import WorkspaceContext

log = logging.getLogger(__name__)


def files_limit(settings: Settings, ctx: WorkspaceContext) -> int:
    return settings.guest_max_files if ctx.is_guest else settings.workspace_max_files


def _scoped(ctx: WorkspaceContext) -> ColumnElement[bool]:
    """WHERE clause for this workspace. is_guest lets Postgres prune partitions (Phase 3+)."""
    return (Document.workspace_id == ctx.workspace_id) & (Document.is_guest == ctx.is_guest)


async def count_documents(session: AsyncSession, ctx: WorkspaceContext) -> int:
    return (
        await session.execute(select(func.count()).select_from(Document).where(_scoped(ctx)))
    ).scalar_one()


async def to_out(
    session: AsyncSession, docs: list[Document], duplicate_of: uuid.UUID | None = None
) -> list[DocumentOut]:
    uploader_ids = {d.uploaded_by_user_id for d in docs if d.uploaded_by_user_id}
    names: dict[uuid.UUID, str | None] = {}
    if uploader_ids:
        users = User.__table__.c  # fastapi-users types User.id as a plain UUID
        rows = await session.execute(
            select(users.id, users.display_name).where(users.id.in_(uploader_ids))
        )
        names = {uid: name for uid, name in rows.all()}
    return [
        DocumentOut(
            id=d.id,
            filename=d.filename,
            mime_type=d.mime_type,
            size_bytes=d.size_bytes,
            page_count=d.page_count,
            status=d.status,
            error_code=d.error_code,
            error_message=d.error_message,
            chunk_count=d.chunk_count,
            uploaded_by=(
                UploadedBy(id=d.uploaded_by_user_id, display_name=names.get(d.uploaded_by_user_id))
                if d.uploaded_by_user_id
                else None
            ),
            created_at=d.created_at,
            processed_at=d.processed_at,
            duplicate_of=duplicate_of,
        )
        for d in docs
    ]


async def list_documents(session: AsyncSession, ctx: WorkspaceContext) -> list[Document]:
    result = await session.execute(
        select(Document).where(_scoped(ctx)).order_by(Document.created_at.desc())
    )
    return list(result.scalars())


async def get_document(
    session: AsyncSession, ctx: WorkspaceContext, document_id: uuid.UUID
) -> Document:
    doc = (
        await session.execute(select(Document).where(_scoped(ctx), Document.id == document_id))
    ).scalar_one_or_none()
    if doc is None:
        raise AppError("not_found", "Document not found.", 404)
    return doc


async def upload_document(
    session: AsyncSession,
    settings: Settings,
    storage: StorageRegistry,
    ctx: WorkspaceContext,
    raw_filename: str | None,
    data: bytes,
) -> tuple[Document, uuid.UUID | None]:
    """Validate, store, then insert. Returns the document and the id of an identical one, if any."""
    if len(data) > settings.max_upload_bytes:
        raise AppError("file_too_large", f"Files can be at most {settings.max_upload_mb} MB.", 413)
    filename = sanitize_filename(raw_filename)
    detected = await asyncio.to_thread(detect, data, filename)
    sha256 = hashlib.sha256(data).hexdigest()

    # Lock the workspace row so two parallel uploads can't both slip under the limit.
    await session.execute(
        select(Workspace.id).where(Workspace.id == ctx.workspace_id).with_for_update()
    )
    limit = files_limit(settings, ctx)
    if await count_documents(session, ctx) >= limit:
        await session.rollback()
        if ctx.is_guest:
            raise AppError(
                "guest_file_limit",
                f"Guests can upload {limit} files. Create a free account to upload more.",
                403,
            )
        raise AppError(
            "workspace_file_limit",
            f"This workspace already has {limit} files. Delete one to upload another.",
            403,
        )
    duplicate_of = (
        await session.execute(
            select(Document.id).where(_scoped(ctx), Document.sha256 == sha256).limit(1)
        )
    ).scalar_one_or_none()

    doc_id = uuid.uuid4()
    backend = storage.active
    try:
        key = await backend.save(str(doc_id), data, detected.mime_type)
    except StorageError as exc:
        await session.rollback()
        log.error("storage save failed", extra={"backend": backend.name, "error": str(exc)})
        raise AppError(
            "storage_unavailable", "File storage is unavailable right now. Please try again.", 503
        ) from exc

    doc = Document(
        id=doc_id,
        workspace_id=ctx.workspace_id,
        is_guest=ctx.is_guest,
        uploaded_by_user_id=ctx.user_id,
        filename=filename,
        mime_type=detected.mime_type,
        size_bytes=len(data),
        sha256=sha256,
        page_count=detected.page_count,
        storage_backend=backend.name,
        storage_key=key,
        status="pending",
    )
    session.add(doc)
    if ctx.guest_session_id is not None:
        guest = await session.get(GuestSession, ctx.guest_session_id)
        if guest is not None:
            guest.upload_count += 1
    try:
        await session.commit()
    except Exception:
        await session.rollback()
        await backend.delete(key)  # don't leave an orphan file behind
        raise
    await session.refresh(doc)
    return doc, duplicate_of


async def reset_for_retry(
    session: AsyncSession, ctx: WorkspaceContext, document_id: uuid.UUID
) -> Document:
    """A failed document goes back to pending so ingestion runs again."""
    doc = await get_document(session, ctx, document_id)
    if doc.status != "failed":
        raise AppError("document_not_failed", "Only a failed document can be retried.", 409)
    await session.execute(
        update(Document)
        .where(_scoped(ctx), Document.id == doc.id, Document.status == "failed")
        .values(
            status="pending",
            error_code=None,
            error_message=None,
            ingest_attempts=0,
            processed_at=None,
        )
    )
    await session.commit()
    await session.refresh(doc)
    return doc


async def delete_stored_file(storage: StorageRegistry, doc: Document) -> None:
    """Delete from the document's OWN backend (not the current STORAGE_BACKEND)."""
    try:
        await storage.get(doc.storage_backend).delete(doc.storage_key)
    except StorageError as exc:
        log.error("storage delete failed", extra={"document_id": str(doc.id), "error": str(exc)})
        raise AppError(
            "storage_unavailable", "File storage is unavailable right now. Please try again.", 503
        ) from exc


async def delete_document(
    session: AsyncSession, storage: StorageRegistry, ctx: WorkspaceContext, document_id: uuid.UUID
) -> None:
    doc = await get_document(session, ctx, document_id)
    await delete_stored_file(storage, doc)  # file first: FK cascades never touch storage
    await session.execute(delete(Document).where(_scoped(ctx), Document.id == doc.id))
    await session.commit()


async def delete_workspace_files(
    session: AsyncSession, storage: StorageRegistry, workspace_id: uuid.UUID
) -> None:
    """Delete every stored file of a workspace. Call before deleting the workspace row."""
    docs = (
        await session.execute(select(Document).where(Document.workspace_id == workspace_id))
    ).scalars()
    for doc in docs:
        await delete_stored_file(storage, doc)


async def read_document_file(
    session: AsyncSession, storage: StorageRegistry, ctx: WorkspaceContext, document_id: uuid.UUID
) -> tuple[Document, bytes]:
    """The stored file, read from the document's own backend (not the current default)."""
    doc = await get_document(session, ctx, document_id)
    try:
        data = await storage.get(doc.storage_backend).get(doc.storage_key)
    except FileNotFoundError as exc:
        raise AppError("file_missing", "The stored file couldn't be found.", 404) from exc
    except StorageError as exc:
        raise AppError(
            "storage_unavailable", "File storage is unavailable right now.", 503
        ) from exc
    return doc, data
