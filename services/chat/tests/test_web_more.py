"""More tests of the HTTP layer, from testing: hostile input, the size limit at its edges, the
in-flight limit under cancellation, the headers and error shape on every kind of response, and start-up.
"""

import asyncio
import json
import logging

import httpx
import pytest

from chat.conversation import MAX_MESSAGE_CHARS, MAX_MESSAGES, Passage
from chat.knowledge.store import StoreUnavailable
from chat.llm.base import ModelReply
from chat.retrieval import SearchResult
from chat.web import __main__ as entry
from chat.web.app import MAX_BODY_BYTES, UNAVAILABLE, create_app
from fakes import DownModel, RecordingTickets, ScriptedModel, second_reading

WIFI = Passage("Connect to Wi-Fi", "https://example.test/wifi", "Forget the network, then join again.", "CC BY-SA 3.0")
STEPS = ModelReply(text="1. Forget the network.\n2. Join again.")
QUESTION = {"messages": [{"role": "student", "text": "I can't connect to eduroam."}]}
GOOD = json.dumps(QUESTION).encode()
JSON = {"content-type": "application/json"}
MARKER = "quokka-lantern-93"     # stands for something a student typed


class FoundWifi:
    async def search(self, query: str) -> SearchResult:
        return SearchResult(passages=[WIFI], nearest_distance=0.3)


class AlwaysSteps:
    """A model that can be asked any number of times."""

    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, messages, tools) -> ModelReply:
        self.calls += 1
        return STEPS


class HeldModel:
    """Answers only when released, and counts how many requests reached it."""

    def __init__(self) -> None:
        self.started = 0
        self.release = asyncio.Event()

    async def complete(self, messages, tools) -> ModelReply:
        self.started += 1
        await self.release.wait()
        return STEPS


async def _ready() -> None:
    return None


def _client(model, search=None, **options) -> httpx.AsyncClient:
    app = create_app(model, search or FoundWifi(), RecordingTickets(), check_ready=options.pop("check_ready", _ready), **options)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://chat.test")


def _padded_to(size: int) -> bytes:
    """A valid request padded with spaces to exactly `size` bytes."""
    body = GOOD[:-1] + b" " * (size - len(GOOD)) + b"}"
    assert len(body) == size
    return body


async def _until(condition) -> None:
    for _ in range(500):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached")


# --- hostile and malformed bodies -------------------------------------------------------------------

HOSTILE = {
    "deeply nested arrays": b'{"messages":' + b"[" * 50_000 + b"]" * 50_000 + b"}",
    "deeply nested object in a message": b'{"messages":[{"role":"student","text":"hi","x":' + b'{"a":' * 5000 + b"1" + b"}" * 5000 + b"}]}",
    "a 5,000-digit number as text": b'{"messages":[{"role":"student","text":' + b"9" * 5000 + b"}]}",
    "NaN as text": b'{"messages":[{"role":"student","text":NaN}]}',
    "a raw NUL byte inside a string": b'{"messages":[{"role":"student","text":"a\x00b"}]}',
    "invalid UTF-8 inside a string": b'{"messages":[{"role":"student","text":"a\xc3\x28b"}]}',
    "half of an emoji (lone surrogate)": b'{"messages":[{"role":"student","text":"hi \\ud83d"}]}',
    "null messages": b'{"messages":null}',
    "null text": b'{"messages":[{"role":"student","text":null}]}',
    "text as a list": b'{"messages":[{"role":"student","text":["hi"]}]}',
    "role as a number": b'{"messages":[{"role":1,"text":"hi"}]}',
    "a 150,000-character role": b'{"messages":[{"role":"' + b"s" * 150_000 + b'","text":"hi"}]}',
    "messages as an object": b'{"messages":{"role":"student","text":"hi"}}',
    "an extra field inside a message": b'{"messages":[{"role":"student","text":"hi","id":1}]}',
    "a top-level array": b"[]",
    "an empty body": b"",
}


@pytest.mark.parametrize("body", HOSTILE.values(), ids=HOSTILE.keys())
async def test_hostile_json_is_refused_with_the_error_shape_and_never_reaches_the_model(body):
    model = AlwaysSteps()
    async with _client(model) as client:
        response = await client.post("/api/chat", content=body, headers=JSON)
    assert response.status_code in (400, 422)
    assert response.json()["code"] == "invalid_request" and set(response.json()) == {"code", "message"}
    assert response.headers["cache-control"] == "no-store" and model.calls == 0


@pytest.mark.parametrize("content_type", [None, "text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"])
async def test_a_body_that_is_not_sent_as_json_is_refused(content_type):
    model = AlwaysSteps()
    headers = {} if content_type is None else {"content-type": content_type}
    async with _client(model) as client:
        response = await client.post("/api/chat", content=GOOD, headers=headers)
    assert response.status_code == 422 and response.json()["code"] == "invalid_request" and model.calls == 0


async def test_a_form_encoded_body_is_refused():
    async with _client(AlwaysSteps()) as client:
        response = await client.post("/api/chat", data={"messages": "hello"})
    assert response.status_code == 422 and response.json()["code"] == "invalid_request"


# --- the size limit at its edges --------------------------------------------------------------------

async def test_a_body_of_exactly_the_limit_is_accepted_and_one_byte_more_is_refused():
    async with _client(AlwaysSteps()) as client:
        at_limit = await client.post("/api/chat", content=_padded_to(MAX_BODY_BYTES), headers=JSON)
        over = await client.post("/api/chat", content=_padded_to(MAX_BODY_BYTES + 1), headers=JSON)
    assert at_limit.status_code == 200
    assert over.status_code == 413 and over.json()["code"] == "too_large"


async def _send_raw(app, headers: list[tuple[bytes, bytes]], pieces: list[bytes]) -> list[dict]:
    """Drive the application directly, so the declared size can be a lie."""
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
             "path": "/api/chat", "raw_path": b"/api/chat", "query_string": b"", "root_path": "",
             "headers": [(b"content-type", b"application/json"), *headers], "client": ("127.0.0.1", 1), "server": ("chat.test", 80)}
    queue = [{"type": "http.request", "body": piece, "more_body": i < len(pieces) - 1} for i, piece in enumerate(pieces)]
    sent: list[dict] = []

    async def receive():
        return queue.pop(0) if queue else {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    return sent


@pytest.mark.parametrize("declared", [b"10", b"-1", b"abc"], ids=["too small", "negative", "not a number"])
async def test_a_body_larger_than_its_declared_size_is_still_refused(declared):
    model = AlwaysSteps()
    app = create_app(model, FoundWifi(), RecordingTickets(), check_ready=_ready)
    sent = await _send_raw(app, [(b"content-length", declared)], [b" " * 50_000] * (MAX_BODY_BYTES // 50_000 + 1) + [GOOD])
    starts = [message for message in sent if message["type"] == "http.response.start"]
    assert [start["status"] for start in starts] == [413]      # one answer only, and it is 413
    assert json.loads(b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body"))["code"] == "too_large"
    assert model.calls == 0


# --- the limit on requests in progress --------------------------------------------------------------

async def test_exactly_the_limit_is_accepted_and_the_next_request_is_told_busy_while_they_run():
    model = HeldModel()
    async with _client(model, max_in_flight=3) as client:
        running = [asyncio.ensure_future(client.post("/api/chat", json=QUESTION)) for _ in range(3)]
        await _until(lambda: model.started == 3)
        try:
            # Answered while the three are still held. If it were let in, it would wait on the model for good.
            extra = await asyncio.wait_for(client.post("/api/chat", json=QUESTION), timeout=5)
        finally:
            model.release.set()
        finished = await asyncio.gather(*running)
    assert extra.status_code == 503 and extra.json()["code"] == "busy" and extra.headers["retry-after"] == "5"
    assert [response.status_code for response in finished] == [200, 200, 200]


async def test_requests_cancelled_while_in_progress_give_their_places_back():
    # A student closing the page mid-answer can cancel the request; its place must not be lost for good.
    model = HeldModel()
    async with _client(model, max_in_flight=2) as client:
        running = [asyncio.ensure_future(client.post("/api/chat", json=QUESTION)) for _ in range(2)]
        await _until(lambda: model.started == 2)
        for request in running:
            request.cancel()
        await asyncio.gather(*running, return_exceptions=True)
        model.release.set()
        after = [await client.post("/api/chat", json=QUESTION) for _ in range(2)]
    assert [response.status_code for response in after] == [200, 200]


# --- headers and error shape on every kind of response ----------------------------------------------

async def _not_ready() -> None:
    raise StoreUnavailable("connection refused")


async def _broken_ready() -> None:
    raise RuntimeError("bug")


class _SearchFails:
    def __init__(self, error: Exception) -> None:
        self._error = error

    async def search(self, query: str) -> SearchResult:
        raise self._error


async def _every_kind_of_response() -> dict[str, httpx.Response]:
    responses = {}
    async with _client(AlwaysSteps()) as client:
        responses["answer"] = await client.post("/api/chat", json=QUESTION)
        responses["health"] = await client.get("/healthz")
        responses["ready"] = await client.get("/readyz")
        responses["contract"] = await client.get("/api/openapi.json")
        responses["not found"] = await client.get("/nothing")
        responses["wrong method"] = await client.put("/healthz")
        responses["invalid"] = await client.post("/api/chat", json={})
        responses["unreadable bytes"] = await client.post("/api/chat", content=b"\xff\xfe", headers=JSON)
        responses["too large (declared)"] = await client.post("/api/chat", content=b" " * (MAX_BODY_BYTES + 1), headers=JSON)
    async with _client(DownModel()) as client:
        responses["model down"] = await client.post("/api/chat", json=QUESTION)
    async with _client(AlwaysSteps(), check_ready=_not_ready) as client:
        responses["database down (readyz)"] = await client.get("/readyz")
    async with _client(AlwaysSteps(), check_ready=_broken_ready) as client:
        responses["readiness check bug"] = await client.get("/readyz")
    async with _client(AlwaysSteps(), _SearchFails(KeyError("x"))) as client:
        responses["unexpected error"] = await client.post("/api/chat", json=QUESTION)
    return responses


async def test_every_kind_of_response_says_it_must_not_be_cached():
    for name, response in (await _every_kind_of_response()).items():
        assert response.headers.get("cache-control") == "no-store", name
        assert response.headers.get("x-content-type-options") == "nosniff", name


async def test_every_failure_has_exactly_code_and_message():
    for name, response in (await _every_kind_of_response()).items():
        if response.status_code >= 400:
            assert set(response.json()) == {"code", "message"}, name


async def test_readiness_failure_tells_the_caller_when_to_try_again():
    async with _client(AlwaysSteps(), check_ready=_not_ready) as client:
        response = await client.get("/readyz")
    assert response.status_code == 503 and response.json() == {"code": "unavailable", "message": UNAVAILABLE}
    assert response.headers["retry-after"] == "30"


async def test_a_bug_in_the_readiness_check_is_a_plain_500_not_a_crash():
    async with _client(AlwaysSteps(), check_ready=_broken_ready) as client:
        response = await client.get("/readyz")
    assert response.status_code == 500 and response.json()["code"] == "internal_error"


# --- nothing a student typed in the log ----------------------------------------------------------------

LOGGED_PATHS = {
    "too long": {"messages": [{"role": "student", "text": MARKER * 200}]},
    "unknown sender": {"messages": [{"role": MARKER, "text": "hi"}]},
    "unknown field": {"messages": [{"role": "student", "text": "hi"}], MARKER: 1},
    "text of the wrong type": {"messages": [{"role": "student", "text": [MARKER]}]},
    "assistant last": {"messages": [{"role": "student", "text": MARKER}, {"role": "assistant", "text": MARKER}]},
    "too many messages": {"messages": [{"role": "student", "text": MARKER}] * (MAX_MESSAGES + 1)},
}


@pytest.mark.parametrize("body", LOGGED_PATHS.values(), ids=LOGGED_PATHS.keys())
async def test_refused_requests_do_not_put_what_the_student_typed_in_the_log(body, caplog):
    with caplog.at_level(logging.DEBUG):
        async with _client(AlwaysSteps()) as client:
            response = await client.post("/api/chat", json=body)
    assert response.status_code == 422
    assert MARKER not in caplog.text and MARKER not in response.text


async def test_unreadable_json_does_not_put_what_the_student_typed_in_the_log(caplog):
    with caplog.at_level(logging.DEBUG):
        async with _client(AlwaysSteps()) as client:
            response = await client.post("/api/chat", content=b'{"messages": [{"role": "student", "text": "' + MARKER.encode(), headers=JSON)
            too_large = await client.post("/api/chat", content=MARKER.encode() * (MAX_BODY_BYTES // len(MARKER) + 1), headers=JSON)
    assert response.status_code == 422 and too_large.status_code == 413
    assert MARKER not in caplog.text


# --- start-up ------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("environment", "named"), [({}, "DATABASE_URL"), ({"DATABASE_URL": "postgresql://x", "CHAT_PORT": "80a"}, "CHAT_PORT")])
def test_start_up_with_an_unusable_setting_stops_with_a_message_naming_it(environment, named, monkeypatch):
    for name in ("DATABASE_URL", "CHAT_PORT", "CHAT_HOST", "CHAT_MAX_IN_FLIGHT"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as stopped:
        entry.main()
    # sys.exit with a message: the message goes to stderr and the exit code is 1.
    assert isinstance(stopped.value.code, str) and stopped.value.code.startswith("The chat service could not start.") and named in stopped.value.code


# --- defects found on 2026-11-24 -----------------------------------------------------------------------

async def test_a_long_reply_from_the_service_can_be_sent_back_with_the_next_message():
    # qwen3.5:27b gave a 2,028-character reply on 2026-11-23 (end-to-end-qwen3.5-27b-run3-2026-11-23-221107.json).
    long_reply = ModelReply(text="Try these steps. " * 120)
    async with _client(ScriptedModel(long_reply, second_reading(1), STEPS, second_reading(1))) as client:
        first = await client.post("/api/chat", json=QUESTION)
        follow_up = {"messages": [*QUESTION["messages"], {"role": "assistant", "text": first.json()["reply"]}, {"role": "student", "text": "That did not help."}]}
        second = await client.post("/api/chat", json=follow_up)
    assert first.status_code == 200
    assert second.status_code == 200


async def test_the_largest_allowed_conversation_fits_when_the_json_escapes_non_ascii_characters():
    biggest = {"messages": [{"role": "student", "text": "é" * MAX_MESSAGE_CHARS}] * MAX_MESSAGES}
    async with _client(AlwaysSteps()) as client:
        response = await client.post("/api/chat", content=json.dumps(biggest).encode(), headers=JSON)    # ensure_ascii, as Python sends it
    assert response.status_code == 200


async def test_a_wrong_method_answer_says_which_methods_are_allowed():
    async with _client(AlwaysSteps()) as client:
        response = await client.get("/api/chat")
    assert response.status_code == 405 and response.headers.get("allow") == "POST"


async def test_an_unexpected_error_that_quotes_the_students_words_does_not_put_them_in_the_log(caplog):
    class QuotesItsInput:
        async def search(self, query: str) -> SearchResult:
            raise ValueError(f"could not search for {query!r}")

    with caplog.at_level(logging.DEBUG):
        async with _client(AlwaysSteps(), QuotesItsInput()) as client:
            response = await client.post("/api/chat", json={"messages": [{"role": "student", "text": f"my code is {MARKER}"}]})
    assert response.status_code == 500
    assert MARKER not in caplog.text
