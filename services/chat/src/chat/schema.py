"""Creates the database tables the chatbot needs. Safe to run again: existing tables are left alone.

    python -m chat.schema

Run once when the service is installed or upgraded, with DATABASE_URL set to the login that owns the
database. The running service does not do this itself: its own login may read help pages and add
tickets, and nothing else, so that a fault in a public web service cannot alter or drop a table.
"""

import os
import sys

from chat.database import StoreUnavailable
from chat.knowledge.store import PostgresStore
from chat.runtime import run
from chat.tickets.store import PostgresTickets


async def create_all(database_url: str) -> None:
    async with PostgresStore(database_url, timeout_seconds=30, max_connections=1) as store:
        await store.create_tables()
        await PostgresTickets(store).create_table()


def main() -> None:
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        sys.exit("DATABASE_URL is not set. See services/chat/README.md.")
    try:
        run(create_all(database_url))
    except StoreUnavailable as problem:
        sys.exit(f"The tables could not be created: {problem}")
    print("The help page and ticket tables exist.")


if __name__ == "__main__":
    main()
