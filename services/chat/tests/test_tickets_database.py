"""Tickets in the real database: stored, read, closed, and what closing deletes.

Needs DATABASE_URL (scripts/Connect-DevDatabase.ps1). Every ticket made here is deleted afterwards,
whether the test passed or not; the help pages are not touched.
"""

import psycopg
import pytest

from chat.conversation import Message
from chat.database import Database, StoreUnavailable
from chat.runtime import run
from chat.tickets.__main__ import main as staff_command
from chat.tickets.store import KEEP_DAYS, PostgresTickets
from chat.tickets.ticket import NewTicket, is_reference
from chat.tools import Category, OfferHandover
from dev_database import DATABASE_URL, connect

pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="needs DATABASE_URL (a tunnel to the real database)")

SUMMARY = "TEST TICKET written by test_tickets_database.py. Cannot join eduroam."
ADDRESS = "jo.bloggs@example.test"
CONVERSATION = [Message("student", "wifi broken"), Message("assistant", "I can pass it to IT staff for you.")]


def _new(*, conversation=None, address=ADDRESS) -> NewTicket:
    handover = OfferHandover(problem_summary=SUMMARY, steps_tried=["Forgot the network"], category=Category.WIFI)
    return NewTicket(handover=handover, contact_email=address, conversation=conversation)


@pytest.fixture
def made():
    """Collects the references of tickets a test makes, and deletes those tickets afterwards."""
    references: list[str] = []
    yield references
    with connect() as connection:
        connection.execute("delete from tickets where reference = any(%s) or problem_summary = %s", (references, SUMMARY))


def _with_tickets(action):
    async def go():
        async with Database(DATABASE_URL, timeout_seconds=15, max_connections=1) as database:
            tickets = PostgresTickets(database)
            await tickets.create_table()
            return await action(tickets)
    return run(go())


def test_a_stored_ticket_can_be_read_back_as_it_was_sent(made):
    async def store_and_read(tickets):
        reference = await tickets.create(_new(conversation=CONVERSATION))
        made.append(reference)
        return reference, await tickets.find(reference)

    reference, ticket = _with_tickets(store_and_read)
    assert is_reference(reference) and ticket.reference == reference
    assert (ticket.category, ticket.problem_summary, ticket.steps_tried) == ("wifi", SUMMARY, ["Forgot the network"])
    assert ticket.contact_email == ADDRESS and ticket.conversation == CONVERSATION
    assert ticket.closed_at is None and ticket.created_at is not None


def test_a_ticket_without_the_conversation_stores_none(made):
    async def store_and_read(tickets):
        made.append(await tickets.create(_new()))
        return await tickets.find(made[0])

    assert _with_tickets(store_and_read).conversation is None


def test_closing_deletes_the_address_and_the_conversation_and_keeps_the_rest(made):
    async def store_close_read(tickets):
        made.append(await tickets.create(_new(conversation=CONVERSATION)))
        first = await tickets.close(made[0])
        second = await tickets.close(made[0])
        return first, second, await tickets.find(made[0]), [t.reference for t in await tickets.open_tickets()]

    first, second, ticket, still_open = _with_tickets(store_close_read)
    assert first is True and second is False      # there is nothing left to close the second time
    assert ticket.contact_email is None and ticket.conversation is None and ticket.closed_at is not None
    assert (ticket.category, ticket.problem_summary) == ("wifi", SUMMARY)
    assert made[0] not in still_open
    # Looked at directly, not through our own code: the columns really are empty.
    with connect() as connection:
        assert connection.execute("select contact_email, conversation from tickets where reference = %s", (made[0],)).fetchone() == (None, None)


def test_the_database_itself_refuses_a_closed_ticket_that_keeps_personal_details(made):
    _with_tickets(lambda tickets: _store(tickets, made))
    with connect() as connection:
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute("update tickets set closed_at = now() where reference = %s", (made[0],))
    with connect() as connection:
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute("update tickets set contact_email = null where reference = %s", (made[0],))


async def _store(tickets, made):
    made.append(await tickets.create(_new()))


def test_open_tickets_are_listed_oldest_first(made):
    async def store_three(tickets):
        for _ in range(3):
            made.append(await tickets.create(_new()))
        return [t.reference for t in await tickets.open_tickets() if t.reference in made]

    assert _with_tickets(store_three) == made


def test_a_ticket_the_database_refuses_is_reported_without_quoting_it(made):
    # The "null" character cannot be stored in a conversation. The web layer refuses it first; this
    # goes round that to make the database itself object, which it does by quoting what it was sent.
    # (Found in review, 2026-11-24: an earlier version of this test put the character in the
    # address, which the driver refuses on this side without quoting anything, so it proved nothing.)
    async def store_bad(tickets):
        with pytest.raises(StoreUnavailable) as failure:
            await tickets.create(_new(conversation=[Message("student", "zebra-umbrella-41 \x00 wifi broken")]))
        return str(failure.value)

    message = _with_tickets(store_bad)
    assert "could not be stored" in message and "zebra-umbrella-41" not in message and "wifi" not in message


def test_the_database_really_does_quote_a_refused_conversation():
    # Guards the test above: if the database stopped quoting, that test would pass for the wrong reason.
    with connect() as connection:
        with pytest.raises(psycopg.Error) as failure:
            connection.execute("select %s::jsonb", ('[{"text": "zebra-umbrella-41 \\u0000"}]',))
    assert "zebra-umbrella-41" in str(failure.value) or "zebra-umbrella-41" in (failure.value.diag.context or "")


def test_a_list_of_open_tickets_does_not_carry_their_conversations(made):
    async def store_and_list(tickets):
        made.append(await tickets.create(_new(conversation=CONVERSATION)))
        return [t for t in await tickets.open_tickets() if t.reference == made[0]]

    [listed] = _with_tickets(store_and_list)
    assert listed.conversation is None and listed.problem_summary == SUMMARY


def test_no_more_tickets_are_taken_once_the_limit_of_open_ones_is_reached(made, monkeypatch):
    async def fill_then_one_more(tickets):
        made.append(await tickets.create(_new()))
        open_now = len(await tickets.open_tickets())
        monkeypatch.setattr("chat.tickets.store.MAX_OPEN_TICKETS", open_now)
        with pytest.raises(StoreUnavailable, match="open tickets"):
            await tickets.create(_new())
        # Closing one makes room again.
        await tickets.close(made[0])
        made.append(await tickets.create(_new()))
        return len(await tickets.open_tickets())

    assert _with_tickets(fill_then_one_more) >= 1


def test_purging_deletes_tickets_past_the_keeping_time_whether_open_or_closed(made):
    async def store_age_purge(tickets):
        for _ in range(3):
            made.append(await tickets.create(_new()))
        await tickets.close(made[1])
        # Make the first two look older than the keeping time; the third stays new. Done on the store's
        # own connection: opening and closing another one here makes the development tunnel restart.
        async with tickets._database.connection() as connection:
            await connection.execute("update tickets set created_at = now() - make_interval(days => %s) where reference = any(%s)", (KEEP_DAYS + 1, made[:2]))
        deleted = await tickets.purge()
        return deleted, [await tickets.find(reference) for reference in made]

    deleted, (old_open, old_closed, recent) = _with_tickets(store_age_purge)
    assert deleted >= 2 and old_open is None and old_closed is None and recent is not None


def test_looking_for_a_ticket_that_does_not_exist_finds_nothing():
    assert _with_tickets(lambda tickets: tickets.find("IT-2222-2222")) is None


def _staff(*arguments: str) -> str:
    # Each staff command opens and closes its own connection, and every close makes the development
    # tunnel restart, so the next command can find nothing listening for a few seconds. One more try
    # covers that. It is the tunnel being slow, not the command: a real failure fails twice.
    try:
        return run(staff_command(list(arguments)))
    except StoreUnavailable:
        connect().close()
        return run(staff_command(list(arguments)))


def test_staff_can_list_show_and_close_from_the_command_line(made):
    _with_tickets(lambda tickets: _store_with_conversation(tickets, made))
    reference = made[0]
    assert reference in _staff("list")
    shown = _staff("show", reference)
    assert SUMMARY in shown and ADDRESS in shown and "Student: wifi broken" in shown and "Status:    open" in shown
    assert "not verified" in shown      # staff are told the conversation is the browser's account of it
    assert "deleted" in _staff("close", reference)
    closed = _staff("show", reference)
    assert ADDRESS not in closed and "wifi broken" not in closed and "Closed:" in closed
    assert _staff("close", reference) == f"There is no open ticket {reference}."
    assert reference not in _staff("list")


async def _store_with_conversation(tickets, made):
    made.append(await tickets.create(_new(conversation=CONVERSATION)))
