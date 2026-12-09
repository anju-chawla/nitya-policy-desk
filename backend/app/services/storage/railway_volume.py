import asyncio
import re
from pathlib import Path

from app.services.storage.base import StorageError

_SAFE_NAME = re.compile(r"^[0-9a-f-]{36}$")


class RailwayVolumeStorage:
    """Files on a mounted volume: <root>/<first 2 chars>/<document id>."""

    name = "railway"

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        parts = key.split("/")
        if len(parts) != 2 or not _SAFE_NAME.match(parts[1]) or parts[0] != parts[1][:2]:
            raise StorageError(f"invalid storage key {key!r}")
        return self.root / parts[0] / parts[1]

    async def save(self, name: str, data: bytes, mime_type: str) -> str:
        if not _SAFE_NAME.match(name):
            raise StorageError(f"invalid file name {name!r}")
        key = f"{name[:2]}/{name}"
        path = self._path(key)

        def write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(path)  # atomic: never leaves a half-written file under the real name

        try:
            await asyncio.to_thread(write)
        except OSError as exc:
            raise StorageError(f"volume write failed: {exc}") from exc
        return key

    async def get(self, key: str) -> bytes:
        return await asyncio.to_thread(self._path(key).read_bytes)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, missing_ok=True)

    async def list_keys(self) -> list[str]:
        def scan() -> list[str]:
            if not self.root.exists():
                return []
            return sorted(
                f"{p.parent.name}/{p.name}"
                for p in self.root.glob("*/*")
                if p.is_file() and _SAFE_NAME.match(p.name)
            )

        return await asyncio.to_thread(scan)
