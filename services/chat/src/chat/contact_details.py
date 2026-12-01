"""Finds web addresses, email addresses and phone numbers in a reply that the model may have made up.

A model that is confident about an address is not thereby right about it, and a wrong one in an IT
help chat is how a student ends up on a fake sign-in page. So a reply may contain one only if that
same address or number is in a library passage it was given, or the student wrote it themselves.

Deliberately narrow, because every false alarm costs the student a slower reply, and two in a row cost
them the reply altogether:

- A web address is anything starting http://, https:// or www., or a name ending in one of a few
  common endings written in small letters. That leaves ASP.NET and Socket.IO alone; "Outlook.com" and
  "command.com" are caught, which is the price.
- A phone number starts with +, 0 or a bracket and has 9 to 15 digits, in groups split by spaces,
  hyphens or brackets. That leaves out dates, error codes, product keys, serial numbers and IP
  addresses; a hardware address is excluded by its shape.

Known ways past it, accepted: a number with no leading 0 or +, or split by dots or slashes; an address
spelled out in words ("dot com") or with spaces inside it ("example .com"); letters from another
alphabet that look like Latin ones.
"""

import re
import unicodedata

from chat.conversation import Message, Passage

_WEB_ADDRESS = re.compile(
    r"(?i:https?://|www\.)[^\s<>\"'`*]+"
    r"|(?<![\w.@-])[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.(?:com|org|net|edu|gov|io|co|ly|ms|uk|eu)\b(?:/[^\s<>\"'`*]*)?"
)
_EMAIL_ADDRESS = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_PHONE_SHAPED = re.compile(r"(?<![\w.:/-])[+(]?\d[\d ()-]{7,}\d(?![\w-])")
_HARDWARE_ADDRESS = re.compile(r"\d\d(?:-\d\d){5}")
_SCHEME = re.compile(r"^(?:https?://)?(?:www\.)?")


def unsourced_contact_details(text: str, passages: list[Passage], conversation: list[Message] = ()) -> list[str]:
    """Web addresses, email addresses and phone numbers in the text that are in none of the passages
    and were not written by the student.

    "In" means the same address or number, whole: one that merely starts like a real one, or a real
    one with more on the end, is not it.
    """
    return details_not_given(text, details_given(passages, conversation))


def details_given(passages: list[Passage], conversation: list[Message] = ()) -> frozenset[str]:
    """Every address and number a reply may repeat: those in the passages and in the student's words.
    Worked out once for a reply that is checked many times while it is being written."""
    given = [passage.text for passage in passages] + [passage.source_url for passage in passages]
    # Repeating back a link the student pasted ("is this one safe?") is not inventing it.
    given += [message.text for message in conversation if message.role == "student"]
    return frozenset(_comparable(detail) for part in given for detail in _contact_details(part))


def details_not_given(text: str, given: frozenset[str]) -> list[str]:
    return [detail for detail in dict.fromkeys(_contact_details(text)) if _comparable(detail) not in given]


def _contact_details(text: str) -> list[str]:
    # Characters that show nothing (a zero-width space, say) are dropped first: one inside an address
    # would otherwise hide it from the patterns while the student still sees the address whole. Every
    # kind of space (no-break, thin, hair) and a tab are read as a plain space, so a number spaced
    # with them is still a number.
    text = "".join(" " if unicodedata.category(character) == "Zs" or character == "\t" else character
                   for character in text if unicodedata.category(character) != "Cf")
    addresses = [match.group(0).rstrip(".,;:!?)") for pattern in (_WEB_ADDRESS, _EMAIL_ADDRESS) for match in pattern.finditer(text)]
    return addresses + [match.group(0) for match in _PHONE_SHAPED.finditer(text) if _is_phone_number(match.group(0))]


def _is_phone_number(text: str) -> bool:
    digits = sum(character.isdigit() for character in text)
    return 9 <= digits <= 15 and text[0] in "+(0" and not _HARDWARE_ADDRESS.fullmatch(text)


def _comparable(detail: str) -> str:
    """The same address or number written two ways compares equal: capitals, "https://" and "www."
    present or not, a final slash, the spacing in a number."""
    if "@" not in detail and _PHONE_SHAPED.fullmatch(detail):
        return "".join(character for character in detail if character.isdigit() or character == "+")
    return _SCHEME.sub("", detail.lower()).rstrip("/")


_UNFINISHED_WORD = re.compile(r"\S*$")
# Any run of the characters a phone number is made of, not only one that starts like a number:
# "0114 225 - 5555" and "( 0114 ) 225 5555" are numbers too (_PHONE_SHAPED).
_NUMBER_GROUPS_BEFORE_IT = re.compile(r"(?:[\d()+-]+\s+)*$")


def settled_length(text: str) -> int:
    """How much of a reply that is still being written can be checked and shown.

    Everything except its unfinished end: the last word, which may yet grow into an address, and any
    groups of digits just before it, which may yet turn out to be a phone number. "Ring 0114 225" is
    not a phone number until its last group arrives, and by then two thirds of it would be on screen.
    """
    word_starts = len(text) - len(_UNFINISHED_WORD.search(text).group(0))
    return word_starts - len(_NUMBER_GROUPS_BEFORE_IT.search(text[:word_starts]).group(0))
