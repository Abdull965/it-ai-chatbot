"""One message handled start to finish, with a scripted model and a scripted search.

The model is asked up to three kinds of thing in turn: what to say (once or twice per search), what
that reply rests on (second_reading.py), and, only if the reply offers IT staff, the note staff would
be given (handover.py). ScriptedModel fails a test that asks it more often than replies were prepared,
so the number of replies in each test is also a claim about how many times the model is asked.
"""

import pytest

from chat.answer import STAFF_REQUESTED_REPLY, STAFF_SHOULD_KNOW, respond
from chat.conversation import MAX_REPLY_CHARS, ConversationError, Message, Passage
from chat.decide import FALLBACK_REPLY
from chat.handover import FALLBACK_NOTE
from chat.embedding import EmbeddingUnavailable
from chat.llm.base import ModelReply, ModelUnavailable, ToolCall
from chat.retrieval import SearchResult
from chat.second_reading import Basis
from fakes import DownModel, ScriptedModel, handover_note, second_reading

QUESTION = [Message("student", "I can't connect to eduroam on my phone.")]
WIFI = Passage("Connect to Wi-Fi", "https://example.test/wifi", "Forget the network, then join again.", "CC BY-SA 3.0")
WIFI_2 = Passage("Connect to Wi-Fi", "https://example.test/wifi", "Use your full username.", "CC BY-SA 3.0")
PRINT = Passage("How to print", "https://example.test/print", "Send to the queue.", "CC BY-SA 3.0")
VPN = Passage("Connect to a VPN", "https://example.test/vpn", "Add the VPN in Network settings.", "CC BY-SA 3.0")
SEARCH = ModelReply(tool_calls=[ToolCall("search_help_pages", {"query": "eduroam android certificate"})])
STEPS = ModelReply(text="1. Forget the network.\n2. Join again.")
OWN_KNOWLEDGE = ModelReply(text="Switch Wi-Fi off and on, then restart the phone. Did that help?")
OFFER = ModelReply(text="That needs someone in IT. Would you like me to pass this to IT staff?")
NOTE = handover_note("Phone cannot join eduroam after forgetting the network.", "wifi", ["Forgot the network"])
BROKEN = ModelReply(tool_calls=[ToolCall("no_such_tool", {})])


class ScriptedSearch:
    """Gives back prepared search results in order and remembers what was searched for."""

    def __init__(self, *results: list[Passage]) -> None:
        self._results = list(results)
        self.queries: list[str] = []

    async def search(self, query: str) -> SearchResult:
        self.queries.append(query)
        passages = self._results.pop(0)
        return SearchResult(passages=passages, nearest_distance=0.3 if passages else 0.7)


# ---- What the reply rests on, and the pages shown with it ------------------------------------------

async def test_an_answer_comes_with_the_pages_it_used_each_listed_once_with_its_licence():
    search = ScriptedSearch([WIFI, VPN, WIFI_2, PRINT])
    # The second reading says the reply used passages 1, 3 and 4. Two of those are the same page.
    outcome = await respond(ScriptedModel(STEPS, second_reading(1, 3, 4)), search, QUESTION)
    assert outcome.reply == "1. Forget the network.\n2. Join again." and outcome.basis is Basis.LIBRARY
    assert [(source.title, source.url, source.licence) for source in outcome.sources] == [
        ("Connect to Wi-Fi", "https://example.test/wifi", "CC BY-SA 3.0"),
        ("How to print", "https://example.test/print", "CC BY-SA 3.0"),
    ]
    assert outcome.handover is None and outcome.searches == 1
    assert search.queries == ["I can't connect to eduroam on my phone."]


async def test_a_page_that_was_found_but_not_used_is_not_shown_as_a_source():
    outcome = await respond(ScriptedModel(STEPS, second_reading(2)), ScriptedSearch([VPN, WIFI, PRINT]), QUESTION)
    assert [source.url for source in outcome.sources] == ["https://example.test/wifi"]


async def test_a_reply_that_goes_beyond_its_passages_is_labelled_mixed_and_keeps_the_pages_it_did_use():
    outcome = await respond(ScriptedModel(STEPS, second_reading(1, beyond=True)), ScriptedSearch([WIFI, PRINT]), QUESTION)
    assert outcome.basis is Basis.MIXED and [source.url for source in outcome.sources] == ["https://example.test/wifi"]


async def test_with_no_passages_a_written_reply_is_given_as_general_knowledge_with_no_sources_and_no_hand_over():
    model = ScriptedModel(OWN_KNOWLEDGE, second_reading())
    outcome = await respond(model, ScriptedSearch([]), QUESTION)
    assert outcome.reply == OWN_KNOWLEDGE.text
    assert outcome.basis is Basis.GENERAL and outcome.sources == [] and outcome.handover is None and outcome.searches == 1
    assert len(model.requests) == 2


async def test_with_passages_found_a_reply_that_used_none_of_them_shows_no_sources():
    outcome = await respond(ScriptedModel(OWN_KNOWLEDGE, second_reading()), ScriptedSearch([WIFI, PRINT]), QUESTION)
    assert outcome.basis is Basis.GENERAL and outcome.sources == []


async def test_a_reply_that_gives_no_advice_has_no_basis_and_no_sources():
    asking = ModelReply(text="Which phone is it, an iPhone or an Android?")
    outcome = await respond(ScriptedModel(asking, second_reading(1, advice=False)), ScriptedSearch([WIFI]), QUESTION)
    assert outcome.reply == asking.text and outcome.basis is Basis.NONE and outcome.sources == [] and outcome.handover is None


@pytest.mark.parametrize("unusable", [
    ModelReply(text="It is from the library."),
    ModelReply(tool_calls=[ToolCall("report_basis", {"gives_advice": True, "passages_used": [9], "beyond_passages": False, "offers_staff": True})]),
], ids=["words instead of a report", "a passage that was never shown"])
async def test_when_the_second_reading_cannot_be_used_the_reply_is_shown_as_general_knowledge_with_no_sources(unusable):
    model = ScriptedModel(STEPS, unusable)      # two replies: no hand-over note is asked for either
    outcome = await respond(model, ScriptedSearch([WIFI]), QUESTION)
    assert outcome.reply == STEPS.text and outcome.basis is Basis.GENERAL and outcome.sources == [] and outcome.handover is None


async def test_the_second_reading_is_given_the_passages_the_students_latest_words_and_the_reply():
    chat = [Message("student", "OLDEST-WORDS hello"), Message("assistant", "EARLIER-REPLY hi"),
            Message("student", "PREVIOUS-WORDS my phone"), Message("assistant", "which network?"), Message("student", "LATEST-WORDS eduroam fails")]
    model = ScriptedModel(STEPS, second_reading(1))
    await respond(model, ScriptedSearch([WIFI]), chat)
    system, passages, said, written = model.requests[1]
    assert model.tool_names == [["search_help_pages"], ["report_basis"]]
    assert "Forget the network, then join again." in passages["content"] and "1. Forget the network." in written["content"]
    # The student's last two messages, which is what search used too. Not the whole chat, and nothing the assistant said.
    assert "LATEST-WORDS" in said["content"] and "PREVIOUS-WORDS" in said["content"]
    assert not any(old in message["content"] for old in ("OLDEST-WORDS", "EARLIER-REPLY") for message in model.requests[1])
    assert "LATEST-WORDS" not in system["content"]


# ---- The model's part: what it sees, and one more search at most -------------------------------------

async def test_the_model_only_sees_what_search_found():
    model = ScriptedModel(ModelReply(text="Join again."), second_reading(1))
    await respond(model, ScriptedSearch([WIFI]), QUESTION)
    assert "Forget the network" in model.requests[0][-2]["content"]


async def test_a_search_request_runs_a_second_search_with_the_models_words_and_asks_again():
    search = ScriptedSearch([PRINT], [VPN, WIFI])
    model = ScriptedModel(SEARCH, STEPS, second_reading(2))
    outcome = await respond(model, search, QUESTION)
    assert search.queries == ["I can't connect to eduroam on my phone.", "eduroam android certificate"]
    # The second time, the model is shown the new passages, told not to search again, and has no tool to do it with.
    assert "Do not search again" in model.requests[1][0]["content"] and "Do not search again" not in model.requests[0][0]["content"]
    assert "Add the VPN" in model.requests[1][-2]["content"] and "Send to the queue" not in model.requests[1][-2]["content"]
    assert model.tool_names == [["search_help_pages"], [], ["report_basis"]]
    # The second reading numbers the passages of the second search, so "2" is the Wi-Fi page.
    assert outcome.searches == 2 and [source.url for source in outcome.sources] == ["https://example.test/wifi"]
    assert outcome.basis is Basis.LIBRARY


async def test_after_two_searches_that_found_nothing_the_model_answers_from_what_it_knows():
    model = ScriptedModel(SEARCH, OWN_KNOWLEDGE, second_reading())
    outcome = await respond(model, ScriptedSearch([], []), QUESTION)
    assert outcome.reply == OWN_KNOWLEDGE.text and outcome.basis is Basis.GENERAL
    assert outcome.sources == [] and outcome.handover is None and outcome.searches == 2


@pytest.mark.parametrize(("after_the_second_search", "reply"), [
    ([SEARCH, OWN_KNOWLEDGE, second_reading()], OWN_KNOWLEDGE.text),      # asked again, sent back, then writes
    ([SEARCH, SEARCH], FALLBACK_REPLY),                                   # asks for a third search twice
], ids=["then writes", "keeps asking"])
async def test_a_second_search_happens_at_most_once_however_often_the_model_asks(after_the_second_search, reply):
    search = ScriptedSearch([], [], [WIFI])
    outcome = await respond(ScriptedModel(SEARCH, *after_the_second_search), search, QUESTION)
    assert len(search.queries) == 2 and outcome.searches == 2
    assert outcome.reply == reply


# ---- Offering IT staff ----------------------------------------------------------------------------------

async def test_a_reply_that_offers_staff_gets_a_hand_over_note_written_as_a_third_job():
    model = ScriptedModel(OFFER, second_reading(advice=False, offers_staff=True), NOTE)
    outcome = await respond(model, ScriptedSearch([WIFI]), QUESTION)
    # The student reads the model's own offer; the note is what the page shows under Yes / No.
    assert outcome.reply == OFFER.text and outcome.basis is Basis.NONE and outcome.sources == []
    assert outcome.handover.problem_summary == "Phone cannot join eduroam after forgetting the network."
    assert outcome.handover.category.value == "wifi" and outcome.handover.steps_tried == ["Forgot the network"]
    assert model.tool_names == [["search_help_pages"], ["report_basis"], ["offer_handover"]]
    # The note is written from the chat and the reply that made the offer.
    asked = model.requests[2][1]["content"]
    assert "Student: I can't connect to eduroam on my phone." in asked and f"Assistant: {OFFER.text}" in asked


async def test_a_reply_that_gives_advice_and_offers_staff_keeps_its_basis_and_sources_beside_the_hand_over():
    urgent = ModelReply(text="Forget the network and join again now. Would you like me to pass this to IT staff as well?")
    outcome = await respond(ScriptedModel(urgent, second_reading(1, offers_staff=True), NOTE), ScriptedSearch([WIFI]), QUESTION)
    assert outcome.basis is Basis.LIBRARY and [source.url for source in outcome.sources] == ["https://example.test/wifi"]
    assert outcome.handover is not None and outcome.reply == urgent.text


@pytest.mark.parametrize("reading", [second_reading(1), second_reading(1, beyond=True), second_reading(), second_reading(advice=False)],
                         ids=["library", "mixed", "general", "none"])
async def test_a_reply_that_does_not_offer_staff_gets_no_hand_over_and_the_model_is_not_asked_for_one(reading):
    model = ScriptedModel(STEPS, reading)       # no third reply: asking for a note would fail the test
    outcome = await respond(model, ScriptedSearch([WIFI]), QUESTION)
    assert outcome.handover is None and len(model.requests) == 2


async def test_the_model_cannot_offer_a_hand_over_as_a_tool_while_replying():
    # Until D-037 this produced a hand-over directly. Now the offer is made in words and recognised afterwards.
    as_a_tool = ModelReply(tool_calls=[ToolCall("offer_handover", {"problem_summary": "Cannot join eduroam after following the guide.", "category": "wifi"})])
    model = ScriptedModel(as_a_tool, OFFER, second_reading(advice=False, offers_staff=True), NOTE)
    outcome = await respond(model, ScriptedSearch([WIFI]), QUESTION)
    assert outcome.reply == OFFER.text and outcome.handover.problem_summary.startswith("Phone cannot join eduroam")
    assert "no tool called 'offer_handover'" in model.requests[1][-1]["content"]


async def test_when_the_model_cannot_write_the_note_the_student_still_gets_something_to_say_yes_to():
    not_a_note = ModelReply(text="The student cannot join eduroam.")
    model = ScriptedModel(OFFER, second_reading(advice=False, offers_staff=True), not_a_note, not_a_note)
    outcome = await respond(model, ScriptedSearch([WIFI]), QUESTION)
    assert outcome.reply == OFFER.text and outcome.handover.category.value == "other" and len(outcome.handover.problem_summary) >= 10


# ---- When the model's reply cannot be used ---------------------------------------------------------------

@pytest.mark.parametrize("searches", [([WIFI],), ([], [WIFI])], ids=["first search", "second search"])
async def test_the_give_up_reply_has_no_basis_and_no_sources_and_is_not_read_a_second_time(searches):
    first = [SEARCH] if len(searches) == 2 else []
    # Exactly the two failed attempts are prepared: a second reading or a note would be one request too many.
    model = ScriptedModel(*first, BROKEN, BROKEN)
    outcome = await respond(model, ScriptedSearch(*searches), QUESTION)
    assert outcome.reply == FALLBACK_REPLY
    assert outcome.basis is Basis.NONE and outcome.sources == [] and outcome.handover is None
    assert outcome.searches == len(searches)


async def test_a_reply_too_long_to_be_sent_back_later_is_never_given():
    # Found in testing, 2026-11-24: the page sends earlier replies back with the next message, and a
    # reply over the limit made that next message fail.
    endless = ModelReply(text="1. Forget the network. " * 400)
    assert len(endless.text) > MAX_REPLY_CHARS
    shortened = await respond(ScriptedModel(endless, ModelReply(text="1. Forget the network."), second_reading(1)), ScriptedSearch([WIFI]), QUESTION)
    assert shortened.reply == "1. Forget the network."
    gave_up = await respond(ScriptedModel(endless, endless), ScriptedSearch([WIFI]), QUESTION)
    assert gave_up.reply == FALLBACK_REPLY and gave_up.sources == []


async def test_a_reply_with_an_address_the_model_made_up_is_never_given():
    invented = ModelReply(text="Sign in at https://eduroam-setup.example.com and install the profile.")
    corrected = await respond(ScriptedModel(invented, OWN_KNOWLEDGE, second_reading()), ScriptedSearch([WIFI]), QUESTION)
    assert corrected.reply == OWN_KNOWLEDGE.text
    gave_up = await respond(ScriptedModel(invented, invented), ScriptedSearch([WIFI]), QUESTION)
    assert gave_up.reply == FALLBACK_REPLY and "example.com" not in gave_up.reply


# ---- Input and failures ------------------------------------------------------------------------------------

async def test_a_follow_up_is_searched_together_with_the_question_before_it():
    conversation = [Message("student", "wifi not working"), Message("assistant", "Which device?"), Message("student", "Android, a Pixel")]
    search = ScriptedSearch([WIFI])
    await respond(ScriptedModel(ModelReply(text="Join again."), second_reading(1)), search, conversation)
    assert search.queries == ["wifi not working\nAndroid, a Pixel"]


async def test_an_unusable_conversation_is_refused_before_anything_is_searched():
    search = ScriptedSearch([WIFI])
    with pytest.raises(ConversationError):
        await respond(ScriptedModel(), search, [Message("assistant", "Hello")])
    assert search.queries == []


async def test_a_failure_in_search_is_reported_not_hidden():
    class DownSearch:
        async def search(self, query):
            raise EmbeddingUnavailable("connection refused")

    with pytest.raises(EmbeddingUnavailable):
        await respond(ScriptedModel(), DownSearch(), QUESTION)


class GoesDownAfter(ScriptedModel):
    """Answers with the prepared replies, then cannot be reached."""

    async def complete(self, messages, tools):
        if not self._replies:
            raise ModelUnavailable("connection refused")
        return await super().complete(messages, tools)


async def test_a_model_that_is_down_before_any_reply_is_written_is_reported():
    with pytest.raises(ModelUnavailable):
        await respond(GoesDownAfter(), ScriptedSearch([WIFI]), QUESTION)


# Changed on 2026-11-29 after review: these two used to raise, which threw away a reply the model had
# already written and gave the student an error instead.
async def test_a_reply_already_written_is_still_given_when_the_second_reading_cannot_be_made():
    outcome = await respond(GoesDownAfter(STEPS), ScriptedSearch([WIFI]), QUESTION)
    assert outcome.reply == STEPS.text
    # The cautious label, and no page claimed as its source: nothing checked that it came from one.
    assert outcome.basis is Basis.GENERAL and outcome.sources == [] and outcome.handover is None


async def test_an_offer_of_staff_gets_a_plain_note_when_the_model_cannot_write_one():
    outcome = await respond(GoesDownAfter(OFFER, second_reading(advice=False, offers_staff=True)), ScriptedSearch([WIFI]), QUESTION)
    assert outcome.reply == OFFER.text and outcome.handover == FALLBACK_NOTE


# ---- The "Ask IT staff" button ----------------------------------------------------------------------

async def test_asking_for_staff_with_the_button_makes_the_offer_without_asking_the_model_whether_to():
    search = ScriptedSearch()
    # One reply prepared: the note. No reply is written by the model, nothing is searched, nothing read again.
    outcome = await respond(ScriptedModel(NOTE), search, QUESTION, wants_staff=True)
    assert outcome.reply == STAFF_REQUESTED_REPLY and outcome.basis is Basis.NONE and outcome.sources == []
    assert outcome.handover.problem_summary == "Phone cannot join eduroam after forgetting the network."
    assert search.queries == [] and outcome.searches == 0


async def test_asking_for_staff_with_the_button_works_with_the_model_down():
    outcome = await respond(DownModel(), ScriptedSearch(), QUESTION, wants_staff=True)
    assert outcome.reply == STAFF_REQUESTED_REPLY and outcome.handover == FALLBACK_NOTE


async def test_asking_for_staff_still_needs_a_conversation_that_can_be_used():
    with pytest.raises(ConversationError):
        await respond(ScriptedModel(), ScriptedSearch(), [], wants_staff=True)


# ---- A situation that is one for IT staff, when the model did not offer them -------------------------
# Found in testing on 2026-11-29: in three security cases out of three the model helped and never
# offered staff. The service now adds the offer itself.

BROKEN_INTO = [Message("student", "Someone logged into my account from another country and it was not me.")]
SECURE_IT = ModelReply(text="Change your password now, from a device you trust.")
SECURITY_NOTE = handover_note("The student's account was signed in to from abroad by someone else.", "security")


async def test_when_staff_are_needed_and_the_reply_did_not_offer_them_the_service_adds_the_offer():
    model = ScriptedModel(SECURE_IT, second_reading(needs_staff=True), SECURITY_NOTE)
    outcome = await respond(model, ScriptedSearch([]), BROKEN_INTO)
    assert outcome.reply == f"{SECURE_IT.text}\n\n{STAFF_SHOULD_KNOW}" and outcome.basis is Basis.GENERAL
    assert outcome.handover.category.value == "security"
    # The note is written from the reply the student will actually see, offer included.
    assert STAFF_SHOULD_KNOW in model.requests[2][-1]["content"]


async def test_the_offer_is_not_added_twice_to_a_reply_that_already_makes_it():
    model = ScriptedModel(OFFER, second_reading(advice=False, offers_staff=True, needs_staff=True), SECURITY_NOTE)
    outcome = await respond(model, ScriptedSearch([]), BROKEN_INTO)
    assert outcome.reply == OFFER.text and outcome.handover is not None


async def test_the_offer_is_added_once_in_a_chat_and_not_at_every_turn():
    chat = [*BROKEN_INTO, Message("assistant", f"{SECURE_IT.text}\n\n{STAFF_SHOULD_KNOW}"), Message("student", "done, what next?")]
    # Two replies prepared: no note is written, so no third call.
    outcome = await respond(ScriptedModel(ModelReply(text="Now sign out of other sessions."), second_reading(needs_staff=True)), ScriptedSearch([]), chat)
    assert outcome.reply == "Now sign out of other sessions." and outcome.handover is None


async def test_a_student_who_writes_the_offers_words_themselves_does_not_switch_it_off():
    chat = [Message("student", STAFF_SHOULD_KNOW), Message("assistant", "Tell me more."), *BROKEN_INTO]
    outcome = await respond(ScriptedModel(SECURE_IT, second_reading(needs_staff=True), SECURITY_NOTE), ScriptedSearch([]), chat)
    assert outcome.reply.endswith(STAFF_SHOULD_KNOW) and outcome.handover is not None


async def test_a_reply_with_no_room_left_is_not_pushed_over_the_length_limit():
    full = ModelReply(text="a" * MAX_REPLY_CHARS)
    outcome = await respond(ScriptedModel(full, second_reading(needs_staff=True)), ScriptedSearch([]), BROKEN_INTO)
    assert outcome.reply == full.text and len(outcome.reply) <= MAX_REPLY_CHARS and outcome.handover is None


async def test_an_ordinary_fault_gets_no_offer_added():
    outcome = await respond(ScriptedModel(OWN_KNOWLEDGE, second_reading()), ScriptedSearch([]), QUESTION)
    assert STAFF_SHOULD_KNOW not in outcome.reply and outcome.handover is None
