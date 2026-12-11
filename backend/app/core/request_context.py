"""Request ids and usage counters.

Every request gets an id (the caller's `X-Request-Id`, or a new one). It is sent back in the
`X-Request-Id` response header and added to every log line written while the request runs,
so one user's problem can be found in Railway's logs. The middleware also counts requests,
questions, uploads and rate-limited calls since the process started (shown on /health).
"""

import logging
import re
import time
import uuid
from collections import Counter
from contextvars import ContextVar

from starlette.types import ASGIApp, Message, Receive, Scope, Send

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_ASK = re.compile(r"/workspaces/[^/]+/chat/ask$")
_UPLOAD = re.compile(r"/workspaces/[^/]+/documents$")


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


class Usage:
    """In-memory counters since the process started (reset on every deploy or restart)."""

    def __init__(self) -> None:
        self.started = time.monotonic()
        self.counts: Counter[str] = Counter()

    def snapshot(self) -> dict[str, int]:
        keys = ("requests", "questions", "uploads", "rate_limited", "guests_cleaned_up")
        return {"uptime_seconds": int(time.monotonic() - self.started)} | {
            k: self.counts[k] for k in keys
        }


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp, usage: Usage) -> None:
        self.app = app
        self.usage = usage

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = next(
            (v.decode("latin-1") for k, v in scope["headers"] if k == b"x-request-id"), ""
        )
        rid = incoming if _SAFE_ID.match(incoming) else uuid.uuid4().hex[:16]
        token = request_id_var.set(rid)
        method, path = scope["method"], scope["path"]

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), (b"x-request-id", rid.encode())]
                status = message["status"]
                if method != "OPTIONS":
                    self.usage.counts["requests"] += 1
                if status == 429:
                    self.usage.counts["rate_limited"] += 1
                elif method == "POST" and status < 300:
                    if _ASK.search(path):
                        self.usage.counts["questions"] += 1
                    elif _UPLOAD.search(path):
                        self.usage.counts["uploads"] += 1
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            request_id_var.reset(token)
