"""A reply shown to the student while the model writes it (decide.py, answer.py).

The point of these tests is that showing a reply early never shows what the finished reply would not
be allowed to contain: an address or number the model made up is not on screen for a moment, not even
in part, and a reply that fails is taken back.
"""

import pytest

from chat.answer import respond
from chat.contact_details import settled_length
from chat.conversation import MAX_REPLY_CHARS, Message, Passage
from chat.decide import FALLBACK_REPLY, decide
from chat.llm.base import ModelReply, ModelUnavailable, ToolCall
from chat.retrieval import SearchResult
from fakes import ScriptedModel, WatchingPage, handover_note, second_reading

QUESTION = [Message("student", "I can't connect to eduroam on my phone.")]
PASSAGES = [Passage("Connect to eduroam", "https://example.test/eduroam", "Forget the network, then join again.")]
CONTACTS = Passage("Get IT help", "https://help.example.test/contact", "Call 0114 225 5555 or visit portal.example.org/help.")
SEARCH = ToolCall("search_help_pages", {"query": "eduroam android setup"})
STEPS = "1. Forget the network.\n2. Join it again. Did that work?"
SAFE = "Open the Wi-Fi settings and join the network again."


@pytest.mark.parametrize(("so_far", "can_be_shown"), [
    ("", ""),
    ("Open Settings and", "Open Settings "),                    # the last word may not be finished
    ("Open Settings and ", "Open Settings and "),
    ("Go to exam", "Go to "),                                   # ... and may grow into an address
    ("Ring 0114 225", "Ring "),                                 # groups of digits may grow into a phone number
    ("Ring 0114 225 5555 ", "Ring "),                           # and are only settled by the word after them
    ("Ring (0114) 225 ", "Ring "),
    ("Ring +44 114 ", "Ring "),
    ("Ring 0114 225 5555 now ", "Ring 0114 225 5555 now "),
    ("Use 2 or 3 tries then", "Use 2 or 3 tries "),
    ("Step one.\n\n2. ", "Step one.\n\n2. "),                   # a list number is not the start of one
])
def test_only_the_finished_part_of_a_reply_can_be_shown(so_far, can_be_shown):
    assert so_far[:settled_length(so_far)] == can_be_shown


async def test_a_reply_is_passed_on_in_pieces_that_add_up_to_it():
    page = WatchingPage()
    decision = await decide(ScriptedModel(ModelReply(text=STEPS)), QUESTION, PASSAGES, shown=page)
    assert decision.reply.text == STEPS and page.on_screen == STEPS
    assert len(page.told) > 3 and ("retract",) not in page.told


async def test_without_a_page_to_show_it_the_reply_is_asked_for_whole():
    class WholeOnly(ScriptedModel):
        async def stream(self, messages, tools):
            raise AssertionError("asked for a stream with nobody watching")
            yield

    assert (await decide(WholeOnly(ModelReply(text=STEPS)), QUESTION, PASSAGES)).reply.text == STEPS


@pytest.mark.parametrize(("invented", "never_on_screen"), [
    ("Go to shu-reset.example.com and sign in with your password.", "shu-reset"),
    ("Sign in at https://login.example.net/reset to change it.", "login.example"),
    ("Email the-helpdesk@example.org with your student number.", "helpdesk@"),
    ("Ring 0114 225 9999 and ask for the service desk.", "0114"),
    ("Ring (0114) 225 9999 and ask for the service desk.", "0114"),
    ("Ring +44 114 225 9999 and ask for the service desk.", "44"),
])
async def test_a_made_up_address_or_number_is_never_on_screen_not_even_in_part(invented, never_on_screen):
    page = WatchingPage()
    decision = await decide(ScriptedModel(ModelReply(text=invented), ModelReply(text=SAFE)), QUESTION, PASSAGES, shown=page)
    assert never_on_screen not in page.ever_shown
    # What had been shown is taken back, and the second attempt is not shown as it is written.
    assert page.told[-1] == ("retract",) and page.on_screen == ""
    assert decision.reply.text == SAFE and decision.needed_repair


async def test_an_address_or_number_from_a_passage_is_shown():
    page = WatchingPage()
    reply = "Call 0114 225 5555 or go to portal.example.org/help and choose Reset."
    await decide(ScriptedModel(ModelReply(text=reply)), QUESTION, [CONTACTS], shown=page)
    assert page.on_screen == reply and ("retract",) not in page.told


async def test_a_reply_that_ends_in_a_number_is_shown_to_its_end():
    page = WatchingPage()
    await decide(ScriptedModel(ModelReply(text="Set the port to 8080")), QUESTION, PASSAGES, shown=page)
    assert page.on_screen == "Set the port to 8080"


async def test_words_written_alongside_a_search_are_taken_back():
    page = WatchingPage()
    decision = await decide(ScriptedModel(ModelReply(text="Let me look that up.", tool_calls=[SEARCH])), QUESTION, PASSAGES, shown=page)
    assert decision.search is not None and page.on_screen == "" and page.told[-1] == ("retract",)


async def test_a_search_with_no_words_shows_and_takes_back_nothing():
    page = WatchingPage()
    await decide(ScriptedModel(ModelReply(tool_calls=[SEARCH])), QUESTION, PASSAGES, shown=page)
    assert page.told == []


async def test_a_reply_that_runs_too_long_is_taken_back():
    page = WatchingPage()
    endless = "again and " * (MAX_REPLY_CHARS // 10 + 5)
    decision = await decide(ScriptedModel(ModelReply(text=endless), ModelReply(text=SAFE)), QUESTION, PASSAGES, shown=page)
    assert page.on_screen == "" and len(page.ever_shown) <= MAX_REPLY_CHARS
    assert decision.reply.text == SAFE


async def test_when_both_attempts_fail_nothing_of_either_is_left_on_screen():
    page = WatchingPage()
    bad = ModelReply(text="Go to shu-reset.example.com and sign in.")
    decision = await decide(ScriptedModel(bad, bad), QUESTION, PASSAGES, shown=page)
    assert decision.reply.text == FALLBACK_REPLY and decision.gave_up and page.on_screen == ""


class StopsHalfWay:
    """A model that is cut off while it writes."""

    async def stream(self, messages, tools):
        yield "Open the Wi-Fi "
        raise ModelUnavailable("connection reset")


async def test_a_model_cut_off_while_writing_is_a_model_that_cannot_be_reached():
    with pytest.raises(ModelUnavailable):
        await decide(StopsHalfWay(), QUESTION, PASSAGES, shown=WatchingPage())


class NoClosingReply:
    async def stream(self, messages, tools):
        yield "Join the network "
        yield "again."


async def test_a_stream_that_ends_without_its_closing_reply_still_gives_the_reply():
    page = WatchingPage()
    decision = await decide(NoClosingReply(), QUESTION, PASSAGES, shown=page)
    assert decision.reply.text == "Join the network again." == page.on_screen


# ---- The whole of one message, as the page is told about it ----------------------------------------

class Finds:
    def __init__(self, *results: list[Passage]) -> None:
        self._results = list(results)

    async def search(self, query: str) -> SearchResult:
        passages = self._results.pop(0)
        return SearchResult(passages=passages, nearest_distance=0.3 if passages else 0.7)


async def test_the_page_is_told_each_step_and_the_reply_between_them():
    page = WatchingPage()
    outcome = await respond(ScriptedModel(ModelReply(text=STEPS), second_reading(1)), Finds(PASSAGES), QUESTION, progress=page)
    assert page.stages == ["searching", "writing", "checking"]
    # The words arrive after "writing" and before "checking".
    kinds = [event[0] for event in page.told if event[1:] != ("searching",)]
    assert kinds[0] == "stage" and kinds[-1] == "stage" and set(kinds[1:-1]) == {"text"}
    assert page.on_screen == outcome.reply == STEPS


async def test_a_second_search_is_told_and_only_the_second_reply_is_left_on_screen():
    page = WatchingPage()
    model = ScriptedModel(ModelReply(text="Let me look that up.", tool_calls=[SEARCH]), ModelReply(text=STEPS), second_reading(1))
    outcome = await respond(model, Finds([], PASSAGES), QUESTION, progress=page)
    assert page.stages == ["searching", "writing", "searching", "writing", "checking"]
    assert page.on_screen == outcome.reply == STEPS and outcome.searches == 2


async def test_an_offer_of_staff_is_told_as_a_step_of_its_own():
    page = WatchingPage()
    offer = "That needs someone in IT. Would you like me to pass this to IT staff?"
    model = ScriptedModel(ModelReply(text=offer), second_reading(advice=False, offers_staff=True), handover_note("Cannot join eduroam."))
    outcome = await respond(model, Finds(PASSAGES), QUESTION, progress=page)
    assert page.stages == ["searching", "writing", "checking", "note"] and outcome.handover is not None


async def test_the_ask_it_staff_button_goes_straight_to_the_note():
    page = WatchingPage()
    outcome = await respond(ScriptedModel(handover_note("Cannot join eduroam.")), Finds(), QUESTION, wants_staff=True, progress=page)
    assert page.told == [("stage", "note")] and outcome.handover is not None


# ---- Found by the review on 2026-11-29 -------------------------------------------------------------

class InPiecesOf:
    """A model that writes its reply a few characters at a time, as a real one does (a piece is often
    part of a word), and may close with a different reply from the one its pieces spelled."""

    def __init__(self, size: int, *replies: str, closing: str | None = None) -> None:
        self._size, self._replies, self._closing = size, list(replies), closing

    async def stream(self, messages, tools):
        reply = self._replies.pop(0)
        for start in range(0, len(reply), self._size):
            yield reply[start:start + self._size]
        yield ModelReply(text=reply.strip() if self._closing is None else self._closing)

    async def complete(self, messages, tools) -> ModelReply:
        return ModelReply(text=self._replies.pop(0))


@pytest.mark.parametrize(("so_far", "can_be_shown"), [
    ("Ring 0114 225 - ", "Ring "),              # a number group need not start with a digit
    ("Ring 0114 225 -", "Ring "),
    ("Ring ( 0114 ) ", "Ring "),
    ("Ring 0114\u00a0225\u2009", "Ring "),      # nor be spaced with plain spaces
    ("- Use your ", "- Use your "),             # a list mark is only held until its words come
])
def test_number_groups_of_any_shape_are_held_back(so_far, can_be_shown):
    assert so_far[:settled_length(so_far)] == can_be_shown


@pytest.mark.parametrize("size", [1, 2, 3, 5, 8])
@pytest.mark.parametrize("invented", [
    "Ring 0114 225 9999 and ask for the service desk.",
    "Ring 0114 225 - 9999 and ask for the service desk.",
    "Ring 0114 225 -9999 and ask for the service desk.",
    "Ring ( 0114 ) 225 9999 and ask for the service desk.",
    "Ring 0114\u00a0225\u00a09999 and ask for the service desk.",
    "Ring 0114\u2009225\u20099999 and ask for the service desk.",
    "Ring +44 (0) 114 225 9999 and ask for the service desk.",
    "Go to shu-reset.example.com and sign in with your password.",
    "Email the-helpdesk@example.org with your student number.",
])
async def test_however_the_model_cuts_its_words_no_part_of_a_made_up_detail_is_shown(invented, size):
    page = WatchingPage()
    decision = await decide(InPiecesOf(size, invented, SAFE), QUESTION, PASSAGES, shown=page)
    assert decision.reply.text == SAFE and page.on_screen == ""
    assert not any(character.isdigit() for character in page.ever_shown)
    assert "shu-reset" not in page.ever_shown and "helpdesk@" not in page.ever_shown


@pytest.mark.parametrize("size", [1, 2, 3, 5, 8])
async def test_however_the_model_cuts_its_words_a_good_reply_is_shown_whole(size):
    page = WatchingPage()
    reply = "Call 0114 225 5555 or go to portal.example.org/help.\n\n1. Choose **Reset**.\n2. Wait 10 minutes"
    await decide(InPiecesOf(size, reply), QUESTION, [CONTACTS], shown=page)
    assert page.on_screen == reply and ("retract",) not in page.told


async def test_a_closing_reply_that_is_not_what_was_written_replaces_what_was_shown():
    """Only the closing reply is checked whole. If the pieces spelled something else, what the page
    was shown is taken back, and the student gets the reply that was checked."""
    page = WatchingPage()
    model = InPiecesOf(4, "Open the Wi-Fi settings and join again.", closing="Restart the laptop first.")
    decision = await decide(model, QUESTION, PASSAGES, shown=page)
    assert decision.reply.text == "Restart the laptop first." and page.on_screen == ""


async def test_checking_a_long_reply_as_it_is_written_stays_quick():
    """Each new word is checked against the addresses the reply may repeat. Those are worked out once
    for the reply, not once for each word: with a long chat behind it that took seconds."""
    import time

    from chat.conversation import MAX_MESSAGE_CHARS

    long_chat = [Message("student" if turn % 2 == 0 else "assistant", "portal.example.org/help " * (MAX_MESSAGE_CHARS // 24)) for turn in range(19)]
    reply = "Open the settings page and try again. " * 100
    started = time.perf_counter()
    await decide(InPiecesOf(6, reply), long_chat, [CONTACTS] * 6, shown=WatchingPage())
    assert time.perf_counter() - started < 1.5
