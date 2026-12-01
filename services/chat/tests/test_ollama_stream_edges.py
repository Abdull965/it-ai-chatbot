"""The Ollama adapter's stream (llm/ollama.py) given what a misbehaving model server can send.

Against a fake HTTP server, as test_ollama_adapter.py. Added in testing on 2026-11-29.
"""

import json

import httpx
import pytest

from chat.llm.base import ModelUnavailable
from chat.llm.ollama import OllamaModel

MESSAGES = [{"role": "user", "content": "hi"}]


def _model(body: bytes) -> OllamaModel:
    model = OllamaModel("http://ollama.test", "qwen-test", context_tokens=4096)
    model._client = httpx.AsyncClient(base_url="http://ollama.test", transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body)))
    return model


def _lines(*parts) -> bytes:
    return "".join((part if isinstance(part, str) else json.dumps(part)) + "\n" for part in parts).encode()


async def _parts(model: OllamaModel) -> list:
    return [part async for part in model.stream(MESSAGES, [])]


async def test_many_tiny_pieces_and_empty_ones_add_up_to_the_reply():
    pieces = [{"message": {"content": c}} for c in "Join again."] + [{"message": {"content": ""}}, {"done": True}]
    *text, whole = await _parts(_model(_lines(*pieces)))
    assert "".join(text) == "Join again." == whole.text and "" not in text


async def test_a_tool_request_after_text_is_kept_with_the_text():
    call = {"function": {"name": "search_help_pages", "arguments": '{"query": "vpn"}'}}
    *text, whole = await _parts(_model(_lines({"message": {"content": "Let me look."}}, {"message": {"tool_calls": [call]}}, {"done": True})))
    assert text == ["Let me look."] and whole.tool_calls[0].arguments == {"query": "vpn"}


# Ollama reports a failure part way through a streamed reply as a line {"error": "..."} and then
# closes the stream. The adapter passes over that line, so the half-written reply is returned as if
# it were finished, and the service gives the student a reply cut off mid-sentence.
async def test_an_error_reported_part_way_through_the_stream_is_a_model_that_cannot_be_reached():
    body = _lines({"message": {"content": "First, open the"}}, {"error": "an error was encountered while running the model"})
    with pytest.raises(ModelUnavailable):
        await _parts(_model(body))


async def test_a_stream_that_stops_without_saying_it_is_done_is_not_a_finished_reply():
    with pytest.raises(ModelUnavailable):
        await _parts(_model(_lines({"message": {"content": "First, open the"}})))


# A line whose "message" or "content" is the wrong type is a fault of the model server, so it should
# end as "the model cannot be reached", not as an unexpected fault in our own code.
@pytest.mark.parametrize("line", [
    {"message": "Open Settings"},
    {"message": {"content": 5}},
    {"message": {"tool_calls": ["search"]}},
    {"message": {"tool_calls": [{"function": "search"}]}},
])
async def test_a_wrongly_typed_line_is_a_model_that_cannot_be_reached_or_passed_over(line):
    try:
        await _parts(_model(_lines(line, {"message": {"content": "ok"}}, {"done": True})))
    except ModelUnavailable:
        pass
