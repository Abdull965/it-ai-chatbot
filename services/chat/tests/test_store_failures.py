"""The passage store when the database is missing, drops out or stops answering.

Added in testing on 2026-11-24. The promise in store.py: any database failure reaches the rest of
the service as StoreUnavailable, within roughly the configured timeout, never as a raw driver error
or a request that waits for ever.

The first tests need no database. The rest need DATABASE_URL (scripts/Connect-DevDatabase.ps1) and are
read-only: they only run nearest(), through a small relay on this PC that can cut or freeze the
connection, and end their own database session. No table is written.
"""

import asyncio
import os
import re
import time

import psycopg
import pytest

from chat.embedding import DIMENSIONS
from chat.knowledge.store import PostgresStore, StoreUnavailable
from chat.runtime import run

DATABASE_URL = os.environ.get("DATABASE_URL", "")
needs_database = pytest.mark.skipif(not DATABASE_URL, reason="needs DATABASE_URL (a tunnel to the real database)")
TIMEOUT = 3
VECTOR = [1.0] + [0.0] * (DIMENSIONS - 1)


async def _search_once(url: str, timeout: int = TIMEOUT):
    async with PostgresStore(url, timeout_seconds=timeout, max_connections=1) as store:
        return await store.nearest(VECTOR, 1)


def _within(seconds: float, action) -> float:
    started = time.perf_counter()
    action()
    elapsed = time.perf_counter() - started
    assert elapsed < seconds, f"took {elapsed:.1f}s"
    return elapsed


@pytest.mark.parametrize("url", [
    "postgresql://nobody:nothing@127.0.0.1:1/none?connect_timeout=1",     # nothing listening
    "this is not a connection string",
])
def test_a_database_that_cannot_be_reached_is_reported_as_unavailable_in_time(url):
    def attempt():
        with pytest.raises(StoreUnavailable):
            run(_search_once(url))
    _within(TIMEOUT + 5, attempt)


class Relay:
    """Passes bytes between the store and the real tunnel. Can cut every connection, or freeze them:
    stop passing data while keeping the sockets open, as a frozen server or a lost network does."""

    def __init__(self) -> None:
        self.target = int(re.search(r"@[^/]*:(\d+)/", DATABASE_URL).group(1))
        self.frozen = False
        self.cut_on_large_packet = False
        self._transports: list[asyncio.Transport] = []

    async def __aenter__(self) -> str:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        port = self._server.sockets[0].getsockname()[1]
        return re.sub(r"@([^/:]*):\d+/", rf"@\g<1>:{port}/", DATABASE_URL)

    async def __aexit__(self, *details) -> None:
        self.frozen = False
        self.cut()

    def cut(self) -> None:
        self._server.close()
        for transport in self._transports:
            transport.abort()

    async def _serve(self, reader, writer) -> None:
        upstream_reader, upstream_writer = await asyncio.open_connection("127.0.0.1", self.target)
        self._transports += [writer.transport, upstream_writer.transport]
        await asyncio.gather(self._pipe(reader, upstream_writer), self._pipe(upstream_reader, writer), return_exceptions=True)

    async def _pipe(self, reader, writer) -> None:
        while data := await reader.read(65536):
            # The search sends the 1024-number vector, far larger than any other message in this exchange.
            if self.cut_on_large_packet and len(data) > 2000:
                self.cut()
                return
            while self.frozen:
                await asyncio.sleep(0.05)
            writer.write(data)
            await writer.drain()
        writer.close()


@needs_database
def test_the_relay_itself_passes_a_search_through():
    # The control: without this, every test below could pass because the relay never worked.
    async def search():
        async with Relay() as url:
            return await _search_once(url)
    assert len(run(search())) == 1


@needs_database
def test_a_database_that_goes_away_between_requests_is_reported_as_unavailable():
    async def search_cut_search():
        relay = Relay()
        async with relay as url, PostgresStore(url, timeout_seconds=TIMEOUT, max_connections=1) as store:
            await store.nearest(VECTOR, 1)
            relay.cut()
            with pytest.raises(StoreUnavailable):
                await store.nearest(VECTOR, 1)
    _within(TIMEOUT + 5, lambda: run(search_cut_search()))


@needs_database
def test_a_connection_dropped_while_the_search_is_running_is_reported_as_unavailable():
    async def search_and_drop():
        relay = Relay()
        async with relay as url, PostgresStore(url, timeout_seconds=TIMEOUT, max_connections=1) as store:
            await store.nearest(VECTOR, 1)
            relay.cut_on_large_packet = True
            with pytest.raises(StoreUnavailable):
                await store.nearest(VECTOR, 1)
    _within(TIMEOUT + 5, lambda: run(search_and_drop()))


@needs_database
def test_a_connection_ended_by_the_server_is_replaced_and_the_search_still_answers():
    # As after a database takeover: the pooled connection is dead, the next search must not fail with it.
    async def end_session_then_search():
        async with PostgresStore(DATABASE_URL, timeout_seconds=TIMEOUT, max_connections=1) as store:
            async with store._pool.connection() as connection:
                pid = connection.info.backend_pid
            with psycopg.connect(DATABASE_URL, autocommit=True) as other:
                assert other.execute("select pg_terminate_backend(%s)", (pid,)).fetchone()[0] is True
            hits = await store.nearest(VECTOR, 1)
            async with store._pool.connection() as connection:
                assert connection.info.backend_pid != pid
            return hits
    assert len(run(end_session_then_search())) == 1


def _wait_for_the_tunnel() -> None:
    # The development tunnel restarts when a connection through it is cut, which the tests above do on
    # purpose. Without this wait, the next test sometimes fails to connect before it has tested anything.
    for _ in range(20):
        try:
            psycopg.connect(DATABASE_URL, connect_timeout=2).close()
            return
        except psycopg.Error:
            time.sleep(0.5)
    pytest.fail("the tunnel to the database did not come back")


@needs_database
def test_a_database_that_stops_answering_is_reported_as_unavailable_in_time():
    _wait_for_the_tunnel()

    async def search_while_frozen():
        relay = Relay()
        async with relay as url, PostgresStore(url, timeout_seconds=TIMEOUT, max_connections=1) as store:
            await store.nearest(VECTOR, 1)
            relay.frozen = True
            try:
                with pytest.raises(StoreUnavailable):
                    await asyncio.wait_for(store.nearest(VECTOR, 1), TIMEOUT * 4)
            finally:
                relay.frozen = False
                relay.cut()
    run(search_while_frozen())
