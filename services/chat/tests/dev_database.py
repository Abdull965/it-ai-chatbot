"""Reaching the real database from a test, through the development tunnel."""

import os
import time

import psycopg

DATABASE_URL = os.environ.get("DATABASE_URL", "")


def connect() -> psycopg.Connection:
    """A direct connection, for a test to look at or tidy what the code under test stored.

    Through the development tunnel the first connection or two can be dropped while kubectl restarts
    the port-forward, which it does every time a connection closes (see scripts/Connect-DevDatabase.ps1),
    so this keeps trying for a few seconds.
    """
    deadline = time.monotonic() + 15
    while True:
        try:
            return psycopg.connect(DATABASE_URL, autocommit=True)
        except psycopg.OperationalError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)
