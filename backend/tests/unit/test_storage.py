import uuid
from pathlib import Path

import httpx
import pytest

from app.services.storage.base import StorageError
from app.services.storage.gdrive import GoogleDriveStorage
from app.services.storage.railway_volume import RailwayVolumeStorage


async def test_volume_save_get_delete(tmp_path: Path) -> None:
    store = RailwayVolumeStorage(tmp_path)
    doc_id = str(uuid.uuid4())
    key = await store.save(doc_id, b"hello", "text/plain")
    assert key == f"{doc_id[:2]}/{doc_id}"
    assert (tmp_path / key).read_bytes() == b"hello"
    assert await store.get(key) == b"hello"
    assert await store.list_keys() == [key]
    await store.delete(key)
    await store.delete(key)  # already gone: not an error
    with pytest.raises(FileNotFoundError):
        await store.get(key)
    assert await store.list_keys() == []


async def test_volume_refuses_path_tricks(tmp_path: Path) -> None:
    store = RailwayVolumeStorage(tmp_path)
    with pytest.raises(StorageError):
        await store.save("../../etc/passwd", b"x", "text/plain")
    with pytest.raises(StorageError):
        await store.get("../../../etc/passwd")


class FakeDrive:
    """Mimics the few Drive REST endpoints GoogleDriveStorage uses."""

    def __init__(self) -> None:
        self.files: dict[str, tuple[str, bytes]] = {}  # id -> (parent, content)
        self.token_calls = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://oauth2.googleapis.com/token"):
            self.token_calls += 1
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        assert request.headers["authorization"] == "Bearer tok"
        path = request.url.path
        if request.method == "POST" and path == "/upload/drive/v3/files":
            body = request.content
            boundary = request.headers["content-type"].split("boundary=")[1].encode()
            parts = body.split(b"--" + boundary)
            content = parts[2].split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n", 1)[0]
            file_id = f"drive-{len(self.files) + 1}"
            self.files[file_id] = ("folder-1", content)
            return httpx.Response(200, json={"id": file_id})
        if path == "/drive/v3/files" and request.method == "GET":
            return httpx.Response(200, json={"files": [{"id": i} for i in self.files]})
        file_id = path.rsplit("/", 1)[-1]
        if request.method == "GET":
            if file_id not in self.files:
                return httpx.Response(404, json={"error": "notFound"})
            return httpx.Response(200, content=self.files[file_id][1])
        if request.method == "DELETE":
            if self.files.pop(file_id, None) is None:
                return httpx.Response(404)
            return httpx.Response(204)
        return httpx.Response(500)


def drive_store(fake: FakeDrive) -> GoogleDriveStorage:
    http = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    return GoogleDriveStorage("cid", "secret", "refresh", "folder-1", http=http)


async def test_drive_save_get_delete_list() -> None:
    fake = FakeDrive()
    store = drive_store(fake)
    pdf = b"%PDF-1.7 binary \x00\xff content"
    key = await store.save(str(uuid.uuid4()), pdf, "application/pdf")
    assert fake.files[key] == ("folder-1", pdf)
    assert await store.get(key) == pdf
    assert await store.list_keys() == [key]
    await store.delete(key)
    await store.delete(key)  # 404 on delete is fine
    with pytest.raises(FileNotFoundError):
        await store.get(key)
    assert fake.token_calls == 1  # access token is cached


async def test_drive_token_failure_is_a_storage_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    store = GoogleDriveStorage(
        "cid",
        "secret",
        "refresh",
        "f",
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(StorageError, match="invalid_grant"):
        await store.save(str(uuid.uuid4()), b"x", "text/plain")
