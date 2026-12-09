#!/usr/bin/env python3
"""Live smoke test for a deployed Nitya Policy Docs (standard library only).

Usage:
    python scripts/smoke_test.py --base-url https://<api>.up.railway.app --phase 0 \
        [--frontend-url https://<site>.vercel.app] [--long-pdf path/to/30-pages.pdf] [--json]

Runs the checks for every phase up to --phase and exits non-zero if any fail.
Phase 1 creates a throwaway account (smoke+<random>@example.com) and deletes it again.
Phase 2 uploads to whichever STORAGE_BACKEND is live, then deletes what it uploaded.
Phase 3 uploads a text PDF and a scanned (text-free) PDF and waits for processing. With
--long-pdf it times that file instead of a generated 40-page one (memory: Railway Metrics).
Later phases add their checks here (ask, ...).
"""

from __future__ import annotations

import argparse
import json
import secrets
import sys
import time
import urllib.error
import urllib.parse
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
    long_pdf: str | None = None
    results: list[Result] = field(default_factory=list)


def request(
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    *,
    json_body: object | None = None,
    form: dict[str, str] | None = None,
    file: tuple[str, bytes] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    headers = dict(headers or {})
    data: bytes | None = None
    if file is not None:
        boundary = f"smoke{secrets.token_hex(8)}"
        name, content = file
        data = (
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n"
            ).encode()
            + content
            + f"\r\n--{boundary}--\r\n".encode()
        )
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif json_body is not None:
        data = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    elif form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)  # noqa: S310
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
            assert b"Nitya Policy Docs" in body, "page doesn't mention Nitya Policy Docs"
            return "200, page rendered"

        check(ctx, 0, "Frontend page loads", frontend_loads)


# ---------------------------------------------------------------- Phase 1


def expect(status: int, body: bytes, wanted: int) -> dict[str, object]:
    data: dict[str, object] = json.loads(body) if body else {}
    assert status == wanted, f"HTTP {status} (wanted {wanted}): {data}"
    return data


def phase1(ctx: Ctx) -> None:
    tag = secrets.token_hex(4)
    email = f"smoke+{tag}@example.com"
    password = f"smoke-{secrets.token_urlsafe(12)}"
    state: dict[str, str] = {}

    def auth() -> dict[str, str]:
        return {"Authorization": f"Bearer {state['token']}"}

    def register() -> str:
        status, _, body = request(
            "POST",
            f"{ctx.api}/auth/register",
            json_body={"email": email, "password": password, "display_name": f"Smoke {tag}"},
        )
        data = expect(status, body, 201)
        assert data.get("personal_workspace_id"), data
        state["personal"] = str(data["personal_workspace_id"])
        return email

    def login() -> str:
        status, _, body = request(
            "POST", f"{ctx.api}/auth/jwt/login", form={"username": email, "password": password}
        )
        state["token"] = str(expect(status, body, 200)["access_token"])
        status, _, body = request("GET", f"{ctx.api}/users/me", auth())
        assert expect(status, body, 200)["email"] == email
        return "token works on /users/me"

    def protected_without_token() -> str:
        status, _, body = request("GET", f"{ctx.api}/users/me")
        expect(status, body, 401)
        status, _, body = request(
            "POST", f"{ctx.api}/auth/jwt/login", form={"username": email, "password": "wrong-pw-1"}
        )
        expect(status, body, 401)
        return "no token → 401, wrong password → 401"

    def list_workspaces() -> str:
        status, _, body = request("GET", f"{ctx.api}/workspaces", auth())
        items = expect(status, body, 200)["items"]
        assert isinstance(items, list)
        assert [(w["kind"], w["role"]) for w in items] == [("personal", "owner")], items
        assert items[0]["name"] == f"Smoke {tag}'s workspace", items
        return f"one personal workspace: {items[0]['name']}"

    def team_lifecycle() -> str:
        status, _, body = request(
            "POST", f"{ctx.api}/workspaces", auth(), json_body={"name": f"Smoke team {tag}"}
        )
        team = str(expect(status, body, 201)["id"])
        status, _, body = request(
            "PATCH", f"{ctx.api}/workspaces/{team}", auth(), json_body={"name": "Renamed"}
        )
        assert expect(status, body, 200)["name"] == "Renamed"
        status, _, body = request("DELETE", f"{ctx.api}/workspaces/{state['personal']}", auth())
        expect(status, body, 400)
        status, _, body = request("DELETE", f"{ctx.api}/workspaces/{team}", auth())
        expect(status, body, 204)
        status, _, body = request("GET", f"{ctx.api}/workspaces/{team}", auth())
        expect(status, body, 404)
        return "create → rename → delete; personal workspace can't be deleted"

    def delete_account() -> str:
        status, _, body = request("DELETE", f"{ctx.api}/users/me", auth())
        expect(status, body, 204)
        status, _, body = request(
            "POST", f"{ctx.api}/auth/jwt/login", form={"username": email, "password": password}
        )
        expect(status, body, 401)
        return "test account deleted"

    def guest() -> str:
        status, _, body = request("POST", f"{ctx.api}/guest/sessions")
        data = expect(status, body, 201)
        headers = {"X-Guest-Session-Id": str(data["guest_session_id"])}
        status, _, body = request("POST", f"{ctx.api}/guest/heartbeat", headers)
        expect(status, body, 204)
        status, _, body = request("GET", f"{ctx.api}/workspaces/{data['workspace_id']}", headers)
        assert expect(status, body, 200)["kind"] == "guest"
        status, _, body = request("GET", f"{ctx.api}/workspaces/{state['personal']}", headers)
        expect(status, body, 404)
        return "guest session + heartbeat; other workspaces → 404"

    check(ctx, 1, "Register creates a personal workspace", register)
    check(ctx, 1, "Login returns a working token", login)
    check(ctx, 1, "Protected routes refuse missing/wrong credentials", protected_without_token)
    check(ctx, 1, "List workspaces", list_workspaces)
    check(ctx, 1, "Team workspace create/rename/delete", team_lifecycle)
    check(ctx, 1, "Guest session and heartbeat", guest)
    check(ctx, 1, "Delete the test account", delete_account)


# ---------------------------------------------------------------- Phase 2


def tiny_pdf(text: str = "Smoke test policy") -> bytes:
    """A valid one-page PDF built by hand (correct xref offsets), standard library only."""
    return text_pdf([[text]])


def text_pdf(pages: list[list[str]]) -> bytes:
    """A PDF with one list of text lines per page (Helvetica), standard library only."""
    n = len(pages)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, lines in enumerate(pages):
        stream = (
            "BT /F1 10 Tf 12 TL 50 750 Td " + " ".join(f"({x}) Tj T*" for x in lines)
        ).encode()
        stream += b" ET"
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * i} 0 R "
            "/Resources << /Font << /F1 3 0 R >> >> >>".encode()
        )
        objects.append(
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
        )
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def phase2(ctx: Ctx) -> None:
    tag = secrets.token_hex(4)
    email = f"smoke+{tag}@example.com"
    password = f"smoke-{secrets.token_urlsafe(12)}"
    state: dict[str, str] = {}

    def auth() -> dict[str, str]:
        return {"Authorization": f"Bearer {state['token']}"}

    def storage_ready() -> str:
        _, _, body = request("GET", f"{ctx.api}/health")
        data = json.loads(body)
        active, configured = data["storage_backend"], data.get("storage_configured", [])
        assert active in configured, f"STORAGE_BACKEND={active} but only {configured} configured"
        return f"active {active}, configured {configured}"

    def setup() -> str:
        status, _, body = request(
            "POST", f"{ctx.api}/auth/register", json_body={"email": email, "password": password}
        )
        state["ws"] = str(expect(status, body, 201)["personal_workspace_id"])
        status, _, body = request(
            "POST", f"{ctx.api}/auth/jwt/login", form={"username": email, "password": password}
        )
        state["token"] = str(expect(status, body, 200)["access_token"])
        return email

    def upload_and_list() -> str:
        docs = f"{ctx.api}/workspaces/{state['ws']}/documents"
        status, _, body = request("POST", docs, auth(), file=("smoke-policy.pdf", tiny_pdf()))
        pdf = expect(status, body, 202)
        assert pdf["page_count"] == 1 and pdf["status"] == "pending", pdf
        text = b"Employees get 20 days of paid leave.\n"
        status, _, body = request("POST", docs, auth(), file=("smoke-faq.txt", text))
        expect(status, body, 202)
        status, _, body = request("GET", docs, auth())
        listing = expect(status, body, 200)
        names = [d["filename"] for d in listing["items"]]  # type: ignore[index]
        assert names == ["smoke-faq.txt", "smoke-policy.pdf"], names
        state["ids"] = ",".join(d["id"] for d in listing["items"])  # type: ignore[index]
        return f"2 files stored, usage {listing['usage']}"

    def rejects_bad_files() -> str:
        docs = f"{ctx.api}/workspaces/{state['ws']}/documents"
        exe = b"MZ\x90\x00" + b"\x00" * 200
        status, _, body = request("POST", docs, auth(), file=("test.pdf", exe))
        assert json.loads(body)["error"]["code"] == "content_mismatch" and status == 415, body
        big = b"a" * (10 * 1024 * 1024 + 1)
        status, _, body = request("POST", docs, auth(), file=("big.txt", big))
        assert status == 413, f"HTTP {status}"
        return "renamed .exe → 415, 10 MB + 1 byte → 413"

    def delete_files() -> str:
        docs = f"{ctx.api}/workspaces/{state['ws']}/documents"
        for doc_id in state["ids"].split(","):
            status, _, body = request("DELETE", f"{docs}/{doc_id}", auth())
            expect(status, body, 204)
        status, _, body = request("GET", docs, auth())
        assert expect(status, body, 200)["items"] == []
        return "both files deleted from storage and the list"

    def guest_limit() -> str:
        status, _, body = request("POST", f"{ctx.api}/guest/sessions")
        guest = expect(status, body, 201)
        headers = {"X-Guest-Session-Id": str(guest["guest_session_id"])}
        docs = f"{ctx.api}/workspaces/{guest['workspace_id']}/documents"
        ids = []
        for i in range(3):
            status, _, body = request(
                "POST", docs, headers, file=(f"g{i}.txt", f"guest {i}".encode())
            )
            ids.append(str(expect(status, body, 202)["id"]))
        status, _, body = request("POST", docs, headers, file=("g4.txt", b"one too many"))
        assert status == 403 and json.loads(body)["error"]["code"] == "guest_file_limit", body
        for doc_id in ids:
            status, _, body = request("DELETE", f"{docs}/{doc_id}", headers)
            expect(status, body, 204)
        return "3 uploads ok, 4th → guest_file_limit; cleaned up"

    def cleanup() -> str:
        if "token" not in state:
            return "nothing to clean up"
        status, _, body = request("DELETE", f"{ctx.api}/users/me", auth())
        expect(status, body, 204)
        return "test account (and any leftover files) deleted"

    check(ctx, 2, "Active storage backend is configured", storage_ready)
    check(ctx, 2, "Create test account", setup)
    check(ctx, 2, "Upload PDF + TXT and list them", upload_and_list)
    check(ctx, 2, "Fake PDF and oversized file are rejected", rejects_bad_files)
    check(ctx, 2, "Delete removes the files", delete_files)
    check(ctx, 2, "Guest upload limit", guest_limit)
    check(ctx, 2, "Delete the test account", cleanup)


# ---------------------------------------------------------------- Phase 3


def blank_pdf() -> bytes:
    """A valid one-page PDF with no text at all, like a scanned page."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << >> >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def wait_until_done(url: str, headers: dict[str, str], timeout: float) -> dict[str, object]:
    """Poll a document until it leaves pending/processing."""
    deadline = time.monotonic() + timeout
    while True:
        status, _, body = request("GET", url, headers)
        doc = expect(status, body, 200)
        if doc["status"] not in ("pending", "processing"):
            return doc
        if time.monotonic() > deadline:
            raise AssertionError(f"still {doc['status']} after {timeout:.0f} s")
        time.sleep(2)


def why(doc: dict[str, object]) -> str:
    return f"{doc['status']}: {doc['error_code']} {doc['error_message']}"


def phase3(ctx: Ctx) -> None:
    tag = secrets.token_hex(4)
    email = f"smoke+{tag}@example.com"
    password = f"smoke-{secrets.token_urlsafe(12)}"
    state: dict[str, str] = {}

    def auth() -> dict[str, str]:
        return {"Authorization": f"Bearer {state['token']}"}

    def docs() -> str:
        return f"{ctx.api}/workspaces/{state['ws']}/documents"

    def embeddings_ready() -> str:
        _, _, body = request("GET", f"{ctx.api}/health")
        assert json.loads(body).get("embeddings_configured") is True, "GEMINI_API_KEY isn't set"
        return "GEMINI_API_KEY is set"

    def setup() -> str:
        status, _, body = request(
            "POST", f"{ctx.api}/auth/register", json_body={"email": email, "password": password}
        )
        state["ws"] = str(expect(status, body, 201)["personal_workspace_id"])
        status, _, body = request(
            "POST", f"{ctx.api}/auth/jwt/login", form={"username": email, "password": password}
        )
        state["token"] = str(expect(status, body, 200)["access_token"])
        return email

    def pdf_becomes_ready() -> str:
        pdf = tiny_pdf("Smoke test policy. Employees get 20 days of paid leave per year.")
        status, _, body = request("POST", docs(), auth(), file=("smoke-policy.pdf", pdf))
        doc_id = str(expect(status, body, 202)["id"])
        start = time.monotonic()
        doc = wait_until_done(f"{docs()}/{doc_id}", auth(), 120)
        assert doc["status"] == "ready", why(doc)
        assert int(str(doc["chunk_count"])) > 0, doc
        return f"ready in {time.monotonic() - start:.1f} s, {doc['chunk_count']} chunk(s)"

    def scanned_fails() -> str:
        status, _, body = request("POST", docs(), auth(), file=("smoke-scan.pdf", blank_pdf()))
        doc_id = str(expect(status, body, 202)["id"])
        doc = wait_until_done(f"{docs()}/{doc_id}", auth(), 60)
        assert (doc["status"], doc["error_code"]) == ("failed", "no_text_extracted"), doc
        return f"failed/no_text_extracted: {doc['error_message']}"

    def long_pdf() -> str:
        if ctx.long_pdf:
            with open(ctx.long_pdf, "rb") as f:
                data = f.read()
        else:  # a generated 40-page policy, about 90 chunks
            line = (
                "Rule {p}.{n}: staff follow the leave and travel rules; managers reply in 5 days."
            )
            data = text_pdf([[line.format(p=p, n=n) for n in range(45)] for p in range(1, 41)])
        status, _, body = request("POST", docs(), auth(), file=("smoke-long.pdf", data))
        doc_id = str(expect(status, body, 202)["id"])
        start = time.monotonic()
        doc = wait_until_done(f"{docs()}/{doc_id}", auth(), 900)
        assert doc["status"] == "ready", why(doc)
        return (
            f"{doc['page_count']} pages → {doc['chunk_count']} chunks, "
            f"ready in {time.monotonic() - start:.0f} s"
        )

    def cleanup() -> str:
        if "token" not in state:
            return "nothing to clean up"
        status, _, body = request("DELETE", f"{ctx.api}/users/me", auth())
        expect(status, body, 204)
        return "test account, files and chunks deleted"

    check(ctx, 3, "Embeddings are configured", embeddings_ready)
    check(ctx, 3, "Create test account", setup)
    check(ctx, 3, "Text PDF is processed to ready", pdf_becomes_ready)
    check(ctx, 3, "Scanned PDF fails with no_text_extracted", scanned_fails)
    check(ctx, 3, "Long PDF is processed (memory check)", long_pdf)
    check(ctx, 3, "Delete the test account", cleanup)


PHASES: list[Callable[[Ctx], None]] = [phase0, phase1, phase2, phase3]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-url", required=True, help="backend root URL (no /api/v1)")
    parser.add_argument("--frontend-url", help="deployed frontend URL")
    parser.add_argument("--phase", type=int, default=len(PHASES) - 1)
    parser.add_argument("--min-pgvector", default="0.8.0")
    parser.add_argument("--long-pdf", help="a 30+ page PDF to time (Phase 3 memory check)")
    parser.add_argument("--json", action="store_true", help="print results as JSON")
    args = parser.parse_args()

    if args.phase >= len(PHASES):
        parser.error(f"checks exist for phases 0..{len(PHASES) - 1}")
    ctx = Ctx(
        api=args.base_url.rstrip("/") + "/api/v1",
        frontend=args.frontend_url,
        min_pgvector=version_tuple(args.min_pgvector),
        long_pdf=args.long_pdf,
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
