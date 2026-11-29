"""Provider-neutral contract for Infinity AI.

Nothing outside app/services/ai/openai_provider.py (or a future sibling)
knows which LLM vendor is in use. The assistant service speaks only in
these types: tool specs in, text deltas / tool calls / usage out.
Provider-specific history items are carried as opaque dicts so a stateless
multi-round tool loop can replay them exactly as the provider requires.
"""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class ProviderTurn:
    """One model round. `history_items` are the provider's own output
    items, to be appended verbatim before tool results on the next round."""

    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    history_items: list[dict[str, Any]] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class TurnComplete:
    turn: ProviderTurn


StreamEvent = TextDelta | TurnComplete

ProviderErrorCode = Literal[
    "not_configured", "auth", "rate_limited", "unavailable", "timeout", "bad_response", "refused"
]


class AIProviderError(Exception):
    """Raised for any provider failure. `code` is safe to log and return;
    the message never contains credentials or prompt content."""

    def __init__(self, code: ProviderErrorCode, message: str = "") -> None:
        super().__init__(message or code)
        self.code: ProviderErrorCode = code


@dataclass(frozen=True)
class ProviderHealth:
    ok: bool
    latency_ms: int | None
    error_code: str | None = None


class AIProvider(ABC):
    name: str
    model: str

    @abstractmethod
    def user_item(self, text: str) -> dict[str, Any]:
        """A user message in this provider's history format."""

    @abstractmethod
    def assistant_item(self, text: str) -> dict[str, Any]:
        """A prior assistant answer in this provider's history format."""

    @abstractmethod
    def tool_result_item(self, call: ToolCall, output: str) -> dict[str, Any]:
        """The item that returns a tool's output for `call`."""

    @abstractmethod
    async def generate_response(
        self, *, instructions: str, items: list[dict[str, Any]], tools: list[ToolSpec]
    ) -> ProviderTurn: ...

    @abstractmethod
    def stream_response(
        self, *, instructions: str, items: list[dict[str, Any]], tools: list[ToolSpec]
    ) -> AsyncIterator[StreamEvent]: ...

    async def tool_call(
        self,
        *,
        instructions: str,
        items: list[dict[str, Any]],
        tools: list[ToolSpec],
    ) -> list[ToolCall]:
        """Ask the model which tools it wants, without needing its text."""
        return (
            await self.generate_response(instructions=instructions, items=items, tools=tools)
        ).tool_calls

    @abstractmethod
    async def embed(self, texts: list[str]) -> list[list[float]]: ...

    @abstractmethod
    async def moderate_input(self, text: str) -> bool:
        """True if the provider's moderation flags the text."""

    @abstractmethod
    async def health_check(self) -> ProviderHealth: ...
