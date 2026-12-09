"""Builds the storage backends from settings.

Both backends are built when configured, because existing documents are read and deleted
through their own `storage_backend`, whatever STORAGE_BACKEND says for new uploads.
"""

from app.core.config import Settings
from app.core.errors import AppError
from app.services.storage.base import StorageService
from app.services.storage.gdrive import GoogleDriveStorage
from app.services.storage.railway_volume import RailwayVolumeStorage


class StorageRegistry:
    def __init__(self, backends: dict[str, StorageService], active: str) -> None:
        self.backends = backends
        self.active_name = active

    def get(self, name: str) -> StorageService:
        backend = self.backends.get(name)
        if backend is None:
            raise AppError(
                "storage_unavailable",
                f"The {name} storage backend is not configured on the server.",
                503,
            )
        return backend

    @property
    def active(self) -> StorageService:
        return self.get(self.active_name)


def build_storage(settings: Settings) -> StorageRegistry:
    backends: dict[str, StorageService] = {
        "railway": RailwayVolumeStorage(settings.storage_path),
    }
    if settings.gdrive_configured:
        backends["gdrive"] = GoogleDriveStorage(
            client_id=settings.gdrive_client_id or "",
            client_secret=settings.gdrive_client_secret or "",
            refresh_token=settings.gdrive_refresh_token or "",
            folder_id=settings.gdrive_folder_id or "",
        )
    return StorageRegistry(backends, settings.storage_backend)
