"""EmbeddingClient: turns text into 768-number vectors with Gemini (gemini-embedding-2).

Talks to the Gemini REST API over httpx (no SDK, keeps the image small). Batches are capped by
count (EMBEDDING_BATCH_SIZE) and by estimated tokens (EMBEDDING_BATCH_MAX_TOKENS), and a 429 or
5xx is retried with backoff. Running out of the daily free quota fails fast with
`embedding_quota` so the user can retry later.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, Literal, Protocol

import httpx

from app.core.config import Settings

log = logging.getLogger(__name__)

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
TaskType = Literal["RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"]


class EmbeddingError(Exception):
    """Embedding failed. `code` is shown to the user as the document's error_code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class EmbeddingClient(Protocol):
    dim: int

    async def embed_documents(
        self, texts: Sequence[str], title: str | None = None
    ) -> list[list[float]]: ...

    async def embed_query(self, text: str) -> list[float]: ...


def estimate_tokens(text: str) -> int:
    """Rough token count (about 4 characters per token for English). No tokenizer download."""
    return max(1, math.ceil(len(text) / 4))


def make_batches(texts: Sequence[str], max_items: int, max_tokens: int) -> list[list[int]]:
    """Group indexes of `texts` so each batch has at most max_items items and max_tokens tokens."""
    batches: list[list[int]] = []
    current: list[int] = []
    tokens = 0
    for i, text in enumerate(texts):
        t = estimate_tokens(text)
        if current and (len(current) >= max_items or tokens + t > max_tokens):
            batches.append(current)
            current, tokens = [], 0
        current.append(i)
        tokens += t
    if current:
        batches.append(current)
    return batches


def uses_task_type(model: str) -> bool:
    """gemini-embedding-001 takes a taskType field; gemini-embedding-2 rejects it and wants
    task prefixes in the text instead."""
    return model.startswith("gemini-embedding-001")


def with_prefix(text: str, task: TaskType, title: str | None) -> str:
    """Gemini Embedding 2's documented prefixes for search documents and queries."""
    if task == "RETRIEVAL_QUERY":
        return f"task: search result | query: {text}"
    return f"title: {title or 'none'} | text: {text}"


def normalize(values: Sequence[float], dim: int) -> list[float]:
    """Keep the first `dim` numbers and scale to length 1 (Gemini's advice for < 3072 dims)."""
    head = [float(v) for v in values[:dim]]
    if len(head) != dim:
        raise EmbeddingError(
            "embedding_unavailable", f"Embedding has {len(head)} numbers, expected {dim}."
        )
    norm = math.sqrt(sum(v * v for v in head))
    return [v / norm for v in head] if norm else head


_RETRY_DELAY = re.compile(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"')


def _retry_after(response: httpx.Response, attempt: int) -> float:
    """Seconds to wait: Retry-After header, Gemini's RetryInfo, or exponential backoff."""
    header = response.headers.get("retry-after")
    if header and header.replace(".", "", 1).isdigit():
        return float(header)
    match = _RETRY_DELAY.search(response.text)
    if match:
        return float(match.group(1))
    return float(min(2**attempt, 32))


def _is_daily_quota(response: httpx.Response) -> bool:
    return "PerDay" in response.text or "per day" in response.text.lower()


class GeminiEmbeddings:
    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        max_retries: int = 6,
    ) -> None:
        if not settings.gemini_api_key:
            raise ValueError("GEMINI_API_KEY is not set")
        self.dim = settings.embedding_dim
        self._key = settings.gemini_api_key
        self._model = settings.embedding_model
        self._batch_size = min(settings.embedding_batch_size, 100)  # API maximum is 100
        self._batch_tokens = settings.embedding_batch_max_tokens
        self._client = client or httpx.AsyncClient(timeout=settings.embedding_timeout_seconds)
        self._sleep = sleep
        self._max_retries = max_retries

    async def aclose(self) -> None:
        await self._client.aclose()

    async def embed_documents(
        self, texts: Sequence[str], title: str | None = None
    ) -> list[list[float]]:
        out: list[list[float]] = []
        for batch in make_batches(texts, self._batch_size, self._batch_tokens):
            out.extend(await self._embed([texts[i] for i in batch], "RETRIEVAL_DOCUMENT", title))
        return out

    async def embed_query(self, text: str) -> list[float]:
        return (await self._embed([text], "RETRIEVAL_QUERY"))[0]

    def _request(self, text: str, task: TaskType, title: str | None) -> dict[str, Any]:
        item: dict[str, Any] = {
            "model": f"models/{self._model}",
            "outputDimensionality": self.dim,
        }
        if uses_task_type(self._model):
            item["content"] = {"parts": [{"text": text}]}
            item["taskType"] = task
        else:
            item["content"] = {"parts": [{"text": with_prefix(text, task, title)}]}
        return item

    async def _embed(
        self, texts: list[str], task: TaskType, title: str | None = None
    ) -> list[list[float]]:
        model = f"models/{self._model}"
        body: dict[str, Any] = {"requests": [self._request(t, task, title) for t in texts]}
        url = f"{GEMINI_BASE_URL}/{model}:batchEmbedContents"
        for attempt in range(self._max_retries + 1):
            try:
                response = await self._client.post(
                    url, json=body, headers={"x-goog-api-key": self._key}
                )
            except httpx.HTTPError as exc:
                log.warning("embedding request failed", extra={"error": str(exc)})
                if attempt == self._max_retries:
                    raise EmbeddingError(
                        "embedding_unavailable", "The embedding service can't be reached."
                    ) from exc
                await self._sleep(float(min(2**attempt, 32)))
                continue
            if response.status_code == 200:
                embeddings = response.json().get("embeddings", [])
                if len(embeddings) != len(texts):
                    raise EmbeddingError(
                        "embedding_unavailable", "The embedding service returned the wrong count."
                    )
                return [normalize(e.get("values", []), self.dim) for e in embeddings]
            if response.status_code == 429 and _is_daily_quota(response):
                raise EmbeddingError(
                    "embedding_quota",
                    "Today's free processing limit is used up. Try again tomorrow.",
                )
            retryable = response.status_code == 429 or response.status_code >= 500
            log.warning(
                "embedding request rejected",
                extra={"status": response.status_code, "attempt": attempt},
            )
            if not retryable or attempt == self._max_retries:
                if response.status_code == 429:
                    raise EmbeddingError(
                        "embedding_quota", "The processing service is busy. Try again in a minute."
                    )
                raise EmbeddingError(
                    "embedding_unavailable",
                    f"The embedding service refused the request ({response.status_code}).",
                )
            await self._sleep(min(_retry_after(response, attempt), 60.0))
        raise AssertionError("unreachable")


def build_embeddings(settings: Settings) -> GeminiEmbeddings | None:
    """None when GEMINI_API_KEY isn't set: documents then fail with embedding_unavailable."""
    return GeminiEmbeddings(settings) if settings.gemini_api_key else None
