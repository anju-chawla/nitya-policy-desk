from collections.abc import AsyncIterator, Sequence

from app.services.llm import LLMError, StreamResult, Usage


class FakeProvider:
    """A scripted chat provider: yields `tokens`, or fails before/after some of them."""

    def __init__(self, name: str = "groq", model: str = "openai/gpt-oss-120b") -> None:
        self.name = name
        self.model = model
        self.tokens: list[str] = ["Employees get 20 days. ", "[policy.txt, §1]"]
        self.fail_before: LLMError | None = None
        self.fail_after: int | None = None  # raise after this many tokens
        self.calls: list[list[dict[str, str]]] = []

    async def stream(
        self, messages: Sequence[dict[str, str]], result: StreamResult
    ) -> AsyncIterator[str]:
        self.calls.append(list(messages))
        if self.fail_before is not None:
            raise self.fail_before
        result.provider, result.model = self.name, self.model
        for i, token in enumerate(self.tokens):
            if self.fail_after is not None and i >= self.fail_after:
                raise LLMError("llm_unavailable", "busy", started=True)
            yield token
        result.usage = Usage(100, len(self.tokens))
