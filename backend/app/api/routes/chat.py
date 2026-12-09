import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import StreamingResponse

from app.api.deps import EmbeddingsDep, LLMDep, SessionDep, SettingsDep, WorkspaceCtx
from app.schemas.chat import (
    AskRequest,
    ConversationDetail,
    ConversationList,
    ConversationRename,
    ConversationSummary,
    MessageOut,
)
from app.services.chat import (
    delete_conversation,
    get_conversation,
    list_conversations,
    list_messages,
    prepare_ask,
    rename_conversation,
    stream_answer,
)

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["chat"])


@router.get("/conversations", response_model=ConversationList)
async def conversations(
    ctx: WorkspaceCtx,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: str | None = None,
) -> ConversationList:
    rows, next_cursor = await list_conversations(session, ctx, limit, cursor)
    return ConversationList(
        items=[ConversationSummary(id=c.id, title=c.title, updated_at=c.updated_at) for c in rows],
        next_cursor=next_cursor,
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def conversation(
    ctx: WorkspaceCtx, conversation_id: uuid.UUID, session: SessionDep
) -> ConversationDetail:
    conv = await get_conversation(session, ctx, conversation_id)
    messages = await list_messages(session, conv)
    return ConversationDetail(
        id=conv.id,
        title=conv.title,
        updated_at=conv.updated_at,
        messages=[
            MessageOut(
                id=m.id,
                role=m.role,
                content=m.content,
                citations=m.citations,
                status=m.status,
                created_at=m.created_at,
            )
            for m in messages
        ],
    )


@router.patch("/conversations/{conversation_id}", response_model=ConversationSummary)
async def rename(
    ctx: WorkspaceCtx, conversation_id: uuid.UUID, body: ConversationRename, session: SessionDep
) -> ConversationSummary:
    conv = await rename_conversation(session, ctx, conversation_id, body.title)
    return ConversationSummary(id=conv.id, title=conv.title, updated_at=conv.updated_at)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(ctx: WorkspaceCtx, conversation_id: uuid.UUID, session: SessionDep) -> None:
    await delete_conversation(session, ctx, conversation_id)


@router.post("/chat/ask")
async def ask(
    request: Request,
    ctx: WorkspaceCtx,
    body: AskRequest,
    session: SessionDep,
    settings: SettingsDep,
    llm: LLMDep,
    embeddings: EmbeddingsDep,
) -> StreamingResponse:
    """Limits and lookups fail as JSON errors; after that everything arrives as SSE events."""
    prep = await prepare_ask(
        session,
        settings,
        ctx,
        embeddings,
        llm,
        body.question,
        body.conversation_id,
        body.document_ids,
    )
    return StreamingResponse(
        stream_answer(request.app.state.sessionmaker, llm, prep),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
