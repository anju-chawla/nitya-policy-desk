from typing import Protocol


class StorageError(Exception):
    """A storage backend failed (network, quota, missing configuration)."""


class StorageService(Protocol):
    """Stores file bytes. Keys are opaque and returned by save()."""

    name: str

    async def save(self, name: str, data: bytes, mime_type: str) -> str:
        """Store data under a new file called `name` (the document id); return its storage key."""
        ...

    async def get(self, key: str) -> bytes:
        """Return the file's bytes. Raises FileNotFoundError if it doesn't exist."""
        ...

    async def delete(self, key: str) -> None:
        """Delete the file. A file that is already gone is not an error."""
        ...

    async def list_keys(self) -> list[str]:
        """Every key this backend holds (used by migrate_storage.py --verify)."""
        ...
