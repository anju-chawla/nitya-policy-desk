"""Ask (SSE), chat history and privacy."""

import json
import uuid
from typing import Any

from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text

from app.services.answer import NO_ANSWER
from app.services.embeddings import EmbeddingError
from app.services.llm import LLMError
from tests.helpers import add_member, error_code, new_guest, new_user, upload
from tests.samples import POLICY_TEXT, text_pdf_bytes


def parse_sse(body: str) -> list[tuple[str, dict[str, Any]]]:
    events = []
    for block in body.strip().split("\n\n"):
        lines = [ln for ln in block.split("\n") if not ln.startswith(":")]
        if not lines:
            continue
        name = lines[0].removeprefix("event: ")
        data = json.loads(lines[1].removeprefix("data: "))
        events.append((name, data))
    return events


async def ask(client: AsyncClient, ws: str, h: dict[str, str], question: str, **extra: Any) -> Any:
    return await client.post(
        f"/api/v1/workspaces/{ws}/chat/ask", headers=h, json={"question": question, **extra}
    )


async def ready_doc(
    client: AsyncClient, ws: str, h: dict[str, str], name: str = "policy.txt"
) -> str:
    resp = await upload(client, ws, h, name, POLICY_TEXT.encode())
    assert resp.status_code == 202, resp.text
    doc_id: str = resp.json()["id"]
    d = (await client.get(f"/api/v1/workspaces/{ws}/documents/{doc_id}", headers=h)).json()
    assert d["status"] == "ready", d
    return doc_id


def providers(app: FastAPI) -> tuple[Any, Any]:
    p = app.state.llm.providers
    return p[0], p[1]


async def test_ask_streams_events_in_order(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    doc_id = await ready_doc(client, ws, h)

    resp = await ask(client, ws, h, "How many leave days?")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["cache-control"] == "no-cache"
    events = parse_sse(resp.text)
    names = [e for e, _ in events]
    assert names[:2] == ["meta", "sources"] and names[-1] == "done"
    assert set(names[2:-1]) == {"token"}

    meta, sources, done = events[0][1], events[1][1], events[-1][1]
    assert meta["provider"] == "groq" and meta["model"] == "openai/gpt-oss-120b"
    assert sources["sources"][0]["document_id"] == doc_id
    assert sources["sources"][0]["section"] == 1
    answer = "".join(d["text"] for e, d in events if e == "token")
    assert answer == "Employees get 20 days. [policy.txt, §1]"
    assert [(c["filename"], c["section"]) for c in done["citations"]] == [("policy.txt", 1)]
    assert done["citations"][0]["snippet"].startswith("Employees get 20 days")
    assert done["questions_remaining"] is None  # users have no question limit

    # The prompt is the fixed one, with the context labelled as [file, §N].
    groq, _ = providers(app)
    sent = groq.calls[0]
    assert sent[0]["role"] == "system" and sent[0]["content"].startswith("Answer ONLY")
    assert "Source [policy.txt, §1]:" in sent[-1]["content"]

    # Saved: the conversation with both messages.
    conv_id = meta["conversation_id"]
    detail = (
        await client.get(f"/api/v1/workspaces/{ws}/conversations/{conv_id}", headers=h)
    ).json()
    assert detail["title"] == "How many leave days?"
    assert [(m["role"], m["status"]) for m in detail["messages"]] == [
        ("user", "complete"),
        ("assistant", "complete"),
    ]
    assert detail["messages"][1]["id"] == meta["message_id"]
    assert detail["messages"][1]["citations"][0]["chunk_id"] == done["citations"][0]["chunk_id"]


async def test_invented_citations_are_dropped(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    await ready_doc(client, ws, h)
    groq, _ = providers(app)
    groq.tokens = ["20 days [policy.txt, §1]. Also free cars [benefits.pdf, p.3] [policy.txt, §7]."]
    done = parse_sse((await ask(client, ws, h, "Leave?")).text)[-1][1]
    assert [(c["filename"], c["section"]) for c in done["citations"]] == [("policy.txt", 1)]


async def test_follow_up_uses_history(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    await ready_doc(client, ws, h)
    first = parse_sse((await ask(client, ws, h, "How many leave days?")).text)
    conv_id = first[0][1]["conversation_id"]
    second = parse_sse((await ask(client, ws, h, "And carry-over?", conversation_id=conv_id)).text)
    assert second[0][1]["conversation_id"] == conv_id
    groq, _ = providers(app)
    roles = [m["role"] for m in groq.calls[1]]
    assert roles == ["system", "user", "assistant", "user"]
    detail = (
        await client.get(f"/api/v1/workspaces/{ws}/conversations/{conv_id}", headers=h)
    ).json()
    assert len(detail["messages"]) == 4


async def test_no_documents_gives_fixed_reply_without_llm(
    client: AsyncClient, app: FastAPI
) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    events = parse_sse((await ask(client, ws, h, "What's the capital of France?")).text)
    answer = "".join(d["text"] for e, d in events if e == "token")
    assert answer == NO_ANSWER
    assert events[-1] == ("done", events[-1][1]) and events[-1][1]["citations"] == []
    groq, fallback = providers(app)
    assert groq.calls == [] and fallback.calls == []


async def test_fallback_before_first_token(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    await ready_doc(client, ws, h)
    groq, fallback = providers(app)
    groq.fail_before = LLMError("llm_unavailable", "busy", retryable=True)
    events = parse_sse((await ask(client, ws, h, "Leave?")).text)
    assert events[-1][0] == "done"
    assert events[-1][1]["provider"] == "openrouter"
    assert len(fallback.calls) == 1


async def test_both_providers_down(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    await ready_doc(client, ws, h)
    groq, fallback = providers(app)
    groq.fail_before = LLMError("llm_unavailable", "busy", retryable=True)
    fallback.fail_before = LLMError("llm_unavailable", "The AI service is busy.", retryable=True)
    events = parse_sse((await ask(client, ws, h, "Leave?")).text)
    assert events[-1] == (
        "error",
        {
            "code": "llm_unavailable",
            "message": "The AI service is busy.",
            "retry_after": None,
            "attempts": ["groq: no response", "openrouter: no response"],
        },
    )
    conv_id = events[0][1]["conversation_id"]
    detail = (
        await client.get(f"/api/v1/workspaces/{ws}/conversations/{conv_id}", headers=h)
    ).json()
    assert detail["messages"][-1]["status"] == "error"


async def test_both_rate_limited_says_when_to_retry(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    await ready_doc(client, ws, h)
    groq, fallback = providers(app)
    groq.fail_before = LLMError(
        "llm_unavailable", "busy", retryable=True, status=429, retry_after=12
    )
    fallback.fail_before = LLMError("llm_unavailable", "busy", retryable=True, status=429)
    events = parse_sse((await ask(client, ws, h, "Leave?")).text)
    name, data = events[-1]
    assert name == "error" and data["code"] == "llm_rate_limited"
    assert data["retry_after"] == 12 and data["attempts"] == ["groq: 429", "openrouter: 429"]


async def test_failure_mid_stream_saves_partial(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    await ready_doc(client, ws, h)
    groq, fallback = providers(app)
    groq.fail_after = 1
    events = parse_sse((await ask(client, ws, h, "Leave?")).text)
    assert [e for e, _ in events][-2:] == ["token", "error"]
    assert fallback.calls == []
    conv_id = events[0][1]["conversation_id"]
    detail = (
        await client.get(f"/api/v1/workspaces/{ws}/conversations/{conv_id}", headers=h)
    ).json()
    last = detail["messages"][-1]
    assert (last["status"], last["content"]) == ("partial", "Employees get 20 days. ")


async def test_embedding_outage_is_a_json_error(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    await ready_doc(client, ws, h)

    async def broken(_: str) -> list[float]:
        raise EmbeddingError("embedding_unavailable", "down")

    app.state.embeddings.embed_query = broken
    resp = await ask(client, ws, h, "Leave?")
    assert resp.status_code == 503 and error_code(resp) == "embedding_unavailable"


async def test_document_filter(client: AsyncClient, app: FastAPI) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    first = await ready_doc(client, ws, h, "policy.txt")
    pdf = text_pdf_bytes(["Travel policy. Employees book economy class for every flight."])
    second = (await upload(client, ws, h, "travel.pdf", pdf)).json()["id"]
    events = parse_sse((await ask(client, ws, h, "Travel?", document_ids=[second])).text)
    assert {s["document_id"] for s in events[1][1]["sources"]} == {second}
    assert first not in {s["document_id"] for s in events[1][1]["sources"]}

    resp = await ask(client, ws, h, "Travel?", document_ids=[str(uuid.uuid4())])
    assert resp.status_code == 404
    async with app.state.sessionmaker() as s:
        await s.execute(
            text("UPDATE documents SET status = 'processing' WHERE id = :i"), {"i": first}
        )
        await s.commit()
    resp = await ask(client, ws, h, "Leave?", document_ids=[first])
    assert resp.status_code == 409 and error_code(resp) == "document_not_ready"


async def test_validation(client: AsyncClient) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    assert (await ask(client, ws, h, "   ")).status_code == 422
    assert (await ask(client, ws, h, "x" * 2001)).status_code == 422
    resp = await ask(client, ws, h, "hi", conversation_id=str(uuid.uuid4()))
    assert resp.status_code == 404


async def test_guest_question_limit(client: AsyncClient, app: FastAPI) -> None:
    app.state.settings.guest_max_questions = 3
    guest, gh = await new_guest(client)
    ws = guest["workspace_id"]
    await ready_doc(client, ws, gh)
    remaining = []
    for _ in range(3):
        events = parse_sse((await ask(client, ws, gh, "Leave?")).text)
        remaining.append(events[-1][1]["questions_remaining"])
    assert remaining == [2, 1, 0]
    resp = await ask(client, ws, gh, "One more?")
    assert resp.status_code == 429 and error_code(resp) == "guest_question_limit"


async def test_guest_messages_go_to_guest_partition(client: AsyncClient, app: FastAPI) -> None:
    guest, gh = await new_guest(client)
    ws = guest["workspace_id"]
    await ready_doc(client, ws, gh)
    await ask(client, ws, gh, "Leave?")
    async with app.state.sessionmaker() as s:
        reg = (await s.execute(text("SELECT count(*) FROM messages_registered"))).scalar_one()
        gst = (await s.execute(text("SELECT count(*) FROM messages_guest"))).scalar_one()
    assert (reg, gst) == (0, 2)
    convs = (await client.get(f"/api/v1/workspaces/{ws}/conversations", headers=gh)).json()
    assert len(convs["items"]) == 1


async def test_chats_are_private_in_a_team_workspace(client: AsyncClient, app: FastAPI) -> None:
    """Exit check: an admin uploads, a member asks; the admin can't see the member's chat."""
    _, oh = await new_user(client, "owner")
    admin, ah = await new_user(client, "admin")
    member, mh = await new_user(client, "member")
    ws = (await client.post("/api/v1/workspaces", headers=oh, json={"name": "Team"})).json()["id"]
    await add_member(app, ws, admin["id"], "admin")
    await add_member(app, ws, member["id"], "member")
    await ready_doc(client, ws, ah)

    events = parse_sse((await ask(client, ws, mh, "How many leave days?")).text)
    assert events[-1][1]["citations"]
    conv_id = events[0][1]["conversation_id"]

    for headers in (ah, oh):
        listing = (
            await client.get(f"/api/v1/workspaces/{ws}/conversations", headers=headers)
        ).json()
        assert listing["items"] == []
        base = f"/api/v1/workspaces/{ws}/conversations/{conv_id}"
        assert (await client.get(base, headers=headers)).status_code == 404
        assert (await client.patch(base, headers=headers, json={"title": "x"})).status_code == 404
        assert (await client.delete(base, headers=headers)).status_code == 404
        resp = await ask(client, ws, headers, "follow up", conversation_id=conv_id)
        assert resp.status_code == 404
    mine = (await client.get(f"/api/v1/workspaces/{ws}/conversations", headers=mh)).json()
    assert [c["id"] for c in mine["items"]] == [conv_id]


async def test_search_stays_in_the_workspace(client: AsyncClient, app: FastAPI) -> None:
    a, ah = await new_user(client, "a")
    b, bh = await new_user(client, "b")
    await ready_doc(client, a["personal_workspace_id"], ah, "secret.txt")
    guest, gh = await new_guest(client)
    await ready_doc(client, guest["workspace_id"], gh, "guest.txt")
    events = parse_sse((await ask(client, b["personal_workspace_id"], bh, "Leave?")).text)
    assert events[1][1]["sources"] == []  # B has no documents; A's and the guest's are invisible
    events = parse_sse((await ask(client, guest["workspace_id"], gh, "Leave?")).text)
    assert {s["filename"] for s in events[1][1]["sources"]} == {"guest.txt"}


async def test_rename_list_delete(client: AsyncClient) -> None:
    user, h = await new_user(client)
    ws = user["personal_workspace_id"]
    ids = []
    for q in ("first question", "second question", "third question"):
        ids.append(parse_sse((await ask(client, ws, h, q)).text)[0][1]["conversation_id"])
    base = f"/api/v1/workspaces/{ws}/conversations"
    page1 = (await client.get(f"{base}?limit=2", headers=h)).json()
    assert [c["title"] for c in page1["items"]] == ["third question", "second question"]
    page2 = (await client.get(f"{base}?limit=2&cursor={page1['next_cursor']}", headers=h)).json()
    assert [c["title"] for c in page2["items"]] == ["first question"]
    assert page2["next_cursor"] is None

    resp = await client.patch(f"{base}/{ids[0]}", headers=h, json={"title": "  Leave   rules "})
    assert resp.json()["title"] == "Leave rules"
    assert (await client.delete(f"{base}/{ids[0]}", headers=h)).status_code == 204
    assert (await client.get(f"{base}/{ids[0]}", headers=h)).status_code == 404


async def test_pings_while_waiting(app: FastAPI) -> None:
    """A ': ping' comment keeps the connection alive while the model is slow."""
    import asyncio

    from app.services.chat import PreparedAsk, stream_answer
    from app.services.llm import LLMClient
    from app.services.retrieval import Source
    from tests.fakes.llm import FakeProvider

    class Slow(FakeProvider):
        async def stream(self, messages, result):  # type: ignore[no-untyped-def]
            await asyncio.sleep(0.25)
            async for t in super().stream(messages, result):
                yield t

    user_conv = uuid.uuid4()
    async with app.state.sessionmaker() as s:
        await s.execute(
            text("INSERT INTO workspaces (id, kind, name) VALUES (:w, 'guest', 'G')"),
            {"w": user_conv},
        )
        await s.execute(
            text(
                "INSERT INTO conversations (id, workspace_id, is_guest, title) "
                "VALUES (:c, :w, true, 't')"
            ),
            {"c": user_conv, "w": user_conv},
        )
        await s.commit()
    src = Source(1, uuid.uuid4(), "policy.txt", "Employees get 20 days.", None, None, 1, 0.1)
    prep = PreparedAsk(user_conv, True, uuid.uuid4(), [src], [{"role": "user", "content": "q"}])
    chunks = [
        c
        async for c in stream_answer(
            app.state.sessionmaker, LLMClient([Slow()]), prep, ping_seconds=0.05
        )
    ]
    assert b": ping\n\n" in chunks
    assert chunks[-1].startswith(b"event: done")
