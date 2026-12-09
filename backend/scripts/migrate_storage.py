#!/usr/bin/env python3
"""Move stored files between Google Drive and the Railway volume, or check them.

    uv run python scripts/migrate_storage.py --to railway --dry-run   # list what would move
    uv run python scripts/migrate_storage.py --to railway             # move them
    uv run python scripts/migrate_storage.py --verify                 # orphans / missing files

Uses the same environment variables as the backend (DATABASE_URL, STORAGE_PATH, GDRIVE_*).
Run it where both backends are reachable, e.g. `railway run` or a Railway shell.
Changing STORAGE_BACKEND alone never moves files: old documents keep working from where they are.
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # so `app` imports work

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.db.session import create_engine
from app.services.storage.factory import build_storage
from app.services.storage.migrate import migrate, verify


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    engine = create_engine(settings.database_url)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    storage = build_storage(settings)
    try:
        if args.verify:
            report = await verify(sessionmaker, storage)
            for backend, keys in report.orphans.items():
                print(f"{backend}: {len(keys)} orphan file(s) with no document row")
                for key in keys:
                    print(f"  orphan  {key}")
            for doc in report.missing:
                print(f"  missing file for document {doc}")
            print("OK" if report.ok else "PROBLEMS FOUND")
            return 0 if report.ok else 1

        result = await migrate(sessionmaker, storage, args.to, dry_run=args.dry_run)
        for label in result.would_move:
            print(f"would move  {label}")
        for label in result.moved:
            print(f"moved       {label}")
        for label, error in result.failed.items():
            print(f"FAILED      {label}: {error}")
        verb = "would move" if args.dry_run else "moved"
        count = len(result.would_move) if args.dry_run else len(result.moved)
        failed = len(result.failed)
        print(f"\n{count} {verb}, {result.already_there} already on {args.to}, {failed} failed")
        return 1 if result.failed else 0
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--to", choices=["gdrive", "railway"])
    group.add_argument("--verify", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
