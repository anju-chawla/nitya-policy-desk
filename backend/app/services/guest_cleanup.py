"""Guest cleanup: deletes guest workspaces whose session has been idle longer than the TTL.

Order matters: stored files are deleted first, then the workspace row (the FK cascade removes
the session, documents, chunks, conversations and messages, but never touches storage). If a
file delete fails, the workspace is left for the next run, so there are never rows without
files or files without rows.

Runs from the APScheduler job and from POST /app/open. A Postgres advisory lock makes sure two
runs (two triggers, or two replicas) never work at the same time.
"""

import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.models import Document, GuestSession, Workspace
from app.services.storage.factory import StorageRegistry

log = logging.getLogger(__name__)

# Any constant works; it only has to be the same for every run. ("guest_cl" in ASCII.)
CLEANUP_LOCK_KEY = 0x67756573745F636C
# A guest whose document is still being processed is skipped, unless it has been idle this long
# (then the ingestion is stuck and the workspace goes anyway).
STUCK_INGESTION_GRACE = timedelta(hours=1)
BATCH_SIZE = 50


@dataclass
class CleanupResult:
    ran: bool = True  # False when another run held the lock
    workspaces_deleted: int = 0
    files_deleted: int = 0
    failed_workspaces: list[uuid.UUID] = field(default_factory=list)


async def _stale_workspaces(session: AsyncSession, cutoff: datetime) -> list[uuid.UUID]:
    rows = await session.execute(
        select(GuestSession.workspace_id)
        .where(GuestSession.last_seen_at < cutoff)
        .order_by(GuestSession.last_seen_at)
        .limit(BATCH_SIZE)
    )
    return list(rows.scalars())


async def _cleanup_workspace(
    sessionmaker: async_sessionmaker[AsyncSession],
    storage: StorageRegistry,
    workspace_id: uuid.UUID,
    cutoff: datetime,
    result: CleanupResult,
) -> None:
    async with sessionmaker() as session:
        # Lock the session row and re-check it is still stale (a claim may have just run).
        guest = (
            await session.execute(
                select(GuestSession)
                .where(GuestSession.workspace_id == workspace_id)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if guest is None or guest.last_seen_at >= cutoff:
            return
        docs = list(
            (
                await session.execute(
                    select(Document).where(
                        Document.workspace_id == workspace_id, Document.is_guest.is_(True)
                    )
                )
            ).scalars()
        )
        in_flight = any(d.status in ("pending", "processing") for d in docs)
        if in_flight and guest.last_seen_at >= cutoff - STUCK_INGESTION_GRACE:
            return  # let ingestion finish first; the next run picks it up

        failed = False
        for doc in docs:
            try:
                await storage.get(doc.storage_backend).delete(doc.storage_key)
            except Exception as exc:  # StorageError or anything else: never stop the run
                failed = True
                log.warning(
                    "guest cleanup: file delete failed, will retry",
                    extra={"document_id": str(doc.id), "error": str(exc)},
                )
                continue
            # The file is gone: remove its row now, so a retry never deletes it twice.
            await session.execute(
                delete(Document).where(Document.id == doc.id, Document.is_guest.is_(True))
            )
            result.files_deleted += 1

        if failed:
            await session.commit()  # keeps the deletes that worked; workspace stays for retry
            result.failed_workspaces.append(workspace_id)
            return
        await session.execute(
            delete(Workspace).where(Workspace.id == workspace_id, Workspace.kind == "guest")
        )
        await session.commit()
        result.workspaces_deleted += 1


async def cleanup_expired_guests(
    engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    storage: StorageRegistry,
    ttl_minutes: int,
) -> CleanupResult:
    """Delete every guest workspace idle for more than ttl_minutes. Safe to run concurrently."""
    async with engine.connect() as lock_conn:
        got = (
            await lock_conn.execute(
                text("SELECT pg_try_advisory_lock(:k)"), {"k": CLEANUP_LOCK_KEY}
            )
        ).scalar_one()
        await lock_conn.commit()
        if not got:
            return CleanupResult(ran=False)
        try:
            result = CleanupResult()
            cutoff = datetime.now(UTC) - timedelta(minutes=ttl_minutes)
            seen: set[uuid.UUID] = set()
            while True:
                async with sessionmaker() as session:
                    batch = [w for w in await _stale_workspaces(session, cutoff) if w not in seen]
                if not batch:
                    break
                for workspace_id in batch:
                    seen.add(workspace_id)
                    await _cleanup_workspace(sessionmaker, storage, workspace_id, cutoff, result)
            if result.workspaces_deleted or result.failed_workspaces:
                log.info(
                    "guest cleanup done",
                    extra={
                        "workspaces_deleted": result.workspaces_deleted,
                        "files_deleted": result.files_deleted,
                        "failed": len(result.failed_workspaces),
                    },
                )
            return result
        finally:
            await lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": CLEANUP_LOCK_KEY})
            await lock_conn.commit()


class CleanupTrigger:
    """Runs cleanup for the app. From /app/open it starts at most once per minute.

    Reads engine, sessionmaker and storage from app.state when it runs (tests swap storage
    after the app is built).
    """

    def __init__(self, state: Any, ttl_minutes: int, min_interval_seconds: float = 60.0) -> None:
        self.state = state
        self.ttl_minutes = ttl_minutes
        self.min_interval_seconds = min_interval_seconds
        self._last_started: float | None = None

    def should_run(self) -> bool:
        """True (and records the start) unless a run started within the last interval."""
        now = time.monotonic()
        last = self._last_started
        if last is not None and now - last < self.min_interval_seconds:
            return False
        self._last_started = now
        return True

    async def run(self) -> CleanupResult:
        try:
            result = await cleanup_expired_guests(
                self.state.engine, self.state.sessionmaker, self.state.storage, self.ttl_minutes
            )
            usage = getattr(self.state, "usage", None)
            if usage is not None:
                usage.counts["guests_cleaned_up"] += result.workspaces_deleted
            return result
        except Exception:
            log.exception("guest cleanup failed")
            return CleanupResult(ran=False)
