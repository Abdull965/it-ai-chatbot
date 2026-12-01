"""How the chat page is served, checked without a browser. What the page does is in tests/browser/."""

import re
from pathlib import Path

import httpx
import pytest

import chat.web.__main__ as service
from chat.conversation import MAX_MESSAGE_CHARS, MAX_MESSAGES
from chat.runtime import run
from chat.tickets.ticket import MAX_EMAIL_CHARS
from chat.page_check import CheckedSearch
from chat.web.app import create_app
from chat.web.settings import Settings
from fakes import RecordingTickets, ScriptedModel

STATIC = Path(__file__).parents[1] / "src" / "chat" / "web" / "static"


async def _get(path: str) -> httpx.Response:
    async def ready() -> None:
        return None

    app = create_app(ScriptedModel(), None, RecordingTickets(), check_ready=ready)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://chat.test") as client:
        return await client.get(path)


async def test_the_page_is_served_at_the_root_with_the_headers_that_lock_it_down():
    response = await _get("/")
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/html")
    assert "<title>IT Help Assistant (pilot)</title>" in response.text
    policy = response.headers["content-security-policy"]
    assert "default-src 'none'" in policy and "script-src 'self'" in policy and "frame-ancestors 'none'" in policy
    assert "unsafe" not in policy and "*" not in policy
    assert response.headers["referrer-policy"] == "no-referrer" and response.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize(("name", "kind"), [("main.js", "javascript"), ("api.js", "javascript"), ("render.js", "javascript"), ("chat.css", "text/css"), ("favicon.svg", "image/svg+xml")])
async def test_each_file_of_the_page_is_served_as_the_right_kind(name, kind):
    response = await _get(f"/static/{name}")
    assert response.status_code == 200 and kind in response.headers["content-type"]
    assert "content-security-policy" in response.headers


@pytest.mark.parametrize("path", ["/static/nothing.js", "/static/../app.py", "/static/%2e%2e/app.py", "/static/..%5capp.py", "/static/", "/index.html", "/static"])
async def test_nothing_outside_the_pages_own_files_can_be_fetched(path):
    response = await _get(path)
    assert response.status_code == 404 and response.json()["code"] == "not_found"
    assert "create_app" not in response.text


def test_the_page_uses_nothing_from_any_other_site():
    # No fonts, scripts, styles or images from elsewhere: the policy would block them, and the page
    # must work on a network that can reach only this service.
    for file in STATIC.iterdir():
        text = file.read_text(encoding="utf-8")
        outside = [address for address in re.findall(r"https?://[\w-]+[^\s\"')]*", text) if "www.w3.org" not in address]
        assert outside == [], f"{file.name} refers to {outside}"


def test_the_page_never_builds_html_from_text():
    for script in STATIC.glob("*.js"):
        text = script.read_text(encoding="utf-8")
        for risky in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "localStorage", "sessionStorage", "document.cookie"):
            assert risky not in text, f"{script.name} uses {risky}"


def test_the_limits_written_into_the_page_match_the_service():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    script = (STATIC / "main.js").read_text(encoding="utf-8")
    assert f'maxlength="{MAX_MESSAGE_CHARS}"' in page
    assert f"const MAX_MESSAGES = {MAX_MESSAGES};" in script
    assert f"email.maxLength = {MAX_EMAIL_CHARS};" in (STATIC / "handover.js").read_text(encoding="utf-8")


def test_the_web_server_is_started_without_its_request_log(monkeypatch):
    # That log would record every visitor's network address. Nothing else checks the setting, so
    # removing it would go unnoticed (testing, second pass, 2026-11-24).
    started = {}

    class RecordingServer:
        def __init__(self, config) -> None:
            started["config"] = config

        async def serve(self) -> None:
            return None

    class NoDatabase:
        def __init__(self, url) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *details) -> None:
            return None

        async def count(self):
            return 0, 0

    class NoTickets:
        def __init__(self, database) -> None:
            pass

        async def create_table(self) -> None:
            return None

    monkeypatch.setattr(service.uvicorn, "Server", RecordingServer)
    monkeypatch.setattr(service, "PostgresStore", NoDatabase)
    monkeypatch.setattr(service, "PostgresTickets", NoTickets)
    build_app = service.create_app

    def noting_the_search(model, search, *rest, **options):
        started["search"] = search
        return build_app(model, search, *rest, **options)

    monkeypatch.setattr(service, "create_app", noting_the_search)
    run(service.serve(Settings.from_environment({"DATABASE_URL": "postgresql://example"})))
    config = started["config"]
    assert config.access_log is False and config.server_header is False and config.host == "127.0.0.1"
    # The search the service runs with is the checked one; taking the wrapper out would otherwise pass every test.
    assert isinstance(started["search"], CheckedSearch)
