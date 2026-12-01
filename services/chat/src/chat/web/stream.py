"""A reply sent to the page while it is being made, so the student watches it arrive.

The response is a stream of server-sent events. Each is one line, `data: ` followed by a JSON object,
and a blank line. In the order they can come:

    {"event": "stage", "stage": "searching" | "writing" | "checking" | "note"}   a step has begun
    {"event": "text", "text": "..."}     the next part of the reply, already through the checks
    {"event": "retract"}                 the text so far is not the reply after all: take it down
    {"event": "reply", "reply": ..., "basis": ..., "sources": [...], "handover": ...}
    {"event": "error", "code": ..., "message": ...}

The stream always ends with one "reply" or one "error", and that event is the final word. The "text"
events are a preview of it: the page shows them, then draws the reply again from the "reply" event,
which carries what only the finished reply has (what it rests on, its sources, an offer of staff).
"""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi.responses import StreamingResponse

_LAST = ("reply", "error")


class Events:
    """Collects what happens while a reply is made (it is the `progress` of answer.respond) and hands
    it out as the lines of the stream."""

    def __init__(self) -> None:
        self._waiting: asyncio.Queue[dict[str, Any]] = asyncio.Queue()

    def stage(self, name: str) -> None:
        self._waiting.put_nowait({"event": "stage", "stage": name})

    def text(self, piece: str) -> None:
        self._waiting.put_nowait({"event": "text", "text": piece})

    def retract(self) -> None:
        self._waiting.put_nowait({"event": "retract"})

    def finish(self, event: str, **fields: Any) -> None:
        """The reply, or the error, that ends the stream."""
        self._waiting.put_nowait({"event": event, **fields})

    def response(self, work: asyncio.Task) -> StreamingResponse:
        """The stream, for as long as `work` is making the reply. `work` must end by calling finish().
        If the student goes away first, the work is stopped: nobody is left to read the reply."""
        return StreamingResponse(self._lines(work), media_type="text/event-stream")

    async def _lines(self, work: asyncio.Task) -> AsyncIterator[str]:
        try:
            while True:
                event = await self._waiting.get()
                yield f"data: {json.dumps(event)}\n\n"
                if event["event"] in _LAST:
                    return
        finally:
            work.cancel()
