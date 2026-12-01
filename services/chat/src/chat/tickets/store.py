"""Keeps tickets in PostgreSQL."""

from importlib import resources

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from chat.conversation import Message
from chat.database import Database, StoreUnavailable
from chat.tickets.ticket import NewTicket, Ticket, new_reference

_COLUMNS = "reference, created_at, closed_at, category, problem_summary, steps_tried, contact_email, conversation"
# The same, without fetching the conversations: a list of every open ticket should not have to carry them.
_COLUMNS_FOR_A_LIST = "reference, created_at, closed_at, category, problem_summary, steps_tried, contact_email, null"

# Anyone can send a ticket: there is no sign-in. Without a ceiling, a script could fill the disk the
# help pages also live on and take the whole chatbot down. With one, the worst it can do is stop new
# tickets being taken until staff close some; answers from the help pages carry on.
MAX_OPEN_TICKETS = 2_000

# No ticket is kept longer than this, open or closed. Closing already deletes the address and the
# conversation; this removes what is left, which was checked for personal details but cannot be
# guaranteed free of them. Run by `python -m chat.tickets purge`.
KEEP_DAYS = 90


class PostgresTickets:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def create_table(self) -> None:
        schema = resources.files("chat.tickets").joinpath("schema.sql").read_text(encoding="utf-8")
        async with self._database.connection() as connection:
            await connection.execute(schema)

    async def create(self, ticket: NewTicket) -> str:
        return await self._database.in_time(self._create(ticket))

    async def _create(self, ticket: NewTicket) -> str:
        conversation = None if ticket.conversation is None else Jsonb([{"role": m.role, "text": m.text} for m in ticket.conversation])
        # A reference is eight random characters, so two the same is about as likely as never. If it
        # does happen the database refuses the second, and a fresh one is tried.
        for _ in range(3):
            reference = new_reference()
            try:
                async with self._database.connection() as connection:
                    stored = await connection.execute(
                        "insert into tickets (reference, category, problem_summary, steps_tried, contact_email, conversation) "
                        "select %s, %s, %s, %s, %s, %s "
                        "where (select count(*) from tickets where closed_at is null) < %s",
                        (reference, ticket.handover.category.value, ticket.handover.problem_summary,
                         Jsonb(ticket.handover.steps_tried), ticket.contact_email, conversation, MAX_OPEN_TICKETS),
                    )
                if stored.rowcount == 0:
                    raise StoreUnavailable(f"There are already {MAX_OPEN_TICKETS} open tickets; no more are taken until some are closed.")
                return reference
            except StoreUnavailable as problem:
                cause = problem.__cause__
                if isinstance(cause, UniqueViolation):
                    continue
                if cause is None:
                    raise       # one of our own messages, with nothing of the ticket in it
                # Raised again without the database's own message: when PostgreSQL refuses a row it
                # can quote the row, and this one holds an email address and perhaps a conversation.
                # The error ends up in the service's log, which must hold neither.
                raise StoreUnavailable(f"The ticket could not be stored ({type(cause).__name__}).") from None
        raise StoreUnavailable("Could not find an unused ticket reference.")

    async def open_tickets(self) -> list[Ticket]:
        """Open tickets, oldest first, without their conversations."""
        async with self._database.connection() as connection:
            rows = await (await connection.execute(
                f"select {_COLUMNS_FOR_A_LIST} from tickets where closed_at is null order by created_at, id")).fetchall()
        return [_ticket(row) for row in rows]

    async def purge(self) -> int:
        """Delete every ticket older than KEEP_DAYS, open or closed. Returns how many went."""
        async with self._database.connection() as connection:
            deleted = await connection.execute("delete from tickets where created_at < now() - make_interval(days => %s)", (KEEP_DAYS,))
        return deleted.rowcount

    async def find(self, reference: str) -> Ticket | None:
        async with self._database.connection() as connection:
            row = await (await connection.execute(f"select {_COLUMNS} from tickets where reference = %s", (reference,))).fetchone()
        return _ticket(row) if row else None

    async def close(self, reference: str) -> bool:
        """Close an open ticket and delete its contact address and conversation. False if there was none to close."""
        async with self._database.connection() as connection:
            closed = await connection.execute(
                "update tickets set closed_at = now(), contact_email = null, conversation = null "
                "where reference = %s and closed_at is null",
                (reference,),
            )
        return closed.rowcount == 1


def _ticket(row: tuple) -> Ticket:
    conversation = None if row[7] is None else [Message(message["role"], message["text"]) for message in row[7]]
    return Ticket(reference=row[0], created_at=row[1], closed_at=row[2], category=row[3], problem_summary=row[4],
                  steps_tried=list(row[5]), contact_email=row[6], conversation=conversation)
