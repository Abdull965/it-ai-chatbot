"""A language model served by Ollama."""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from chat.llm.base import ModelReply, ModelUnavailable, ToolCall

# How long to wait for the model server to accept a connection, as opposed to answering.
CONNECT_SECONDS = 5.0

class OllamaModel:
    def __init__(self, base_url: str, model: str, *, timeout_seconds: float = 60.0, context_tokens: int = 8192) -> None:
        self._model = model
        self._context_tokens = context_tokens
        # A model that is thinking gets the full time. One that cannot be reached at all (a firewall
        # silently dropping the connection, say) is known within five seconds, so the student is told
        # "not available" promptly. Found on 2026-11-25: that case took the full minute.
        self._client = httpx.AsyncClient(base_url=base_url, timeout=httpx.Timeout(timeout_seconds, connect=CONNECT_SECONDS))

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelReply:
        body = await self._post_with_one_retry(self._request(messages, tools, stream=False))
        if not isinstance(body, dict):
            raise ModelUnavailable("The language model sent an answer that could not be understood.")
        message = _message_in(body)
        return ModelReply(text=_text_in(message).strip(), tool_calls=_read_tool_calls(message))

    async def stream(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> AsyncIterator[str | ModelReply]:
        request = self._request(messages, tools, stream=True)
        for attempt in (1, 2):
            text: list[str] = []
            tool_calls: list[ToolCall] = []
            finished = False
            try:
                async with self._client.stream("POST", "/api/chat", json=request) as response:
                    response.raise_for_status()
                    # One JSON object per line, each carrying the next piece of the reply.
                    async for line in response.aiter_lines():
                        part = json.loads(line) if line.strip() else None
                        if not isinstance(part, dict):
                            continue
                        # Once a reply has begun, the server can only report a failure (the model
                        # crashing, memory running out) as a line of the reply.
                        if part.get("error"):
                            raise ModelUnavailable(f"The language model stopped while answering: {part['error']}")
                        message = _message_in(part)
                        tool_calls += _read_tool_calls(message)
                        piece = _text_in(message)
                        if piece:
                            text.append(piece)
                            yield piece
                        finished = finished or part.get("done") is True
            except (httpx.HTTPError, json.JSONDecodeError, UnicodeEncodeError) as error:
                # The same one more try as a whole reply gets, but only while nothing has been passed
                # on: words already given cannot be taken back and sent again.
                if attempt == 1 and not text and _worth_retrying(error):
                    continue
                raise ModelUnavailable(f"The language model did not answer: {error}") from error
            if not finished:
                # Without this, half a reply from a connection that closed early would pass for a whole one.
                raise ModelUnavailable("The language model's reply ended before it was complete.")
            yield ModelReply(text="".join(text).strip(), tool_calls=tool_calls)
            return

    def _request(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], *, stream: bool) -> dict[str, Any]:
        return {
            "model": self._model,
            "messages": messages,
            "tools": tools,
            "stream": stream,
            # The model's "thinking out loud" mode makes answers several times slower. The jobs it is
            # given here (writing a reply or asking for one more search, checking passages, reading a
            # reply again, writing the note for staff) do not need it.
            "think": False,
            "options": {
                # Zero randomness: the same question gets the same decision, which makes behaviour testable.
                "temperature": 0,
                # Stated explicitly. Left to its default, Ollama may use a small window and silently drop
                # the start of a long prompt, which is where our instructions are.
                "num_ctx": self._context_tokens,
                # A ceiling on the length of one answer, so a reply that runs away cannot hold the
                # graphics card until the timeout. Troubleshooting steps fit comfortably inside it.
                "num_predict": 700,
            },
        }

    async def _post_with_one_retry(self, request: dict[str, Any]) -> dict[str, Any]:
        # A busy model server now and then fails a single request and answers the next one. One more try
        # turns that into a short delay for the student instead of an error. More than one would only pile
        # extra work onto a server that is already struggling.
        for attempt in (1, 2):
            try:
                response = await self._client.post("/api/chat", json=request)
                response.raise_for_status()
                return response.json()
            except (httpx.HTTPError, json.JSONDecodeError, UnicodeEncodeError) as error:
                if attempt == 2 or not _worth_retrying(error):
                    raise ModelUnavailable(f"The language model did not answer: {error}") from error
        raise AssertionError("unreachable")

    async def close(self) -> None:
        await self._client.aclose()


def _worth_retrying(error: Exception) -> bool:
    """True for failures that are likely to pass: the server erred or was slow. A rejected request is not."""
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code >= 500
    return isinstance(error, httpx.TransportError)


# What the model server sends is read without trusting its shape: a field of the wrong kind counts as
# a field that is not there, so a malformed answer becomes an empty one and not a crash.

def _message_in(part: dict[str, Any]) -> dict[str, Any]:
    message = part.get("message")
    return message if isinstance(message, dict) else {}


def _text_in(message: dict[str, Any]) -> str:
    text = message.get("content")
    return text if isinstance(text, str) else ""


def _read_tool_calls(message: dict[str, Any]) -> list[ToolCall]:
    calls = []
    requested = message.get("tool_calls")
    for call in requested if isinstance(requested, list) else []:
        function = call.get("function") if isinstance(call, dict) else None
        if not isinstance(function, dict):
            function = {}
        arguments = function.get("arguments")
        # Ollama normally gives arguments as an object. Some models send them as JSON text instead.
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except json.JSONDecodeError:
                arguments = {}
        calls.append(ToolCall(name=str(function.get("name") or ""), arguments=arguments if isinstance(arguments, dict) else {}))
    return calls
