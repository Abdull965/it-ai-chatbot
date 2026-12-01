"""What a hand-over ticket is, and the rules it must meet before it is stored.

A ticket is the only place the service keeps anything a student typed, so it holds as little as will
do the job, and for as short a time:

- the problem in a sentence or two and its category, with no personal details (checked in tools.py);
- an address to reply to, which the student types for this purpose;
- the conversation, only if the student ticked the box to include it.

When staff close a ticket the address and the conversation are deleted. What remains (reference,
category, summary, the steps already tried, dates) was checked for personal details before it was
stored.
"""

import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from chat.conversation import Message
from chat.tools import OfferHandover

# Letters and digits that cannot be mistaken for one another when read out or copied down (no 0/O, 1/I/L).
_REFERENCE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_REFERENCE = re.compile(rf"IT-[{_REFERENCE_ALPHABET}]{{4}}-[{_REFERENCE_ALPHABET}]{{4}}")

MAX_EMAIL_CHARS = 254
# One address in the plain letters, digits and marks that addresses are ordinarily made of. Whether it
# really exists can only be found out by writing to it; this catches slips, not lies. Kept narrow on
# purpose: a comma or semicolon would make a mail program send to two people, and letters from other
# alphabets can imitate an address that looks trustworthy. An address with accented letters is refused.
_EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")


class ContactRefused(ValueError):
    """The contact address cannot be used. The message is safe to show to the student."""


@dataclass(frozen=True)
class NewTicket:
    handover: OfferHandover
    contact_email: str
    conversation: list[Message] | None      # None unless the student agreed to include it


@dataclass(frozen=True)
class Ticket:
    """A ticket as staff see it."""

    reference: str
    created_at: datetime
    closed_at: datetime | None
    category: str
    problem_summary: str
    steps_tried: list[str]
    contact_email: str | None       # None once closed
    conversation: list[Message] | None      # None if not included, and always once closed


class TicketStore(Protocol):
    async def create(self, ticket: NewTicket) -> str:
        """Store the ticket and return its reference. Raises StoreUnavailable on failure."""
        ...


def new_reference() -> str:
    """A reference a student can read out over the phone, and that cannot be guessed from another one."""
    letters = "".join(secrets.choice(_REFERENCE_ALPHABET) for _ in range(8))
    return f"IT-{letters[:4]}-{letters[4:]}"


def is_reference(text: str) -> bool:
    # fullmatch, not match: "$" in a pattern also accepts a line break at the end.
    return bool(_REFERENCE.fullmatch(text))


def checked_contact(address: str) -> str:
    """The address with surrounding spaces removed, or ContactRefused if it cannot be an email address."""
    address = address.strip()
    if not address.isascii():
        # Such an address may well be valid; it is this pilot that will not take it, and saying
        # "not valid" would tell the student they had made a mistake.
        raise ContactRefused("Please use an email address written in plain English letters; this pilot cannot take others.")
    if len(address) > MAX_EMAIL_CHARS or not _EMAIL.fullmatch(address):
        raise ContactRefused("Please enter a valid email address.")
    return address
