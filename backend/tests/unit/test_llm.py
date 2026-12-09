import json
import logging

import httpx
import pytest

from app.core.config import Settings
from app.services.llm import LLMClient, LLMError, OpenAICompatProvider, StreamResult

MESSAGES = [{"role": "user", "content": "hi"}]


def settings() -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://x/y",
        openrouter_site_url="https://site.example",
    )


def sse_body(*texts: str, usage: bool = True) -> bytes:
    lines = [": OPENROUTER PROCESSING", ""]
    for t in texts:
        lines += [f"data: {json.dumps({'choices': [{'delta': {'content': t}}]})}", ""]
    if usage:
        usage_chunk = {"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 2}}
        lines += [f"data: {json.dumps(usage_chunk)}", ""]
    lines += ["data: [DONE]", ""]
    return "\n".join(lines).encode()


class BrokenStream(httpx.AsyncByteStream):
    """Sends one token, then the connection drops."""

    async def __aiter__(self):  # type: ignore[no-untyped-def]
        yield f"data: {json.dumps({'choices': [{'delta': {'content': 'Hel'}}]})}\n\n".encode()
        raise httpx.ReadError("connection reset")


def provider(
    name: str, handler: object, model: str = "openai/gpt-oss-120b"
) -> OpenAICompatProvider:
    return OpenAICompatProvider(
        name,
        f"https://{name}.example/v1",
        f"{name}-key",
        model,
        settings(),
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),  # type: ignore[arg-type]
    )


async def collect(client: LLMClient | OpenAICompatProvider) -> tuple[str, StreamResult]:
    result = StreamResult()
    text = "".join([t async for t in client.stream(MESSAGES, result)])
    return text, result


async def test_streams_tokens_and_usage() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, content=sse_body("Hello ", "world"))

    text, result = await collect(provider("groq", handler))
    assert text == "Hello world"
    assert (result.provider, result.usage.prompt_tokens, result.usage.completion_tokens) == (
        "groq",
        9,
        2,
    )
    body = json.loads(seen[0].content)
    assert seen[0].url == "https://groq.example/v1/chat/completions"
    assert seen[0].headers["authorization"] == "Bearer groq-key"
    assert body["stream"] is True and body["model"] == "openai/gpt-oss-120b"
    assert body["reasoning_effort"] == "low"


async def test_openrouter_headers_and_reasoning() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, content=sse_body("ok"))

    await collect(provider("openrouter", handler, "openai/gpt-oss-120b:free"))
    assert seen[0].headers["http-referer"] == "https://site.example"
    assert seen[0].headers["x-title"] == "Nitya Policy Docs"
    assert json.loads(seen[0].content)["reasoning"] == {"effort": "low", "exclude": True}


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_falls_back_on_429_and_5xx(status: int) -> None:
    primary = provider("groq", lambda r: httpx.Response(status, text="busy"))
    fallback = provider("openrouter", lambda r: httpx.Response(200, content=sse_body("backup")))
    text, result = await collect(LLMClient([primary, fallback]))
    assert text == "backup" and result.provider == "openrouter"


async def test_falls_back_on_timeout() -> None:
    def timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=req)

    fallback = provider("openrouter", lambda r: httpx.Response(200, content=sse_body("backup")))
    text, _ = await collect(LLMClient([provider("groq", timeout), fallback]))
    assert text == "backup"


async def test_400_does_not_fall_back() -> None:
    calls: list[str] = []

    def fallback_handler(req: httpx.Request) -> httpx.Response:
        calls.append("fallback")
        return httpx.Response(200, content=sse_body("backup"))

    primary = provider("groq", lambda r: httpx.Response(400, text="bad model"))
    with pytest.raises(LLMError) as err:
        await collect(LLMClient([primary, provider("openrouter", fallback_handler)]))
    assert err.value.code == "llm_unavailable" and not err.value.started
    assert calls == []


async def test_failure_after_first_token_is_not_hidden() -> None:
    calls: list[str] = []

    def fallback_handler(req: httpx.Request) -> httpx.Response:
        calls.append("fallback")
        return httpx.Response(200, content=sse_body("backup"))

    primary = provider("groq", lambda r: httpx.Response(200, stream=BrokenStream()))
    client = LLMClient([primary, provider("openrouter", fallback_handler)])
    got: list[str] = []
    with pytest.raises(LLMError) as err:
        async for t in client.stream(MESSAGES, StreamResult()):
            got.append(t)
    assert got == ["Hel"]
    assert err.value.started
    assert calls == []  # no switching mid-answer


async def test_both_down() -> None:
    down = lambda r: httpx.Response(503)  # noqa: E731
    with pytest.raises(LLMError) as err:
        await collect(LLMClient([provider("groq", down), provider("openrouter", down)]))
    assert err.value.retryable


async def test_both_rate_limited_tells_when_to_retry() -> None:
    groq = provider("groq", lambda r: httpx.Response(429, headers={"retry-after": "7.2"}))
    openrouter = provider("openrouter", lambda r: httpx.Response(429))
    with pytest.raises(LLMError) as err:
        await collect(LLMClient([groq, openrouter]))
    assert err.value.code == "llm_rate_limited"
    assert err.value.retry_after == 7
    assert "7 seconds" in err.value.message
    assert err.value.attempts == ["groq: 429", "openrouter: 429"]


@pytest.mark.parametrize("fallback_status", [503, 404])
async def test_primary_rate_limited_and_fallback_broken_is_still_rate_limited(
    fallback_status: int,
) -> None:
    # Seen live: Groq 429 (per-minute tokens), OpenRouter 404. Asking again soon will work.
    groq = provider("groq", lambda r: httpx.Response(429, headers={"retry-after": "30"}))
    openrouter = provider("openrouter", lambda r: httpx.Response(fallback_status))
    with pytest.raises(LLMError) as err:
        await collect(LLMClient([groq, openrouter]))
    assert err.value.code == "llm_rate_limited" and err.value.retry_after == 30
    assert err.value.attempts == ["groq: 429", f"openrouter: {fallback_status}"]


async def test_outage_without_rate_limit_lists_attempts() -> None:
    groq = provider("groq", lambda r: httpx.Response(503))
    openrouter = provider("openrouter", lambda r: httpx.Response(404, text="no endpoints"))
    with pytest.raises(LLMError) as err:
        await collect(LLMClient([groq, openrouter]))
    assert err.value.code == "llm_unavailable" and err.value.status == 404
    assert err.value.attempts == ["groq: 503", "openrouter: 404"]


async def test_rejection_reason_is_in_the_log_message(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Alembic's fileConfig (run by the integration tests) disables loggers created before it.
    monkeypatch.setattr(logging.getLogger("app.services.llm"), "disabled", False)
    body = '{"error":{"message":"No endpoints found matching your data policy"}}'
    openrouter = provider("openrouter", lambda r: httpx.Response(404, text=body))
    with pytest.raises(LLMError):
        await collect(LLMClient([openrouter]))
    assert "provider=openrouter status=404" in caplog.text
    assert "No endpoints found matching your data policy" in caplog.text
    assert "openrouter-key" not in caplog.text


async def test_attempts_carry_the_providers_short_reason() -> None:
    body = '{"error":{"message":"No endpoints found matching your data policy","code":404}}'
    groq = provider("groq", lambda r: httpx.Response(429))
    openrouter = provider("openrouter", lambda r: httpx.Response(404, text=body))
    with pytest.raises(LLMError) as err:
        await collect(LLMClient([groq, openrouter]))
    assert err.value.attempts == [
        "groq: 429",
        "openrouter: 404 (No endpoints found matching your data policy)",
    ]
