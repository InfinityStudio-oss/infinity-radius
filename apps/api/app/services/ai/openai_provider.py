"""OpenAI implementation of AIProvider, over the Responses API via httpx.

Calls are stateless (`store: false`, no previous_response_id): each round
sends the full input — prior turns, the model's own output items from the
previous round in their original order (which carries any reasoning items
a reasoning model needs), then `function_call_output` items.

The API key lives only in the Authorization header of outbound requests.
It is never logged: errors are mapped to a fixed code, and response bodies
from the provider are never echoed back to callers.
"""

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx
import structlog

from app.services.ai.provider import (
    AIProvider,
    AIProviderError,
    ProviderHealth,
    ProviderTurn,
    StreamEvent,
    TextDelta,
    ToolCall,
    ToolSpec,
    TurnComplete,
    Usage,
)

logger = structlog.get_logger("app.ai.openai")


def _error_for_status(status: int) -> AIProviderError:
    if status in (401, 403):
        return AIProviderError("auth", f"provider rejected credentials ({status})")
    if status == 429:
        return AIProviderError("rate_limited", "provider rate limit")
    if status >= 500:
        return AIProviderError("unavailable", f"provider error ({status})")
    return AIProviderError("bad_response", f"provider rejected request ({status})")


def _usage(raw: dict[str, Any] | None) -> Usage:
    raw = raw or {}
    return Usage(
        input_tokens=int(raw.get("input_tokens") or 0),
        output_tokens=int(raw.get("output_tokens") or 0),
    )


def _text_of(item: dict[str, Any]) -> str:
    if item.get("type") != "message":
        return ""
    parts = item.get("content") or []
    return "".join(
        str(p.get("text", ""))
        for p in parts
        if isinstance(p, dict) and p.get("type") == "output_text"
    )


def _turn_from_items(items: list[dict[str, Any]], usage: Usage) -> ProviderTurn:
    turn = ProviderTurn(history_items=list(items), usage=usage)
    for item in items:
        if item.get("type") == "function_call":
            turn.tool_calls.append(
                ToolCall(
                    call_id=str(item.get("call_id", "")),
                    name=str(item.get("name", "")),
                    arguments=str(item.get("arguments") or "{}"),
                )
            )
        else:
            turn.text += _text_of(item)
    return turn


class OpenAIProvider(AIProvider):
    name = "openai"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        timeout_seconds: float = 45.0,
        max_output_tokens: int = 1200,
        embedding_model: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.model = model
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._max_output_tokens = max_output_tokens
        self._embedding_model = embedding_model
        self._transport = transport

    def __repr__(self) -> str:  # never include the key
        return f"OpenAIProvider(model={self.model!r})"

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(self._timeout, connect=10.0),
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
            },
            transport=self._transport,
        )

    # --- history items -------------------------------------------------
    def user_item(self, text: str) -> dict[str, Any]:
        return {"role": "user", "content": text}

    def assistant_item(self, text: str) -> dict[str, Any]:
        return {"role": "assistant", "content": text}

    def tool_result_item(self, call: ToolCall, output: str) -> dict[str, Any]:
        return {"type": "function_call_output", "call_id": call.call_id, "output": output}

    def _body(
        self, *, instructions: str, items: list[dict[str, Any]], tools: list[ToolSpec], stream: bool
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "instructions": instructions,
            "input": items,
            "max_output_tokens": self._max_output_tokens,
            "store": False,
            "stream": stream,
        }
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.parameters,
                    "strict": False,
                }
                for t in tools
            ]
            body["tool_choice"] = "auto"
        return body

    # --- generation ----------------------------------------------------
    async def generate_response(
        self, *, instructions: str, items: list[dict[str, Any]], tools: list[ToolSpec]
    ) -> ProviderTurn:
        try:
            async with self._client() as client:
                response = await client.post(
                    "/responses",
                    json=self._body(
                        instructions=instructions, items=items, tools=tools, stream=False
                    ),
                )
        except httpx.TimeoutException as exc:
            raise AIProviderError("timeout") from exc
        except httpx.HTTPError as exc:
            raise AIProviderError("unavailable", type(exc).__name__) from exc
        if response.status_code >= 400:
            raise _error_for_status(response.status_code)
        try:
            data = response.json()
        except ValueError as exc:
            raise AIProviderError("bad_response", "non-JSON response") from exc
        if data.get("error"):
            raise AIProviderError("bad_response", "response error")
        output = [i for i in (data.get("output") or []) if isinstance(i, dict)]
        return _turn_from_items(output, _usage(data.get("usage")))

    async def stream_response(
        self, *, instructions: str, items: list[dict[str, Any]], tools: list[ToolSpec]
    ) -> AsyncIterator[StreamEvent]:
        done_items: list[tuple[int, dict[str, Any]]] = []
        usage = Usage()
        completed = False
        try:
            async with (
                self._client() as client,
                client.stream(
                    "POST",
                    "/responses",
                    json=self._body(
                        instructions=instructions, items=items, tools=tools, stream=True
                    ),
                ) as response,
            ):
                if response.status_code >= 400:
                    await response.aread()
                    raise _error_for_status(response.status_code)
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if not payload or payload == "[DONE]":
                        continue
                    try:
                        event = json.loads(payload)
                    except ValueError:
                        continue
                    kind = event.get("type")
                    if kind == "response.output_text.delta":
                        delta = event.get("delta")
                        if isinstance(delta, str) and delta:
                            yield TextDelta(delta)
                    elif kind == "response.output_item.done":
                        item = event.get("item")
                        if isinstance(item, dict):
                            done_items.append((int(event.get("output_index") or 0), item))
                    elif kind == "response.completed":
                        usage = _usage((event.get("response") or {}).get("usage"))
                        completed = True
                    elif kind == "response.incomplete":
                        # Hit max_output_tokens or similar: keep what we have.
                        usage = _usage((event.get("response") or {}).get("usage"))
                        completed = True
                    elif kind in ("response.failed", "error"):
                        raise AIProviderError("unavailable", "provider reported failure")
        except httpx.TimeoutException as exc:
            raise AIProviderError("timeout") from exc
        except httpx.HTTPError as exc:
            raise AIProviderError("unavailable", type(exc).__name__) from exc
        if not completed and not done_items:
            raise AIProviderError("bad_response", "stream ended without output")
        ordered = [item for _, item in sorted(done_items, key=lambda pair: pair[0])]
        yield TurnComplete(_turn_from_items(ordered, usage))

    # --- other capabilities --------------------------------------------
    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not self._embedding_model:
            raise AIProviderError("not_configured", "no embedding model configured")
        try:
            async with self._client() as client:
                response = await client.post(
                    "/embeddings", json={"model": self._embedding_model, "input": texts}
                )
        except httpx.HTTPError as exc:
            raise AIProviderError("unavailable", type(exc).__name__) from exc
        if response.status_code >= 400:
            raise _error_for_status(response.status_code)
        rows = response.json().get("data") or []
        return [list(map(float, row.get("embedding") or [])) for row in rows]

    async def moderate_input(self, text: str) -> bool:
        try:
            async with self._client() as client:
                response = await client.post("/moderations", json={"input": text})
        except httpx.HTTPError as exc:
            raise AIProviderError("unavailable", type(exc).__name__) from exc
        if response.status_code >= 400:
            raise _error_for_status(response.status_code)
        results = response.json().get("results") or []
        return any(bool(r.get("flagged")) for r in results if isinstance(r, dict))

    async def health_check(self) -> ProviderHealth:
        started = time.monotonic()
        try:
            async with self._client() as client:
                response = await client.get(f"/models/{self.model}")
        except httpx.HTTPError:
            return ProviderHealth(ok=False, latency_ms=None, error_code="unavailable")
        latency = int((time.monotonic() - started) * 1000)
        if response.status_code >= 400:
            return ProviderHealth(
                ok=False,
                latency_ms=latency,
                error_code=_error_for_status(response.status_code).code,
            )
        return ProviderHealth(ok=True, latency_ms=latency)
