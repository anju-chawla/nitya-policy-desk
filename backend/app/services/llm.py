"""LLMClient: OpenAI-compatible chat streaming with a fallback provider.

Primary (Groq) is tried first. On a 429, a 5xx, a timeout or a connection error **before the
first token**, the fallback (OpenRouter) is used. A 4xx other than 429 is a bug in our request,
so it isn't retried elsewhere. A failure after tokens have streamed can't be hidden from the user
any more: it surfaces as LLMError(started=True) and the answer is saved as `partial`.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.core.config import Settings

log = logging.getLogger(__name__)


class LLMError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        started: bool = False,
        status: int | None = None,
        retry_after: float | None = None,
        attempts: list[str] | None = None,
        reason: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable  # worth trying the fallback
        self.started = started  # tokens were already streamed
        self.status = status  # the provider's HTTP status, when it answered
        self.retry_after = retry_after  # seconds, from a 429's Retry-After
        self.attempts = attempts or []  # "groq: 429", "openrouter: timeout" (no secrets)
        self.reason = reason  # the provider's own short error message, for a rejected request


def _reason(body: str) -> str | None:
    """The provider's error.message (OpenAI-style JSON), shortened. Never the request or key."""
    try:
        message = json.loads(body).get("error", {}).get("message")
    except (ValueError, AttributeError):
        return None
    return " ".join(str(message).split())[:120] if message else None


def _retry_after(value: str | None) -> float | None:
    try:
        seconds = float(value) if value else None
    except ValueError:
        return None
    return seconds if seconds is not None and seconds >= 0 else None


@dataclass
class Usage:
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


@dataclass
class StreamResult:
    """Filled in while streaming: which provider answered and the token usage."""

    provider: str = ""
    model: str = ""
    usage: Usage = field(default_factory=Usage)


class ChatProvider(Protocol):
    name: str
    model: str

    def stream(
        self, messages: Sequence[dict[str, str]], result: StreamResult
    ) -> AsyncIterator[str]: ...


BUSY = "The AI service is busy. Please try again in a minute."


class OpenAICompatProvider:
    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: str,
        model: str,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.name = name
        self.model = model
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._key = api_key
        self._settings = settings
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(settings.llm_timeout_seconds, connect=10.0)
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def _body(self, messages: Sequence[dict[str, str]]) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": list(messages),
            "stream": True,
            "temperature": self._settings.llm_temperature,
            "max_tokens": self._settings.llm_max_tokens,
            "stream_options": {"include_usage": True},
        }
        # gpt-oss thinks before answering; little thinking is needed to quote a context.
        if "gpt-oss" in self.model:
            if self.name == "openrouter":
                body["reasoning"] = {"effort": "low", "exclude": True}
            else:
                body["reasoning_effort"] = "low"
        return body

    def _headers(self) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self._key}", "Accept": "text/event-stream"}
        if self.name == "openrouter":
            if self._settings.openrouter_site_url:
                headers["HTTP-Referer"] = self._settings.openrouter_site_url
            if self._settings.openrouter_app_name:
                headers["X-Title"] = self._settings.openrouter_app_name
        return headers

    async def stream(
        self, messages: Sequence[dict[str, str]], result: StreamResult
    ) -> AsyncIterator[str]:
        started = False
        try:
            async with self._client.stream(
                "POST", self._url, json=self._body(messages), headers=self._headers()
            ) as response:
                if response.status_code != 200:
                    await response.aread()
                    status = response.status_code
                    # The log format prints only the message, so the details go in it.
                    log.warning(
                        "llm request rejected: provider=%s status=%s body=%s",
                        self.name,
                        status,
                        response.text[:300].replace("\n", " "),
                    )
                    retryable = status == 429 or status >= 500
                    raise LLMError(
                        "llm_unavailable",
                        BUSY if retryable else "The AI service rejected the request.",
                        retryable=retryable,
                        status=status,
                        retry_after=_retry_after(response.headers.get("retry-after"))
                        if status == 429
                        else None,
                        reason=_reason(response.text) if status != 429 else None,
                    )
                result.provider, result.model = self.name, self.model
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue  # blank lines and ": keep-alive" comments
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    if chunk.get("error"):
                        raise LLMError(
                            "llm_unavailable", BUSY, retryable=not started, started=started
                        )
                    usage = chunk.get("usage")
                    if usage:
                        result.usage = Usage(
                            usage.get("prompt_tokens"), usage.get("completion_tokens")
                        )
                    for choice in chunk.get("choices") or []:
                        text = (choice.get("delta") or {}).get("content")
                        if text:
                            started = True
                            yield text
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            log.warning("llm connection failed: provider=%s error=%r", self.name, exc)
            raise LLMError("llm_unavailable", BUSY, retryable=not started, started=started) from exc
        except json.JSONDecodeError as exc:
            raise LLMError("llm_unavailable", BUSY, retryable=not started, started=started) from exc
        except LLMError as exc:
            exc.started = exc.started or started
            raise


class LLMClient:
    """Tries each provider in order until one starts streaming."""

    def __init__(self, providers: Sequence[ChatProvider]) -> None:
        if not providers:
            raise ValueError("at least one LLM provider is needed")
        self.providers = list(providers)

    @property
    def primary(self) -> ChatProvider:
        return self.providers[0]

    async def stream(
        self, messages: Sequence[dict[str, str]], result: StreamResult
    ) -> AsyncIterator[str]:
        failures: list[LLMError] = []
        attempts: list[str] = []
        for provider in self.providers:
            started = False
            try:
                async for text in provider.stream(messages, result):
                    started = True
                    yield text
                return
            except LLMError as exc:
                attempt = f"{provider.name}: {exc.status or 'no response'}"
                attempts.append(f"{attempt} ({exc.reason})" if exc.reason else attempt)
                exc.attempts = list(attempts)
                if started or exc.started:
                    exc.started = True
                    raise
                failures.append(exc)
                if not exc.retryable:
                    break  # our request is wrong (4xx): another provider won't help
                log.warning("llm falling back: from=%s status=%s", provider.name, exc.status)
        raise _all_failed(failures, attempts)

    async def aclose(self) -> None:
        for provider in self.providers:
            close = getattr(provider, "aclose", None)
            if close is not None:
                await close()


def _all_failed(failures: list[LLMError], attempts: list[str]) -> LLMError:
    """Every provider failed before streaming.

    If any of them was only rate-limited, asking again shortly will work, so say when.
    """
    if any(f.status == 429 for f in failures):
        hints = [f.retry_after for f in failures if f.retry_after]
        wait = max(1, min(60, round(min(hints)))) if hints else 30
        return LLMError(
            "llm_rate_limited",
            f"The AI service is at its free-tier limit. Try again in {wait} seconds.",
            retryable=True,
            retry_after=wait,
            attempts=attempts,
        )
    last = failures[-1]
    last.attempts = attempts
    return last


def build_llm(settings: Settings) -> LLMClient | None:
    """None when no provider has an API key: questions then fail with llm_unavailable."""
    providers: list[ChatProvider] = []
    if settings.llm_primary_api_key:
        providers.append(
            OpenAICompatProvider(
                settings.llm_primary_provider,
                settings.llm_primary_base_url,
                settings.llm_primary_api_key,
                settings.llm_primary_model,
                settings,
            )
        )
    if settings.llm_fallback_api_key:
        providers.append(
            OpenAICompatProvider(
                settings.llm_fallback_provider,
                settings.llm_fallback_base_url,
                settings.llm_fallback_api_key,
                settings.llm_fallback_model,
                settings,
            )
        )
    return LLMClient(providers) if providers else None
