#!/usr/bin/env python3
"""Live smoke test for a deployed ai-ask-docs (standard library only).

Usage:
    python scripts/smoke_test.py --base-url https://<api>.up.railway.app --phase 0 \
        [--frontend-url https://<site>.vercel.app] [--json]

Runs the checks for every phase up to --phase and exits non-zero if any fail.
Later phases add their checks here (register, upload, ask, ...).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass
class Result:
    phase: int
    name: str
    ok: bool
    detail: str
    ms: int


@dataclass
class Ctx:
    api: str  # e.g. https://x.up.railway.app/api/v1
    frontend: str | None
    min_pgvector: tuple[int, ...]
    results: list[Result] = field(default_factory=list)


def request(
    method: str, url: str, headers: dict[str, str] | None = None
) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, method=method, headers=headers or {})  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as err:
        return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read()


def check(ctx: Ctx, phase: int, name: str, fn: Callable[[], str]) -> None:
    start = time.monotonic()
    try:
        detail, ok = fn(), True
    except Exception as exc:  # report every failure, keep going
        detail, ok = f"{type(exc).__name__}: {exc}", False
    ctx.results.append(Result(phase, name, ok, detail, int((time.monotonic() - start) * 1000)))


def version_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in v.split(".") if p.isdigit())


# ---------------------------------------------------------------- Phase 0


def phase0(ctx: Ctx) -> None:
    def health() -> str:
        status, _, body = request("GET", f"{ctx.api}/health")
        data = json.loads(body)
        assert status == 200, f"HTTP {status}: {data}"
        assert data["status"] == "ok" and data["db"] == "ok", data
        pgv = data["pgvector"]
        assert pgv and version_tuple(pgv) >= ctx.min_pgvector, (
            f"pgvector {pgv} < required {'.'.join(map(str, ctx.min_pgvector))}"
        )
        return f"db ok, pgvector {pgv}, storage {data['storage_backend']}"

    check(ctx, 0, "API /health is ok with pgvector", health)

    def cors_rejects_other_origin() -> str:
        _, headers, _ = request(
            "OPTIONS",
            f"{ctx.api}/health",
            {"Origin": "https://not-allowed.example.com", "Access-Control-Request-Method": "GET"},
        )
        assert "access-control-allow-origin" not in headers, "foreign origin was allowed"
        return "foreign origin refused"

    check(ctx, 0, "CORS refuses other origins", cors_rejects_other_origin)

    if ctx.frontend:
        origin = ctx.frontend.rstrip("/")

        def cors_allows_frontend() -> str:
            status, headers, _ = request(
                "OPTIONS",
                f"{ctx.api}/health",
                {"Origin": origin, "Access-Control-Request-Method": "GET"},
            )
            assert headers.get("access-control-allow-origin") == origin, (
                f"HTTP {status}, allow-origin={headers.get('access-control-allow-origin')}"
            )
            return f"{origin} allowed"

        check(ctx, 0, "CORS allows the frontend", cors_allows_frontend)

        def frontend_loads() -> str:
            status, _, body = request("GET", origin + "/")
            assert status == 200, f"HTTP {status}"
            assert b"ai-ask-docs" in body, "page doesn't mention ai-ask-docs"
            return "200, page rendered"

        check(ctx, 0, "Frontend page loads", frontend_loads)


PHASES: list[Callable[[Ctx], None]] = [phase0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-url", required=True, help="backend root URL (no /api/v1)")
    parser.add_argument("--frontend-url", help="deployed frontend URL")
    parser.add_argument("--phase", type=int, default=len(PHASES) - 1)
    parser.add_argument("--min-pgvector", default="0.8.0")
    parser.add_argument("--json", action="store_true", help="print results as JSON")
    args = parser.parse_args()

    if args.phase >= len(PHASES):
        parser.error(f"checks exist for phases 0..{len(PHASES) - 1}")
    ctx = Ctx(
        api=args.base_url.rstrip("/") + "/api/v1",
        frontend=args.frontend_url,
        min_pgvector=version_tuple(args.min_pgvector),
    )
    for run in PHASES[: args.phase + 1]:
        run(ctx)

    failed = [r for r in ctx.results if not r.ok]
    if args.json:
        print(json.dumps([r.__dict__ for r in ctx.results], indent=2))
    else:
        for r in ctx.results:
            print(f"{'PASS' if r.ok else 'FAIL'}  [P{r.phase}] {r.name}  ({r.ms} ms)  {r.detail}")
        print(f"\n{len(ctx.results) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
