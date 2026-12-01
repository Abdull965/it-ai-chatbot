"""The shape of what the browser sends and what it gets back.

This is the contract with the web page. Changing a field here is a change the page must follow, so the
contract tests in tests/test_web_contract.py pin it down.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from chat.answer import Outcome
from chat.conversation import MAX_MESSAGES, MAX_REPLY_CHARS, Message, check_messages
from chat.tickets.ticket import MAX_EMAIL_CHARS, NewTicket, checked_contact
from chat.tools import OfferHandover


class _Strict(BaseModel):
    # A request with a field we did not ask for is refused, not quietly trimmed.
    model_config = ConfigDict(extra="forbid")


class MessageIn(_Strict):
    role: Literal["student", "assistant"]
    # The larger of the two limits. The student's own, smaller limit is applied by check_conversation,
    # which knows who is speaking.
    text: str = Field(min_length=1, max_length=MAX_REPLY_CHARS)


class ChatRequest(_Strict):
    """The whole conversation so far. The service keeps nothing between requests, so the browser sends it each time."""

    messages: list[MessageIn] = Field(min_length=1, max_length=MAX_MESSAGES)
    # Sent as true by the page's "Ask IT staff" button. The offer of staff is then made by the service
    # itself, not left to the model to think of.
    wants_staff: StrictBool = False

    def conversation(self) -> list[Message]:
        return [Message(message.role, message.text) for message in self.messages]


class SourceOut(BaseModel):
    title: str
    url: str
    licence: str


class HandoverOut(BaseModel):
    """An offer to pass the problem to IT staff. Nothing has been sent to anyone at this point."""

    category: str
    problem_summary: str
    steps_tried: list[str]


class ChatResponse(BaseModel):
    reply: str
    # What the reply rests on, shown to the student under it: "library" (the pages in `sources`),
    # "general" (the model's own knowledge of IT, not checked against the library), "mixed", or "none"
    # when the reply gives no advice. `sources` is empty unless this is "library" or "mixed".
    basis: Literal["library", "general", "mixed", "none"]
    sources: list[SourceOut]
    handover: HandoverOut | None

    @classmethod
    def from_outcome(cls, outcome: Outcome) -> "ChatResponse":
        offer = outcome.handover
        return cls(
            reply=outcome.reply,
            basis=outcome.basis.value,
            sources=[SourceOut(title=source.title, url=source.url, licence=source.licence) for source in outcome.sources],
            handover=offer and HandoverOut(category=offer.category.value, problem_summary=offer.problem_summary, steps_tried=offer.steps_tried),
        )


class TicketRequest(_Strict):
    """A student accepting a hand-over offer.

    The offer was sent to the browser and comes back from it, so it is checked again here exactly as
    when the model first made it (OfferHandover refuses personal details and unknown categories). A
    browser that has been tampered with can still send a summary the model never wrote; staff tools
    must treat every field of a ticket as text from a stranger.
    """

    handover: OfferHandover
    contact_email: str = Field(min_length=3, max_length=MAX_EMAIL_CHARS)
    # The conversation is stored only when this is true. The page does not even send it otherwise.
    # StrictBool: agreement is the JSON value true and nothing else. Left as a plain bool, the text
    # "yes" or the number 1 would be read as agreement, which is not what the student's tick sends.
    include_conversation: StrictBool
    messages: list[MessageIn] = Field(default_factory=list, max_length=MAX_MESSAGES)

    @field_validator("contact_email")
    @classmethod
    def _is_an_address(cls, address: str) -> str:
        return checked_contact(address)

    def new_ticket(self) -> NewTicket:
        """Raises ConversationError, with a message for the student, if the attached messages break
        the rules of a chat (too long for their speaker, empty, unreadable characters)."""
        conversation = [Message(message.role, message.text) for message in self.messages]
        check_messages(conversation)
        return NewTicket(handover=self.handover, contact_email=self.contact_email,
                         conversation=conversation if self.include_conversation else None)


class TicketResponse(BaseModel):
    reference: str


class ErrorResponse(BaseModel):
    """Every failure has this shape. `message` is written for the student and is safe to show as it is."""

    code: Literal["invalid_request", "too_large", "busy", "unavailable", "not_found", "internal_error"]
    message: str
