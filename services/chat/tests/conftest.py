"""Settings shared by all the tests."""

from pathlib import Path

BROWSER_TESTS = Path(__file__).parent / "browser"


def pytest_collection_modifyitems(items: list) -> None:
    """Run the browser tests after everything else.

    Playwright, once started, keeps an event loop running for the rest of the test session. The
    asynchronous tests each need to start their own, and fail with "cannot be called from a running
    event loop" if Playwright got there first. Running the browser tests last keeps the two apart.
    """
    items.sort(key=lambda item: BROWSER_TESTS in Path(item.fspath).parents)
