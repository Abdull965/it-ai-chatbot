"""The line under a reply that says what it rests on: the help library, general IT knowledge, both, or neither.

The service decides which (second_reading.py) and sends it as `basis`. These tests check what the page
does with each value, first through the real service and then with exact bodies given to the page by
intercepting /api/chat (page.route), for the values the service would never send.
"""

import json
import re

import pytest
from playwright.sync_api import Page, expect

from test_chat_page_accessibility import AA_NORMAL_TEXT, CONTRAST

ASSISTANT = ".message.assistant"
BASIS = f"{ASSISTANT} .basis"
SOURCES = f"{ASSISTANT} .sources"
LIBRARY = "Judged to be from the help library. The pages are listed below, so you can check."
MIXED = "Partly from the help library, partly from general IT knowledge that was not checked against it."
GENERAL = "From general IT knowledge, not checked against the help library. Treat it as a suggestion."
WIFI = {"title": "Connect to Wi-Fi", "url": "https://help.example.test/wifi", "licence": "CC BY-SA 3.0"}
# WCAG 2.1 level AA for things that are not text, such as the coloured edge beside the line.
AA_NOT_TEXT = 3

# The words that get each kind of reply from the stand-in model (conftest.py), and what the page should say.
FROM_THE_SERVICE = {
    "library": ("my wifi will not connect", LIBRARY, 1),
    "mixed": ("my wifi drops", MIXED, 1),
    "general": ("my laptop is slow", GENERAL, 0),
}

EDGE_CONTRAST = """
(selector) => {
  const parse = (colour) => colour.match(/[\\d.]+/g).map(Number);
  const luminance = ([r, g, b]) => [r, g, b].map((v) => v / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
    .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
  const edge = getComputedStyle(document.querySelector(selector)).borderLeftColor;
  const behind = getComputedStyle(document.querySelector('#messages')).backgroundColor;
  const [light, dark] = [luminance(parse(edge)), luminance(parse(behind))].sort((a, b) => b - a);
  return (light + 0.05) / (dark + 0.05);
}
"""


def ask(page: Page, text: str) -> None:
    page.fill("#message", text)
    page.click("#send")


def answer_with(page: Page, **fields) -> None:
    """Make the next requests get a reply with these fields, exactly as given."""
    body = json.dumps({"reply": "Restart the laptop.", "sources": [], "handover": None} | fields)
    page.route("**/api/chat", lambda route: route.fulfill(status=200, content_type="application/json", body=body))


@pytest.mark.parametrize("basis", ["library", "mixed", "general"])
def test_a_reply_that_gives_advice_says_what_it_rests_on(chat: Page, basis):
    said, line, pages = FROM_THE_SERVICE[basis]
    ask(chat, said)
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    expect(chat.locator(BASIS)).to_have_text([line])
    expect(chat.locator(BASIS)).to_have_class(f"basis {basis}")
    expect(chat.locator(BASIS)).to_be_visible()
    expect(chat.locator(f"{SOURCES} li")).to_have_count(pages)
    # The line sits under the advice and above the pages it points to.
    order = chat.locator(ASSISTANT).evaluate("message => [...message.children].map(part => part.classList[0] || part.localName)")
    ending = ["basis", "sources"] if pages else ["basis"]
    assert order[0] == "speaker" and order[-len(ending):] == ending, order
    assert chat.complaints == []


def test_advice_from_general_knowledge_shows_no_list_of_pages(chat: Page):
    # Search found the Wi-Fi page for this message too; the reply did not use it, so it is not shown.
    ask(chat, "my laptop is slow")
    answer = chat.locator(ASSISTANT)
    expect(answer).to_contain_text("Restart the laptop")
    expect(answer.locator(".basis")).to_have_text(GENERAL)
    expect(answer.locator(".sources")).to_have_count(0)
    expect(answer.get_by_text("Summarised by the assistant from")).to_have_count(0)
    expect(answer.locator("a")).to_have_count(0)


def test_a_reply_that_gives_no_advice_has_no_line_and_no_pages(chat: Page):
    ask(chat, "hello")
    answer = chat.locator(ASSISTANT)
    expect(answer).to_contain_text("What is going wrong?")
    expect(answer.locator(".basis")).to_have_count(0)
    expect(answer.locator(".sources")).to_have_count(0)
    # The speaker's name and the reply, and nothing else.
    expect(answer.locator(":scope > *")).to_have_count(2)


def test_an_offer_of_staff_without_advice_has_no_line(chat: Page):
    ask(chat, "my account is locked")
    expect(chat.locator(f"{ASSISTANT} .handover")).to_have_count(1)
    expect(chat.locator(BASIS)).to_have_count(0)


def test_each_reply_keeps_its_own_line_as_the_chat_goes_on(chat: Page, stage):
    for number, said in enumerate(["my wifi will not connect", "my laptop is slow", "hello", "my wifi drops"], start=1):
        ask(chat, said)
        expect(chat.locator(ASSISTANT)).to_have_count(number)
    expect(chat.locator(BASIS)).to_have_text([LIBRARY, GENERAL, MIXED])
    had_a_line = chat.locator(ASSISTANT).evaluate_all("replies => replies.map(reply => reply.querySelector('.basis') !== null)")
    assert had_a_line == [True, True, False, True]
    # The line is the page's own. It is not sent back to the model as something the assistant said.
    assert not any(LIBRARY in turn or GENERAL in turn for turn in stage.conversations[-1])


@pytest.mark.parametrize("fields", [
    {"basis": "none"},
    {"basis": "official"},
    {"basis": "LIBRARY"},
    {"basis": " library"},
    {"basis": ""},
    {"basis": None},
    {"basis": 1},
    {"basis": {"library": True}},
    {},
], ids=["none", "unknown word", "capitals", "leading space", "empty", "null", "number", "object", "missing"])
def test_no_line_is_shown_for_none_or_for_a_value_the_page_does_not_know(chat: Page, fields):
    answer_with(chat, **fields)
    ask(chat, "anything")
    answer = chat.locator(ASSISTANT)
    expect(answer).to_contain_text("Restart the laptop.")
    expect(answer.locator(".basis")).to_have_count(0)
    expect(answer.locator(":scope > *")).to_have_count(2)
    assert chat.complaints == []


# Regression, 2026-11-29: the page looked the value up in a plain object, and "constructor" drew a
# line reading "function Object() { [native code] }".
@pytest.mark.parametrize("basis", ["constructor", "toString", "__proto__", "hasOwnProperty"])
def test_no_line_is_shown_for_a_value_that_names_something_every_javascript_object_has(chat: Page, basis):
    # render.js looks the value up in a plain object, and a plain object answers to these names too.
    answer_with(chat, basis=basis)
    ask(chat, "anything")
    answer = chat.locator(ASSISTANT)
    expect(answer).to_contain_text("Restart the laptop.")
    expect(answer.locator(".basis")).to_have_count(0)


@pytest.mark.parametrize("basis", ["library", "mixed", "general"])
def test_the_page_draws_the_line_from_the_basis_alone(chat: Page, basis):
    # No sources even for "library": the line follows the field it was given, and no empty list is drawn.
    answer_with(chat, basis=basis)
    ask(chat, "anything")
    expect(chat.locator(BASIS)).to_have_text([FROM_THE_SERVICE[basis][1]])
    expect(chat.locator(SOURCES)).to_have_count(0)


def test_pages_are_still_listed_when_the_basis_is_missing(chat: Page):
    # The list of pages does not depend on the line: it appears whenever there are pages.
    answer_with(chat, sources=[WIFI])
    ask(chat, "anything")
    expect(chat.locator(f"{SOURCES} a")).to_have_attribute("href", WIFI["url"])
    expect(chat.locator(BASIS)).to_have_count(0)


def test_the_line_reaches_screen_readers_inside_the_conversation(chat: Page):
    ask(chat, "my laptop is slow")
    expect(chat.locator(BASIS)).to_have_count(1)
    tree = chat.get_by_role("log", name="Conversation").aria_snapshot()
    assert GENERAL in tree, tree


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("basis", ["library", "mixed", "general"])
def test_the_line_and_its_coloured_edge_can_be_made_out(chat: Page, scheme, basis):
    chat.emulate_media(color_scheme=scheme)
    ask(chat, FROM_THE_SERVICE[basis][0])
    expect(chat.locator(BASIS)).to_have_count(1)
    text = chat.evaluate(CONTRAST, f".basis.{basis}")
    edge = chat.evaluate(EDGE_CONTRAST, f".basis.{basis}")
    assert text >= AA_NORMAL_TEXT, round(text, 2)
    assert edge >= AA_NOT_TEXT, round(edge, 2)


def test_in_forced_colours_the_line_keeps_its_edge_and_its_words(chat: Page):
    chat.emulate_media(forced_colors="active")
    ask(chat, "my laptop is slow")
    expect(chat.locator(BASIS)).to_have_text(GENERAL)
    style, width = chat.locator(BASIS).evaluate("line => { const s = getComputedStyle(line); return [s.borderLeftStyle, parseFloat(s.borderLeftWidth)]; }")
    assert style == "solid" and width >= 2


@pytest.mark.parametrize("width", [320, 640])
def test_the_line_wraps_inside_its_reply_on_a_narrow_screen(chat: Page, width):
    chat.set_viewport_size({"width": width, "height": 640})
    ask(chat, "my wifi drops")
    expect(chat.locator(BASIS)).to_have_count(1)
    assert chat.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    inside = chat.evaluate("""() => {
      const line = document.querySelector('.basis').getBoundingClientRect();
      const reply = document.querySelector('.message.assistant').getBoundingClientRect();
      return line.left >= reply.left && line.right <= reply.right;
    }""")
    assert inside


# ---- The pages an answer was summarised from, and the terms they are shared under ---------------------

def _with_source(licence: str) -> dict:
    return {"basis": "library", "sources": [{"title": "Phishing: spot it", "url": "https://library.example.test/phishing", "licence": licence}]}


def test_the_sources_are_headed_as_summarised_not_as_the_pages_own_words(chat: Page):
    answer_with(chat, **_with_source("Open Government Licence v3.0, Example Centre, https://licence.example.test/ogl/3/"))
    ask(chat, "anything")
    expect(chat.locator(f"{SOURCES} h3")).to_have_text("Summarised by the assistant from")


def test_the_licence_is_named_and_its_terms_are_a_link_that_opens_apart_from_the_chat(chat: Page):
    answer_with(chat, **_with_source("Open Government Licence v3.0, Example Centre, https://licence.example.test/ogl/3/"))
    ask(chat, "anything")
    item = chat.locator(f"{SOURCES} li")
    expect(item).to_contain_text("(Open Government Licence v3.0, Example Centre, licence terms")
    terms = item.get_by_role("link", name=re.compile("licence terms"))
    expect(terms).to_have_attribute("href", "https://licence.example.test/ogl/3/")
    expect(terms).to_have_attribute("target", "_blank")
    expect(terms).to_have_attribute("rel", "noopener noreferrer")
    # The address itself is no longer printed as loose text beside the link.
    expect(item).not_to_contain_text("https://licence.example.test")


@pytest.mark.parametrize("licence", [
    "CC BY 4.0, Example",                                            # no address at all
    "CC BY 4.0, Example, http://licence.example.test/by/4.0/",       # not https
    "CC BY 4.0, Example, javascript:window.attacked=true",
])
def test_a_licence_whose_terms_are_not_at_an_https_address_is_shown_as_plain_words(chat: Page, licence):
    answer_with(chat, **_with_source(licence))
    ask(chat, "anything")
    item = chat.locator(f"{SOURCES} li")
    expect(item).to_contain_text(licence)
    expect(item.locator("a")).to_have_count(1)        # only the page's own link
    assert chat.evaluate("window.attacked") is None
