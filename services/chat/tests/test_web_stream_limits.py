"""The stream form of /api/chat under pressure: many at once, a student who leaves at different moments,
a client that never reads, the time limit, and what reaches the log. Added in testing on 2026-11-29.

The tests that need a student to go away run the service over a real connection (uvicorn in a thread),
because only a real connection can be closed part way through.
"""

import asyncio
import json
import logging
import socket
import threading
import time
from contextlib import contextmanager

import httpx
import pytest

import chat.web.app as web_app
from chat.llm.base import ModelReply
from chat.web.app import BUSY, UNAVAILABLE, create_app
from fakes import RecordingTickets, ScriptedModel
from test_web import FROM_THE_PAGE, QUESTION, SECRET_WORDS, STEPS, FoundWifi, _client
from test_web_stream import AS_A_STREAM, _events


# ---- Many streams at once, in process --------------------------------------------------------------

class HeldStreams:
    """Every stream writes its first words, then waits for `release`."""

    def __init__(self) -> None:
        self.release = asyncio.Event()
        self.writing = 0

    async def stream(self, messages, tools):
        yield "1. Forget "
        self.writing += 1
        await self.release.wait()
        yield "the network.\n2. Join again."
        yield STEPS

    async def complete(self, messages, tools) -> ModelReply:
        return FROM_THE_PAGE


async def test_ten_streams_at_once_against_a_limit_of_three_let_exactly_three_in_and_then_three_more():
    model = HeldStreams()
    async with _client(model, max_in_flight=3) as client:
        requests = [asyncio.ensure_future(client.post("/api/chat", json=QUESTION, headers=AS_A_STREAM)) for _ in range(10)]
        deadline = time.monotonic() + 5
        while (model.writing < 3 or sum(r.done() for r in requests) < 7) and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        turned_away = [r.result() for r in requests if r.done()]
        assert len(turned_away) == 7 and model.writing == 3
        assert all(r.status_code == 503 and r.json() == {"code": "busy", "message": BUSY} for r in turned_away)
        pending = [r for r in requests if not r.done()]
        model.release.set()
        let_in = [await r for r in pending]
        assert [_events(r)[-1]["event"] for r in let_in] == ["reply"] * 3
        again = await asyncio.gather(*[client.post("/api/chat", json=QUESTION, headers=AS_A_STREAM) for _ in range(3)])
        assert [r.status_code for r in again] == [200, 200, 200]


# ---- Over a real connection ------------------------------------------------------------------------

@contextmanager
def _served(model, search=None, *, max_in_flight=1):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    async def ready() -> None:
        return None

    app = create_app(model, search or FoundWifi(), RecordingTickets(), check_ready=ready, max_in_flight=max_in_flight)
    import uvicorn
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        while not server.started:
            time.sleep(0.02)
        yield f"http://127.0.0.1:{port}", port
    finally:
        server.should_exit = True
        thread.join(timeout=5)


class HeldOnce:
    """Holds at one point the first time only (`where`: "search", "writing" or "checking") and records
    whether the held work was stopped. Later requests go straight through."""

    def __init__(self, where: str) -> None:
        self.where = where
        self.reached = threading.Event()
        self.stopped = threading.Event()
        self.calls = 0

    async def _hold(self, here: str) -> None:
        if here == self.where and not self.reached.is_set():
            self.reached.set()
            try:
                await asyncio.sleep(3600)
            finally:
                self.stopped.set()

    async def search(self, query):
        await self._hold("search")
        return await FoundWifi().search(query)

    async def stream(self, messages, tools):
        yield "1. Forget "
        await self._hold("writing")
        yield "the network.\n2. Join again."
        yield STEPS

    async def complete(self, messages, tools) -> ModelReply:
        await self._hold("checking")
        return FROM_THE_PAGE


async def _place_is_free(base: str, within: float) -> float | None:
    """Seconds until a whole-form request is let in again, or None if it never is within the time."""
    started = time.monotonic()
    async with httpx.AsyncClient(base_url=base, timeout=10) as client:
        while time.monotonic() - started < within:
            if (await client.post("/api/chat", json=QUESTION)).status_code != 503:
                return time.monotonic() - started
            await asyncio.sleep(0.05)
    return None


@pytest.mark.parametrize(("where", "leave_after"), [
    ("search", None),           # before reading anything at all
    ("search", "stage"),        # while the library is searched
    ("writing", "text"),        # while the model writes
    ("checking", "checking"),   # while the reply is read a second time
])
async def test_a_student_who_leaves_at_any_moment_stops_the_work_and_frees_the_place(where, leave_after):
    held = HeldOnce(where)
    with _served(held, held) as (base, _):
        async with httpx.AsyncClient(base_url=base, timeout=10) as client:
            async with client.stream("POST", "/api/chat", json=QUESTION, headers=AS_A_STREAM) as response:
                assert response.status_code == 200
                if leave_after:
                    async for line in response.aiter_lines():
                        if f'"{leave_after}"' in line and held.reached.wait(0):
                            break
        assert held.reached.wait(5), "the request never reached the point it was to be held at"
        assert held.stopped.wait(5), "the work went on after the student left"
        assert await _place_is_free(base, 5) is not None


async def test_a_client_that_never_reads_does_not_keep_the_place():
    with _served(ScriptedModel(STEPS, FROM_THE_PAGE, STEPS, FROM_THE_PAGE)) as (base, port):
        body = json.dumps(QUESTION).encode()
        silent = socket.create_connection(("127.0.0.1", port))
        try:
            silent.sendall(b"POST /api/chat HTTP/1.1\r\nHost: x\r\nAccept: text/event-stream\r\nContent-Type: application/json\r\n"
                           + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
            # The connection stays open and nothing is ever read from it.
            assert await _place_is_free(base, 5) is not None
        finally:
            silent.close()


class WritesThenHangs:
    async def stream(self, messages, tools):
        yield "1. Forget "
        await asyncio.sleep(3600)
        yield STEPS

    async def complete(self, messages, tools) -> ModelReply:
        await asyncio.sleep(3600)
        return STEPS


async def test_the_time_limit_ends_a_stream_with_one_error_and_frees_the_place(monkeypatch):
    monkeypatch.setattr(web_app, "REPLY_SECONDS", 0.5)
    with _served(WritesThenHangs()) as (base, _):
        async with httpx.AsyncClient(base_url=base, timeout=10) as client:
            started = time.monotonic()
            events = _events(await client.post("/api/chat", json=QUESTION, headers=AS_A_STREAM))
            took = time.monotonic() - started
        assert events[-1] == {"event": "error", "code": "unavailable", "message": UNAVAILABLE}
        assert [e["event"] for e in events].count("error") == 1 and "reply" not in [e["event"] for e in events]
        assert 0.4 <= took < 3


async def test_the_time_limit_frees_the_place_of_a_client_that_never_reads(monkeypatch):
    monkeypatch.setattr(web_app, "REPLY_SECONDS", 0.5)
    model = WritesThenHangs()
    with _served(model) as (base, port):
        body = json.dumps(QUESTION).encode()
        silent = socket.create_connection(("127.0.0.1", port))
        try:
            silent.sendall(b"POST /api/chat HTTP/1.1\r\nHost: x\r\nAccept: text/event-stream\r\nContent-Type: application/json\r\n"
                           + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
            time.sleep(0.2)
            async with httpx.AsyncClient(base_url=base, timeout=10) as client:
                assert (await client.post("/api/chat", json=QUESTION)).status_code == 503     # still held
                time.sleep(0.6)
                # The time limit has passed for the silent one; a whole-form request now gets in
                # (and itself runs into the limit, so it ends as "unavailable", not "busy").
                second = await client.post("/api/chat", json=QUESTION)
            assert second.status_code == 503 and second.json()["code"] == "unavailable"
        finally:
            silent.close()


# ---- The log ---------------------------------------------------------------------------------------

async def test_nothing_the_student_typed_reaches_the_log_on_any_stream_path(caplog):
    caplog.set_level(logging.DEBUG)
    asked = {"messages": [{"role": "student", "text": f"My code is {SECRET_WORDS}, go to {SECRET_WORDS}.example.com?"}]}
    invented = ModelReply(text=f"Visit {SECRET_WORDS}.example.net to sign in.")
    echo = ModelReply(text=f"About {SECRET_WORDS}: forget the network and join again.")
    paths = [
        ScriptedModel(echo, FROM_THE_PAGE),                     # a reply that repeats the student
        ScriptedModel(invented, invented),                      # both attempts refused
        ScriptedModel(echo, ModelReply(text="not a verdict")),  # the second reading fails
    ]
    for model in paths:
        async with _client(model) as client:
            response = await client.post("/api/chat", json=asked, headers=AS_A_STREAM)
        assert _events(response)[-1]["event"] == "reply"
    assert caplog.records, "nothing was logged at all, so this test would pass for the wrong reason"
    assert SECRET_WORDS not in caplog.text
