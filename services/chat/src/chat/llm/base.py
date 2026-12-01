"""What the service needs from a language model, and nothing more.

Any model that can take a conversation plus a list of tools, and reply with either text or a request to
use a tool, can sit behind this. Ollama is one implementation; tests use a scripted fake.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ToolCall:
    """The model asking for a tool to be used. Arguments are whatever the model sent, not yet checked."""

    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ModelReply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


class ModelUnavailable(Exception):
    """The model could not be reached or did not answer in time."""


class ChatModel(Protocol):
    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelReply:
        """Send the conversation and the tool list; return the model's reply.

        Raises ModelUnavailable if the model cannot be reached or times out.
        """
        ...

    def stream(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> AsyncIterator["str | ModelReply"]:
        """The same request, with the reply's text given piece by piece as the model writes it.

        Yields each piece of text as it arrives and, last of all, the whole ModelReply, which is what
        `complete` would have returned. Raises ModelUnavailable as `complete` does, possibly after
        some text has been yielded.
        """
        ...
