import hashlib
import math
from collections.abc import Sequence

from app.services.embeddings import EmbeddingError


def fake_vector(text: str, dim: int = 768) -> list[float]:
    """Deterministic unit vector from the text (same text → same vector)."""
    seed = hashlib.sha256(text.encode()).digest()
    raw = [((seed[i % 32] + i * 37) % 251) / 251.0 - 0.5 for i in range(dim)]
    norm = math.sqrt(sum(v * v for v in raw))
    return [v / norm for v in raw]


class FakeEmbeddings:
    """Stands in for Gemini in tests. Records calls; can be told to fail."""

    def __init__(self, dim: int = 768) -> None:
        self.dim = dim
        self.calls: list[int] = []  # batch sizes
        self.fail_with: EmbeddingError | None = None
        self.fail_after_calls: int | None = None

    async def embed_documents(
        self, texts: Sequence[str], title: str | None = None
    ) -> list[list[float]]:
        if self.fail_with is not None and (
            self.fail_after_calls is None or len(self.calls) >= self.fail_after_calls
        ):
            raise self.fail_with
        self.calls.append(len(texts))
        return [fake_vector(t, self.dim) for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        return fake_vector(text, self.dim)

    async def aclose(self) -> None:
        return None
