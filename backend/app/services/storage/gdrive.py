"""Google Drive storage over the REST API (httpx), scope drive.file.

No Google SDK: it keeps the backend small (512 MB limit) and fully async.
The app acts as the owner's account through a refresh token from scripts/gdrive_auth.py,
and only sees files and folders it created itself (drive.file).
"""

import asyncio
import json
import time
import uuid

import httpx

from app.services.storage.base import StorageError

TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 (a URL, not a secret)
API = "https://www.googleapis.com/drive/v3"
UPLOAD_API = "https://www.googleapis.com/upload/drive/v3"


class GoogleDriveStorage:
    name = "gdrive"

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        folder_id: str,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self.folder_id = folder_id
        self._http = http or httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))
        self._token: str | None = None
        self._token_expires = 0.0
        self._lock = asyncio.Lock()

    async def _access_token(self) -> str:
        async with self._lock:
            if self._token and time.monotonic() < self._token_expires - 60:
                return self._token
            resp = await self._http.post(
                TOKEN_URL,
                data={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "refresh_token": self._refresh_token,
                    "grant_type": "refresh_token",
                },
            )
            if resp.status_code != 200:
                # invalid_grant usually means the consent screen is still in "Testing"
                # (tokens expire after 7 days) or the token was revoked.
                raise StorageError(f"Google token refresh failed: {resp.status_code} {resp.text}")
            body = resp.json()
            self._token = str(body["access_token"])
            self._token_expires = time.monotonic() + float(body.get("expires_in", 3600))
            return self._token

    async def _request(self, method: str, url: str, **kwargs: object) -> httpx.Response:
        token = await self._access_token()
        headers = {"Authorization": f"Bearer {token}"}
        try:
            resp = await self._http.request(method, url, headers=headers, **kwargs)  # type: ignore[arg-type]
        except httpx.HTTPError as exc:
            raise StorageError(f"Google Drive unreachable: {exc}") from exc
        return resp

    async def save(self, name: str, data: bytes, mime_type: str) -> str:
        boundary = f"aad-{uuid.uuid4().hex}"
        metadata = json.dumps({"name": name, "parents": [self.folder_id]})
        body = (
            (
                f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                f"{metadata}\r\n--{boundary}\r\nContent-Type: {mime_type}\r\n\r\n"
            ).encode()
            + data
            + f"\r\n--{boundary}--\r\n".encode()
        )
        return await self._upload(body, boundary)

    async def _upload(self, body: bytes, boundary: str) -> str:
        token = await self._access_token()
        try:
            resp = await self._http.post(
                f"{UPLOAD_API}/files",
                params={"uploadType": "multipart", "fields": "id"},
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": f"multipart/related; boundary={boundary}",
                },
                content=body,
            )
        except httpx.HTTPError as exc:
            raise StorageError(f"Google Drive unreachable: {exc}") from exc
        if resp.status_code != 200:
            raise StorageError(f"Drive upload failed: {resp.status_code} {resp.text[:300]}")
        return str(resp.json()["id"])

    async def get(self, key: str) -> bytes:
        resp = await self._request("GET", f"{API}/files/{key}", params={"alt": "media"})
        if resp.status_code == 404:
            raise FileNotFoundError(key)
        if resp.status_code != 200:
            raise StorageError(f"Drive download failed: {resp.status_code} {resp.text[:300]}")
        return resp.content

    async def delete(self, key: str) -> None:
        resp = await self._request("DELETE", f"{API}/files/{key}")
        if resp.status_code not in (204, 200, 404):
            raise StorageError(f"Drive delete failed: {resp.status_code} {resp.text[:300]}")

    async def list_keys(self) -> list[str]:
        keys: list[str] = []
        page_token: str | None = None
        while True:
            params = {
                "q": f"'{self.folder_id}' in parents and trashed = false",
                "fields": "nextPageToken, files(id)",
                "pageSize": "1000",
            }
            if page_token:
                params["pageToken"] = page_token
            resp = await self._request("GET", f"{API}/files", params=params)
            if resp.status_code != 200:
                raise StorageError(f"Drive list failed: {resp.status_code} {resp.text[:300]}")
            body = resp.json()
            keys.extend(str(f["id"]) for f in body.get("files", []))
            page_token = body.get("nextPageToken")
            if not page_token:
                return keys

    async def aclose(self) -> None:
        await self._http.aclose()
