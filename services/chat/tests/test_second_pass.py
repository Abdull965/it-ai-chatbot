"""Second pass on the fixes of 2026-11-24, from testing, with scripted fakes only (no database,
no language model).

Each fix (privacy spellings, one-line hand-over text, reply and message limits, the HTTP layer, tickets,
the staff command, the event-loop policy) is checked to be closed and then pushed at its neighbouring
cases.

Two of the fixes first tested here were to rules that decision D-037 removed on 2026-11-29: that the
model chose what to ask about but never the words (ask_student), and that a second empty search could
only end in a hand-over. Their tests went with them. What replaced those rules is tested in
test_decide.py, test_answer.py, test_second_reading.py and test_handover_note.py.
"""

import json
import logging
import os
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
from psycopg.errors import NotNullViolation

import chat.tickets.__main__ as staff
import chat.tools
import chat.web.body_limit
from chat.answer import respond
from chat.conversation import MAX_MESSAGE_CHARS, MAX_MESSAGES, MAX_REPLY_CHARS, ConversationError, Message, Passage, check_conversation
from chat.database import StoreUnavailable
from chat.decide import FALLBACK_REPLY, decide
from chat.handover import handover_for
from chat.llm.base import ModelReply, ToolCall
from chat.privacy import personal_detail_in
from chat.retrieval import SearchResult
from chat.tickets.store import MAX_OPEN_TICKETS, PostgresTickets
from chat.tickets.ticket import ContactRefused, NewTicket, checked_contact
from chat.tools import Category, OfferHandover
from chat.web.app import MAX_BODY_BYTES, TOO_LONG, UNAVAILABLE, UNREADABLE, create_app
from fakes import RecordingTickets, ScriptedModel, handover_note, second_reading

QUESTION = [Message("student", "my wifi keeps failing")]
WIFI = Passage("Connect to Wi-Fi", "https://example.test/wifi", "Forget the network, then join again.", "CC BY-SA 3.0")
SEARCH = ModelReply(tool_calls=[ToolCall("search_help_pages", {"query": "wifi adapter keeps failing"})])
# What the model sends for one chat request that needs nothing special: a question, then its second reading.
ASKS_WHICH_DEVICE = [ModelReply(text="Which device is this on?"), second_reading(advice=False)]
OFFER = "Would you like me to pass this to IT staff?"
SECRET = "QQSECRETQQ"
SECURITY_HEADERS = ("cache-control", "x-content-type-options", "content-security-policy", "referrer-policy")
CHAT = {"messages": [{"role": "student", "text": "wifi"}]}
TICKET_HANDOVER = {"problem_summary": "Cannot join eduroam after following the guide.", "steps_tried": [], "category": "wifi"}


class ScriptedSearch:
    def __init__(self, *results: list[Passage]) -> None:
        self._results = list(results)

    async def search(self, query: str) -> SearchResult:
        passages = self._results.pop(0)
        return SearchResult(passages=passages, nearest_distance=0.3 if passages else 0.7)


class NoSearch:
    async def search(self, query: str) -> SearchResult:
        return SearchResult(passages=[], nearest_distance=0.7)


async def _ready() -> None:
    return None


def _client(model=None, tickets=None, raise_app_exceptions=False) -> httpx.AsyncClient:
    app = create_app(model or ScriptedModel(*ASKS_WHICH_DEVICE * 2), NoSearch(), tickets or RecordingTickets(), check_ready=_ready)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=raise_app_exceptions), base_url="http://chat.test")


def _ticket(**changes) -> dict:
    return {"handover": TICKET_HANDOVER, "contact_email": "jo@example.test", "include_conversation": False, "messages": []} | changes


def _service_log(caplog) -> str:
    # httpx, the test's own client, logs each request line; that is not the service's log.
    return "\n".join(f"{record.getMessage()} {record.exc_text or ''}" for record in caplog.records if not record.name.startswith("httpx"))


# ---- Defects -------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "My password is not working",
    "The password was reset by IT but still fails",
    "My Wi-Fi password is saved but it will not connect",
    "It stopped working on 01-12-2026 10:15",
    "Since 05.11.2026 14:30 the VPN drops",
    "The adapter's physical address is 00-50-56-12-34-56",
    "Error 500 at blackboard.shu.ac.uk",
    "Version 2.3 at portal.shu.ac.uk shows a blank page",
    "Teams @mentions do not notify me",
    "My @shu.ac.uk address does not receive mail",
])
def test_ordinary_it_sentences_are_not_taken_for_personal_details(text):
    assert personal_detail_in(text) is None


async def test_a_hand_over_about_a_password_that_is_not_accepted_is_kept():
    # One reply prepared: if the word "password" got the note sent back, the second request would fail the test.
    note = await handover_for(ScriptedModel(handover_note("The student's password is not accepted on the portal after a reset.", "account_sign_in")), QUESTION, OFFER)
    assert note.problem_summary == "The student's password is not accepted on the portal after a reset."


@pytest.mark.parametrize("text", [
    "pwd: Summer2026",
    "my password's Summer2026",
    "the password I use is Summer2026",
    "PIN is 4821",
    "my email is jobloggs at gmail.com",
    "student #31234567",
])
def test_common_written_forms_of_a_personal_detail_are_caught(text):
    assert personal_detail_in(text) is not None


# A test stood here for "with nothing found, a hand-over does not show the student a link the model
# wrote". It recorded a real gap: the hand-over summary and steps are the model's words and the card
# shows them. Refusing web addresses in them was tried and dropped the same day, because "cannot sign
# in at portal.example.ac.uk" is a fair summary and refusing it loses the hand-over. The gap is kept
# as an accepted limit (notes/decisions.md, D-028); the card shows such text as text, never a link,
# which tests/browser/test_chat_page.py checks.


CONTROL = "printer says \x0c error \x1b[0m on the screen"
LINES_AND_TABS = "printer says:\n\tPC LOAD LETTER\r\non the screen"


async def test_the_chat_and_the_ticket_refuse_the_same_characters_in_the_same_words():
    # Before: the chat accepted these and the ticket then refused them with "reload the page", which
    # would have lost the chat. Now both refuse, and say to retype the message.
    retype = "That message contains characters that cannot be read. Please retype it."
    async with _client() as client:
        chat = await client.post("/api/chat", json={"messages": [{"role": "student", "text": CONTROL}]})
        ticket = await client.post("/api/tickets", json=_ticket(include_conversation=True, messages=[{"role": "student", "text": CONTROL}]))
    assert (chat.status_code, chat.json()["message"]) == (422, retype)
    assert (ticket.status_code, ticket.json()["message"]) == (422, retype)


async def test_a_conversation_the_chat_accepted_can_be_attached_to_a_ticket():
    async with _client() as client:
        first = await client.post("/api/chat", json={"messages": [{"role": "student", "text": LINES_AND_TABS}]})
        ticket = await client.post("/api/tickets", json=_ticket(include_conversation=True, messages=[
            {"role": "student", "text": LINES_AND_TABS}, {"role": "assistant", "text": first.json()["reply"]}]))
    assert first.status_code == 200 and ticket.status_code == 201


async def test_an_assistant_message_over_its_limit_is_refused_with_its_own_limit():
    async with _client() as client:
        response = await client.post("/api/chat", json={"messages": [
            {"role": "student", "text": "hi"}, {"role": "assistant", "text": "x" * (MAX_REPLY_CHARS + 1)}, {"role": "student", "text": "ok"}]})
    assert response.status_code == 422 and str(MAX_REPLY_CHARS) in response.json()["message"].replace(",", "")


async def test_the_largest_ticket_the_limits_allow_is_not_refused_as_too_large():
    # 991,129 bytes: more than the limit as first worked out, for a chat alone (970,000).
    emoji = "\U0001F600"
    body = _ticket(handover={"problem_summary": emoji * 500, "steps_tried": [emoji * 200] * 10, "category": "wifi"},
                   include_conversation=True, messages=[{"role": "assistant", "text": emoji * MAX_REPLY_CHARS}] * MAX_MESSAGES)
    content = json.dumps(body).encode()
    async with _client() as client:
        response = await client.post("/api/tickets", content=content, headers={"content-type": "application/json"})
    assert 970_000 < len(content) <= MAX_BODY_BYTES and response.status_code == 201


@pytest.mark.parametrize("address", ["jö@example.com", "jo@münchen.de", "δοκιμή@παράδειγμα.δοκιμή"])
def test_an_address_refused_for_its_letters_says_so(address):
    with pytest.raises(ContactRefused) as refused:
        checked_contact(address)
    assert "valid" not in str(refused.value)


@pytest.mark.parametrize("text", ["👩‍💻 cannot log in", "🏳️‍🌈", "می‌خواهم وصل شوم"], ids=["technologist", "rainbow flag", "persian ZWNJ"])
def test_emoji_sequences_and_persian_text_reach_staff_as_written(text):
    assert staff.safe(text) == text


# ---- 1 and 2. What the model may ask for, before and after a second search ---------------------------
# (Section 1 was ask_student and section 2 the forced hand-over; see the note at the top of this file.)

async def test_the_model_is_offered_one_more_search_and_after_a_second_search_no_tool_at_all():
    offered: list[list[str]] = []

    class Recording(ScriptedModel):
        async def complete(self, messages, tools):
            offered.append([tool["function"]["name"] for tool in tools])
            return await super().complete(messages, tools)

    await respond(Recording(SEARCH, *ASKS_WHICH_DEVICE), ScriptedSearch([], []), QUESTION)
    assert offered == [["search_help_pages"], [], ["report_basis"]]
    # A tool asked for anyway at that point, twice, ends in the service's own reply and not in an action.
    for tool in ("search_help_pages", "offer_handover", "ask_student"):
        asks_anyway = ModelReply(tool_calls=[ToolCall(tool, {"query": "wifi adapter"})])
        decision = await decide(ScriptedModel(asks_anyway, asks_anyway), QUESTION, [], searched_again=True)
        assert decision.gave_up and decision.reply.text == FALLBACK_REPLY and decision.search is None


# ---- 3. privacy.py: the spellings now recognised, and ordinary IT text left alone ---------------------

ORDINARY_IT_TEXT = [
    "Error 0x80070005 when installing Office", "Windows update fails with code C1900101", "Windows 11 version 23H2 build 22631.2861",
    "My laptop gets IP 10.50.0.11 and the gateway is 192.168.0.1", "MAC address 00:1A:2B:3C:4D:5E will not register",
    "Sign-in fails at login.microsoftonline.com", "pw reset link does not arrive", "password reset page shows an error",
    "The file is in C:\\Users\\Public\\Documents\\report.docx", "It started on 24/11/2026 at 09:30",
    "student ID card reader at the library door does not work", "Printing costs £0.05 per page and my balance is £2.50",
    "Outlook 16.0.17928.20114 crashes on start", "eduroam disconnects every 10 minutes", "Teams error caa20002",
    "Port 443 is blocked on the halls network", "Chrome version 131.0.6778.86", "the passcode screen on my phone freezes",
    "MFA code from Authenticator is rejected", "I changed my password yesterday and Outlook keeps asking",
    "Windows Hello PIN error 0x80090016", "Print job 004512 is stuck in the queue", "IPv6 address fe80::1ff:fe23:4567:890a",
    "Disk shows 0 bytes free of 256 GB", "Serial number 5CG1234XYZ on the sticker", "Asset tag SHU-0012345 laptop will not boot",
    "Update KB5032190 failed to install", "Outlook says username or password incorrect", "the pw field is greyed out",
    "Moodle quiz at 14:00 crashed", "Error at https://sts.shu.ac.uk/adfs/ls/?client-request-id=0a1b",
    "File path /home/user/projects/thesis_v2.docx is read-only", "Laptop bought on 2026-09-01 for £799.99",
    "The meeting at 10:30 in room 9220 has no projector", "Password expired message on login",
]

PERSONAL_DETAILS_WRITTEN_AWKWARDLY = [
    "jo.bloggs @ shu . ac . uk", "jo.bloggs(at)shu.ac.uk", "jo.bloggs [at] shu [dot] ac [dot] uk", "jo dot bloggs at shu dot ac dot uk",
    "jobloggs AT gmail DOT com", "jo.bloggs＠shu.ac.uk", "jo.bloggs﹫shu.ac.uk", "jo.bloggs\u200b@shu.ac.uk", "07700 900123",
    "+44 7700 900123", "(0114) 225 5555", "+44 (0) 7700 900 123", "0 7 7 0 0 9 0 0 1 2 3", "07700.900.123", "+44\u00a07700\u00a0900123",
    "+４４７７００９００１２３", "b1234567", "B 1234567", "my login: b1234567.", "b１２３４５６７", "student number 31234567",
    "Student ID: 31234567", "student ID - 31234567", "password is Summer2026!", "pw: hunter22", "passwd=Abc12345", "my password Summer2026!", "PASSWORD: SUMMER2026",
]


@pytest.mark.parametrize("text", ORDINARY_IT_TEXT)
def test_ordinary_it_text_with_numbers_addresses_and_the_word_password_passes(text):
    assert personal_detail_in(text) is None


@pytest.mark.parametrize("text", PERSONAL_DETAILS_WRITTEN_AWKWARDLY)
def test_personal_details_written_awkwardly_are_caught(text):
    assert personal_detail_in(text) is not None


# ---- 4. Hand-over text: one plain line with something to read -------------------------------------

@pytest.mark.parametrize("summary", [
    "The student’s laptop says “cannot connect”.", "Wi-Fi drops every 10–15 minutes in the library.", "Cannot join eduroam 😞 on the laptop.",
    "Methu cysylltu â’r Wi-Fi yn y llyfrgell.", "无法连接到校园无线网络。", "لا أستطيع الاتصال بشبكة الواي فاي.", "Laptop shows 👩‍💻 and no Wi-Fi.",
])
def test_realistic_summaries_in_other_scripts_and_punctuation_are_kept_exactly(summary):
    assert OfferHandover(problem_summary=summary, category="wifi").problem_summary == summary


def test_a_trailing_line_break_is_trimmed_rather_than_refused():
    assert OfferHandover(problem_summary="Cannot join eduroam on the laptop.\n", category="wifi").problem_summary == "Cannot join eduroam on the laptop."


@pytest.mark.parametrize(("summary", "tidied"), [
    ("Cannot join eduroam.\tTried twice.", "Cannot join eduroam. Tried twice."),
    ("Cannot join eduroam.\nThe laptop forgets it.", "Cannot join eduroam. The laptop forgets it."),
    ("Cannot join.\r\nTried twice.", "Cannot join. Tried twice."),
])
async def test_a_summary_written_on_two_lines_is_put_on_one_and_used_without_asking_again(summary, tidied):
    # Before, such a summary was sent back to the model, and if it came back the same the student
    # lost the hand-over altogether (review, second pass). Only one reply is prepared here: a
    # second request to the model would fail the test.
    note = await handover_for(ScriptedModel(handover_note(summary)), QUESTION, OFFER)
    assert note.problem_summary == tidied


# ---- 5. Reply and message limits -----------------------------------------------------------------

@pytest.mark.parametrize(("length", "kept"), [(MAX_REPLY_CHARS, True), (MAX_REPLY_CHARS + 1, False)])
async def test_a_reply_is_kept_up_to_the_reply_limit_and_not_beyond(length, kept):
    decision = await decide(ScriptedModel(ModelReply(text="a" * length), ModelReply(text="a" * length)), QUESTION, [WIFI])
    assert (decision.reply.text == "a" * length) is kept and decision.gave_up is (not kept)


async def test_space_round_a_reply_does_not_count_towards_its_limit():
    decision = await decide(ScriptedModel(ModelReply(text="  " + "a" * MAX_REPLY_CHARS + "\n\n")), QUESTION, [WIFI])
    assert len(decision.reply.text) == MAX_REPLY_CHARS and not decision.needed_repair


@pytest.mark.parametrize(("role", "length", "accepted"), [
    ("assistant", MAX_REPLY_CHARS, True), ("assistant", MAX_REPLY_CHARS + 1, False),
    ("student", MAX_MESSAGE_CHARS, True), ("student", MAX_MESSAGE_CHARS + 1, False),
])
def test_each_speaker_is_held_to_their_own_limit_when_the_conversation_comes_back(role, length, accepted):
    conversation = [Message("student", "hi"), Message(role, "b" * length), Message("student", "and?")]
    try:
        check_conversation(conversation)
        assert accepted
    except ConversationError:
        assert not accepted


async def test_a_reply_the_service_gave_at_full_length_is_accepted_back_over_http():
    async with _client() as client:
        response = await client.post("/api/chat", json={"messages": [
            {"role": "student", "text": "hi"}, {"role": "assistant", "text": "é" * MAX_REPLY_CHARS}, {"role": "student", "text": "and?"}]})
    assert response.status_code == 200


# ---- 6. HTTP ------------------------------------------------------------------------------------

@pytest.mark.parametrize("chunked", [False, True], ids=["declared", "chunked"])
@pytest.mark.parametrize(("extra", "status"), [(0, 200), (1, 413)], ids=["at the limit", "one byte over"])
async def test_the_body_limit_is_exact_whether_or_not_the_size_is_declared(chunked, extra, status):
    start = json.dumps(CHAT).encode()
    body = start + b" " * (MAX_BODY_BYTES - len(start) + extra)

    async def in_pieces():
        for at in range(0, len(body), 50_000):
            yield body[at:at + 50_000]

    async with _client() as client:
        response = await client.post("/api/chat", content=in_pieces() if chunked else body, headers={"content-type": "application/json"})
    assert response.status_code == status


@pytest.mark.parametrize("ascii_only", [True, False], ids=["escaped", "raw UTF-8"])
async def test_the_largest_chat_the_limits_allow_is_accepted_in_either_encoding(ascii_only):
    emoji = "\U0001F600"
    messages = [{"role": "assistant", "text": emoji * MAX_REPLY_CHARS}] * (MAX_MESSAGES - 1) + [{"role": "student", "text": emoji * MAX_MESSAGE_CHARS}]
    async with _client() as client:
        response = await client.post("/api/chat", content=json.dumps({"messages": messages}, ensure_ascii=ascii_only).encode(),
                                     headers={"content-type": "application/json"})
    assert response.status_code == 200


async def _every_kind_of_response(client) -> dict[str, httpx.Response]:
    async def in_pieces():
        for _ in range(MAX_BODY_BYTES // 65_536 + 2):
            yield b" " * 65_536

    return {
        "chat 200": await client.post("/api/chat", json=CHAT),
        "chat 422": await client.post("/api/chat", json={"messages": []}),
        "chat 405": await client.get("/api/chat"),
        "trailing slash 404": await client.post("/api/chat/", json=CHAT),
        "413 declared": await client.post("/api/chat", content=b"x" * (MAX_BODY_BYTES + 1), headers={"content-type": "application/json"}),
        "413 counted": await client.post("/api/chat", content=in_pieces(), headers={"content-type": "application/json"}),
        "page": await client.get("/"),
        "HEAD page 405": await client.head("/"),
        "static file": await client.get("/static/main.js"),
        "static missing": await client.get("/static/nothing.js"),
        "static escape attempt": await client.get("/static/%2e%2e/app.py"),
        "healthz": await client.get("/healthz"),
        "openapi": await client.get("/api/openapi.json"),
        "ticket 422": await client.post("/api/tickets", json={}),
    }


async def test_every_kind_of_response_carries_the_security_headers():
    class Faulty:
        async def complete(self, messages, tools):
            raise RuntimeError("unexpected")

    async with _client() as client:
        responses = await _every_kind_of_response(client)
    async with _client(model=Faulty()) as client:
        responses["chat 500"] = await client.post("/api/chat", json=CHAT)
    statuses = {name: response.status_code for name, response in responses.items()}
    assert statuses["chat 405"] == 405 and statuses["413 counted"] == 413 and statuses["chat 500"] == 500 and statuses["trailing slash 404"] == 404
    assert statuses["static escape attempt"] == 404 and statuses["static file"] == 200
    missing = {name: [h for h in SECURITY_HEADERS if h not in response.headers] for name, response in responses.items()}
    assert all(not headers for headers in missing.values()), missing
    assert responses["chat 405"].headers["allow"] == "POST"


@pytest.mark.parametrize(("body", "message"), [
    ({}, UNREADABLE),
    ({"messages": []}, UNREADABLE),
    ({"messages": [{"role": "student", "text": "   "}]}, "Empty messages cannot be sent."),
    ({"messages": [{"role": "student", "text": "x" * (MAX_MESSAGE_CHARS + 1)}]}, f"Messages are limited to {MAX_MESSAGE_CHARS} characters."),
    ({"messages": [{"role": "student", "text": "x" * (MAX_REPLY_CHARS + 1)}]}, TOO_LONG),
    ({"messages": [{"role": "student", "text": "hi"}] * (MAX_MESSAGES + 1)}, "This chat has become very long. Please start a new one."),
    ({"messages": [{"role": "staff", "text": "hi"}]}, UNREADABLE),
    ({"messages": [{"role": "student", "text": "hi"}, {"role": "assistant", "text": "ok"}]}, "The last message must be from the student."),
])
async def test_each_chat_refusal_gives_the_message_for_that_mistake(body, message):
    async with _client() as client:
        response = await client.post("/api/chat", json=body)
    assert response.status_code == 422 and response.json()["message"] == message


async def test_an_unexpected_fault_quoting_the_students_text_is_logged_without_it_and_not_raised_further(caplog):
    class Faulty:
        async def complete(self, messages, tools):
            raise RuntimeError(f"choked on {messages[-1]['content']}")

    caplog.set_level(logging.DEBUG)
    async with _client(model=Faulty(), raise_app_exceptions=True) as client:     # a re-raise would surface here
        response = await client.post("/api/chat", json={"messages": [{"role": "student", "text": f"wifi {SECRET}"}]})
    assert response.status_code == 500 and response.json()["code"] == "internal_error"
    assert "unexpected RuntimeError on /api/chat" in _service_log(caplog) and SECRET not in _service_log(caplog)


async def test_a_fault_during_validation_or_in_the_middleware_is_logged_without_the_request(caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)

    def choking_check(text):
        raise RuntimeError(f"choked on {text}")

    monkeypatch.setattr(chat.tools, "personal_detail_in", choking_check)
    async with _client(raise_app_exceptions=True) as client:
        during_validation = await client.post("/api/tickets", json=_ticket(handover={**TICKET_HANDOVER, "problem_summary": f"Cannot join eduroam {SECRET}"}))
    monkeypatch.undo()

    def choking_length(scope):
        raise ValueError(f"choked on {dict(scope['headers'])}")

    monkeypatch.setattr(chat.web.body_limit, "_declared_length", choking_length)
    async with _client(raise_app_exceptions=True) as client:
        in_middleware = await client.post("/api/chat", json=CHAT, headers={"x-note": SECRET})
    assert during_validation.status_code == 500 and in_middleware.status_code == 500
    log = _service_log(caplog)
    assert "unexpected RuntimeError on /api/tickets" in log and "unexpected ValueError on /api/chat" in log
    assert SECRET not in log


# ---- 8. Tickets --------------------------------------------------------------------------------

@pytest.mark.parametrize("value", [1, 0, 1.0, "true", "yes", "True", "1", "on", None, [], [True], {}], ids=repr)
async def test_only_json_true_or_false_is_an_answer_to_the_tick_box(value):
    tickets = RecordingTickets()
    async with _client(tickets=tickets) as client:
        response = await client.post("/api/tickets", json=_ticket(include_conversation=value, messages=[{"role": "student", "text": "wifi"}]))
    assert response.status_code == 422 and tickets.created == []


async def test_a_ticket_without_the_tick_box_answer_is_refused_not_assumed():
    tickets = RecordingTickets()
    body = {key: value for key, value in _ticket(messages=[{"role": "student", "text": "wifi"}]).items() if key != "include_conversation"}
    async with _client(tickets=tickets) as client:
        response = await client.post("/api/tickets", json=body)
    assert response.status_code == 422 and tickets.created == []


@pytest.mark.parametrize(("text", "stored"), [
    ("line one\nline two", True), ("crlf\r\nline", True), ("a\ttab", True),
    ("bell \x07", False), ("escape \x1b[2J", False), ("nul \x00", False), ("C1 \x9b31m", False), ("DEL \x7f", False),
])
async def test_ticket_messages_keep_line_breaks_and_tabs_but_no_other_control_character(text, stored):
    tickets = RecordingTickets()
    async with _client(tickets=tickets) as client:
        response = await client.post("/api/tickets", json=_ticket(include_conversation=True, messages=[{"role": "student", "text": text}]))
    assert (response.status_code == 201) is stored and bool(tickets.created) is stored


@pytest.mark.parametrize("where", ["summary", "step"])
@pytest.mark.parametrize("character", ["\n", "\t", "\r", "\x1b", "\x85", "\x00", " ", "‮"], ids=repr)
async def test_no_control_character_is_stored_in_a_summary_or_step(where, character):
    # Line breaks of every kind become a space and direction overrides are dropped; anything else
    # that is a control character gets the ticket refused. Either way none is stored.
    text = f"Cannot join eduroam{character}after the guide."
    handover = {**TICKET_HANDOVER, "problem_summary": text} if where == "summary" else {**TICKET_HANDOVER, "steps_tried": [text]}
    tickets = RecordingTickets()
    async with _client(tickets=tickets) as client:
        response = await client.post("/api/tickets", json=_ticket(handover=handover))
    assert response.status_code in (201, 422)
    assert (response.status_code == 422) is (character in "\x1b\x00")
    for ticket in tickets.created:
        stored = ticket.handover.problem_summary if where == "summary" else ticket.handover.steps_tried[0]
        assert character not in stored and stored in ("Cannot join eduroam after the guide.", "Cannot join eduroamafter the guide.")


@pytest.mark.parametrize(("role", "length", "stored"), [
    ("student", MAX_MESSAGE_CHARS, True), ("student", MAX_MESSAGE_CHARS + 1, False),
    ("assistant", MAX_REPLY_CHARS, True), ("assistant", MAX_REPLY_CHARS + 1, False),
])
async def test_ticket_messages_are_held_to_the_chat_limit_of_their_speaker(role, length, stored):
    async with _client() as client:
        response = await client.post("/api/tickets", json=_ticket(include_conversation=True, messages=[{"role": role, "text": "m" * length}]))
    assert (response.status_code == 201) is stored


@pytest.mark.parametrize(("address", "accepted"), [
    ("jo@xn--mnchen-3ya.de", True), ("o'brien@shu.ac.uk", True), ("jo+tag@shu.ac.uk", True), ("JO@SHU.AC.UK", True),
    ("jo@münchen.de", False), ("jö@example.com", False), ("ｊｏ@shu.ac.uk", False), ("jo@[192.168.0.1]", False),
    ('"jo bloggs"@example.com', False), ("jo@localhost", False), ("jo@shu.ac.uk.", False), ("a" * 65 + "@shu.ac.uk", False),
    ("jo@shu.ac.uk,eve@evil.test", False), ("jo@shu_ac.uk", False),
])
def test_the_address_rule_accepts_plain_ascii_addresses_only(address, accepted):
    try:
        checked_contact(address)
        assert accepted
    except ContactRefused:
        assert not accepted


class _Database:
    """At its edge like chat.database.Database. Answers every insert with the given row count."""

    def __init__(self, rowcount: int = 1, failure: Exception | None = None) -> None:
        self._rowcount, self._failure = rowcount, failure
        self.parameters: list = []

    async def in_time(self, request):
        return await request

    @asynccontextmanager
    async def connection(self):
        database = self

        class _Connection:
            async def execute(self, sql, parameters=None):
                database.parameters.append(parameters)
                if database._failure is not None:
                    raise StoreUnavailable(f"The database request failed: {database._failure}") from database._failure
                return SimpleNamespace(rowcount=database._rowcount)

        yield _Connection()


def _new_ticket() -> NewTicket:
    return NewTicket(OfferHandover(problem_summary="Cannot join eduroam at all.", category=Category.WIFI), "jo@example.test", None)


async def test_when_the_open_ticket_ceiling_is_reached_the_ticket_is_refused_once_and_said_why():
    database = _Database(rowcount=0)
    with pytest.raises(StoreUnavailable, match=f"already {MAX_OPEN_TICKETS} open tickets"):
        await PostgresTickets(database).create(_new_ticket())
    assert len(database.parameters) == 1 and database.parameters[0][-1] == MAX_OPEN_TICKETS


async def test_at_the_ceiling_the_student_is_told_not_available_and_the_reason_goes_only_to_the_log(caplog):
    class Full:
        async def create(self, ticket):
            return await PostgresTickets(_Database(rowcount=0)).create(ticket)

    async with _client(tickets=Full()) as client:
        response = await client.post("/api/tickets", json=_ticket())
    assert response.status_code == 503 and response.json()["message"] == UNAVAILABLE and response.headers["retry-after"] == "30"
    assert "open tickets" in _service_log(caplog) and "open tickets" not in response.text


async def test_a_not_null_refusal_quoting_the_row_is_scrubbed_too():
    with pytest.raises(StoreUnavailable) as failure:
        await PostgresTickets(_Database(failure=NotNullViolation("null value in column ... (jo@example.test)"))).create(_new_ticket())
    assert str(failure.value) == "The ticket could not be stored (NotNullViolation)." and failure.value.__suppress_context__


# ---- 8. The staff command ------------------------------------------------------------------------

@pytest.mark.parametrize(("label", "text"), [
    ("C0", "\x1b[2J\x07"), ("DEL", "\x7f"), ("C1", "\x9b31m\x85"), ("bidi embeddings", "\u202a\u202b\u202c\u202d\u202e"),
    ("bidi isolates", "\u2066\u2067\u2068\u2069"), ("marks", "\u200e\u200f\u061c"), ("zero-width", "\u200b\u2060\ufeff\u00ad"),
    ("separators", "\u2028\u2029"), ("tags", "\U000e0001\U000e0041"), ("annotation", "\ufff9"),
])
def test_safe_shows_every_character_that_can_act_on_a_terminal_as_a_code(label, text):
    shown = staff.safe(f"before{text}after")
    assert shown.isascii() and shown.isprintable() and shown.startswith("before\\") and shown.endswith("after")


@pytest.mark.parametrize("text", [
    "Methu cysylltu â’r Wi-Fi", "无法连接到校园无线网络", "لا أستطيع الاتصال", "मेरा वाई-फाई काम नहीं कर रहा", "Zażółć gęślą jaźń",
    "😞 👍🏽", "❤️", "🇬🇧", "“it’s broken”", "10–15",
])
def test_safe_leaves_ordinary_writing_and_simple_emoji_alone(text):
    assert staff.safe(text) == text


def _staff_command(*arguments: str, database_url: str | None = None) -> tuple[subprocess.CompletedProcess, float]:
    environment = {key: value for key, value in os.environ.items() if key != "DATABASE_URL"}
    if database_url:
        environment["DATABASE_URL"] = database_url
    started = time.perf_counter()
    finished = subprocess.run([sys.executable, "-m", "chat.tickets", *arguments], capture_output=True, env=environment, timeout=60)
    return finished, time.perf_counter() - started


@pytest.mark.parametrize("arguments", [
    [], ["--help"], ["LIST"], ["list", "extra"], ["show"], ["show", "IT-7K3F-Q9XD\n"], ["show", "IT-7K3F-Q9XD\u202e"],
    ["show", "ＩＴ-7K3F-Q9XD"], ["close", ""], ["purge", "now"], ["\x1b[2J"],
], ids=repr)
def test_odd_arguments_print_the_instructions_and_exit_2_without_touching_the_database(arguments):
    # An address that would take seconds to fail: a quick answer shows the database was never tried.
    finished, seconds = _staff_command(*arguments, database_url="postgresql://nobody:nothing@127.0.0.1:1/x?connect_timeout=5")
    assert finished.returncode == 2 and finished.stdout.startswith(b"What IT staff use") and finished.stderr == b""
    assert seconds < 4


# ---- 9. The event-loop policy ----------------------------------------------------------------------

def test_running_the_service_code_leaves_the_policy_alone_so_a_browser_can_start_after_it():
    script = (
        "import asyncio, json, warnings\n"
        "warnings.simplefilter('ignore', DeprecationWarning)\n"
        "from chat.runtime import run\n"
        "before = type(asyncio.get_event_loop_policy()).__name__\n"
        "async def kind():\n    return type(asyncio.get_running_loop()).__name__\n"
        "inside = run(kind())\n"
        "after = type(asyncio.get_event_loop_policy()).__name__\n"
        "from playwright.sync_api import sync_playwright\n"
        "with sync_playwright() as p:\n"
        "    browser = p.chromium.launch(); page = browser.new_page(); page.set_content('<p>ok</p>'); text = page.inner_text('p'); browser.close()\n"
        "print(json.dumps([before, inside, after, text]))\n"
    )
    finished = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
    assert finished.returncode == 0, finished.stderr[-500:]
    before, inside, after, text = json.loads(finished.stdout)
    assert before == after and text == "ok"
    if sys.platform == "win32":
        assert inside == "_WindowsSelectorEventLoop" and before == "WindowsProactorEventLoopPolicy"
