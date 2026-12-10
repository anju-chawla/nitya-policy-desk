"""Rate limits: in-memory (one replica), applied as ASGI middleware to every API route.

Who is counted (docs/planning/03-api-endpoints.md, "Rate limits"):
- a logged-in user by user id (read from the JWT, no database call),
- a guest by guest session id,
- anyone else by client IP (Railway's proxy puts it in X-Real-IP / X-Forwarded-For).

Public routes that create sessions or accounts are always counted by IP, so a bot can't reset
its count by changing identity. When a limit is hit the API answers 429 `rate_limited` with
a Retry-After header, before the route runs.

Built on `limits` (the engine slowapi uses). slowapi's decorators can't reach the
fastapi-users login/register routes, so one middleware with one rule table covers everything.
"""

import json
import math
import re
import time
from dataclasses import dataclass

import jwt
from limits import RateLimitItem, parse
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_body


@dataclass(frozen=True)
class Rule:
    name: str
    method: str
    path: re.Pattern[str]  # matched against the path after API_PREFIX
    guest: str | None = None
    user: str | None = None
    ip: str | None = None  # set: always counted by IP, whoever is calling


_WS = r"/workspaces/[^/]+"
# First matching rule wins. Numbers: Anju's confirmation pending (Phase 6), see 03-api-endpoints.
RULES: tuple[Rule, ...] = (
    Rule("ask", "POST", re.compile(rf"^{_WS}/chat/ask$"), guest="5/minute", user="15/minute"),
    Rule("upload", "POST", re.compile(rf"^{_WS}/documents$"), guest="6/minute", user="10/minute"),
    Rule("invite", "POST", re.compile(rf"^{_WS}/invites$"), user="20/hour"),
    Rule("invite_token", "GET", re.compile(r"^/invites/[^/]+$"), ip="10/minute"),
    Rule("invite_accept", "POST", re.compile(r"^/invites/[^/]+/accept$"), ip="10/minute"),
    Rule("login", "POST", re.compile(r"^/auth/jwt/login$"), ip="30/minute"),
    Rule("register", "POST", re.compile(r"^/auth/register$"), ip="20/hour"),
    Rule("guest_start", "POST", re.compile(r"^/guest/sessions$"), ip="10/hour"),
    Rule("app_open", "POST", re.compile(r"^/app/open$"), ip="10/minute"),
)
DEFAULT = Rule("default", "*", re.compile(".*"), guest="60/minute", user="120/minute")
# Health checks (Railway, uptime monitors) and CORS preflights are never limited.
EXEMPT = re.compile(r"^/health$")
ANON_DEFAULT = "120/minute"  # calls with no identity on non-public routes (they get 401 anyway)


class RateLimiter:
    def __init__(self, jwt_secret: str) -> None:
        self.jwt_secret = jwt_secret
        self.storage = MemoryStorage()
        self.limiter = MovingWindowRateLimiter(self.storage)
        self._items: dict[str, RateLimitItem] = {}

    def reset(self) -> None:
        self.storage.reset()

    def _item(self, spec: str) -> RateLimitItem:
        item = self._items.get(spec)
        if item is None:
            item = self._items[spec] = parse(spec)
        return item

    def _user_id(self, headers: dict[str, str]) -> str | None:
        auth = headers.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            return None
        try:
            payload = jwt.decode(
                auth[7:],
                self.jwt_secret,
                algorithms=["HS256"],
                audience="fastapi-users:auth",
            )
        except jwt.PyJWTError:
            return None  # the route answers 401; count it by IP meanwhile
        sub = payload.get("sub")
        return str(sub) if sub else None

    @staticmethod
    def client_ip(scope: Scope, headers: dict[str, str]) -> str:
        real = headers.get("x-real-ip")
        if real:
            return real.strip()
        forwarded = headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
        client = scope.get("client")
        return str(client[0]) if client else "unknown"

    def check(self, scope: Scope, method: str, path: str, headers: dict[str, str]) -> int | None:
        """None if allowed (and counted), else seconds until the caller may retry."""
        if method == "OPTIONS" or EXEMPT.match(path):
            return None
        spec: str | None
        rule = next((r for r in RULES if r.method == method and r.path.match(path)), DEFAULT)
        if rule.ip is not None:
            spec, who = rule.ip, f"ip:{self.client_ip(scope, headers)}"
        else:
            user_id = self._user_id(headers)
            guest_id = headers.get("x-guest-session-id")
            if user_id is not None:
                spec, who = rule.user, f"user:{user_id}"
            elif guest_id:
                spec, who = rule.guest, f"guest:{guest_id[:64]}"
            else:
                spec, who = ANON_DEFAULT, f"ip:{self.client_ip(scope, headers)}"
            if spec is None:  # e.g. guests on a users-only route: the route answers 403
                return None
        item = self._item(spec)
        if self.limiter.hit(item, rule.name, who):
            return None
        reset_at, _ = self.limiter.get_window_stats(item, rule.name, who)
        return max(1, math.ceil(reset_at - time.time()))


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp, limiter: RateLimiter, api_prefix: str) -> None:
        self.app = app
        self.limiter = limiter
        self.api_prefix = api_prefix.rstrip("/")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path: str = scope["path"]
        if not path.startswith(self.api_prefix + "/"):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        retry_after = self.limiter.check(
            scope, scope["method"], path[len(self.api_prefix) :], headers
        )
        if retry_after is None:
            await self.app(scope, receive, send)
            return
        unit = "second" if retry_after == 1 else "seconds"
        body = json.dumps(
            error_body(
                "rate_limited", f"Slow down, try again in {retry_after} {unit}.", retry_after
            )
        ).encode()
        start: Message = {
            "type": "http.response.start",
            "status": 429,
            "headers": [
                (b"content-type", b"application/json"),
                (b"retry-after", str(retry_after).encode()),
                (b"content-length", str(len(body)).encode()),
            ],
        }
        await send(start)
        await send({"type": "http.response.body", "body": body})
