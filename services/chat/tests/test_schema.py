"""The tables are created by "python -m chat.schema", not by the web service.

The service's own database login cannot create a table, so a start-up that tried would stop the
service from starting at all.
"""
import asyncio
import socket
import threading

import httpx
import pytest
import uvicorn

import chat.schema as schema
import chat.web.__main__ as start_up
from chat.web.settings import Settings
from tests.dev_database import DATABASE_URL, connect


class _Store:
    def __init__(self, url) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *details) -> None:
        return None

    async def count(self):
        return (1, 1)


class _TicketsThatMustNotCreateTables:
    def __init__(self, store) -> None:
        pass

    async def create_table(self) -> None:
        raise AssertionError("the web service tried to create a table at start-up")


async def test_the_web_service_starts_without_creating_any_table(monkeypatch):
    servers = []

    class _Server(uvicorn.Server):
        def __init__(self, config) -> None:
            super().__init__(config)
            servers.append(self)

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(start_up, "PostgresStore", _Store)
    monkeypatch.setattr(start_up, "PostgresTickets", _TicketsThatMustNotCreateTables)
    monkeypatch.setattr(uvicorn, "Server", _Server)
    settings = Settings(database_url="postgresql://stand-in", ollama_url="http://127.0.0.1:9", chat_model="none", host="127.0.0.1", port=port, max_in_flight=8)
    failures = []

    def serve() -> None:
        try:
            asyncio.run(start_up.serve(settings))
        except BaseException as failure:      # an AssertionError from the stand-in ends up here
            failures.append(failure)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        for _ in range(200):
            if failures or (servers and servers[0].started):
                break
            await asyncio.sleep(0.05)
        assert not failures, failures
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10) as client:
            assert (await client.get("/healthz")).status_code == 200
    finally:
        if servers:
            servers[0].should_exit = True
        thread.join(timeout=10)


def test_the_schema_command_says_so_when_no_database_is_named(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(SystemExit) as stopped:
        schema.main()
    assert "DATABASE_URL is not set" in str(stopped.value)


def test_the_schema_command_reports_an_unreachable_database(monkeypatch):
    # Port 9 on this machine answers nothing, so this needs no real database. It takes the 30 seconds
    # the schema command allows the database before giving up.
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:nothing@127.0.0.1:9/none?connect_timeout=2")
    with pytest.raises(SystemExit) as stopped:
        schema.main()
    assert "could not be created" in str(stopped.value)


@pytest.mark.skipif(not DATABASE_URL, reason="needs the development database")
def test_the_schema_command_creates_every_table_and_can_run_twice(capsys):
    schema.main()
    schema.main()
    assert "tables exist" in capsys.readouterr().out
    with connect() as connection:
        tables = {row[0] for row in connection.execute("select tablename from pg_tables where schemaname = 'public'")}
    assert {"documents", "passages", "tickets"} <= tables
