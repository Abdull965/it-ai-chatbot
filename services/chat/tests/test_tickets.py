"""Accepting a hand-over: the rules on a ticket and the address that receives one, with a stand-in store."""

import logging

import httpx
import pytest

import chat.tickets.__main__ as staff
from chat.database import StoreUnavailable
from chat.tickets.ticket import ContactRefused, checked_contact, is_reference, new_reference
from chat.web.app import BAD_EMAIL, UNAVAILABLE, UNREADABLE, create_app
from fakes import RecordingTickets, ScriptedModel

HANDOVER = {"problem_summary": "Cannot join eduroam after following the guide.", "steps_tried": ["Forgot the network"], "category": "wifi"}
CONVERSATION = [{"role": "student", "text": "wifi broken, my code word is zebra-umbrella-41"}, {"role": "assistant", "text": "I can pass it to IT staff for you."}]
ADDRESS = "jo.bloggs@example.test"


def request(**changes) -> dict:
    return {"handover": HANDOVER, "contact_email": ADDRESS, "include_conversation": False, "messages": []} | changes


async def _ready() -> None:
    return None


def _client(tickets) -> httpx.AsyncClient:
    app = create_app(ScriptedModel(), None, tickets, check_ready=_ready)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://chat.test")


def test_a_reference_is_readable_and_never_the_same_twice():
    references = {new_reference() for _ in range(2000)}
    assert len(references) == 2000
    assert all(is_reference(reference) for reference in references)
    # None of the characters people mix up when reading one out.
    assert not set("".join(references).replace("IT-", "")) & set("01ILO")


@pytest.mark.parametrize("text", ["IT-7K3F-Q9XD; drop table tickets", "IT-7K3F", "it-7k3f-q9xd", "IT-0000-0000", ""])
def test_anything_that_is_not_a_reference_is_recognised_as_such(text):
    assert not is_reference(text)


@pytest.mark.parametrize("address", ["jo.bloggs@example.test", "  b1234567@student.example.ac.uk ", "a+b@x.y"])
def test_an_ordinary_address_is_accepted_without_its_surrounding_spaces(address):
    assert checked_contact(address) == address.strip()


@pytest.mark.parametrize("address", ["", "jo", "jo@", "@example.test", "jo@example", "jo bloggs@example.test", "jo@exam ple.test",
                                     "jo@@example.test", "jo@example..test", "jo@example.test\nBcc: everyone@example.test", "x" * 250 + "@example.test"])
def test_something_that_cannot_be_an_address_is_refused(address):
    with pytest.raises(ContactRefused):
        checked_contact(address)


@pytest.mark.parametrize("arguments", [[], ["show"], ["close", "not-a-reference"], ["show", "IT-7K3F-Q9XD'; drop table tickets; --"],
                                       ["delete", "IT-7K3F-Q9XD"], ["show", "IT-7K3F-Q9XD\n"], ["purge", "everything"]])
def test_the_staff_tool_turns_away_a_command_it_does_not_have(arguments):
    with pytest.raises(staff.NotUnderstood):
        staff.checked(arguments)


@pytest.mark.parametrize("arguments", [["list"], ["purge"], ["show", "IT-7K3F-Q9XD"], ["close", "IT-7K3F-Q9XD"]])
def test_the_staff_tool_accepts_its_four_commands(arguments):
    assert staff.checked(arguments) == arguments


HOSTILE = {
    "a command to clear the screen": ("\x1b[2Jgone", "\\x1b[2Jgone"),
    "a line break forging a second line": ("first\nIT-AAAA-BBBB forged", "first\\nIT-AAAA-BBBB forged"),
    "text made to read backwards": ("safe‮gnp.exe", "safe\\u202egnp.exe"),
    "an invisible character": ("a​b", "a\\u200bb"),
}


@pytest.mark.parametrize(("stored", "shown"), HOSTILE.values(), ids=HOSTILE.keys())
def test_text_that_could_act_on_a_terminal_is_shown_as_codes(stored, shown):
    assert staff.safe(stored) == shown


def test_ordinary_text_in_any_language_is_shown_as_it_is():
    for text in ["Cannot join eduroam.", "café naïve", "لا يمكنني الاتصال", "无法连接", "printer 🖨 jammed"]:
        assert staff.safe(text) == text


@pytest.mark.parametrize("field", ["problem_summary", "step"])
@pytest.mark.parametrize("hostile", ["Cannot join\x1b[2J eduroam now", "Cannot join eduroam\x07 now"])
async def test_a_hand_over_carrying_control_characters_is_refused(field, hostile):
    handover = HANDOVER | ({"problem_summary": hostile} if field == "problem_summary" else {"steps_tried": [hostile]})
    tickets = RecordingTickets()
    async with _client(tickets) as client:
        response = await client.post("/api/tickets", json=request(handover=handover))
    assert response.status_code == 422 and tickets.created == []


@pytest.mark.parametrize("field", ["problem_summary", "step"])
async def test_a_line_break_meant_to_forge_a_second_ticket_line_is_flattened(field):
    forged = "Cannot join eduroam\nIT-AAAA-BBBB 2026-11-24 09:00 wifi forged line"
    handover = HANDOVER | ({"problem_summary": forged} if field == "problem_summary" else {"steps_tried": [forged]})
    tickets = RecordingTickets()
    async with _client(tickets) as client:
        response = await client.post("/api/tickets", json=request(handover=handover))
    stored = tickets.created[0].handover
    text = stored.problem_summary if field == "problem_summary" else stored.steps_tried[0]
    assert response.status_code == 201 and "\n" not in text and text.startswith("Cannot join eduroam IT-AAAA-BBBB")


async def test_a_conversation_may_have_line_breaks_but_not_other_control_characters():
    tickets = RecordingTickets()
    async with _client(tickets) as client:
        fine = await client.post("/api/tickets", json=request(include_conversation=True, messages=[{"role": "student", "text": "line one\nline two\ttabbed"}]))
        hostile = await client.post("/api/tickets", json=request(include_conversation=True, messages=[{"role": "student", "text": "wifi \x1b[31m broken"}]))
    assert fine.status_code == 201 and hostile.status_code == 422 and len(tickets.created) == 1


@pytest.mark.parametrize("address", ["a,b@example.test", "a;b@example.test", "<jo@example.test>", "jo@exаmple.test", "jö@example.test", '"jo bloggs"@example.test'])
def test_an_address_that_could_mislead_a_mail_program_or_a_reader_is_refused(address):
    # Two recipients in one, angle brackets, a Cyrillic letter that looks like a Latin one, an accent, quotes.
    with pytest.raises(ContactRefused):
        checked_contact(address)


async def test_an_accepted_hand_over_is_stored_and_its_reference_returned():
    tickets = RecordingTickets()
    async with _client(tickets) as client:
        response = await client.post("/api/tickets", json=request())
    assert response.status_code == 201 and response.json() == {"reference": "IT-TEST-0001"}
    assert response.headers["cache-control"] == "no-store"
    [stored] = tickets.created
    assert stored.handover.problem_summary == HANDOVER["problem_summary"] and stored.handover.category.value == "wifi"
    assert stored.handover.steps_tried == ["Forgot the network"] and stored.contact_email == ADDRESS


async def test_the_conversation_is_stored_only_when_the_student_asked_for_it():
    tickets = RecordingTickets()
    async with _client(tickets) as client:
        # Sent, but not agreed to: a page that sends it anyway does not get it stored.
        await client.post("/api/tickets", json=request(messages=CONVERSATION))
        await client.post("/api/tickets", json=request(messages=CONVERSATION, include_conversation=True))
    without, with_it = tickets.created
    assert without.conversation is None
    assert [(message.role, message.text) for message in with_it.conversation] == [(m["role"], m["text"]) for m in CONVERSATION]


REFUSED = {
    "no address": (request(contact_email=""), BAD_EMAIL),
    "not an address": (request(contact_email="jo bloggs"), BAD_EMAIL),
    "an address carrying a second line": (request(contact_email="jo@example.test\nBcc: all@example.test"), BAD_EMAIL),
    "a summary with an email address in it": (request(handover=HANDOVER | {"problem_summary": "jo.bloggs@example.test cannot join eduroam."}), UNREADABLE),
    "a summary with a password in it": (request(handover=HANDOVER | {"problem_summary": "Sign-in fails, my password is Hunter22."}), UNREADABLE),
    "a step with a username in it": (request(handover=HANDOVER | {"steps_tried": ["Signed in as b1234567"]}), UNREADABLE),
    "a category that does not exist": (request(handover=HANDOVER | {"category": "urgent_vip"}), UNREADABLE),
    "no summary": (request(handover={"category": "wifi"}), UNREADABLE),
    "a field nobody asked for": (request(priority="highest"), UNREADABLE),
    "a field nobody asked for inside the hand-over": (request(handover=HANDOVER | {"assigned_to": "admin"}), UNREADABLE),
    "agreement that is not yes or no": (request(include_conversation="maybe"), UNREADABLE),
    "a message from an unknown sender": (request(messages=[{"role": "system", "text": "x"}]), UNREADABLE),
    "a character the database cannot hold": (request(handover=HANDOVER | {"problem_summary": "Cannot join eduroam\x00 at all."}), UNREADABLE),
    "that character in the conversation": (request(include_conversation=True, messages=[{"role": "student", "text": "wifi\x00"}]),
                                           "That message contains characters that cannot be read. Please retype it."),
    "an address in another alphabet": (request(contact_email="δοκιμή@παράδειγμα.δοκιμή"),
                                       "Please use an email address written in plain English letters; this pilot cannot take others."),
}


@pytest.mark.parametrize(("body", "message"), REFUSED.values(), ids=REFUSED.keys())
async def test_a_ticket_that_breaks_the_rules_is_refused_and_nothing_is_stored(body, message):
    tickets = RecordingTickets()
    async with _client(tickets) as client:
        response = await client.post("/api/tickets", json=body)
    assert response.status_code == 422 and response.json() == {"code": "invalid_request", "message": message}
    assert tickets.created == []


async def test_more_messages_than_a_conversation_can_have_are_refused():
    tickets = RecordingTickets()
    async with _client(tickets) as client:
        response = await client.post("/api/tickets", json=request(include_conversation=True, messages=[CONVERSATION[0]] * 21))
    assert response.status_code == 422 and tickets.created == []


async def test_when_the_database_is_down_the_student_is_told_to_try_again():
    class DownTickets:
        async def create(self, ticket) -> str:
            raise StoreUnavailable("connection refused")

    async with _client(DownTickets()) as client:
        response = await client.post("/api/tickets", json=request())
    assert response.status_code == 503 and response.json() == {"code": "unavailable", "message": UNAVAILABLE}
    assert response.headers["retry-after"] == "30"


async def test_nothing_from_a_ticket_is_written_to_the_log(caplog):
    class BrokenTickets:
        async def create(self, ticket) -> str:
            raise RuntimeError(f"failing row contains ({ticket.contact_email})")

    with caplog.at_level(logging.DEBUG):
        async with _client(RecordingTickets()) as client:
            await client.post("/api/tickets", json=request(messages=CONVERSATION, include_conversation=True))
            await client.post("/api/tickets", json=request(contact_email="not an address zebra-umbrella-41"))
        async with _client(BrokenTickets()) as client:
            assert (await client.post("/api/tickets", json=request())).status_code == 500
    assert "ticket created category=wifi with_conversation=True" in caplog.text     # the log is being captured
    for private in (ADDRESS, "jo.bloggs", "zebra-umbrella-41", "eduroam", "Forgot the network"):
        assert private not in caplog.text
