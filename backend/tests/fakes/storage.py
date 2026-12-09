from app.services.storage.base import StorageError


class InMemoryStorage:
    """Keeps files in a dict. Used by tests in place of Drive and the volume."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.files: dict[str, bytes] = {}
        self.fail_next_save = False

    async def save(self, name: str, data: bytes, mime_type: str) -> str:
        if self.fail_next_save:
            self.fail_next_save = False
            raise StorageError("simulated storage outage")
        key = f"{self.name}-{name}"
        self.files[key] = data
        return key

    async def get(self, key: str) -> bytes:
        if key not in self.files:
            raise FileNotFoundError(key)
        return self.files[key]

    async def delete(self, key: str) -> None:
        self.files.pop(key, None)

    async def list_keys(self) -> list[str]:
        return sorted(self.files)
