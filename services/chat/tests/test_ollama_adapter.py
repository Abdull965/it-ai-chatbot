"""The Ollama adapter, tested against a fake HTTP server (httpx.MockTransport). Added in testing on 2026-11-23."""

import json

import httpx
import pytest

from chat.conversation import Message, Passage
from chat.decide import decide
from chat.llm.base import ModelReply, ModelUnavailable
from chat.llm.ollama import OllamaModel

MESSAGES = [{"role": "user", "content": "hi"}]


def _model(handler) -> tuple[OllamaModel, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    model = OllamaModel("http://ollama.test", "qwen-test", context_tokens=4096)
    model._client = httpx.AsyncClient(base_url="http://ollama.test", transport=httpx.MockTransport(record))
    return model, seen


async def test_the_request_fixes_temperature_thinking_and_context():
    model, seen = _model(lambda r: httpx.Response(200, json={"message": {"content": "ok"}}))
    await model.complete(MESSAGES, [])
    body = json.loads(seen[0].content)
    assert body["model"] == "qwen-test" and body["stream"] is False and body["think"] is False
    assert body["options"] == {"temperature": 0, "num_ctx": 4096, "num_predict": 700}


async def test_text_is_trimmed():
    model, _ = _model(lambda r: httpx.Response(200, json={"message": {"content": "  1. Forget the network.\n"}}))
    assert (await model.complete(MESSAGES, [])).text == "1. Forget the network."


async def test_arguments_sent_as_json_text_are_read():
    call = {"function": {"name": "search_help_pages", "arguments": '{"query": "vpn"}'}}
    model, _ = _model(lambda r: httpx.Response(200, json={"message": {"content": "", "tool_calls": [call]}}))
    reply = await model.complete(MESSAGES, [])
    assert reply.tool_calls[0].name == "search_help_pages" and reply.tool_calls[0].arguments == {"query": "vpn"}


@pytest.mark.parametrize("arguments", ["{not json", "[1, 2]", None, 42])
async def test_unreadable_arguments_become_empty_and_are_then_rejected(arguments):
    call = {"function": {"name": "search_help_pages", "arguments": arguments}}
    responses = iter([{"message": {"tool_calls": [call]}}, {"message": {"content": "Which device?"}}])
    model, seen = _model(lambda r: httpx.Response(200, json=next(responses)))
    # ToolCall.arguments promises a dict, whatever the model sent.
    probe, _ = _model(lambda r: httpx.Response(200, json={"message": {"tool_calls": [call]}}))
    assert (await probe.complete(MESSAGES, [])).tool_calls[0].arguments == {}
    # A passage is supplied because a reply in words is only allowed when there is something to answer from.
    decision = await decide(model, [Message("student", "vpn help")], [Passage("VPN", "https://example.test/vpn", "Install the client.")])
    # The empty arguments fail the check, the model is told, and its second answer is used.
    assert decision.needed_repair and decision.reply.text == "Which device?" and len(seen) == 2


async def test_a_server_error_is_retried_once_then_reported():
    model, seen = _model(lambda r: httpx.Response(500))
    with pytest.raises(ModelUnavailable):
        await model.complete(MESSAGES, [])
    assert len(seen) == 2


async def test_a_single_server_error_is_hidden_by_the_retry():
    responses = iter([httpx.Response(503), httpx.Response(200, json={"message": {"content": "ok"}})])
    model, seen = _model(lambda r: next(responses))
    assert (await model.complete(MESSAGES, [])).text == "ok" and len(seen) == 2


async def test_a_rejected_request_is_not_retried():
    model, seen = _model(lambda r: httpx.Response(400, json={"error": "bad"}))
    with pytest.raises(ModelUnavailable):
        await model.complete(MESSAGES, [])
    assert len(seen) == 1


async def test_a_timeout_is_reported_as_unavailable():
    def slow(request):
        raise httpx.ReadTimeout("timed out", request=request)

    model, seen = _model(slow)
    with pytest.raises(ModelUnavailable):
        await model.complete(MESSAGES, [])
    assert len(seen) == 2


async def test_a_body_that_is_not_json_is_reported_as_unavailable():
    model, _ = _model(lambda r: httpx.Response(200, content=b"<html>proxy error</html>"))
    with pytest.raises(ModelUnavailable):
        await model.complete(MESSAGES, [])


async def test_a_reply_with_no_message_is_empty_not_a_crash():
    model, _ = _model(lambda r: httpx.Response(200, json={"done": True}))
    reply = await model.complete(MESSAGES, [])
    assert reply.text == "" and reply.tool_calls == []


async def test_text_that_cannot_be_encoded_is_reported_as_unavailable():
    model, _ = _model(lambda r: httpx.Response(200, json={"message": {"content": "ok"}}))
    with pytest.raises(ModelUnavailable):
        await model.complete([{"role": "user", "content": json.loads(r'"\ud800"')}], [])


async def test_a_model_server_that_cannot_be_reached_is_given_up_on_quickly_but_a_slow_answer_is_waited_for():
    """Regression, 2026-11-25: in the cluster the model was behind a firewall and a question waited a full minute."""
    from chat.embedding import OllamaEmbedder

    for client in (OllamaModel("http://ollama.test", "qwen-test")._client, OllamaEmbedder("http://ollama.test")._client):
        assert client.timeout.connect == 5.0 and client.timeout.read == 60.0


async def test_a_connection_that_times_out_is_reported_as_the_model_being_unavailable():
    def no_answer(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("no route", request=request)

    model, _ = _model(no_answer)
    with pytest.raises(ModelUnavailable):
        await model.complete(MESSAGES, [])


# ---- A reply read as it is written (added 2026-11-29) ----------------------------------------------

DONE = {"message": {"content": ""}, "done": True}


def _lines(*parts: dict) -> bytes:
    return "".join(json.dumps(part) + "\n" for part in parts).encode()


async def _parts(model: OllamaModel, tools=()) -> list:
    return [part async for part in model.stream(MESSAGES, list(tools))]


async def test_a_streamed_reply_gives_each_piece_as_it_comes_and_then_the_whole_reply():
    body = _lines({"message": {"content": " 1. Forget"}}, {"message": {"content": " the network.\n"}}, {"message": {"content": ""}, "done": True})
    model, seen = _model(lambda r: httpx.Response(200, content=body))
    *pieces, whole = await _parts(model)
    assert pieces == [" 1. Forget", " the network.\n"]
    assert whole.text == "1. Forget the network." and whole.tool_calls == []
    sent = json.loads(seen[0].content)
    assert sent["stream"] is True and sent["think"] is False and sent["options"]["temperature"] == 0


async def test_a_tool_request_in_a_streamed_reply_is_in_the_whole_reply():
    call = {"function": {"name": "search_help_pages", "arguments": {"query": "vpn"}}}
    model, _ = _model(lambda r: httpx.Response(200, content=_lines({"message": {"content": "", "tool_calls": [call]}}, DONE)))
    (whole,) = await _parts(model)
    assert whole.text == "" and whole.tool_calls[0].name == "search_help_pages" and whole.tool_calls[0].arguments == {"query": "vpn"}


@pytest.mark.parametrize("answer", [
    httpx.Response(500, text="model crashed"),
    httpx.Response(404, json={"error": "model not found"}),
    httpx.Response(200, content=b'{"message": {"content": "Open "}}\n{not json\n'),
    # The model crashing part way through: the server says so in a line of the reply.
    httpx.Response(200, content=_lines({"message": {"content": "Open the "}}, {"error": "llama runner process has terminated"})),
    # The connection closing early: the words so far, and no closing line.
    httpx.Response(200, content=_lines({"message": {"content": "Open the "}}, {"message": {"content": "Wi-Fi"}})),
    httpx.Response(200, content=b""),
])
async def test_a_stream_that_fails_or_cannot_be_read_is_a_model_that_cannot_be_reached(answer):
    model, _ = _model(lambda r: answer)
    with pytest.raises(ModelUnavailable):
        await _parts(model)


async def test_a_stream_that_cannot_connect_is_a_model_that_cannot_be_reached():
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    model, _ = _model(refuse)
    with pytest.raises(ModelUnavailable):
        await _parts(model)


@pytest.mark.parametrize("line", [b"[1, 2]\n", b'"text"\n', b'{"message": null}\n', b"\n"])
async def test_a_line_of_the_stream_that_is_not_a_message_is_passed_over(line):
    model, _ = _model(lambda r: httpx.Response(200, content=line + _lines({"message": {"content": "ok"}}, DONE)))
    assert (await _parts(model))[-1].text == "ok"


async def test_a_stream_that_fails_before_any_words_is_tried_once_more():
    answers = iter([httpx.Response(500, text="busy"), httpx.Response(200, content=_lines({"message": {"content": "ok"}}, DONE))])
    model, seen = _model(lambda r: next(answers))
    assert await _parts(model) == ["ok", ModelReply(text="ok")] and len(seen) == 2


async def test_a_stream_that_fails_twice_or_is_refused_is_not_tried_a_third_time():
    model, seen = _model(lambda r: httpx.Response(500, text="busy"))
    with pytest.raises(ModelUnavailable):
        await _parts(model)
    refused, seen_refused = _model(lambda r: httpx.Response(400, json={"error": "bad request"}))
    with pytest.raises(ModelUnavailable):
        await _parts(refused)
    assert len(seen) == 2 and len(seen_refused) == 1


class BreaksAfterTheFirstWords(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield _lines({"message": {"content": "Open the "}})
        raise httpx.ReadError("connection reset")


async def test_a_stream_that_fails_after_words_were_passed_on_is_not_sent_again():
    model, seen = _model(lambda r: httpx.Response(200, stream=BreaksAfterTheFirstWords()))
    given = []
    with pytest.raises(ModelUnavailable):
        async for part in model.stream(MESSAGES, []):
            given.append(part)
    # The words cannot be taken back and sent again, so there is no second try.
    assert given == ["Open the "] and len(seen) == 1
