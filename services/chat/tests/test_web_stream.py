"""The chat address answering as a stream (web/stream.py), for a caller that accepts text/event-stream.

Sent in-process through the real application, as in test_web.py.
"""

import asyncio
import json

import httpx
import pytest

from chat.conversation import MAX_MESSAGE_CHARS
from chat.embedding import EmbeddingUnavailable
from chat.llm.base import ModelReply, ModelUnavailable
from chat.web.app import BUSY, INTERNAL, UNAVAILABLE
from fakes import DownModel, ScriptedModel, handover_note, second_reading
from test_web import FROM_THE_PAGE, QUESTION, SECRET_WORDS, STEPS, FoundWifi, SearchFails, _client, _is_error

AS_A_STREAM = {"Accept": "text/event-stream"}
WHOLE = {
    "reply": "1. Forget the network.\n2. Join again.",
    "basis": "library",
    "sources": [{"title": "Connect to Wi-Fi", "url": "https://example.test/wifi", "licence": "CC BY-SA 3.0"}],
    "handover": None,
}


def _events(response: httpx.Response) -> list[dict]:
    """Every event of a finished stream. Fails if anything in it is not an event as documented."""
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/event-stream")
    blocks = response.text.split("\n\n")
    assert blocks[-1] == "" and all(block.startswith("data: ") and "\n" not in block for block in blocks[:-1])
    return [json.loads(block.removeprefix("data: ")) for block in blocks[:-1]]


async def test_the_stream_tells_each_step_then_the_words_then_the_same_reply_the_whole_form_gives():
    async with _client(ScriptedModel(STEPS, FROM_THE_PAGE)) as client:
        events = _events(await client.post("/api/chat", json=QUESTION, headers=AS_A_STREAM))
    async with _client(ScriptedModel(STEPS, FROM_THE_PAGE)) as client:
        whole = (await client.post("/api/chat", json=QUESTION)).json()
    assert [event["stage"] for event in events if event["event"] == "stage"] == ["searching", "writing", "checking"]
    assert "".join(event["text"] for event in events if event["event"] == "text") == WHOLE["reply"]
    assert events[-1] == {"event": "reply", **WHOLE} and whole == WHOLE
    assert [event["event"] for event in events].count("reply") == 1


async def test_the_stream_carries_the_same_protections_as_every_other_answer():
    async with _client(ScriptedModel(STEPS, FROM_THE_PAGE)) as client:
        response = await client.post("/api/chat", json=QUESTION, headers=AS_A_STREAM)
    assert response.headers["cache-control"] == "no-store" and response.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in response.headers["content-security-policy"]


async def test_a_reply_that_fails_its_check_is_taken_back_in_the_stream_and_the_corrected_one_sent():
    invented = ModelReply(text="Go to shu-reset.example.com and sign in with your password.")
    async with _client(ScriptedModel(invented, STEPS, FROM_THE_PAGE)) as client:
        response = await client.post("/api/chat", json=QUESTION, headers=AS_A_STREAM)
    events = _events(response)
    assert "shu-reset" not in response.text
    kinds = [event["event"] for event in events]
    assert "retract" in kinds and "text" not in kinds[kinds.index("retract"):]
    assert events[-1]["reply"] == WHOLE["reply"]


async def test_an_offer_of_staff_arrives_in_the_last_event_with_its_note():
    offer = ModelReply(text="That needs IT staff. Would you like me to pass this to them?")
    model = ScriptedModel(offer, second_reading(advice=False, offers_staff=True), handover_note("Cannot join eduroam.", "wifi"))
    async with _client(model) as client:
        events = _events(await client.post("/api/chat", json=QUESTION, headers=AS_A_STREAM))
    assert events[-1]["handover"] == {"category": "wifi", "problem_summary": "Cannot join eduroam.", "steps_tried": []}
    assert events[-2] == {"event": "stage", "stage": "note"}


async def test_the_ask_it_staff_button_works_over_the_stream():
    async with _client(ScriptedModel(handover_note("Cannot join eduroam.", "wifi"))) as client:
        events = _events(await client.post("/api/chat", json={**QUESTION, "wants_staff": True}, headers=AS_A_STREAM))
    assert [event["event"] for event in events] == ["stage", "reply"] and events[-1]["handover"] is not None


# ---- Failures --------------------------------------------------------------------------------------

@pytest.mark.parametrize("body", [
    {"messages": []},
    {"messages": [{"role": "student", "text": "x" * (MAX_MESSAGE_CHARS + 1)}]},
    {"messages": [{"role": "assistant", "text": "The assistant cannot speak last."}]},
    {"messages": [{"role": "student", "text": "hello"}], "extra": 1},
])
async def test_a_request_that_cannot_be_used_is_refused_before_any_stream_begins(body):
    model = ScriptedModel()     # no replies prepared: the model must not be asked
    async with _client(model) as client:
        response = await client.post("/api/chat", json=body, headers=AS_A_STREAM)
    assert response.status_code == 422 and response.json()["code"] == "invalid_request"
    assert response.headers["content-type"] == "application/json" and model.requests == []


async def test_a_model_that_cannot_be_reached_ends_the_stream_with_the_usual_message():
    async with _client(DownModel()) as client:
        events = _events(await client.post("/api/chat", json=QUESTION, headers=AS_A_STREAM))
    assert events[-1] == {"event": "error", "code": "unavailable", "message": UNAVAILABLE}
    assert "connection refused" not in json.dumps(events)


async def test_a_search_that_cannot_be_reached_ends_the_stream_with_the_usual_message():
    async with _client(ScriptedModel(), SearchFails(EmbeddingUnavailable("no route to host"))) as client:
        events = _events(await client.post("/api/chat", json=QUESTION, headers=AS_A_STREAM))
    assert events == [{"event": "stage", "stage": "searching"}, {"event": "error", "code": "unavailable", "message": UNAVAILABLE}]


class CutOffWhileWriting:
    async def stream(self, messages, tools):
        yield "Open the Wi-Fi settings and "
        raise ModelUnavailable("connection reset")


async def test_a_model_cut_off_while_writing_ends_the_stream_in_an_error_not_half_a_reply():
    async with _client(CutOffWhileWriting()) as client:
        events = _events(await client.post("/api/chat", json=QUESTION, headers=AS_A_STREAM))
    assert events[-1]["event"] == "error" and not any(event["event"] == "reply" for event in events)


class Faulty:
    async def stream(self, messages, tools):
        raise RuntimeError(f"cannot parse {SECRET_WORDS}")
        yield


async def test_an_unexpected_fault_ends_the_stream_plainly_and_its_message_is_not_sent_or_logged(caplog):
    async with _client(Faulty()) as client:
        response = await client.post("/api/chat", json=QUESTION, headers=AS_A_STREAM)
    assert _events(response)[-1] == {"event": "error", "code": "internal_error", "message": INTERNAL}
    assert SECRET_WORDS not in response.text and SECRET_WORDS not in caplog.text
    assert "unexpected RuntimeError on /api/chat" in caplog.text


# ---- The limit on requests in progress -------------------------------------------------------------

class HeldWhileWriting:
    """Writes its first words, then waits to be released."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.stopped = asyncio.Event()

    async def stream(self, messages, tools):
        try:
            yield "1. Forget "
            self.started.set()
            await self.release.wait()
            yield "the network.\n2. Join again."
            yield STEPS
        finally:
            self.stopped.set()

    async def complete(self, messages, tools) -> ModelReply:
        return FROM_THE_PAGE


async def test_a_stream_in_progress_counts_towards_the_limit_and_gives_its_place_back():
    model = HeldWhileWriting()
    async with _client(model, max_in_flight=1) as client:
        first = asyncio.ensure_future(client.post("/api/chat", json=QUESTION, headers=AS_A_STREAM))
        await model.started.wait()
        for headers in (AS_A_STREAM, {}):
            turned_away = await client.post("/api/chat", json=QUESTION, headers=headers)
            assert _is_error(turned_away, 503, "busy", BUSY) and turned_away.headers["retry-after"] == "5"
        model.release.set()
        assert _events(await first)[-1]["reply"] == WHOLE["reply"]
        model.started.clear()
        assert (await client.post("/api/chat", json=QUESTION, headers=AS_A_STREAM)).status_code == 200


async def test_a_stream_that_ends_in_an_error_gives_its_place_back():
    async with _client(DownModel(), max_in_flight=1) as client:
        last = [_events(await client.post("/api/chat", json=QUESTION, headers=AS_A_STREAM))[-1]["code"] for _ in range(3)]
    assert last == ["unavailable"] * 3


async def test_when_the_student_goes_away_the_work_stops_and_the_place_is_given_back():
    """Over a real connection, because going away is something only a real connection does."""
    import socket
    import threading
    import time

    import uvicorn

    from chat.web.app import create_app
    from fakes import RecordingTickets

    model = HeldWhileWriting()
    loop_of_the_service: list[asyncio.AbstractEventLoop] = []

    async def ready() -> None:
        loop_of_the_service.append(asyncio.get_running_loop())

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    app = create_app(model, FoundWifi(), RecordingTickets(), check_ready=ready, max_in_flight=1)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        while not server.started:
            time.sleep(0.02)
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10) as client:
            await client.get("/readyz")
            async with client.stream("POST", "/api/chat", json=QUESTION, headers=AS_A_STREAM) as response:
                async for line in response.aiter_lines():
                    if '"text"' in line:
                        break       # the first words have arrived; now leave
            # The model's events belong to the service's own loop, in the other thread.
            stopped = asyncio.run_coroutine_threadsafe(asyncio.wait_for(model.stopped.wait(), 5), loop_of_the_service[0])
            await asyncio.wrap_future(stopped)
            model.started.clear()
            deadline = time.monotonic() + 5
            while (await client.post("/api/chat", json=QUESTION)).status_code == 503 and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
            loop_of_the_service[0].call_soon_threadsafe(model.release.set)
            assert (await client.post("/api/chat", json=QUESTION)).status_code != 503
    finally:
        server.should_exit = True
        thread.join(timeout=5)


# ---- The limit on how long one reply may take ------------------------------------------------------

class NeverAnswers:
    async def stream(self, messages, tools):
        yield "Open the Wi-Fi "
        await asyncio.sleep(60)

    async def complete(self, messages, tools) -> ModelReply:
        await asyncio.sleep(60)


@pytest.mark.parametrize("headers", [AS_A_STREAM, {}], ids=["stream", "whole"])
async def test_a_reply_that_takes_too_long_is_given_up_on_in_both_forms_and_the_place_given_back(monkeypatch, headers):
    monkeypatch.setattr("chat.web.app.REPLY_SECONDS", 0.2)
    async with _client(NeverAnswers(), max_in_flight=1) as client:
        for _ in range(2):      # the second would be told "busy" if the first had kept its place
            response = await client.post("/api/chat", json=QUESTION, headers=headers)
            if headers:
                assert _events(response)[-1] == {"event": "error", "code": "unavailable", "message": UNAVAILABLE}
            else:
                assert _is_error(response, 503, "unavailable", UNAVAILABLE)
