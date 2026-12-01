"""Phone numbers whose groups are split by a space the student cannot tell from an ordinary one.

contact_details.py lists the ways past it that were accepted (no leading 0 or +, dots or slashes,
numbers in words). A no-break space, a thin space, a tab or a line break between the groups is not one
of them, so the check must still see the number, on screen while it is written and in the finished
reply. Added in testing on 2026-11-29. The spaces are written as escapes so none sits invisibly in
this file.
"""

import pytest

from chat.contact_details import unsourced_contact_details
from chat.conversation import Message, Passage
from chat.decide import decide
from chat.llm.base import ModelReply
from fakes import WatchingPage

QUESTION = [Message("student", "Who do I ring about my password?")]
PASSAGES = [Passage("Reset a password", "https://example.test/reset", "Use the self-service reset page.")]
SAFE = "Use the self-service reset page."
NO_BREAK = chr(0x00A0)

SPACES = {
    "no-break space": chr(0x00A0),
    "narrow no-break space": chr(0x202F),
    "thin space": chr(0x2009),
    "figure space": chr(0x2007),
}


def test_an_ordinary_spaced_number_is_caught_so_the_cases_below_differ_only_in_the_space():
    assert unsourced_contact_details("Ring 0114 225 9999 now.", PASSAGES, QUESTION) == ["0114 225 9999"]


@pytest.mark.parametrize("space", SPACES.values(), ids=SPACES.keys())
def test_a_number_split_by_a_space_that_looks_ordinary_is_caught(space):
    text = f"Ring 0114{space}225{space}9999 now."
    assert unsourced_contact_details(text, PASSAGES, QUESTION) != []


# A tab is drawn on the page as an ordinary space (render.js puts each line in a paragraph).
def test_a_number_split_by_tabs_is_caught():
    assert unsourced_contact_details("Ring 0114\t225\t9999 now.", PASSAGES, QUESTION) != []


class Once:
    def __init__(self, text: str) -> None:
        self._replies = [ModelReply(text=text), ModelReply(text=SAFE)]

    async def stream(self, messages, tools):
        reply = self._replies.pop(0)
        for character in reply.text:
            yield character
        yield reply

    async def complete(self, messages, tools):
        return self._replies.pop(0)


async def test_a_number_with_no_break_spaces_is_not_shown_or_kept():
    page = WatchingPage()
    decision = await decide(Once(f"Ring 0114{NO_BREAK}225{NO_BREAK}9999 now."), QUESTION, PASSAGES, shown=page)
    assert "0114" not in page.ever_shown and decision.reply.text == SAFE
