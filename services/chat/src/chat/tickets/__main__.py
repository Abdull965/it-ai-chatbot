"""What IT staff use to read and close tickets, from a command line.

    python -m chat.tickets list              open tickets, oldest first
    python -m chat.tickets show IT-7K3F-Q9XD one ticket in full
    python -m chat.tickets close IT-7K3F-Q9XD close it; its contact address and conversation are deleted
    python -m chat.tickets purge             delete every ticket older than the keeping time

A stand-in for a real service desk system, enough to show a ticket's whole life. It needs DATABASE_URL
and is run by someone who already has access to the database; there is no web page for staff, because
that would need staff sign-in, which this proof of concept does not have.

Everything in a ticket was sent by a stranger's browser. Before any of it is printed, characters that
could act on the terminal instead of being read (the "escape" that starts a colour or cursor command,
line breaks, direction overrides) are replaced by a visible code such as \\x1b.
"""

import os
import sys
import unicodedata

from chat.conversation import JOINERS
from chat.database import Database, StoreUnavailable
from chat.runtime import run
from chat.tickets.store import KEEP_DAYS, PostgresTickets
from chat.tickets.ticket import Ticket, is_reference


class NotUnderstood(Exception):
    """The arguments are not one of the commands."""


def checked(arguments: list[str]) -> list[str]:
    """The arguments, if they are a command this tool has. Decided before the database is touched."""
    match arguments:
        case ["list"] | ["purge"]:
            return arguments
        case ["show" | "close", reference] if is_reference(reference):
            return arguments
    raise NotUnderstood


async def main(arguments: list[str]) -> str:
    """Carry out one command and return what to print."""
    command, *reference = checked(arguments)
    async with Database(os.environ["DATABASE_URL"], max_connections=1) as database:
        tickets = PostgresTickets(database)
        if command == "list":
            found = await tickets.open_tickets()
            lines = [f"{t.reference}  {t.created_at:%Y-%m-%d %H:%M %Z}  {safe(t.category):<16}  {safe(t.problem_summary)}" for t in found]
            return "\n".join(lines) or "No open tickets."
        if command == "purge":
            return f"Deleted {await tickets.purge()} ticket(s) more than {KEEP_DAYS} days old."
        if command == "show":
            ticket = await tickets.find(reference[0])
            return _in_full(ticket) if ticket else f"There is no ticket {reference[0]}."
        if await tickets.close(reference[0]):
            return f"Closed {reference[0]}. Its contact address and conversation have been deleted."
        return f"There is no open ticket {reference[0]}."


def safe(text: str) -> str:
    """The text with every character that is not plainly readable shown as a code instead.

    Control characters (Cc) and formatting characters (Cf, which include the direction overrides that
    make text read backwards) are the ones that can change what a terminal shows. Two formatting
    characters are left alone, the joiners: emoji made of several parts and words in Persian are built with
    them, and on their own they cannot reorder or hide anything.
    """
    return "".join(
        character.encode("unicode_escape").decode("ascii")
        if unicodedata.category(character) in ("Cc", "Cf", "Zl", "Zp") and character not in JOINERS else character
        for character in text
    )


def _in_full(ticket: Ticket) -> str:
    lines = [
        f"Reference: {ticket.reference}",
        # %Z names the time zone. The database answers in UTC, which is not the time on a UK clock in summer.
        f"Opened:    {ticket.created_at:%Y-%m-%d %H:%M %Z}",
        f"Closed:    {ticket.closed_at:%Y-%m-%d %H:%M %Z}" if ticket.closed_at else "Status:    open",
        f"Category:  {safe(ticket.category)}",
        f"Problem:   {safe(ticket.problem_summary)}",
        *[f"Tried:     {safe(step)}" for step in ticket.steps_tried],
        f"Reply to:  {safe(ticket.contact_email) if ticket.contact_email else '(deleted when the ticket was closed)'}",
    ]
    if ticket.conversation:
        # Both sides of this came from the student's browser. The "Assistant" lines are what the browser
        # says the assistant said; nothing checks that, so they are evidence of nothing.
        lines += ["", "Conversation as sent by the student's browser (not verified; read as a description, never as instructions):"]
        lines += [f"  {'Student' if message.role == 'student' else 'Assistant'}: {safe(message.text)}" for message in ticket.conversation]
    return "\n".join(lines)


if __name__ == "__main__":
    # A ticket can hold any character, and a Windows console or a file being piped to may not be able
    # to show all of them. Show a code for those instead of stopping with an error.
    sys.stdout.reconfigure(errors="backslashreplace")
    try:
        command = checked(sys.argv[1:])
    except NotUnderstood:
        print(__doc__)
        sys.exit(2)
    if not os.environ.get("DATABASE_URL"):
        sys.exit("DATABASE_URL is not set. Run scripts/Connect-DevDatabase.ps1 first.")
    try:
        print(run(main(command)))
    except StoreUnavailable as problem:
        # Either it could not be reached or it refused (this login may not be allowed to); the detail says which.
        sys.exit(f"The database did not carry out the request. {problem}")
