"""The plain data the service passes around: what was said, and what was found in the help pages.

Nothing here knows about any particular language model, so the model can be swapped without touching it.
"""

import unicodedata
from dataclasses import dataclass
from typing import Literal

Role = Literal["student", "assistant"]

# Limits on what a browser may send us. A conversation is held by the browser and sent with each request,
# so it is untrusted input and is bounded before anything else looks at it.
MAX_MESSAGE_CHARS = 2_000
MAX_MESSAGES = 20
# The service's own replies come back to it as part of the conversation, and a set of steps can run
# longer than a student's message may. decide.py refuses to send a reply longer than this, so a reply
# the service gave is always one it will accept back.
MAX_REPLY_CHARS = 4_000

# How much of the conversation is passed to the model. The model has a fixed-size window; if more than
# that is sent, the model server silently drops text, and it may be our instructions that go. So the
# conversation is cut to its most recent part before sending, which is also the part that matters most.
# 8,000 characters is roughly 2,000 words: plenty for a troubleshooting exchange.
MODEL_WINDOW_CHARS = 8_000


@dataclass(frozen=True)
class Message:
    role: Role
    text: str


@dataclass(frozen=True)
class Passage:
    """One piece of a help page, as returned by the search."""

    source_title: str
    source_url: str
    text: str
    licence: str = ""       # the terms the page is reused under, shown with it as a source


class ConversationError(ValueError):
    """The conversation sent by the browser cannot be used. The message is safe to show to the student."""


def check_conversation(messages: list[Message]) -> None:
    """Refuse a conversation that is empty, too long, or does not end with the student speaking."""
    if not messages:
        raise ConversationError("Please type your question.")
    if messages[-1].role != "student":
        raise ConversationError("The last message must be from the student.")
    check_messages(messages)


def check_messages(messages: list[Message]) -> None:
    """Refuse messages that are too many, too long, empty or unreadable, whoever speaks last.

    Used alone for a conversation attached to a ticket, which normally ends with the assistant's offer.
    """
    if len(messages) > MAX_MESSAGES:
        raise ConversationError("This chat has become very long. Please start a new one.")
    for message in messages:
        if message.role not in ("student", "assistant"):
            raise ConversationError("That message has an unknown sender.")
        if not has_something_to_read(message.text):
            raise ConversationError("Empty messages cannot be sent.")
        limit = MAX_MESSAGE_CHARS if message.role == "student" else MAX_REPLY_CHARS
        if len(message.text) > limit:
            raise ConversationError(f"Messages are limited to {limit} characters.")
        # Control characters other than line breaks and tabs are refused in a chat for the same reason
        # as in a ticket: a conversation can be attached to a ticket and read by staff. Refusing them
        # in one place and not the other meant a chat that worked could not be sent on.
        if not _is_sendable(message.text) or control_character_in(message.text, allow=LINE_BREAKS_AND_TABS):
            raise ConversationError("That message contains characters that cannot be read. Please retype it.")


def has_something_to_read(text: str) -> bool:
    """False for a message made only of spaces or of characters that show nothing, such as zero-width spaces."""
    return any(character.isprintable() and not character.isspace() for character in text)


LINE_BREAKS_AND_TABS = "\n\r\t"
# The zero-width non-joiner and joiner, written as numbers so that no invisible character sits in this
# file. They are formatting characters, like the ones that make text read backwards, but harmless:
# emoji made of several parts and words in Persian are built with them. Code that strips or escapes
# formatting characters leaves these two alone.
JOINERS = chr(0x200C) + chr(0x200D)


def control_character_in(text: str, *, allow: str = "") -> bool:
    """True if the text holds a control character, such as the "escape" that starts a terminal command.

    Text that will be stored and later shown to staff is checked with this. Line breaks and tabs are
    control characters too, so a caller that wants to permit them says so with `allow`.
    """
    return any(unicodedata.category(character) == "Cc" and character not in allow for character in text)


def _is_sendable(text: str) -> bool:
    """False for text that cannot be encoded, such as half of a broken emoji sent by a faulty client."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def recent_part(messages: list[Message], budget: int = MODEL_WINDOW_CHARS) -> list[Message]:
    """The latest messages that fit the budget, oldest first. The student's last message is always kept."""
    kept: list[Message] = []
    used = 0
    for message in reversed(messages):
        used += len(message.text)
        if kept and used > budget:
            break
        kept.append(message)
    # A window that opens on the assistant's words would start mid-exchange; begin with the student instead.
    while len(kept) > 1 and kept[-1].role != "student":
        kept.pop()
    return list(reversed(kept))
