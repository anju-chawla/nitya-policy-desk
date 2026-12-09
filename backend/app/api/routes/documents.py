import uuid
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, Response, UploadFile, status

from app.api.deps import (
    IngestionDep,
    SessionDep,
    SettingsDep,
    StorageDep,
    WorkspaceContext,
    WorkspaceCtx,
    require_role,
)
from app.core.errors import AppError
from app.schemas.documents import DocumentList, DocumentOut, DocumentUsage
from app.services.documents import (
    delete_document,
    files_limit,
    get_document,
    list_documents,
    read_document_file,
    reset_for_retry,
    to_out,
    upload_document,
)

router = APIRouter(prefix="/workspaces/{workspace_id}/documents", tags=["documents"])

# Owner/admin of a team or personal workspace, or the guest in their own guest workspace.
Uploader = Annotated[WorkspaceContext, Depends(require_role("admin"))]


@router.post("", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
async def upload(
    ctx: Uploader,
    file: UploadFile,
    session: SessionDep,
    settings: SettingsDep,
    storage: StorageDep,
    ingestion: IngestionDep,
    background: BackgroundTasks,
) -> DocumentOut:
    # Read at most limit+1 bytes: enough to tell "too large" without buffering a huge body.
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise AppError("file_too_large", f"Files can be at most {settings.max_upload_mb} MB.", 413)
    doc, duplicate_of = await upload_document(session, settings, storage, ctx, file.filename, data)
    background.add_task(ingestion.run, doc.id)  # parse, chunk, embed after the response
    return (await to_out(session, [doc], duplicate_of))[0]


@router.get("", response_model=DocumentList)
async def list_all(ctx: WorkspaceCtx, session: SessionDep, settings: SettingsDep) -> DocumentList:
    docs = await list_documents(session, ctx)
    return DocumentList(
        items=await to_out(session, docs),
        usage=DocumentUsage(files_used=len(docs), files_limit=files_limit(settings, ctx)),
    )


@router.get("/{document_id}", response_model=DocumentOut)
async def detail(ctx: WorkspaceCtx, document_id: uuid.UUID, session: SessionDep) -> DocumentOut:
    return (await to_out(session, [await get_document(session, ctx, document_id)]))[0]


@router.get("/{document_id}/file")
async def file(
    ctx: WorkspaceCtx, document_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> Response:
    """The original file, for viewing a cited page (any member of the workspace)."""
    doc, data = await read_document_file(session, storage, ctx, document_id)
    return Response(
        content=data,
        media_type=doc.mime_type,
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(doc.filename)}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/{document_id}/retry", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED
)
async def retry(
    ctx: Uploader,
    document_id: uuid.UUID,
    session: SessionDep,
    ingestion: IngestionDep,
    background: BackgroundTasks,
) -> DocumentOut:
    doc = await reset_for_retry(session, ctx, document_id)
    background.add_task(ingestion.run, doc.id)
    return (await to_out(session, [doc]))[0]


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(
    ctx: Uploader, document_id: uuid.UUID, session: SessionDep, storage: StorageDep
) -> None:
    await delete_document(session, storage, ctx, document_id)
