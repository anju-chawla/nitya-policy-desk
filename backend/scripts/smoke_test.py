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
Phase 4 asks a known question and checks the streamed answer has a citation, and that an
unrelated question gets the fixed "couldn't find" reply. --golden runs the golden set
(docs/test-logs/golden-set.json) and prints a results table.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
import time
import unicodedata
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
    golden: str | None = None
    golden_rows: list[dict[str, object]] = field(default_factory=list)
    # Full answers with the sources the app used, for the groundedness judge (--save-answers).
    golden_answers: list[dict[str, object]] = field(default_factory=list)
    cleanup_wait_minutes: int = 0  # Phase 6: wait this long for a guest to be cleaned up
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


# ---------------------------------------------------------------- Phase 4

NO_ANSWER = "I couldn't find this in your documents."


def ask_stream(
    url: str, headers: dict[str, str], question: str, timeout: float = 120
) -> tuple[list[tuple[str, dict[str, object]]], float | None]:
    """POST a question and read the SSE stream. Returns the events and time to first token."""
    data = json.dumps({"question": question}).encode()
    req = urllib.request.Request(  # noqa: S310
        url,
        data=data,
        method="POST",
        headers={**headers, "Content-Type": "application/json", "Accept": "text/event-stream"},
    )
    start = time.monotonic()
    first: float | None = None
    events: list[tuple[str, dict[str, object]]] = []
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)  # noqa: S310
    except urllib.error.HTTPError as err:
        raise AssertionError(f"HTTP {err.code}: {err.read()[:300]!r}") from err
    with resp:
        event = ""
        for raw in resp:
            line = raw.decode().rstrip("\r\n")
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                payload = json.loads(line[5:].strip())
                if event == "token" and first is None:
                    first = time.monotonic() - start
                events.append((event, payload))
    return events, first


_LOOKALIKES = str.maketrans(
    {c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"}
    | {c: " " for c in "\u00a0\u202f\u2007"}
)


def _plain(text: str) -> str:
    """Lower case, look-alike hyphens and spaces made plain, markdown bold/italics dropped."""
    text = unicodedata.normalize("NFKC", text).translate(_LOOKALIKES).replace("*", "")
    return " ".join(text.lower().split())


def _has(text: str, term: str, original: str = "") -> bool:
    """`term` appears in `text` (already plain) at the start of a word, so stems such as
    "accountab" or "decision" also match "accountability" or "decisions". Short all-caps terms
    such as "IT" are matched as whole words, case-sensitively, against `original`, so the
    pronoun "it" doesn't count."""
    if term.isupper() and len(term) <= 4 and original:
        haystack = " ".join(unicodedata.normalize("NFKC", original).replace("*", "").split())
        return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", haystack) is not None
    return re.search(rf"(?<!\w){re.escape(_plain(term))}", text) is not None


def ask_paced(
    url: str, headers: dict[str, str], question: str, tries: int = 4
) -> tuple[list[tuple[str, dict[str, object]]], float | None, int]:
    """Ask, waiting out free-tier rate limits (llm_rate_limited + retry_after) between tries."""
    waited = 0
    for attempt in range(tries):
        events, first = ask_stream(url, headers, question)
        last = events[-1] if events else ("", {})
        if last[0] != "error" or last[1].get("code") != "llm_rate_limited" or attempt == tries - 1:
            break
        pause = min(65, int(last[1].get("retry_after") or 30) + 2)  # type: ignore[call-overload]
        time.sleep(pause)
        waited += pause
    return events, first, waited


def answer_of(events: list[tuple[str, dict[str, object]]]) -> str:
    return "".join(str(d["text"]) for e, d in events if e == "token")


# Phase 4's test handbook. It shares a workspace with the golden documents, so
# judge_groundedness.py rebuilds it too.
HANDBOOK_FILENAME = "smoke-handbook.pdf"
HANDBOOK_PAGES = [
    ["Leave policy.", "Employees get 20 days of paid leave per year."],
    ["Travel policy.", "Book economy class for flights under six hours."],
]


def phase4(ctx: Ctx) -> None:
    tag = secrets.token_hex(4)
    email = f"smoke+{tag}@example.com"
    password = f"smoke-{secrets.token_urlsafe(12)}"
    state: dict[str, str] = {}

    def auth() -> dict[str, str]:
        return {"Authorization": f"Bearer {state['token']}"}

    def ask_url() -> str:
        return f"{ctx.api}/workspaces/{state['ws']}/chat/ask"

    def llm_ready() -> str:
        _, _, body = request("GET", f"{ctx.api}/health")
        providers = json.loads(body).get("llm_providers") or []
        assert providers, "no LLM API key is set"
        return f"providers in order: {providers}"

    def setup() -> str:
        status, _, body = request(
            "POST", f"{ctx.api}/auth/register", json_body={"email": email, "password": password}
        )
        state["ws"] = str(expect(status, body, 201)["personal_workspace_id"])
        status, _, body = request(
            "POST", f"{ctx.api}/auth/jwt/login", form={"username": email, "password": password}
        )
        state["token"] = str(expect(status, body, 200)["access_token"])
        docs = f"{ctx.api}/workspaces/{state['ws']}/documents"
        pdf = text_pdf(HANDBOOK_PAGES)
        status, _, body = request("POST", docs, auth(), file=(HANDBOOK_FILENAME, pdf))
        doc_id = str(expect(status, body, 202)["id"])
        doc = wait_until_done(f"{docs}/{doc_id}", auth(), 120)
        assert doc["status"] == "ready", why(doc)
        return f"{email}, handbook ready"

    def known_question() -> str:
        question = "How many days of paid leave do employees get?"
        events, first = ask_stream(ask_url(), auth(), question)
        names = [e for e, _ in events]
        assert names[:2] == ["meta", "sources"], names[:3]
        assert names[-1] == "done", f"ended with {events[-1]}"
        answer = answer_of(events)
        citations = events[-1][1]["citations"]
        assert "20" in answer, answer
        assert isinstance(citations, list) and citations, f"no valid citation in: {answer}"
        pages = sorted({c["page"] for c in citations})  # type: ignore[index]
        provider = events[-1][1].get("provider")
        ttft = f"{first:.1f}" if first is not None else "?"
        return f"{provider}, first token {ttft} s, cites p.{pages}: {answer[:80]}"

    def unknown_question() -> str:
        events, _ = ask_stream(ask_url(), auth(), "What's the capital of France?")
        answer = answer_of(events).strip()
        assert events[-1][0] == "done", events[-1]
        assert NO_ANSWER in answer, answer
        return "fixed reply"

    def history() -> str:
        status, _, body = request(
            "GET", f"{ctx.api}/workspaces/{state['ws']}/conversations", auth()
        )
        items = expect(status, body, 200)["items"]
        assert isinstance(items, list) and len(items) == 2, items
        return "2 conversations saved"

    def golden() -> str:
        if not ctx.golden:
            return "skipped (no --golden given)"
        with open(ctx.golden, encoding="utf-8") as f:
            spec = json.load(f)
        source = os.path.join(os.path.dirname(ctx.golden), spec["file"])
        with open(source, "rb") as f:
            data = f.read()
        docs = f"{ctx.api}/workspaces/{state['ws']}/documents"
        status, _, body = request("POST", docs, auth(), file=(spec["filename"], data))
        doc_id = str(expect(status, body, 202)["id"])
        doc = wait_until_done(f"{docs}/{doc_id}", auth(), 900)
        assert doc["status"] == "ready", why(doc)
        for extra in spec.get("extra_documents", []):
            with open(os.path.join(os.path.dirname(ctx.golden), extra["file"]), "rb") as f:
                status, _, body = request("POST", docs, auth(), file=(extra["filename"], f.read()))
            extra_id = str(expect(status, body, 202)["id"])
            extra_doc = wait_until_done(f"{docs}/{extra_id}", auth(), 300)
            assert extra_doc["status"] == "ready", why(extra_doc)
        right = cited = 0
        for item in spec["questions"]:
            events, first, waited = ask_paced(ask_url(), auth(), item["question"])
            answer = answer_of(events)
            done = events[-1][1] if events and events[-1][0] == "done" else {}
            error = events[-1][1] if events and events[-1][0] == "error" else {}
            cites = done.get("citations") or []
            if item.get("cite_file"):
                cites = [c for c in cites if c.get("filename") == item["cite_file"]]  # type: ignore[union-attr]
            pages = sorted({c["page"] for c in cites if c.get("page")})  # type: ignore[union-attr]
            if item.get("unanswerable"):
                ok_answer = NO_ANSWER in answer
                ok_cite = not cites
            else:
                text = _plain(answer)
                groups = item["expect"]
                ok_answer = all(any(_has(text, k, answer) for k in g) for g in groups)
                ok_answer = ok_answer and not any(_has(text, k) for k in item.get("forbid", []))
                ok_cite = any(p in item["pages"] for p in pages)
            right += ok_answer
            cited += ok_cite
            sources = next((d.get("sources") for e, d in events if e == "sources"), None) or []
            ctx.golden_answers.append(
                {
                    "id": item["id"],
                    "question": item["question"],
                    "answer": answer,
                    "sources": sources,
                    "citations": done.get("citations") or [],
                    "provider": done.get("provider"),
                    "model": done.get("model"),
                    "error": error.get("code"),
                }
            )
            ctx.golden_rows.append(
                {
                    "id": item["id"],
                    "question": item["question"],
                    "answer_ok": ok_answer,
                    "citation_ok": ok_cite,
                    "pages": pages,
                    "first_token_s": round(first, 1) if first is not None else None,
                    "provider": done.get("provider"),
                    "waited_s": waited,
                    "answer": answer[: 300 if ok_answer else 1500]
                    or f"ERROR {error.get('code')}: {error.get('message')} {error.get('attempts')}",
                }
            )
        total = len(spec["questions"])
        summary = f"answers {right}/{total}, citations {cited}/{total}"
        assert right == total and cited == total, summary
        return summary

    def cleanup() -> str:
        if "token" not in state:
            return "nothing to clean up"
        status, _, body = request("DELETE", f"{ctx.api}/users/me", auth())
        expect(status, body, 204)
        return "test account, files, chunks and chats deleted"

    check(ctx, 4, "LLM is configured", llm_ready)
    check(ctx, 4, "Create test account with a ready PDF", setup)
    check(ctx, 4, "Known question streams a cited answer", known_question)
    check(ctx, 4, "Unrelated question gets the fixed reply", unknown_question)
    check(ctx, 4, "Both chats are saved", history)
    check(ctx, 4, "Golden set", golden)
    check(ctx, 4, "Delete the test account", cleanup)


# ---------------------------------------------------------------- Phase 5


def phase5(ctx: Ctx) -> None:
    tag = secrets.token_hex(4)
    password = f"smoke-{secrets.token_urlsafe(12)}"
    people = {
        "owner": f"smoke+{tag}-owner@example.com",
        "member": f"smoke+{tag}-member@example.com",
    }
    tokens: dict[str, str] = {}
    state: dict[str, str] = {}

    def auth(who: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {tokens[who]}"}

    def setup() -> str:
        for who, email in people.items():
            status, _, body = request(
                "POST",
                f"{ctx.api}/auth/register",
                json_body={"email": email, "password": password, "display_name": f"Smoke {who}"},
            )
            state[f"{who}_id"] = str(expect(status, body, 201)["id"])
            status, _, body = request(
                "POST", f"{ctx.api}/auth/jwt/login", form={"username": email, "password": password}
            )
            tokens[who] = str(expect(status, body, 200)["access_token"])
        status, _, body = request(
            "POST", f"{ctx.api}/workspaces", auth("owner"), json_body={"name": f"Smoke team {tag}"}
        )
        state["ws"] = str(expect(status, body, 201)["id"])
        return f"owner + member accounts, team workspace {state['ws'][:8]}"

    def invite_and_accept() -> str:
        status, _, body = request(
            "POST",
            f"{ctx.api}/workspaces/{state['ws']}/invites",
            auth("owner"),
            json_body={"role": "member"},
        )
        url = str(expect(status, body, 201)["invite_url"])
        assert "/invite/" in url, url
        if ctx.frontend:  # FRONTEND_BASE_URL on the API must point at the site
            assert url.startswith(ctx.frontend.rstrip("/") + "/invite/"), url
        state["token"] = url.rsplit("/invite/", 1)[1]
        status, _, body = request("GET", f"{ctx.api}/invites/{state['token']}")  # logged out
        preview = expect(status, body, 200)
        assert preview["workspace_name"] == f"Smoke team {tag}", preview
        status, _, body = request(
            "POST", f"{ctx.api}/invites/{state['token']}/accept", auth("member")
        )
        assert expect(status, body, 200)["role"] == "member"
        status, _, body = request("GET", f"{ctx.api}/workspaces/{state['ws']}", auth("member"))
        assert expect(status, body, 200)["role"] == "member"
        return f"link {url.split('/invite/')[0]}/invite/…, preview works logged out, joined"

    def member_asks() -> str:
        url = f"{ctx.api}/workspaces/{state['ws']}/chat/ask"
        events, _ = ask_stream(url, auth("member"), "What is the leave policy?")
        assert events and events[-1][0] == "done", events[-1:]
        return "member's question answered (no documents yet → fixed reply)"

    def member_cannot_upload() -> str:
        status, _, body = request(
            "POST",
            f"{ctx.api}/workspaces/{state['ws']}/documents",
            auth("member"),
            file=("member.pdf", tiny_pdf()),
        )
        expect(status, body, 403)
        return "upload → 403"

    def invite_single_use() -> str:
        status, _, body = request("GET", f"{ctx.api}/invites/{state['token']}")
        data = expect(status, body, 410)
        error = data["error"]
        assert isinstance(error, dict) and error["code"] == "invite_used", data
        return str(error["message"])

    def remove_member() -> str:
        status, _, body = request(
            "DELETE",
            f"{ctx.api}/workspaces/{state['ws']}/members/{state['member_id']}",
            auth("owner"),
        )
        expect(status, body, 204)
        status, _, body = request("GET", f"{ctx.api}/workspaces/{state['ws']}", auth("member"))
        expect(status, body, 404)
        return "removed → workspace is 404 for them"

    def cleanup() -> str:
        for who in ("member", "owner"):
            if who in tokens:
                status, _, body = request("DELETE", f"{ctx.api}/users/me", auth(who))
                expect(status, body, 204)
        return "both test accounts and the team deleted"

    check(ctx, 5, "Create owner, member and a team", setup)
    check(ctx, 5, "Invite link: preview logged out, accept as member", invite_and_accept)
    check(ctx, 5, "Member can ask", member_asks)
    check(ctx, 5, "Member can't upload", member_cannot_upload)
    check(ctx, 5, "Used invite is refused", invite_single_use)
    check(ctx, 5, "Owner removes the member; access is gone", remove_member)
    check(ctx, 5, "Delete the test accounts", cleanup)


# ---------------------------------------------------------------- Phase 6


def new_guest_session(ctx: Ctx) -> tuple[str, dict[str, str]]:
    status, _, body = request("POST", f"{ctx.api}/guest/sessions")
    data = expect(status, body, 201)
    return str(data["workspace_id"]), {"X-Guest-Session-Id": str(data["guest_session_id"])}


def guest_txt(ctx: Ctx, ws: str, gh: dict[str, str], name: str) -> str:
    text = b"Smoke travel policy. Claims are filed within 30 days of the trip.\n"
    status, _, body = request("POST", f"{ctx.api}/workspaces/{ws}/documents", gh, file=(name, text))
    doc_id = str(expect(status, body, 202)["id"])
    doc = wait_until_done(f"{ctx.api}/workspaces/{ws}/documents/{doc_id}", gh, 120)
    assert doc["status"] == "ready", why(doc)
    return doc_id


def phase6(ctx: Ctx) -> None:
    tag = secrets.token_hex(4)
    email = f"smoke+{tag}-claim@example.com"
    password = f"smoke-{secrets.token_urlsafe(12)}"
    state: dict[str, str] = {}

    def app_open() -> str:
        status, _, body = request("POST", f"{ctx.api}/app/open")
        expect(status, body, 202)
        return "202, cleanup started in the background (at most once a minute)"

    def claim_flow() -> str:
        ws, gh = new_guest_session(ctx)
        guest_txt(ctx, ws, gh, f"smoke-claim-{tag}.txt")
        status, _, body = request(
            "POST", f"{ctx.api}/auth/register", json_body={"email": email, "password": password}
        )
        expect(status, body, 201)
        status, _, body = request(
            "POST", f"{ctx.api}/auth/jwt/login", form={"username": email, "password": password}
        )
        state["token"] = str(expect(status, body, 200)["access_token"])
        uh = {"Authorization": f"Bearer {state['token']}"}
        status, _, body = request("POST", f"{ctx.api}/guest/claim", {**uh, **gh}, json_body={})
        moved = expect(status, body, 200)
        assert moved["documents_moved"] == 1, moved
        status, _, body = request(
            "GET", f"{ctx.api}/workspaces/{moved['workspace_id']}/documents", uh
        )
        items = expect(status, body, 200)["items"]
        assert isinstance(items, list) and len(items) == 1, items
        assert items[0]["status"] == "ready", items[0]
        status, _, body = request("POST", f"{ctx.api}/guest/claim", {**uh, **gh}, json_body={})
        expect(status, body, 410)  # second claim of the same session
        return "guest file moved to the personal workspace (still ready); second claim → 410"

    def guest_rate_limit() -> str:
        ws, gh = new_guest_session(ctx)
        url = f"{ctx.api}/workspaces/{ws}/chat/ask"
        for i in range(5):  # no documents: fixed reply, no LLM call
            events, _ = ask_stream(url, gh, f"Question {i}?")
            assert events and events[-1][0] == "done", events[-1:]
        status, headers, body = request("POST", url, gh, json_body={"question": "One more?"})
        data = expect(status, body, 429)
        error = data["error"]
        assert isinstance(error, dict) and error["code"] == "rate_limited", data
        assert int(headers["retry-after"]) >= 1, headers
        return f"6th question in a minute → 429, Retry-After {headers['retry-after']} s"

    def cleanup_expires_guest() -> str:
        ws, gh = new_guest_session(ctx)
        guest_txt(ctx, ws, gh, f"smoke-cleanup-{tag}.txt")
        wait = ctx.cleanup_wait_minutes * 60
        time.sleep(wait)  # no heartbeat: the session goes stale
        request("POST", f"{ctx.api}/app/open")
        deadline = time.monotonic() + 120
        while True:
            status, _, body = request("GET", f"{ctx.api}/guest/sessions/me", gh)
            if status == 401:
                break
            assert time.monotonic() < deadline, f"guest still alive: {status} {body[:200]!r}"
            time.sleep(10)
            request("POST", f"{ctx.api}/app/open")
        return f"after {ctx.cleanup_wait_minutes} min idle the guest and its file were cleaned up"

    def cleanup() -> str:
        if "token" in state:
            uh = {"Authorization": f"Bearer {state['token']}"}
            status, _, body = request("DELETE", f"{ctx.api}/users/me", uh)
            expect(status, body, 204)
        return "test account (and the claimed file) deleted"

    check(ctx, 6, "App open starts cleanup", app_open)
    check(ctx, 6, "Claim a guest's file after sign-up", claim_flow)
    check(ctx, 6, "Guest rate limit on asking", guest_rate_limit)
    if ctx.cleanup_wait_minutes:
        check(ctx, 6, "Idle guest is cleaned up", cleanup_expires_guest)
    check(ctx, 6, "Delete the test account", cleanup)


# ---------------------------------------------------------------- Phase 7

SAMPLE_PACK = (
    "Larkspur_Leave_Policy.pdf",
    "Larkspur_Travel_and_Expenses_Policy.pdf",
    "Larkspur_Hybrid_Work_Policy.pdf",
)
SAMPLE_DIR = os.path.join(
    os.path.dirname(__file__), "..", "..", "frontend", "public", "sample-pack"
)


def phase7(ctx: Ctx) -> None:
    def health_extras() -> str:
        rid = f"smoke-{secrets.token_hex(6)}"
        status, headers, body = request("GET", f"{ctx.api}/health", {"X-Request-Id": rid})
        data = expect(status, body, 200)
        assert headers.get("x-request-id") == rid, headers.get("x-request-id")
        usage = data.get("usage")
        assert isinstance(usage, dict), data
        wanted = {"uptime_seconds", "requests", "questions", "uploads", "rate_limited"}
        assert wanted <= usage.keys(), usage
        return f"X-Request-Id echoed; usage {', '.join(f'{k}={usage[k]}' for k in sorted(wanted))}"

    def sample_pack_served() -> str:
        assert ctx.frontend, "needs --frontend-url"
        for name in SAMPLE_PACK:
            status, _, body = request("GET", f"{ctx.frontend.rstrip('/')}/sample-pack/{name}")
            assert status == 200 and body[:5] == b"%PDF-", f"{name}: HTTP {status}"
        return "all 3 sample PDFs load from the site"

    def sample_question() -> str:
        name = SAMPLE_PACK[0]
        if ctx.frontend:
            status, _, pdf = request("GET", f"{ctx.frontend.rstrip('/')}/sample-pack/{name}")
            assert status == 200, f"HTTP {status}"
        else:
            with open(os.path.join(SAMPLE_DIR, name), "rb") as fh:
                pdf = fh.read()
        ws, gh = new_guest_session(ctx)
        upload_url = f"{ctx.api}/workspaces/{ws}/documents"
        status, _, body = request("POST", upload_url, gh, file=(name, pdf))
        doc_id = str(expect(status, body, 202)["id"])
        doc = wait_until_done(f"{ctx.api}/workspaces/{ws}/documents/{doc_id}", gh, 120)
        assert doc["status"] == "ready", why(doc)
        url = f"{ctx.api}/workspaces/{ws}/chat/ask"
        events, _ = ask_stream(url, gh, "How many days of annual leave do I get?")
        assert events[-1][0] == "done", f"ended with {events[-1]}"
        answer = answer_of(events)
        citations = events[-1][1]["citations"]
        assert "24" in answer, answer
        assert isinstance(citations, list) and citations, f"no valid citation in: {answer}"
        assert all(c["filename"] == name for c in citations), citations  # type: ignore[index]
        return f"leave policy ready, answer says 24 days, cites {name}: {answer[:60]}"

    check(ctx, 7, "Health has request ids and usage counters", health_extras)
    if ctx.frontend:
        check(ctx, 7, "Sample policy pack is served", sample_pack_served)
    check(ctx, 7, "Guest asks the sample pack", sample_question)


PHASES: list[Callable[[Ctx], None]] = [
    phase0,
    phase1,
    phase2,
    phase3,
    phase4,
    phase5,
    phase6,
    phase7,
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-url", required=True, help="backend root URL (no /api/v1)")
    parser.add_argument("--frontend-url", help="deployed frontend URL")
    parser.add_argument("--phase", type=int, default=len(PHASES) - 1)
    parser.add_argument("--min-pgvector", default="0.8.0")
    parser.add_argument("--long-pdf", help="a 30+ page PDF to time (Phase 3 memory check)")
    parser.add_argument("--golden", help="golden set JSON, e.g. docs/test-logs/golden-set.json")
    parser.add_argument(
        "--cleanup-wait",
        type=int,
        default=0,
        help="Phase 6: minutes to leave a guest idle before checking it was cleaned up (17)",
    )
    parser.add_argument(
        "--save-answers",
        help="write the golden answers with their sources here (for judge_groundedness.py)",
    )
    parser.add_argument("--json", action="store_true", help="print results as JSON")
    args = parser.parse_args()

    if args.phase >= len(PHASES):
        parser.error(f"checks exist for phases 0..{len(PHASES) - 1}")
    ctx = Ctx(
        # Accept the root URL with or without /api/v1 (the LIVE_API_URL secret may hold either).
        api=args.base_url.rstrip("/").removesuffix("/api/v1") + "/api/v1",
        frontend=args.frontend_url,
        min_pgvector=version_tuple(args.min_pgvector),
        long_pdf=args.long_pdf,
        golden=args.golden,
        cleanup_wait_minutes=args.cleanup_wait,
    )
    for run in PHASES[: args.phase + 1]:
        run(ctx)

    failed = [r for r in ctx.results if not r.ok]
    if args.save_answers:
        with open(args.save_answers, "w", encoding="utf-8") as f:
            json.dump(ctx.golden_answers, f, indent=2, ensure_ascii=False)
    if args.json:
        print(json.dumps([r.__dict__ for r in ctx.results], indent=2))
    else:
        for r in ctx.results:
            print(f"{'PASS' if r.ok else 'FAIL'}  [P{r.phase}] {r.name}  ({r.ms} ms)  {r.detail}")
        print(f"\n{len(ctx.results) - len(failed)} passed, {len(failed)} failed")
        if ctx.golden_rows:
            print("\nGolden set:")
            for row in ctx.golden_rows:
                a = "✓" if row["answer_ok"] else "✗"
                c = "✓" if row["citation_ok"] else "✗"
                print(f"  {row['id']}: answer {a}, cite {c}, pages {row['pages']}, ", end="")
                extra = f", waited {row['waited_s']} s" if row.get("waited_s") else ""
                print(f"{row['provider']}, {row['first_token_s']} s{extra}: {row['answer']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
