"""The connection to PostgreSQL, shared by everything in the service that stores or reads data.

It keeps a small pool of open connections. Opening one costs an encrypted handshake and a login each
time; keeping a few open and reusing them avoids paying that on every request. Use it as:

    async with Database(url) as database:
        ...

Whatever goes wrong with the database leaves here as one error, StoreUnavailable, so the rest of the
service has a single thing to handle.
"""

import asyncio
from collections.abc import Coroutine
from typing import Any, TypeVar

import psycopg
from psycopg_pool import AsyncConnectionPool, PoolTimeout

Result = TypeVar("Result")


class StoreUnavailable(Exception):
    """The database could not be reached or refused the request."""


class Database:
    def __init__(self, connection_string: str, *, timeout_seconds: int = 5, max_connections: int = 4) -> None:
        self._timeout = timeout_seconds
        self._pool = AsyncConnectionPool(
            connection_string,
            min_size=1,
            max_size=max_connections,
            timeout=timeout_seconds,
            open=False,
            # Test each connection before lending it out. After the database fails over, the connections
            # held here point at a server that has gone; without this they would be handed out and fail.
            check=AsyncConnectionPool.check_connection,
            kwargs={
                "connect_timeout": timeout_seconds,
                # The statement limit means a database that is waiting (for a follower, say) gives the
                # student a clear error after a few seconds instead of a page that never loads.
                "options": f"-c statement_timeout={timeout_seconds * 1000}",
            },
        )

    async def __aenter__(self):
        try:
            await self._pool.open(wait=True, timeout=self._timeout)
        except (PoolTimeout, psycopg.Error) as error:
            raise StoreUnavailable(f"The database did not answer: {error}") from error
        return self

    async def __aexit__(self, *exception_details: object) -> None:
        await self._pool.close()

    def connection(self) -> "_Borrowed":
        """Borrow a connection for the length of an `async with` block."""
        return _Borrowed(self._pool)

    async def in_time(self, request: Coroutine[Any, Any, Result]) -> Result:
        """Run one database request, giving up after twice the timeout (once to borrow, once to run).

        The database's own statement limit only works if the database receives the request. If the
        network or the server freezes with the connection still open, nothing comes back at all, so
        the wait is also limited from this side.
        """
        running = asyncio.ensure_future(request)
        finished, _ = await asyncio.wait({running}, timeout=self._timeout * 2)
        if not finished:
            # Cancelling makes the driver try to tell the frozen server to stop, which itself takes
            # seconds. The caller is answered now; that tidying-up finishes on its own afterwards.
            running.cancel()
            running.add_done_callback(lambda done: done.cancelled() or done.exception())
            raise StoreUnavailable(f"The database did not answer within {self._timeout * 2} seconds.")
        return running.result()


class _Borrowed:
    """Borrows a connection from the pool, turning "could not get one" into StoreUnavailable."""

    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._context = pool.connection()

    async def __aenter__(self) -> psycopg.AsyncConnection:
        try:
            return await self._context.__aenter__()
        except (PoolTimeout, psycopg.Error) as error:
            raise StoreUnavailable(f"The database did not answer: {error}") from error

    async def __aexit__(self, exception_type, exception, traceback) -> bool | None:
        try:
            await self._context.__aexit__(exception_type, exception, traceback)
        except psycopg.Error as error:
            raise StoreUnavailable(f"The database request failed: {error}") from error
        # A database error raised while the connection was in use (a statement that timed out, a
        # connection dropped by a failover) leaves here as the one error the rest of the service handles.
        if isinstance(exception, psycopg.Error):
            raise StoreUnavailable(f"The database request failed: {exception}") from exception
        return None
