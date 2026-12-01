"""One step of the chatbot's thinking: given the conversation and the passages, what should happen next?

The answer is one of two things: search the library again, or reply to the student in words.

The model writes its own replies and may draw on its own knowledge of IT (decision D-037). What a
program can still decide is decided here, not left to the model:

- A reply may not contain a web address, an email address or a phone number unless that same one is
  in a passage it was given or the student wrote it (contact_details.py).
- A reply has a length limit and may not contain control characters.
- A request to use a tool is checked by tools.py before anything acts on it.

A reply or request that fails a check is sent back to the model once with the reason. If the second
attempt also fails, the student gets a plain reply from the service instead.

A reply can be shown to the student while it is being written (`shown`). The checks stay in front of
it: only the part that has passed them is shown, an unfinished word or number is held back until it
is finished, and if the reply fails after all, what was shown is withdrawn.
"""

from dataclasses import dataclass
from typing import Any, Protocol

from chat.contact_details import details_given, details_not_given, settled_length
from chat.conversation import LINE_BREAKS_AND_TABS, MAX_REPLY_CHARS, Message, Passage, check_conversation, control_character_in, recent_part
from chat.llm.base import ChatModel, ModelReply
from chat.prompting import build_messages
from chat.tools import SEARCH_AGAIN, SearchHelpPages, ToolCallRejected, check_tool_call, tool_schemas

FALLBACK_REPLY = (
    "Sorry, I could not work out how to help with that. "
    "Could you describe the problem again in different words?"
)

@dataclass(frozen=True)
class Reply:
    text: str


class Shown(Protocol):
    """Where a reply goes while it is being written, for a page that shows it arriving."""

    def text(self, piece: str) -> None:
        """The next part of the reply, already checked."""
        ...

    def retract(self) -> None:
        """Everything given so far is not the reply after all. Take it off the page."""
        ...


@dataclass(frozen=True)
class Decision:
    """What to do next. Exactly one of reply and search is set."""

    reply: Reply | None = None
    search: SearchHelpPages | None = None
    # True when the model's first attempt failed a check and had to be corrected. Counted in tests.
    needed_repair: bool = False
    # True when both attempts were unusable and the reply is the service's own give-up message.
    gave_up: bool = False


async def decide(
    model: ChatModel, conversation: list[Message], passages: list[Passage], *, searched_again: bool = False, shown: Shown | None = None,
) -> Decision:
    """Ask the model what to do. With `shown`, its reply is passed on as it is written.

    Raises ConversationError if the conversation cannot be used, and ModelUnavailable if the model cannot
    be reached.
    """
    check_conversation(conversation)
    # Once a second search has been run there is no third, and then the model has no tool at all.
    allowed = () if searched_again else SEARCH_AGAIN
    messages = build_messages(recent_part(conversation), passages, searched_again=searched_again)
    tools = tool_schemas(allowed)

    given = details_given(passages, conversation)
    view = _View(shown, given)
    reply = await (view.watch(model.stream(messages, tools)) if shown else model.complete(messages, tools))
    try:
        decision = _to_decision(reply, allowed, given)
        if decision.search is not None:
            view.withdraw()     # words written alongside a search were never the reply
        else:
            view.show_the_rest(decision.reply.text)
        return decision
    except ToolCallRejected as problem:
        # The second attempt is not shown as it is written. The student sees it whole, once it has passed.
        view.withdraw()
        messages += _correction(reply, str(problem))
        second = await model.complete(messages, tools)
        try:
            decision = _to_decision(second, allowed, given)
        except ToolCallRejected:
            return Decision(reply=Reply(FALLBACK_REPLY), needed_repair=True, gave_up=True)
        return Decision(reply=decision.reply, search=decision.search, needed_repair=True)


class _View:
    """Passes a reply on to the page as the model writes it, as far as it has passed the checks."""

    def __init__(self, shown: Shown | None, given: frozenset[str]) -> None:
        self._shown, self._given_details = shown, given
        self._written = ""
        self._given = 0             # how many characters of the reply have been passed on
        self._open = True           # False once something has failed a check: nothing more is passed on

    async def watch(self, parts: Any) -> ModelReply:
        """Follow the model's stream to its end and return the whole reply."""
        async for part in parts:
            if isinstance(part, ModelReply):
                return part
            self._written = written = self._written + part
            settled = settled_length(written)
            if not self._open or settled <= self._given:
                continue
            try:
                _checked(written[:settled], self._given_details)
            except ToolCallRejected:
                self.withdraw()
                continue
            self._shown.text(written[self._given:settled])
            self._given = settled
        return ModelReply(text=self._written.strip())      # a stream that ended without its closing reply

    def show_the_rest(self, checked: str) -> None:
        """The whole reply has passed (`checked`), so its held-back end can go too. Otherwise the
        student would look at a sentence missing its last word for as long as the second reading takes.

        The end is taken from the text that was checked, not from the pieces as they came. If the two
        differ (a model whose closing reply is not its pieces joined), what was shown is withdrawn and
        the student gets the checked reply whole."""
        if not self._shown or not self._open:
            return
        on_screen = self._written[:self._given].lstrip()
        if not checked.startswith(on_screen):
            self.withdraw()
        elif checked[len(on_screen):]:
            self._shown.text(checked[len(on_screen):])

    def withdraw(self) -> None:
        if self._shown and self._given:
            self._shown.retract()
        self._given, self._open = 0, False


def _to_decision(reply: ModelReply, allowed: tuple[str, ...], given: frozenset[str]) -> Decision:
    if len(reply.tool_calls) > 1:
        raise ToolCallRejected("Ask for one tool at a time.")
    if reply.tool_calls:
        if not allowed:
            raise ToolCallRejected("There is no tool to use now. Write your reply to the student in words.")
        # Anything written alongside a search is dropped: the reply comes after the search, not before.
        return Decision(search=check_tool_call(reply.tool_calls[0], allowed))
    text = reply.text.strip()
    if not text:
        raise ToolCallRejected("You sent neither a reply nor a tool request. Write a reply to the student.")
    return Decision(reply=Reply(_checked(text, given)))


def _checked(text: str, given: frozenset[str]) -> str:
    """The reply, if it is fit to show: `given` is every address and number it may repeat
    (contact_details.details_given). Raises ToolCallRejected, worded for the model, if not."""
    if len(text) > MAX_REPLY_CHARS:
        raise ToolCallRejected(f"That reply is too long. Say it in under {MAX_REPLY_CHARS} characters.")
    # The page sends each reply back with the next message, where check_messages would refuse it.
    if control_character_in(text, allow=LINE_BREAKS_AND_TABS):
        raise ToolCallRejected("That reply contains control characters. Write it again in plain text.")
    unsourced = details_not_given(text, given)
    if unsourced:
        raise ToolCallRejected(
            f"That reply contains {', '.join(unsourced)}, which is not in any library passage. Write it again without "
            "any web address, email address or phone number that is not in a passage or in the student's own words. Describe where to go in words instead "
            "(for example the name of the app or the settings page)."
        )
    return text


def _correction(reply: ModelReply, problem: str) -> list[dict[str, Any]]:
    """Show the model its own attempt and what was wrong with it."""
    attempted = ", ".join(f"{call.name}({call.arguments})" for call in reply.tool_calls)
    # Always show the request itself, even when words came with it: the model cannot correct what it cannot see.
    said = "\n".join(part for part in (reply.text, f"[tool request: {attempted}]" if attempted else "") if part) or "(nothing)"
    return [
        {"role": "assistant", "content": said},
        # The student never saw the first attempt, so the second must not refer to it. Without the last
        # sentence the model opened with "You're right, I shouldn't have included those links" (seen live).
        {"role": "user", "content": f"That could not be used and was not shown to the student. {problem} "
                                    "Write only the reply the student should see, as if it were your first. Do not apologise or mention this."},
    ]
