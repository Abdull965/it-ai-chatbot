"""Starting the service's asynchronous code the same way on every operating system."""

import asyncio
import sys
from collections.abc import Coroutine
from typing import Any, TypeVar

Result = TypeVar("Result")


def run(main: Coroutine[Any, Any, Result]) -> Result:
    """Run a coroutine to completion.

    On Windows, Python's default event loop cannot be used by the PostgreSQL driver, which stops with
    "cannot use the ProactorEventLoop". The service itself runs on Linux, where this does not arise; the
    switch below is for running the loader, the service and the tests from a Windows PC.

    The other kind of loop is chosen for this one run only. Changing Python's setting for the whole
    process, as an earlier version did, broke anything run afterwards that needs the default (the
    browser tests, which start a browser as a separate program).
    """
    selector_loop = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    with asyncio.Runner(loop_factory=selector_loop) as runner:
        return runner.run(main)
