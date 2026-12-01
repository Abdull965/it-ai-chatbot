"""The contract with the web page, read from the description the service publishes about itself.

The page is written against these names and limits. If one changes by accident, a test here fails
before the page does.
"""

import httpx
import pytest

from chat.conversation import MAX_MESSAGES, MAX_REPLY_CHARS
from chat.web.app import create_app
from chat.web.settings import Settings, SettingsError
from fakes import RecordingTickets, ScriptedModel


async def _description() -> dict:
    async def ready() -> None:
        return None

    app = create_app(ScriptedModel(), None, RecordingTickets(), check_ready=ready)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://chat.test") as client:
        return (await client.get("/api/openapi.json")).json()


async def test_the_three_addresses_and_their_methods():
    paths = (await _description())["paths"]
    assert {path: sorted(methods) for path, methods in paths.items()} == {
        "/api/chat": ["post"], "/api/tickets": ["post"], "/healthz": ["get"], "/readyz": ["get"]}


async def test_a_ticket_request_has_the_agreed_fields():
    schemas = (await _description())["components"]["schemas"]
    ticket = schemas["TicketRequest"]
    assert sorted(ticket["required"]) == ["contact_email", "handover", "include_conversation"] and ticket["additionalProperties"] is False
    assert ticket["properties"]["messages"]["maxItems"] == MAX_MESSAGES
    # The hand-over that comes back is checked against the same rules as the one that went out.
    assert ticket["properties"]["handover"]["$ref"].endswith("/OfferHandover")
    assert sorted(schemas["OfferHandover"]["required"]) == ["category", "problem_summary"] and schemas["OfferHandover"]["additionalProperties"] is False
    assert schemas["TicketResponse"]["required"] == ["reference"]


async def test_the_request_has_one_field_with_the_agreed_limits():
    schemas = (await _description())["components"]["schemas"]
    request, message = schemas["ChatRequest"], schemas["MessageIn"]
    assert request["required"] == ["messages"] and request["additionalProperties"] is False
    assert (request["properties"]["messages"]["minItems"], request["properties"]["messages"]["maxItems"]) == (1, MAX_MESSAGES)
    assert sorted(message["required"]) == ["role", "text"] and message["additionalProperties"] is False
    assert message["properties"]["role"]["enum"] == ["student", "assistant"]
    assert (message["properties"]["text"]["minLength"], message["properties"]["text"]["maxLength"]) == (1, MAX_REPLY_CHARS)


async def test_the_reply_and_the_error_have_the_agreed_fields():
    schemas = (await _description())["components"]["schemas"]
    assert sorted(schemas["ChatResponse"]["required"]) == ["basis", "handover", "reply", "sources"]
    # The page words its label under each reply from this value, so the four are part of the contract.
    assert schemas["ChatResponse"]["properties"]["basis"]["enum"] == ["library", "general", "mixed", "none"]
    assert sorted(schemas["SourceOut"]["required"]) == ["licence", "title", "url"]
    assert sorted(schemas["HandoverOut"]["required"]) == ["category", "problem_summary", "steps_tried"]
    assert sorted(schemas["ErrorResponse"]["required"]) == ["code", "message"]
    assert schemas["ErrorResponse"]["properties"]["code"]["enum"] == ["invalid_request", "too_large", "busy", "unavailable", "not_found", "internal_error"]


def test_settings_have_safe_defaults_and_need_only_the_database_address():
    settings = Settings.from_environment({"DATABASE_URL": "postgresql://example"})
    assert (settings.host, settings.port, settings.max_in_flight) == ("127.0.0.1", 8000, 8)
    assert settings.ollama_url == "http://127.0.0.1:11434" and settings.chat_model == "qwen3.5:27b"


def test_settings_are_read_from_the_environment():
    settings = Settings.from_environment({"DATABASE_URL": "postgresql://example", "CHAT_HOST": "0.0.0.0", "CHAT_PORT": "8080", "CHAT_MAX_IN_FLIGHT": "3", "OLLAMA_URL": "http://10.50.0.1:11434", "CHAT_MODEL": "other"})
    assert (settings.host, settings.port, settings.max_in_flight, settings.ollama_url, settings.chat_model) == ("0.0.0.0", 8080, 3, "http://10.50.0.1:11434", "other")


@pytest.mark.parametrize(("environment", "named"), [
    ({}, "DATABASE_URL"),
    ({"DATABASE_URL": ""}, "DATABASE_URL"),
    ({"DATABASE_URL": "x", "CHAT_PORT": "eighty"}, "CHAT_PORT"),
    ({"DATABASE_URL": "x", "CHAT_PORT": "0"}, "CHAT_PORT"),
    ({"DATABASE_URL": "x", "CHAT_PORT": "70000"}, "CHAT_PORT"),
    ({"DATABASE_URL": "x", "CHAT_MAX_IN_FLIGHT": "-1"}, "CHAT_MAX_IN_FLIGHT"),
])
def test_a_missing_or_unusable_setting_is_named_in_the_error(environment, named):
    with pytest.raises(SettingsError, match=named):
        Settings.from_environment(environment)
