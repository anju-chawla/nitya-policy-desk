"""Private chat history and the ask flow (retrieve → prompt → stream → save).

Conversations and messages are filtered by workspace AND by the caller (user_id, or the guest
workspace for a guest), so members of a shared workspace never see each other's chats.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import ColumnElement, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AppError
from app.models import Conversation, Document, GuestSession, Message
from app.services.answer import NO_ANSWER, build_messages, citation_of, validate_citations
from app.services.embeddings import EmbeddingClient, EmbeddingError
from app.services.llm import LLMClient, LLMError, StreamResult
from app.services.retrieval import Source, search

if TYPE_CHECKING:
    from app.api.deps import WorkspaceContext

log = logging.getLogger(__name__)

PING_SECONDS = 15.0
TITLE_CHARS = 80


def _mine(ctx: WorkspaceContext) -> ColumnElement[bool]:
    """This workspace, this partition, and only the caller's own conversations."""
    owner = (
        Conversation.user_id.is_(None)
        if ctx.user_id is None
        else Conversation.user_id == ctx.user_id
    )
    return (
        (Conversation.workspace_id == ctx.workspace_id)
        & (Conversation.is_guest == ctx.is_guest)
        & owner
    )


async def list_conversations(
    session: AsyncSession, ctx: WorkspaceContext, limit: int, cursor: str | None
) -> tuple[list[Conversation], str | None]:
    stmt = select(Conversation).where(_mine(ctx))
    if cursor:
        try:
            ts, cid = base64.urlsafe_b64decode(cursor.encode()).decode().split("|", 1)
            when, last_id = datetime.fromisoformat(ts), uuid.UUID(cid)
        except (ValueError, binascii.Error) as exc:
            raise AppError("bad_request", "Invalid cursor.", 400) from exc
        stmt = stmt.where(
            (Conversation.updated_at < when)
            | ((Conversation.updated_at == when) & (Conversation.id < last_id))
        )
    rows = list(
        (
            await session.execute(
                stmt.order_by(Conversation.updated_at.desc(), Conversation.id.desc()).limit(
                    limit + 1
                )
            )
        ).scalars()
    )
    next_cursor = None
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1]
        raw = f"{last.updated_at.isoformat()}|{last.id}"
        next_cursor = base64.urlsafe_b64encode(raw.encode()).decode()  # safe in a URL
    return rows, next_cursor


async def get_conversation(
    session: AsyncSession, ctx: WorkspaceContext, conversation_id: uuid.UUID
) -> Conversation:
    conv = (
        await session.execute(
            select(Conversation).where(_mine(ctx), Conversation.id == conversation_id)
        )
    ).scalar_one_or_none()
    if conv is None:
        raise AppError("not_found", "Conversation not found.", 404)
    return conv


async def list_messages(session: AsyncSession, conv: Conversation) -> list[Message]:
    return list(
        (
            await session.execute(
                select(Message)
                .where(Message.is_guest == conv.is_guest, Message.conversation_id == conv.id)
                .order_by(Message.created_at, Message.role.desc())  # user before assistant
            )
        ).scalars()
    )


async def rename_conversation(
    session: AsyncSession, ctx: WorkspaceContext, conversation_id: uuid.UUID, title: str
) -> Conversation:
    conv = await get_conversation(session, ctx, conversation_id)
    conv.title = title[:200]
    await session.commit()
    await session.refresh(conv)
    return conv


async def delete_conversation(
    session: AsyncSession, ctx: WorkspaceContext, conversation_id: uuid.UUID
) -> None:
    conv = await get_conversation(session, ctx, conversation_id)
    await session.execute(delete(Conversation).where(_mine(ctx), Conversation.id == conv.id))
    await session.commit()


# --- asking ---------------------------------------------------------------------------------


@dataclass
class PreparedAsk:
    """Everything decided before the stream starts (errors before this are plain JSON)."""

    conversation_id: uuid.UUID
    is_guest: bool
    assistant_id: uuid.UUID
    sources: list[Source]
    messages: list[dict[str, str]] = field(default_factory=list)
    questions_remaining: int | None = None


async def _check_documents(
    session: AsyncSession, ctx: WorkspaceContext, document_ids: list[uuid.UUID] | None
) -> bool:
    """True when at least one ready document is in scope. Unknown ids → 404, unready → 409."""
    scope = (Document.workspace_id == ctx.workspace_id) & (Document.is_guest == ctx.is_guest)
    if document_ids:
        rows = (
            await session.execute(
                select(Document.id, Document.status).where(scope, Document.id.in_(document_ids))
            )
        ).all()
        if len(rows) != len(set(document_ids)):
            raise AppError("not_found", "Document not found.", 404)
        if any(status != "ready" for _, status in rows):
            raise AppError(
                "document_not_ready", "That document is still processing or failed.", 409
            )
        return True
    count = (
        await session.execute(
            select(func.count()).select_from(Document).where(scope, Document.status == "ready")
        )
    ).scalar_one()
    return bool(count)


async def _count_guest_question(
    session: AsyncSession, settings: Settings, ctx: WorkspaceContext
) -> int | None:
    """Atomically use one of the guest's questions. Returns how many remain (None for users)."""
    if ctx.guest_session_id is None:
        return None
    used = (
        await session.execute(
            update(GuestSession)
            .where(
                GuestSession.id == ctx.guest_session_id,
                GuestSession.question_count < settings.guest_max_questions,
            )
            .values(question_count=GuestSession.question_count + 1)
            .returning(GuestSession.question_count)
        )
    ).scalar_one_or_none()
    if used is None:
        await session.rollback()
        raise AppError(
            "guest_question_limit",
            f"Guests can ask {settings.guest_max_questions} questions. "
            "Create a free account to keep going.",
            429,
        )
    return settings.guest_max_questions - used


async def prepare_ask(
    session: AsyncSession,
    settings: Settings,
    ctx: WorkspaceContext,
    embeddings: EmbeddingClient | None,
    llm: LLMClient | None,
    question: str,
    conversation_id: uuid.UUID | None,
    document_ids: list[uuid.UUID] | None,
) -> PreparedAsk:
    conv = await get_conversation(session, ctx, conversation_id) if conversation_id else None
    has_documents = await _check_documents(session, ctx, document_ids)

    sources: list[Source] = []
    if has_documents:
        if llm is None:
            raise AppError("llm_unavailable", "Answering isn't set up on the server yet.", 503)
        if embeddings is None:
            raise AppError("embedding_unavailable", "Search isn't set up on the server yet.", 503)
        try:
            query = await embeddings.embed_query(question)
        except EmbeddingError as exc:
            raise AppError(
                "embedding_unavailable", "Search is busy right now. Please try again.", 503
            ) from exc
        sources = await search(session, ctx, query, settings.retrieval_top_k, document_ids)

    history: list[tuple[str, str]] = []
    if conv is not None:
        history = [
            (m.role, m.content)
            for m in await list_messages(session, conv)
            if m.status == "complete" and m.content
        ]

    remaining = await _count_guest_question(session, settings, ctx)
    if conv is None:
        conv = Conversation(
            workspace_id=ctx.workspace_id,
            user_id=ctx.user_id,
            is_guest=ctx.is_guest,
            title=question[:TITLE_CHARS],
        )
        session.add(conv)
        await session.flush()
    session.add(
        Message(
            is_guest=ctx.is_guest,  # copied from the workspace
            conversation_id=conv.id,
            role="user",
            content=question,
            citations=[],
            status="complete",
        )
    )
    conv.updated_at = datetime.now(UTC)
    await session.commit()
    return PreparedAsk(
        conversation_id=conv.id,
        is_guest=ctx.is_guest,
        assistant_id=uuid.uuid4(),
        sources=sources,
        messages=build_messages(question, sources, history) if sources else [],
        questions_remaining=remaining,
    )


def sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


async def _save_answer(
    sessionmaker: async_sessionmaker[AsyncSession],
    prep: PreparedAsk,
    content: str,
    citations: list[dict[str, Any]],
    status: str,
    result: StreamResult,
    latency_ms: int,
) -> None:
    async with sessionmaker() as session:
        session.add(
            Message(
                id=prep.assistant_id,
                is_guest=prep.is_guest,
                conversation_id=prep.conversation_id,
                role="assistant",
                content=content,
                citations=citations,
                status=status,
                provider=result.provider or None,
                model=result.model or None,
                prompt_tokens=result.usage.prompt_tokens,
                completion_tokens=result.usage.completion_tokens,
                latency_ms=latency_ms,
            )
        )
        await session.execute(
            update(Conversation)
            .where(Conversation.id == prep.conversation_id)
            .values(updated_at=datetime.now(UTC))
        )
        await session.commit()


async def stream_answer(
    sessionmaker: async_sessionmaker[AsyncSession],
    llm: LLMClient | None,
    prep: PreparedAsk,
    ping_seconds: float = PING_SECONDS,
) -> AsyncIterator[bytes]:
    """SSE: meta → sources → token… → done (or error). A ': ping' comment every 15 s."""
    queue: asyncio.Queue[bytes | None] = asyncio.Queue()
    result = StreamResult()
    if llm is not None and prep.sources:
        result.provider, result.model = llm.primary.name, llm.primary.model

    async def produce() -> None:
        started = time.monotonic()
        parts: list[str] = []
        status = "complete"
        citations: list[dict[str, Any]] = []
        try:
            await queue.put(
                sse(
                    "meta",
                    {
                        "conversation_id": str(prep.conversation_id),
                        "message_id": str(prep.assistant_id),
                        "provider": result.provider or None,
                        "model": result.model or None,
                    },
                )
            )
            await queue.put(
                sse(
                    "sources",
                    {
                        "sources": [
                            {
                                **citation_of(s),
                                "distance": round(s.distance, 4),
                            }
                            for s in prep.sources
                        ]
                    },
                )
            )
            if not prep.sources or llm is None:
                parts.append(NO_ANSWER)  # nothing to search: no LLM call
                await queue.put(sse("token", {"text": NO_ANSWER}))
            else:
                async for text in llm.stream(prep.messages, result):
                    parts.append(text)
                    await queue.put(sse("token", {"text": text}))
                if not "".join(parts).strip():
                    parts = [NO_ANSWER]
                    await queue.put(sse("token", {"text": NO_ANSWER}))
            answer = "".join(parts)
            citations = validate_citations(answer, prep.sources)
            await queue.put(
                sse(
                    "done",
                    {
                        "citations": citations,
                        "usage": {
                            "prompt_tokens": result.usage.prompt_tokens,
                            "completion_tokens": result.usage.completion_tokens,
                        },
                        "provider": result.provider or None,
                        "model": result.model or None,
                        "questions_remaining": prep.questions_remaining,
                    },
                )
            )
        except asyncio.CancelledError:
            status = "partial" if parts else "error"  # the client went away mid-answer
            raise
        except LLMError as exc:
            status = "partial" if parts else "error"
            await queue.put(
                sse(
                    "error",
                    {
                        "code": exc.code,
                        "message": exc.message,
                        "retry_after": exc.retry_after,
                        "attempts": exc.attempts,
                    },
                )
            )
        except Exception:
            log.exception("ask stream failed")
            status = "partial" if parts else "error"
            await queue.put(
                sse("error", {"code": "internal_error", "message": "Something went wrong."})
            )
        finally:
            answer = "".join(parts)
            await asyncio.shield(
                _save_answer(
                    sessionmaker,
                    prep,
                    answer,
                    citations if status == "complete" else validate_citations(answer, prep.sources),
                    status,
                    result,
                    int((time.monotonic() - started) * 1000),
                )
            )
            await queue.put(None)

    task = asyncio.create_task(produce())
    try:
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=ping_seconds)
            except TimeoutError:
                yield b": ping\n\n"
                continue
            if item is None:
                break
            yield item
    finally:
        if not task.done():
            task.cancel()  # the client went away; produce() still saves what it has
            await asyncio.gather(task, return_exceptions=True)
