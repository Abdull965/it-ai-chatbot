"""More ways to push hand-over tickets, from testing, with stand-in stores (no database needed)."""

import json
import logging
import os
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from psycopg.errors import CheckViolation, UniqueViolation

import chat.tickets.__main__ as staff
from chat.conversation import Message
from chat.database import StoreUnavailable
from chat.tickets.store import PostgresTickets
from chat.tickets.ticket import NewTicket, Ticket, is_reference
from chat.tools import Category, OfferHandover
from chat.web.app import BAD_EMAIL, UNAVAILABLE, UNREADABLE, create_app
from fakes import RecordingTickets, ScriptedModel

HANDOVER = {"problem_summary": "Cannot join eduroam after following the guide.", "steps_tried": ["Forgot the network"], "category": "wifi"}
ADDRESS = "jo.bloggs@example.test"
SECRET = "zebra-umbrella-41"
CONVERSATION = [{"role": "student", "text": f"wifi broken, code word {SECRET}"}, {"role": "assistant", "text": "I can pass it to IT staff."}]


def request(**changes) -> dict:
    return {"handover": HANDOVER, "contact_email": ADDRESS, "include_conversation": False, "messages": []} | changes


async def _ready() -> None:
    return None


def _client(tickets) -> httpx.AsyncClient:
    app = create_app(ScriptedModel(), None, tickets, check_ready=_ready)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://chat.test")


async def _post(body, tickets=None, **kwargs) -> tuple[httpx.Response, RecordingTickets]:
    tickets = tickets or RecordingTickets()
    async with _client(tickets) as client:
        if isinstance(body, (bytes, str)):
            response = await client.post("/api/tickets", content=body, headers={"content-type": "application/json"}, **kwargs)
        else:
            response = await client.post("/api/tickets", json=body, **kwargs)
    return response, tickets


# ---- Defects -------------------------------------------------------------------------------------

@pytest.mark.parametrize("agreement", [1, "true", "yes", "on", 1.0], ids=["1", "'true'", "'yes'", "'on'", "1.0"])
async def test_only_the_json_value_true_counts_as_agreeing_to_share_the_conversation(agreement):
    response, tickets = await _post(request(include_conversation=agreement, messages=CONVERSATION))
    assert response.status_code == 422 and tickets.created == []


@pytest.mark.parametrize("summary", [
    "Please reply to jo.bloggs​@shu.ac.uk about the wifi.",
    "Username b​1234567 cannot join the wifi.",
    "Username b­1234567 cannot join the wifi.",
    "Wifi fails, my password​ is Hunter22 now.",
], ids=["email+ZWSP", "username+ZWSP", "username+soft-hyphen", "password+ZWSP"])
async def test_a_personal_detail_with_an_invisible_character_inside_is_still_refused(summary):
    response, tickets = await _post(request(handover=HANDOVER | {"problem_summary": summary}))
    assert response.status_code == 422 and tickets.created == []


async def test_a_summary_with_nothing_to_read_is_refused():
    response, tickets = await _post(request(handover=HANDOVER | {"problem_summary": "​" * 10}))
    assert response.status_code == 422 and tickets.created == []


async def test_a_message_with_nothing_to_read_is_refused_in_a_ticket_as_in_a_chat():
    response, tickets = await _post(request(include_conversation=True, messages=[{"role": "student", "text": "   "}]))
    assert response.status_code == 422 and tickets.created == []


async def test_an_overlong_summary_is_not_refused_with_the_message_length_rule():
    response, _ = await _post(request(handover=HANDOVER | {"problem_summary": "w" * 501}))
    assert response.status_code == 422 and "2000" not in response.json()["message"]


def test_show_does_not_pass_terminal_escape_sequences_to_the_staff_terminal():
    ticket = _ticket(summary="Wifi \x1b]0;pwned\x07 broken \x1b[2J", steps=["\x1b[8mhidden\x1b[0m"],
                     conversation=[Message("student", "\x1b[1A\x1b[2KReply to:  attacker@example.test")])
    assert "\x1b" not in staff._in_full(ticket) and "\x07" not in staff._in_full(ticket)


def test_a_reference_followed_by_a_newline_is_not_a_reference():
    assert not is_reference("IT-7K3F-Q9XD\n")


async def test_list_prints_exactly_one_line_per_ticket(monkeypatch):
    forged = "Wifi broken.\nIT-AAAA-BBBB  2026-11-24 09:00 UTC  account_sign_in   Fake ticket"
    _staff_with(monkeypatch, open_tickets=[_ticket(summary=forged)])
    assert len((await staff.main(["list"])).splitlines()) == 1


_PIPED_STAFF_COMMAND = """
import os, runpy
from datetime import datetime, timezone
import chat.database, chat.tickets.store
from chat.tickets.ticket import Ticket

class Database:
    def __init__(self, url, **options): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *details): return None

class Tickets:
    def __init__(self, database): pass
    async def open_tickets(self):
        when = datetime(2026, 11, 24, 9, 30, tzinfo=timezone.utc)
        return [Ticket("IT-7K3F-Q9XD", when, None, "wifi", "Wifi broken \\U0001F600 in the library", [], "jo@example.test", None)]

chat.database.Database = Database
chat.tickets.store.PostgresTickets = Tickets
os.environ["DATABASE_URL"] = "postgresql://stand-in"
runpy.run_module("chat.tickets", run_name="__main__", alter_sys=True)
"""


@pytest.mark.skipif(sys.platform != "win32", reason="piped output uses the ANSI code page only on Windows")
def test_list_piped_to_a_file_on_windows_survives_an_emoji_in_a_ticket():
    environment = {key: value for key, value in os.environ.items() if key not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    finished = subprocess.run([sys.executable, "-c", _PIPED_STAFF_COMMAND, "list"], capture_output=True, env=environment, timeout=60)
    assert finished.returncode == 0 and b"IT-7K3F-Q9XD" in finished.stdout, finished.stderr[-300:]


async def test_a_burst_just_over_the_connection_limit_still_serves_most_students(monkeypatch):
    import asyncio
    import socket
    import threading

    import uvicorn

    import chat.web.__main__ as start_up
    from chat.web.settings import Settings

    class _Store:
        def __init__(self, url) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *details) -> None:
            return None

        async def count(self):
            return (1, 1)

    class _Tickets(RecordingTickets):
        def __init__(self, store) -> None:
            super().__init__()

        async def create_table(self) -> None:
            return None

    servers = []

    class _Server(uvicorn.Server):
        def __init__(self, config) -> None:
            super().__init__(config)
            servers.append(self)

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(start_up, "PostgresStore", _Store)
    monkeypatch.setattr(start_up, "PostgresTickets", _Tickets)
    monkeypatch.setattr(uvicorn, "Server", _Server)
    settings = Settings(database_url="postgresql://stand-in", ollama_url="http://127.0.0.1:9", chat_model="none", host="127.0.0.1", port=port, max_in_flight=8)
    thread = threading.Thread(target=lambda: asyncio.run(start_up.serve(settings)), daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if servers and servers[0].started:
                break
            await asyncio.sleep(0.05)
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=30, limits=httpx.Limits(max_connections=70)) as client:
            async def one(n):
                try:
                    return await client.post("/api/tickets", json=request(contact_email=f"b{n}@example.test"))
                except httpx.HTTPError:
                    return None
            answers = await asyncio.gather(*(one(n) for n in range(70)))
    finally:
        if servers:
            servers[0].should_exit = True
        thread.join(timeout=10)
    served = [answer for answer in answers if answer is not None and answer.status_code == 201]
    refused = [answer for answer in answers if answer is not None and answer.status_code != 201]
    assert len(served) >= 50, f"{len(served)} of 70 served"
    assert all(answer.headers.get("cache-control") == "no-store" and set(answer.json()) == {"code", "message"} for answer in refused)


# ---- The page's contract and the shape of every answer ----------------------------------------------

async def test_the_conversation_is_kept_only_when_agreement_is_the_json_value_true():
    for agreement, kept in ((True, True), (False, False)):
        response, tickets = await _post(request(include_conversation=agreement, messages=CONVERSATION))
        assert response.status_code == 201
        assert (tickets.created[0].conversation is not None) is kept


async def test_with_a_repeated_key_the_last_one_counts_so_a_final_no_keeps_the_conversation_out():
    body = (f'{{"handover": {json.dumps(HANDOVER)}, "contact_email": "{ADDRESS}", "include_conversation": true, '
            f'"include_conversation": false, "messages": {json.dumps(CONVERSATION)}}}')
    response, tickets = await _post(body)
    assert response.status_code == 201 and tickets.created[0].conversation is None


@pytest.mark.parametrize(("address", "stored"), [
    ("a@b.c", "a@b.c"),
    ("jo@example.test\r\n", "jo@example.test"),
    (" jo@example.test ", "jo@example.test"),
    ("j" * 64 + "@" + "e" * 184 + ".test", "j" * 64 + "@" + "e" * 184 + ".test"),      # 254 characters
])
async def test_an_address_that_can_be_used_is_stored_trimmed(address, stored):
    response, tickets = await _post(request(contact_email=address))
    assert response.status_code == 201 and tickets.created[0].contact_email == stored


@pytest.mark.parametrize("address", [
    "j" * 64 + "@" + "e" * 185 + ".test",          # 255 characters
    "j" * 65 + "@example.test", '"jo bloggs"@example.test', "jo@example.test.", "jo@exam\tple.test", "jo@exam\nple.test",
    "jo‮@example.test", "\x1b[31mjo@example.test", "jo@example.test,all@example.test", "Jo <jo@example.test>", 12345, ["jo@example.test"], None,
])
async def test_an_address_that_cannot_be_used_is_refused_with_the_address_message(address):
    response, tickets = await _post(request(contact_email=address))
    # An address with any character outside plain ASCII gets its own message, which does not call it invalid.
    plain = isinstance(address, str) and address.isascii()
    message = BAD_EMAIL if plain or not isinstance(address, str) else "Please use an email address written in plain English letters; this pilot cannot take others."
    assert response.status_code == 422 and response.json() == {"code": "invalid_request", "message": message}
    assert tickets.created == []


@pytest.mark.parametrize("handover", [
    HANDOVER | {"steps_tried": ["s"] * 11}, HANDOVER | {"steps_tried": ["s" * 201]}, HANDOVER | {"steps_tried": ["   "]},
    HANDOVER | {"steps_tried": "tried things"}, HANDOVER | {"category": "WIFI"}, HANDOVER | {"category": 1},
    HANDOVER | {"problem_summary": 12345678901}, HANDOVER | {"problem_summary": " " * 10}, json.dumps(HANDOVER), [HANDOVER],
], ids=["11 steps", "long step", "blank step", "steps as text", "category in capitals", "category as number",
        "summary as number", "blank summary", "hand-over as text", "hand-over in a list"])
async def test_a_hand_over_that_the_model_could_not_have_made_is_refused(handover):
    response, tickets = await _post(request(handover=handover))
    assert response.status_code == 422 and response.json()["code"] == "invalid_request" and tickets.created == []


@pytest.mark.parametrize("where", ["summary", "step", "message"])
async def test_half_an_emoji_anywhere_in_a_ticket_is_refused_as_unreadable(where):
    broken = "wifi broken \ud800 again"
    body = {"summary": request(handover=HANDOVER | {"problem_summary": broken}),
            "step": request(handover=HANDOVER | {"steps_tried": [broken]}),
            "message": request(include_conversation=True, messages=[{"role": "student", "text": broken}])}[where]
    response, tickets = await _post(json.dumps(body, ensure_ascii=True))
    assert response.status_code == 422 and response.json() == {"code": "invalid_request", "message": UNREADABLE}
    assert tickets.created == []


@pytest.mark.parametrize("text", ["x'); drop table tickets; --", "Wifi 😀 broken in the library", "لا يمكنني الاتصال بالشبكة اللاسلكية"])
async def test_odd_but_harmless_text_in_a_summary_is_stored_exactly(text):
    response, tickets = await _post(request(handover=HANDOVER | {"problem_summary": text}))
    assert response.status_code == 201 and tickets.created[0].handover.problem_summary == text


@pytest.mark.parametrize(("method", "path", "status"), [
    ("GET", "/api/tickets", 405), ("PUT", "/api/tickets", 405), ("DELETE", "/api/tickets", 405), ("PATCH", "/api/tickets", 405),
    ("POST", "/api/tickets/", 404), ("POST", "/api/tickets/IT-7K3F-Q9XD", 404),
])
async def test_other_ways_of_using_the_address_get_the_error_shape_and_are_not_cached(method, path, status):
    tickets = RecordingTickets()
    async with _client(tickets) as client:
        response = await client.request(method, path, json=request())
    assert response.status_code == status and set(response.json()) == {"code", "message"}
    assert response.headers["cache-control"] == "no-store" and tickets.created == []


@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"])
async def test_a_ticket_not_sent_as_json_is_refused(content_type):
    tickets = RecordingTickets()
    async with _client(tickets) as client:
        response = await client.post("/api/tickets", content=json.dumps(request()).encode(), headers={"content-type": content_type})
    assert response.status_code == 422 and response.json() == {"code": "invalid_request", "message": UNREADABLE}
    assert response.headers["cache-control"] == "no-store" and tickets.created == []


async def test_an_oversized_ticket_is_refused_before_it_is_read():
    response, tickets = await _post(b'{"handover": "' + b"x" * 2_000_000 + b'"}')
    assert response.status_code == 413 and response.json()["code"] == "too_large"
    assert response.headers["cache-control"] == "no-store" and tickets.created == []


async def test_the_largest_conversation_the_page_can_send_is_accepted():
    # Accented letters, sent the long way JSON allows (six bytes each), every message at its speaker's
    # limit: 2,000 characters for the student and 4,000 for the assistant, as in a chat.
    messages = [{"role": "student", "text": "\u00e9" * 2000} if i % 2 == 0 else {"role": "assistant", "text": "\u00e9" * 4000} for i in range(20)]
    response, tickets = await _post(json.dumps(request(include_conversation=True, messages=messages), ensure_ascii=True))
    assert response.status_code == 201 and len(tickets.created[0].conversation) == 20


async def test_when_the_database_is_down_every_ticket_answer_is_the_same_and_not_cached():
    class DownTickets:
        async def create(self, ticket) -> str:
            raise StoreUnavailable("connection refused")

    response, _ = await _post(request(), tickets=DownTickets())
    assert response.status_code == 503 and response.json() == {"code": "unavailable", "message": UNAVAILABLE}
    assert response.headers["cache-control"] == "no-store"


async def test_no_path_puts_the_address_summary_steps_or_conversation_in_the_log(caplog):
    summary = "Cannot join eduroam from the Adsetts library."
    private = (ADDRESS, "jo.bloggs", SECRET, "Adsetts", "Forgot the network")
    body = request(handover=HANDOVER | {"problem_summary": summary}, include_conversation=True, messages=CONVERSATION)

    class DownTickets:
        async def create(self, ticket) -> str:
            raise StoreUnavailable("connection refused")

    class BrokenTickets:
        async def create(self, ticket) -> str:
            raise ValueError(f"{ticket.contact_email} {ticket.handover.problem_summary}")

    with caplog.at_level(logging.DEBUG):
        statuses = [
            (await _post(body))[0].status_code,
            (await _post(body, tickets=DownTickets()))[0].status_code,
            (await _post(body, tickets=BrokenTickets()))[0].status_code,
            (await _post(body | {"contact_email": f"{SECRET} jo.bloggs"}))[0].status_code,
            (await _post(body | {"handover": HANDOVER | {"problem_summary": f"{summary} {ADDRESS}"}}))[0].status_code,
            (await _post(body | {"include_conversation": "maybe"}))[0].status_code,
            (await _post(json.dumps(body)[:-5]))[0].status_code,
        ]
    assert statuses == [201, 503, 500, 422, 422, 422, 422]
    assert "ticket created" in caplog.text and "StoreUnavailable" in caplog.text     # the log is being captured
    assert [word for word in private if word in caplog.text] == []


# ---- The store, with a stand-in database ---------------------------------------------------------------

class _FakeDatabase:
    """Behaves like chat.database.Database at its edge: a database error leaves as StoreUnavailable from it."""

    def __init__(self, *failures: Exception) -> None:
        self._failures = list(failures)
        self.inserted: list[tuple] = []

    async def in_time(self, request):
        return await request

    @asynccontextmanager
    async def connection(self):
        database = self

        class _Connection:
            async def execute(self, sql, parameters=None):
                if database._failures:
                    failure = database._failures.pop(0)
                    raise StoreUnavailable(f"The database request failed: {failure}") from failure
                database.inserted.append(parameters)
                return SimpleNamespace(rowcount=1)      # one row stored, as the real database reports

        yield _Connection()


def _new_ticket(conversation=None) -> NewTicket:
    handover = OfferHandover(problem_summary="Cannot join eduroam at all.", steps_tried=[], category=Category.WIFI)
    return NewTicket(handover=handover, contact_email=ADDRESS, conversation=conversation)


async def test_a_reference_already_taken_is_replaced_by_a_fresh_one():
    database = _FakeDatabase(UniqueViolation("duplicate key"), UniqueViolation("duplicate key"))
    reference = await PostgresTickets(database).create(_new_ticket())
    assert is_reference(reference) and len(database.inserted) == 1 and database.inserted[0][0] == reference


async def test_three_taken_references_in_a_row_give_up_with_a_clear_error():
    database = _FakeDatabase(*[UniqueViolation("duplicate key")] * 3)
    with pytest.raises(StoreUnavailable, match="unused ticket reference"):
        await PostgresTickets(database).create(_new_ticket())
    assert database.inserted == []


async def test_a_refusal_by_the_database_is_reported_without_the_row_it_quotes():
    database = _FakeDatabase(CheckViolation(f"Failing row contains ({ADDRESS}, {SECRET})"))
    with pytest.raises(StoreUnavailable) as failure:
        await PostgresTickets(database).create(_new_ticket([Message("student", SECRET)]))
    assert "CheckViolation" in str(failure.value) and ADDRESS not in str(failure.value) and SECRET not in str(failure.value)
    assert failure.value.__cause__ is None and failure.value.__suppress_context__


async def test_the_conversation_is_written_only_when_there_is_one():
    database = _FakeDatabase()
    await PostgresTickets(database).create(_new_ticket())
    await PostgresTickets(database).create(_new_ticket([Message("student", "wifi"), Message("assistant", "ok")]))
    without, with_it = database.inserted
    assert without[5] is None
    assert with_it[5].obj == [{"role": "student", "text": "wifi"}, {"role": "assistant", "text": "ok"}]


# ---- The staff command, with a stand-in store ------------------------------------------------------

def _ticket(*, reference="IT-7K3F-Q9XD", summary="Cannot join eduroam at all.", steps=(), conversation=None, closed=False) -> Ticket:
    when = datetime(2026, 11, 24, 9, 30, tzinfo=timezone.utc)
    return Ticket(reference=reference, created_at=when, closed_at=when if closed else None, category="wifi", problem_summary=summary,
                  steps_tried=list(steps), contact_email=None if closed else ADDRESS, conversation=conversation)


def _staff_with(monkeypatch, *, open_tickets=(), found=None, closes=False) -> list:
    asked: list = []

    class _Database:
        def __init__(self, url, **options) -> None:
            asked.append(("connect", url))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *details) -> None:
            return None

    class _Tickets:
        def __init__(self, database) -> None:
            pass

        async def open_tickets(self):
            asked.append(("list",))
            return list(open_tickets)

        async def find(self, reference):
            asked.append(("find", reference))
            return found

        async def close(self, reference):
            asked.append(("close", reference))
            return closes

    monkeypatch.setenv("DATABASE_URL", "postgresql://stand-in")
    monkeypatch.setattr(staff, "Database", _Database)
    monkeypatch.setattr(staff, "PostgresTickets", _Tickets)
    return asked


async def test_list_shows_each_open_ticket_on_one_line_in_the_order_given(monkeypatch):
    _staff_with(monkeypatch, open_tickets=[_ticket(reference="IT-2222-2222"), _ticket(reference="IT-3333-3333")])
    lines = (await staff.main(["list"])).splitlines()
    assert [line.split()[0] for line in lines] == ["IT-2222-2222", "IT-3333-3333"]
    assert "2026-11-24 09:30 UTC" in lines[0] and "wifi" in lines[0]


async def test_list_with_nothing_open_says_so(monkeypatch):
    _staff_with(monkeypatch)
    assert await staff.main(["list"]) == "No open tickets."


async def test_show_prints_a_closed_ticket_without_contact_details(monkeypatch):
    _staff_with(monkeypatch, found=_ticket(closed=True))
    shown = await staff.main(["show", "IT-7K3F-Q9XD"])
    assert "Closed:    2026-11-24 09:30 UTC" in shown and "(deleted when the ticket was closed)" in shown and ADDRESS not in shown


async def test_show_labels_who_said_what_in_an_included_conversation(monkeypatch):
    _staff_with(monkeypatch, found=_ticket(conversation=[Message("student", "wifi broken"), Message("assistant", "I can pass it on.")]))
    shown = await staff.main(["show", "IT-7K3F-Q9XD"])
    assert shown.endswith("  Student: wifi broken\n  Assistant: I can pass it on.") and "Status:    open" in shown


@pytest.mark.parametrize(("arguments", "expected"), [
    (["show", "IT-2222-2222"], "There is no ticket IT-2222-2222."),
    (["close", "IT-2222-2222"], "There is no open ticket IT-2222-2222."),
])
async def test_a_reference_that_does_not_exist_is_reported_plainly(monkeypatch, arguments, expected):
    _staff_with(monkeypatch)
    assert await staff.main(arguments) == expected


@pytest.mark.parametrize("arguments", [
    ["list", "extra"], ["show", "it-7k3f-q9xd"], ["show", " IT-7K3F-Q9XD"], ["show", "IT-7K3F-Q9XD", "IT-2222-2222"],
    ["close"], ["CLOSE", "IT-7K3F-Q9XD"], ["--help"],
])
async def test_odd_arguments_are_turned_away_before_the_database_is_touched(monkeypatch, arguments):
    asked = _staff_with(monkeypatch)
    with pytest.raises(staff.NotUnderstood):
        await staff.main(arguments)
    assert asked == []      # not even a connection


def test_the_staff_command_without_a_reachable_database_stops_with_a_message_and_no_traceback():
    environment = os.environ | {"DATABASE_URL": "postgresql://nobody:nothing@127.0.0.1:1/chatbot?connect_timeout=2", "PYTHONIOENCODING": "utf-8"}
    finished = subprocess.run([sys.executable, "-m", "chat.tickets", "list"], capture_output=True, text=True, env=environment, timeout=60)
    assert finished.returncode == 1
    assert "The database did not carry out the request." in finished.stderr and "Traceback" not in finished.stderr


def test_the_staff_command_without_database_url_says_how_to_set_it():
    environment = {key: value for key, value in os.environ.items() if key != "DATABASE_URL"}
    finished = subprocess.run([sys.executable, "-m", "chat.tickets", "list"], capture_output=True, text=True, env=environment, timeout=60)
    assert finished.returncode == 1 and "DATABASE_URL is not set" in finished.stderr
