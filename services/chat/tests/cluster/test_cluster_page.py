"""The chat page as served by the cluster, in a real (headless) Chromium.

Opt-in: runs only when CHAT_CLUSTER_ENTRY is set to the entry point's address (10.50.0.200), so the
ordinary test run on a PC without the cluster is not affected:

    $env:CHAT_CLUSTER_ENTRY = '10.50.0.200'; .venv\\Scripts\\python.exe -m pytest -q tests/cluster

chat.eam.test is pointed at the entry point inside the browser only (no hosts file change). The browser
does not trust our private CA (that would need a change to the Windows certificate store), so
certificate errors are ignored here; the certificate itself is checked with curl by
infra/tests/Test-ChatService.ps1.

The second test was written before the cluster could reach the AI model. It expects a question to be
refused with a 503 and to end in the page's own "not available" notice, with the student's text put
back in the box and nothing broken. That holds only while the model cannot be reached from the
cluster; once it can (infra/host/01-open-model-to-cluster.ps1), the question is answered instead.
"""

import os

import pytest
from playwright.sync_api import sync_playwright

ENTRY = os.environ.get("CHAT_CLUSTER_ENTRY")
SITE = "https://chat.eam.test/"

pytestmark = pytest.mark.skipif(not ENTRY, reason="CHAT_CLUSTER_ENTRY is not set")


@pytest.fixture()
def page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=[f"--host-resolver-rules=MAP chat.eam.test {ENTRY}"])
        context = browser.new_context(ignore_https_errors=True)
        page = context.new_page()
        page.errors = []
        page.on("pageerror", lambda error: page.errors.append(str(error)))
        page.on("console", lambda message: message.type == "error" and page.errors.append(message.text))
        yield page
        browser.close()


def test_page_loads_from_the_cluster(page):
    response = page.goto(SITE)
    assert response.status == 200
    assert page.title() == "IT Help Assistant (pilot)"
    assert page.locator("#send").is_enabled()
    assert page.errors == []


def test_a_question_without_the_model_shows_not_available_and_keeps_the_text(page):
    page.goto(SITE)
    question = "my wifi keeps dropping out"
    page.fill("#message", question)
    with page.expect_response(lambda r: r.url.endswith("/api/chat"), timeout=20_000) as answer:
        page.click("#send")
    assert answer.value.status == 503
    notice = page.locator("#messages > .notice")
    notice.wait_for(timeout=10_000)
    assert "not available" in notice.inner_text()
    # Not hanging: the button is usable again, the waiting text is gone, and the question is back in the box.
    assert page.locator("#send").is_enabled()
    assert page.locator("#status").inner_text() == ""
    assert page.input_value("#message") == question
    assert page.locator("#messages .as-typed").count() == 0
    # The CSP must not have blocked any of the page's own scripts or styles.
    assert [e for e in page.errors if "503" not in e] == []
