"""Move stored files between backends, and find files and rows that don't match.

Used by scripts/migrate_storage.py. Safe to re-run: documents already on the target are
skipped, and each document is switched over only after its copy is read back and its
sha256 matches.
"""

import hashlib
import logging
from dataclasses import dataclass, field

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Document
from app.services.storage.base import StorageError
from app.services.storage.factory import StorageRegistry

log = logging.getLogger(__name__)


@dataclass
class MigrationReport:
    moved: list[str] = field(default_factory=list)
    would_move: list[str] = field(default_factory=list)
    already_there: int = 0
    failed: dict[str, str] = field(default_factory=dict)


@dataclass
class VerifyReport:
    orphans: dict[str, list[str]] = field(default_factory=dict)  # backend -> keys without a row
    missing: list[str] = field(default_factory=list)  # document ids whose file is gone

    @property
    def ok(self) -> bool:
        return not self.missing and not any(self.orphans.values())


async def migrate(
    sessionmaker: async_sessionmaker[AsyncSession],
    storage: StorageRegistry,
    target: str,
    *,
    dry_run: bool,
) -> MigrationReport:
    report = MigrationReport()
    dest = storage.get(target)
    async with sessionmaker() as session:
        docs = list(
            (await session.execute(select(Document).order_by(Document.created_at))).scalars()
        )
    for doc in docs:
        if doc.storage_backend == target:
            report.already_there += 1
            continue
        label = f"{doc.id} ({doc.filename})"
        if dry_run:
            report.would_move.append(label)
            continue
        source = storage.get(doc.storage_backend)
        try:
            data = await source.get(doc.storage_key)
            if hashlib.sha256(data).hexdigest() != doc.sha256:
                raise StorageError("source file doesn't match its recorded sha256")
            new_key = await dest.save(str(doc.id), data, doc.mime_type)
            if hashlib.sha256(await dest.get(new_key)).hexdigest() != doc.sha256:
                await dest.delete(new_key)
                raise StorageError("copy on the target doesn't match the sha256")
        except (StorageError, FileNotFoundError) as exc:
            report.failed[label] = str(exc) or type(exc).__name__
            continue
        async with sessionmaker() as session:
            # Only switch if nobody changed or deleted the row meanwhile.
            result = await session.execute(
                update(Document)
                .where(Document.id == doc.id, Document.storage_key == doc.storage_key)
                .values(storage_backend=target, storage_key=new_key)
            )
            await session.commit()
        if result.rowcount != 1:  # type: ignore[attr-defined]
            await dest.delete(new_key)
            report.failed[label] = "document changed during the move; left as it was"
            continue
        await source.delete(doc.storage_key)
        report.moved.append(label)
    return report


async def verify(
    sessionmaker: async_sessionmaker[AsyncSession], storage: StorageRegistry
) -> VerifyReport:
    report = VerifyReport()
    async with sessionmaker() as session:
        rows = (
            await session.execute(
                select(Document.id, Document.storage_backend, Document.storage_key)
            )
        ).all()
    for name, backend in storage.backends.items():
        expected = {key for _, b, key in rows if b == name}
        held = set(await backend.list_keys())
        report.orphans[name] = sorted(held - expected)
        report.missing.extend(
            str(doc_id) for doc_id, b, key in rows if b == name and key not in held
        )
    configured = set(storage.backends)
    report.missing.extend(
        f"{doc_id} (backend {b} not configured)" for doc_id, b, _ in rows if b not in configured
    )
    return report
