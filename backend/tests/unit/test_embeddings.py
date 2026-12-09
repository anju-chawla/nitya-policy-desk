import json
import math

import httpx
import pytest

from app.core.config import Settings
from app.services.embeddings import EmbeddingError, GeminiEmbeddings, make_batches, normalize


def settings(**extra: object) -> Settings:
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://x/y",
        gemini_api_key="test-key",
        **extra,  # type: ignore[arg-type]
    )


class Recorder:
    def __init__(self, responses: list[httpx.Response] | None = None, dims: int = 768) -> None:
        self.requests: list[httpx.Request] = []
        self.responses = responses or []
        self.dims = dims
        self.sleeps: list[float] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.responses:
            return self.responses.pop(0)
        n = len(json.loads(request.content)["requests"])
        return httpx.Response(
            200, json={"embeddings": [{"values": [1.0] * self.dims} for _ in range(n)]}
        )

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)

    def client(self, **extra: object) -> GeminiEmbeddings:
        return GeminiEmbeddings(
            settings(**extra),
            client=httpx.AsyncClient(transport=httpx.MockTransport(self.handler)),
            sleep=self.sleep,
        )


def test_250_chunks_make_3_batches() -> None:
    assert [len(b) for b in make_batches(["short text"] * 250, 100, 20000)] == [100, 100, 50]


def test_batches_respect_the_token_cap() -> None:
    texts = ["x" * 3200] * 10  # 800 tokens each
    assert [len(b) for b in make_batches(texts, 100, 2000)] == [2, 2, 2, 2, 2]


async def test_request_shape_and_order() -> None:
    rec = Recorder()
    vectors = await rec.client().embed_documents(
        [f"text {i}" for i in range(250)], title="leave.pdf"
    )
    assert len(vectors) == 250 and len(rec.requests) == 3
    req = rec.requests[0]
    assert req.url.path.endswith("/models/gemini-embedding-2:batchEmbedContents")
    assert req.headers["x-goog-api-key"] == "test-key"
    item = json.loads(req.content)["requests"][0]
    assert item["model"] == "models/gemini-embedding-2"
    assert "taskType" not in item  # gemini-embedding-2 rejects it
    assert item["outputDimensionality"] == 768
    assert item["content"] == {"parts": [{"text": "title: leave.pdf | text: text 0"}]}
    assert math.isclose(sum(v * v for v in vectors[0]), 1.0)  # normalized


async def test_query_prefix() -> None:
    rec = Recorder()
    assert len(await rec.client().embed_query("how many leave days?")) == 768
    item = json.loads(rec.requests[0].content)["requests"][0]
    assert item["content"]["parts"][0]["text"] == (
        "task: search result | query: how many leave days?"
    )


async def test_embedding_001_uses_task_type() -> None:
    rec = Recorder()
    client = rec.client(embedding_model="gemini-embedding-001")
    await client.embed_documents(["text"])
    await client.embed_query("q")
    doc_item, query_item = (json.loads(r.content)["requests"][0] for r in rec.requests)
    assert doc_item["taskType"] == "RETRIEVAL_DOCUMENT"
    assert doc_item["content"] == {"parts": [{"text": "text"}]}
    assert query_item["taskType"] == "RETRIEVAL_QUERY"


async def test_429_is_retried_with_backoff() -> None:
    busy = httpx.Response(429, json={"error": {"details": [{"retryDelay": "7s"}]}})
    rec = Recorder([busy, httpx.Response(503, text="down")])
    vectors = await rec.client().embed_documents(["a", "b"])
    assert len(vectors) == 2
    assert len(rec.requests) == 3
    assert rec.sleeps == [7.0, 2.0]  # Gemini's retryDelay, then backoff


async def test_daily_quota_fails_fast() -> None:
    rec = Recorder(
        [httpx.Response(429, text='{"quotaId": "EmbedContentRequestsPerDayPerProjectPerModel"}')]
    )
    with pytest.raises(EmbeddingError) as err:
        await rec.client().embed_documents(["a"])
    assert err.value.code == "embedding_quota"
    assert len(rec.requests) == 1


async def test_gives_up_after_retries() -> None:
    rec = Recorder([httpx.Response(500)] * 10)
    with pytest.raises(EmbeddingError) as err:
        await rec.client().embed_documents(["a"])
    assert err.value.code == "embedding_unavailable"
    assert len(rec.requests) == 7  # first try + 6 retries


async def test_bad_request_is_not_retried() -> None:
    rec = Recorder([httpx.Response(400, text="API key not valid")])
    with pytest.raises(EmbeddingError) as err:
        await rec.client().embed_documents(["a"])
    assert err.value.code == "embedding_unavailable"
    assert len(rec.requests) == 1


async def test_wrong_vector_size_is_rejected() -> None:
    rec = Recorder(dims=512)
    with pytest.raises(EmbeddingError):
        await rec.client().embed_documents(["a"])


def test_longer_vectors_are_truncated_and_normalized() -> None:
    v = normalize([3.0, 4.0] + [100.0] * 10, 2)
    assert v == [0.6, 0.8]
