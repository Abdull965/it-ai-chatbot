"""The HTTP face of the chat service: the chat page, and the two addresses it posts to.

    GET  /            the chat page (its files are under /static)
    POST /api/chat    the conversation so far in, the next reply out. A caller that accepts
                      text/event-stream is sent the reply as it is made (stream.py); any other gets
                      it whole, as JSON
    POST /api/tickets a hand-over the student accepted in, a ticket reference out
    GET  /healthz     "the process is running" (used to decide whether to restart it)
    GET  /readyz      "the database can be reached" (for people and monitoring; the cluster's
                      readiness check uses /healthz, so a database fault does not empty the service)

Nothing is remembered between requests, so any copy of the service can answer any request and more
copies can be added behind the load balancer.

What a student typed is never written to the log by this module: a log line says what kind of reply was
given and how long it took. An unexpected fault is logged as its type and where it happened, without
its message, because an error message can quote the text that caused it. The web server's own log of
each request, which would record every client's network address, is switched off where the service is
started (__main__.py).
"""

import asyncio
import logging
import time
import traceback
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from chat import __version__
from chat.answer import Outcome, Progress, respond
from chat.conversation import MAX_MESSAGE_CHARS, MAX_MESSAGES, MAX_REPLY_CHARS, ConversationError, check_conversation
from chat.embedding import EmbeddingUnavailable
from chat.database import StoreUnavailable
from chat.llm.base import ChatModel, ModelUnavailable
from chat.retrieval import HelpSearch
from chat.web.body_limit import BodyLimit
from chat.tickets.ticket import ContactRefused, TicketStore
from chat.web.schemas import ChatRequest, ChatResponse, ErrorResponse, TicketRequest, TicketResponse
from chat.web.stream import Events

log = logging.getLogger("chat.web")

# The largest request the limits allow, and no more. Worked out from those limits so the two cannot
# drift apart: every message full, plus the largest hand-over a ticket can carry (a 500-character
# summary and ten 200-character steps), every character written the longest way JSON allows (an emoji
# sent as two \uXXXX escapes is twelve bytes), plus room for the JSON around them.
MAX_BODY_BYTES = (MAX_MESSAGES * MAX_REPLY_CHARS + 500 + 10 * 200) * 12 + 10_000

_PAGE = Path(__file__).parent / "static"

_HEADERS = {
    # Replies depend on what the student typed, so no browser or proxy should keep a copy. The page's
    # own files are small enough that fetching them each visit costs nothing worth a second rule.
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    # The page may load scripts, styles and images only from this service, talk only to this service,
    # and may not be shown inside another site's page. If text from a help page or the model ever did
    # get into the page as HTML, the browser would still refuse to run it.
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    # Following a link to a help page tells that site nothing about where the student came from.
    "Referrer-Policy": "no-referrer",
}

UNAVAILABLE = "The IT help assistant is not available at the moment. Please try again in a minute."
BUSY = "The IT help assistant is very busy at the moment. Please try again in a few seconds."
UNREADABLE = "That message could not be read. Please reload the page and try again."
# Sent when a message is longer than even a reply may be. The exact limit for each speaker is given
# by check_messages; this only has to be true for both.
TOO_LONG = f"That message is too long. A message can have {MAX_MESSAGE_CHARS} characters and a reply {MAX_REPLY_CHARS}."
TOO_MANY = "This chat has become very long. Please start a new one."
INTERNAL = "Something went wrong on our side. Please try again."
# Under the 90 seconds the page waits (static/api.js), and above a normal reply by a wide margin.
REPLY_SECONDS = 75
BAD_EMAIL = "Please enter a valid email address."

_ERRORS = {status: {"model": ErrorResponse} for status in (400, 405, 413, 422, 500, 503)}


class _Busy(Exception):
    pass


def create_app(
    model: ChatModel,
    retriever: HelpSearch,
    tickets: TicketStore,
    *,
    check_ready: Callable[[], Awaitable[Any]],
    max_in_flight: int = 8,
) -> FastAPI:
    """Build the application around a model, a search and a ticket store, which the caller creates and later closes.

    `check_ready` is awaited by /readyz and should raise StoreUnavailable when the database is not there.
    `max_in_flight` is how many chat requests may be in progress at once in this copy of the service.
    The model server answers only a few at a time (four, as infra/host/01-open-model-to-cluster.ps1
    sets it up), so beyond a short queue a new request is better told "busy, try again" at once than
    left waiting for a minute.
    """
    # The interactive documentation pages are switched off: they load scripts from an outside site.
    app = FastAPI(title="SHU IT help assistant", version=__version__, docs_url=None, redoc_url=None, openapi_url="/api/openapi.json", redirect_slashes=False)
    app.add_middleware(BodyLimit, max_bytes=MAX_BODY_BYTES)
    in_flight = 0

    @app.middleware("http")
    async def add_headers_and_catch_faults(request: Request, call_next):
        # Faults are caught here, not by a handler for Exception: the framework re-raises after such a
        # handler, and the web server then logs the error with its message.
        try:
            response = await call_next(request)
        except Exception as fault:
            where = "".join(traceback.format_tb(fault.__traceback__)[-3:])
            log.error("unexpected %s on %s\n%s", type(fault).__name__, request.url.path, where)
            return _error(500, "internal_error", INTERNAL)
        response.headers.update(_HEADERS)
        return response

    async def answer(asked: ChatRequest, progress: Progress | None = None) -> ChatResponse:
        started = time.perf_counter()
        try:
            # One reply can take several calls to the model, each with its own time limit. This is the
            # limit on all of them together, set below the page's own, so the student gets our message
            # and the request stops holding a place in the queue.
            async with asyncio.timeout(REPLY_SECONDS):
                outcome = await respond(model, retriever, asked.conversation(), wants_staff=asked.wants_staff, progress=progress)
        except TimeoutError as slow:
            raise ModelUnavailable(f"No reply within {REPLY_SECONDS} seconds.") from slow
        log.info("chat kind=%s searches=%d seconds=%.1f", _kind(outcome), outcome.searches, time.perf_counter() - started)
        return ChatResponse.from_outcome(outcome)

    async def answer_as_events(asked: ChatRequest, events: Events) -> None:
        """The same reply, told to the stream as it is made. The stream has already begun with "200 OK"
        by the time anything can fail, so a failure is its last event, with the code and message the
        whole-reply form of this address would have sent."""
        try:
            reply = await answer(asked, events)
            events.finish("reply", **reply.model_dump())
        except ConversationError as refused:
            events.finish("error", code="invalid_request", message=str(refused))
        except (ModelUnavailable, EmbeddingUnavailable, StoreUnavailable) as down:
            log.error("%s on /api/chat: %s", type(down).__name__, down)
            events.finish("error", code="unavailable", message=UNAVAILABLE)
        except Exception as fault:
            where = "".join(traceback.format_tb(fault.__traceback__)[-3:])
            log.error("unexpected %s on /api/chat\n%s", type(fault).__name__, where)
            events.finish("error", code="internal_error", message=INTERNAL)

    @app.post("/api/chat", response_model=ChatResponse, responses=_ERRORS)
    async def chat(asked: ChatRequest, request: Request):
        nonlocal in_flight
        if in_flight >= max_in_flight:
            raise _Busy

        def done(_: object = None) -> None:
            nonlocal in_flight
            in_flight -= 1

        if "text/event-stream" not in request.headers.get("accept", ""):
            in_flight += 1
            try:
                return await answer(asked)
            finally:
                done()
        # Refused here, while it can still be an ordinary "422" and not an event in a stream.
        check_conversation(asked.conversation())
        in_flight += 1
        events = Events()
        work = asyncio.create_task(answer_as_events(asked, events))
        # Counted as finished when the work ends, however it ends: the reply sent, the student gone
        # (the stream stops the work), or the stream never read at all.
        work.add_done_callback(done)
        return events.response(work)

    @app.post("/api/tickets", status_code=201, response_model=TicketResponse, responses=_ERRORS)
    async def create_ticket(request: TicketRequest) -> TicketResponse:
        ticket = request.new_ticket()
        reference = await tickets.create(ticket)
        log.info("ticket created category=%s with_conversation=%s", ticket.handover.category.value, ticket.conversation is not None)
        return TicketResponse(reference=reference)

    @app.get("/", include_in_schema=False)
    async def page() -> FileResponse:
        return FileResponse(_PAGE / "index.html")

    app.mount("/static", StaticFiles(directory=_PAGE), name="static")

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", responses={503: {"model": ErrorResponse}})
    async def readyz() -> dict[str, str]:
        # Only the database is checked. Every copy of the service shares the one model server, so
        # taking a copy out of service when the model is down would help nobody; requests then get a
        # clear "not available" answer instead.
        await check_ready()
        return {"status": "ready"}

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
        # What kind of mistake and where is looked at, and for a refused address our own reason
        # (ContactRefused, written for the student). The value that was sent is never repeated.
        issues = error.errors()
        mistakes = {(issue["type"], issue["loc"][-1]) for issue in issues}
        refused = [issue["ctx"]["error"] for issue in issues if isinstance(issue.get("ctx", {}).get("error"), ContactRefused)]
        if refused:
            message = str(refused[0])
        elif any(where == "contact_email" for _, where in mistakes):
            message = BAD_EMAIL
        elif ("string_too_long", "text") in mistakes:
            message = TOO_LONG
        elif ("too_long", "messages") in mistakes:
            message = TOO_MANY
        else:
            message = UNREADABLE
        return _error(422, "invalid_request", message)

    @app.exception_handler(ConversationError)
    async def unusable_conversation(request: Request, error: ConversationError) -> JSONResponse:
        return _error(422, "invalid_request", str(error))

    @app.exception_handler(_Busy)
    async def busy(request: Request, error: _Busy) -> JSONResponse:
        log.warning("chat refused: %d requests already in progress", max_in_flight)
        return _error(503, "busy", BUSY, retry_after=5)

    @app.exception_handler(ModelUnavailable)
    @app.exception_handler(EmbeddingUnavailable)
    @app.exception_handler(StoreUnavailable)
    async def part_unavailable(request: Request, error: Exception) -> JSONResponse:
        # The reason goes to the log for whoever runs the service. The student gets a plain message.
        # These three errors are raised by our own code with messages about the connection, not the request.
        log.error("%s on %s: %s", type(error).__name__, request.url.path, error)
        return _error(503, "unavailable", UNAVAILABLE, retry_after=30)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        if error.status_code == 404:
            return _error(404, "not_found", "There is nothing at this address.")
        # Keeps what the framework wanted to say in headers, such as which methods are allowed.
        message = "This address cannot be used that way." if error.status_code == 405 else UNREADABLE
        return _error(error.status_code, "invalid_request", message, extra_headers=error.headers)

    return app


def _kind(outcome: Outcome) -> str:
    if outcome.handover is not None:
        return "handover"
    return outcome.basis.value


def _error(status: int, code: str, message: str, *, retry_after: int | None = None, extra_headers: Mapping[str, str] | None = None) -> JSONResponse:
    headers = {**(extra_headers or {}), **_HEADERS}
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    return JSONResponse({"code": code, "message": message}, status_code=status, headers=headers)
