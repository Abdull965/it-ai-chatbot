"""A reply shown while it is written, cut into pieces every possible way (decide._View).

Whatever the model's stream does with the reply (one character at a time, everything at once, empty
pieces, a cut in the middle of an address), what is shown must be a part of the reply that comes before
any invented address or number, and must add up to the finished reply when nothing was invented.
Added in testing on 2026-11-29.
"""

import re
from itertools import combinations

import pytest

from chat.conversation import MAX_REPLY_CHARS, Message, Passage
from chat.decide import decide
from chat.llm.base import ModelReply, ToolCall
from fakes import WatchingPage

QUESTION = [Message("student", "How do I reset my university password?")]
PASSAGES = [Passage("Reset a password", "https://example.test/reset", "Use the self-service reset page.")]
SAFE = "Open the self-service reset page and follow the steps."
SEARCH = ToolCall("search_help_pages", {"query": "password reset"})


class InPieces:
    """A model whose stream gives exactly these pieces, then the whole reply; a second attempt is SAFE."""

    def __init__(self, pieces: list[str], tool_calls: list[ToolCall] = (), second: str = SAFE) -> None:
        self.pieces, self.tool_calls, self.second = pieces, list(tool_calls), second

    async def stream(self, messages, tools):
        for piece in self.pieces:
            yield piece
        yield ModelReply(text="".join(self.pieces).strip(), tool_calls=self.tool_calls)

    async def complete(self, messages, tools) -> ModelReply:
        return ModelReply(text=self.second)


def _cut(text: str, at: tuple[int, ...]) -> list[str]:
    edges = [0, *at, len(text)]
    return [text[a:b] for a, b in zip(edges, edges[1:])]


async def _shown(pieces: list[str], **model) -> tuple[WatchingPage, object]:
    page = WatchingPage()
    decision = await decide(InPieces(pieces, **model), QUESTION, PASSAGES, shown=page)
    return page, decision


# (reply, where the invented detail begins). Everything shown must come from before that point.
INVENTED = [
    ("Ring 0114 225 9999 for the desk.", "0114"),
    ("Ring (0114) 225 9999 for the desk.", "(0114)"),
    ("Ring +44 114 225 9999 now.", "+44"),
    ("Ring 0114-225-9999 now.", "0114"),
    ("Go to https://shu-reset.example.com/x now.", "https"),
    ("Go to www.shu-reset.net now.", "www"),
    ("Go to shu-reset.example.com now.", "shu-reset"),
    ("Email desk@shu-help.org today.", "desk@"),
    ("See [the page](https://evil.example.io) now.", "page]("),
]


def _assert_nothing_from_the_detail_on(page: WatchingPage, text: str, starts: str) -> None:
    before = text[: text.index(starts)]
    assert before.startswith(page.ever_shown), f"shown {page.ever_shown!r}, only {before!r} may be"


@pytest.mark.parametrize(("text", "starts"), INVENTED)
async def test_an_invented_detail_is_never_shown_whatever_two_pieces_the_reply_comes_in(text, starts):
    for at in range(len(text) + 1):
        page, decision = await _shown(_cut(text, (at,)))
        _assert_nothing_from_the_detail_on(page, text, starts)
        assert page.on_screen == "" and decision.reply.text == SAFE


@pytest.mark.parametrize(("text", "starts"), INVENTED[:4] + INVENTED[6:7])
async def test_an_invented_detail_is_never_shown_whatever_three_pieces_the_reply_comes_in(text, starts):
    for at in combinations(range(1, len(text)), 2):
        page, _ = await _shown(_cut(text, at))
        _assert_nothing_from_the_detail_on(page, text, starts)
        assert page.on_screen == ""


@pytest.mark.parametrize(("text", "starts"), INVENTED)
async def test_an_invented_detail_is_never_shown_one_character_at_a_time_or_with_empty_pieces(text, starts):
    one_by_one = list(text)
    with_gaps = [piece for character in text for piece in ("", character, "")]
    for pieces in (one_by_one, with_gaps, [text]):
        page, _ = await _shown(pieces)
        _assert_nothing_from_the_detail_on(page, text, starts)
        assert page.on_screen == ""


# Found by this file: a phone number whose groups are split by " - " or written "( 0114 ) ..." is a
# number to the check on the finished reply, but settled_length does not hold its first groups back,
# so they are shown before the rest arrives and the whole is retracted.
@pytest.mark.parametrize(("text", "starts"), [
    ("Ring 0114 - 225 - 9999 for the desk.", "0114"),
    ("Ring ( 0114 ) 225 9999 for the desk.", "( 0114"),
])
async def test_a_phone_number_with_spaced_separators_is_never_shown_even_in_part(text, starts):
    page, _ = await _shown(list(text))
    _assert_nothing_from_the_detail_on(page, text, starts)


SAFE_REPLIES = [
    "1. Open Settings.\n2. Choose Wi-Fi.\n3. Forget eduroam, then join again.",
    "Restart the laptop  twice,\n\n   then try port 8080 or error 0x80070005.",
    "Café Wi-Fi: open “Settings” → Network. Done 👍",
    "Use 2 or 3 tries, then wait 15 minutes.",
    "Version 10.0.26100 is fine; IP 192.168.1.1 is your router.",
]


@pytest.mark.parametrize("text", SAFE_REPLIES)
async def test_a_reply_with_nothing_invented_adds_up_to_itself_whatever_pieces_it_comes_in(text):
    for pieces in (list(text), [text], ["", *re.split(r"(?<= )", text), ""], *[_cut(text, (at,)) for at in range(len(text) + 1)]):
        page, decision = await _shown(pieces)
        assert ("retract",) not in page.told
        # What a page following along ends up showing is the finished reply, and every piece was text.
        assert page.on_screen == decision.reply.text == text.strip()
        assert all(event[1] for event in page.told if event[0] == "text"), "an empty text event was sent"


async def test_a_stream_of_nothing_but_empty_pieces_is_corrected_and_shows_nothing():
    page, decision = await _shown(["", "", "   ", "\n"])
    assert page.ever_shown.strip() == "" and page.on_screen.strip() == "" and decision.reply.text == SAFE and decision.needed_repair


@pytest.mark.parametrize("pieces", [["Let me look", " that up."], ["Searching now. "]])
async def test_words_before_a_tool_request_are_taken_back_and_a_search_follows(pieces):
    page, decision = await _shown(pieces, tool_calls=[SEARCH])
    assert decision.search is not None and page.on_screen == ""
    assert page.told == [] or page.told[-1] == ("retract",)


async def test_two_tool_requests_after_text_are_taken_back_and_only_the_second_attempt_counts():
    page, decision = await _shown(["Here is the answer: open Settings. "], tool_calls=[SEARCH, SEARCH])
    assert page.on_screen == "" and decision.reply.text == SAFE and decision.needed_repair


async def test_a_very_long_reply_never_shows_more_than_a_reply_may_hold_and_is_taken_back():
    long = ("Open Settings and choose Network. " * (MAX_REPLY_CHARS // 30 + 20))
    page, decision = await _shown([long[i:i + 7] for i in range(0, len(long), 7)])
    assert len(page.ever_shown) <= MAX_REPLY_CHARS and page.on_screen == "" and decision.reply.text == SAFE


async def test_a_control_character_part_way_through_withdraws_what_was_shown():
    text = "Open Settings and \x07 then choose Network."
    page, decision = await _shown(list(text))
    assert "\x07" not in page.ever_shown and page.on_screen == "" and decision.reply.text == SAFE
