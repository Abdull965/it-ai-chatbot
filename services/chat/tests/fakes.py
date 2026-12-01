"""Stand-ins used by the tests in place of a real language model."""

from typing import Any

from chat.llm.base import ModelReply, ModelUnavailable, ToolCall


class ScriptedModel:
    """Gives back prepared replies in order, and remembers what it was sent."""

    def __init__(self, *replies: ModelReply) -> None:
        self._replies = list(replies)
        self.requests: list[list[dict[str, Any]]] = []
        # The names of the tools on offer in each request, in step with `requests`.
        self.tool_names: list[list[str]] = []

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelReply:
        self.requests.append(list(messages))
        self.tool_names.append([tool["function"]["name"] for tool in tools])
        if not self._replies:
            raise AssertionError("The model was asked more times than the test prepared replies for.")
        return self._replies.pop(0)

    async def stream(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]):
        """The next prepared reply, its text given a word at a time and then the whole reply."""
        reply = await self.complete(messages, tools)
        for position, word in enumerate(reply.text.split(" ") if reply.text else []):
            yield word if position == 0 else " " + word
        yield reply


def second_reading(*used: int, advice: bool = True, beyond: bool = False, offers_staff: bool = False, needs_staff: bool = False) -> ModelReply:
    """What the model sends back when it reads a reply a second time (second_reading.py): the numbers
    of the passages the reply used, whether it gives advice, goes beyond them and offers IT staff, and
    whether the student's situation is one for staff."""
    return ModelReply(tool_calls=[ToolCall("report_basis", {
        "gives_advice": advice, "passages_used": list(used), "beyond_passages": beyond,
        "offers_staff": offers_staff, "needs_staff": needs_staff})])


def handover_note(summary: str, category: str = "wifi", steps: list[str] | None = None) -> ModelReply:
    """What the model sends back when asked for the note IT staff would be given (handover.py)."""
    return ModelReply(tool_calls=[ToolCall("offer_handover", {"problem_summary": summary, "steps_tried": steps or [], "category": category})])


class WatchingPage:
    """Stands in for a page that shows a reply while it is made: remembers everything it was told."""

    def __init__(self) -> None:
        # In order: ("stage", name), ("text", piece) and ("retract",).
        self.told: list[tuple[str, ...]] = []

    def stage(self, name: str) -> None:
        self.told.append(("stage", name))

    def text(self, piece: str) -> None:
        self.told.append(("text", piece))

    def retract(self) -> None:
        self.told.append(("retract",))

    @property
    def stages(self) -> list[str]:
        return [event[1] for event in self.told if event[0] == "stage"]

    @property
    def ever_shown(self) -> str:
        """Every piece of text it was given, joined, whether or not it was later taken back."""
        return "".join(event[1] for event in self.told if event[0] == "text")

    @property
    def on_screen(self) -> str:
        """What a page that followed along would be showing now."""
        text = ""
        for event in self.told:
            text = "" if event[0] == "retract" else text + event[1] if event[0] == "text" else text
        return text


class RecordingTickets:
    """Stands in for the ticket store: remembers what it was asked to store and hands out references."""

    def __init__(self) -> None:
        self.created: list = []

    async def create(self, ticket) -> str:
        self.created.append(ticket)
        return f"IT-TEST-{len(self.created):04d}"


class DownModel:
    """A model that cannot be reached."""

    async def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ModelReply:
        raise ModelUnavailable("connection refused")

    async def stream(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]):
        raise ModelUnavailable("connection refused")
        yield       # never reached: its presence is what makes this a stream
