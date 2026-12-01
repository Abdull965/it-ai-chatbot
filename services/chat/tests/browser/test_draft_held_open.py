"""The draft of a reply, looked at while the stream is held open part way (added in testing, 2026-11-29).

test_reply_arrives.py either uses the stand-in model, which can stop only once half way, or hands the
page a whole stream at once. Here the page's fetch of /api/chat is given a stream the test feeds one
event at a time, so the page can be looked at between any two events: layout on a 320 px screen,
keyboard use, what a screen reader is given, scrolling, and words taken back and written again.
"""

import re

import pytest
from playwright.sync_api import Page, expect

from test_chat_page import ASSISTANT, BOX, NOTICE, STUDENT

DRAFT = f"{ASSISTANT}.draft"
FINISHED = f"{ASSISTANT}:not(.draft)"

# Runs before the page's own scripts. A fetch of /api/chat gets a stream that window.__push feeds.
HELD_STREAM = """
(() => {
  const realFetch = window.fetch.bind(window);
  window.__asked = [];
  window.fetch = (address, options) => {
    if (!String(address).includes("/api/chat")) return realFetch(address, options);
    window.__asked.push(JSON.parse(options.body));
    let feed;
    const body = new ReadableStream({ start(controller) { feed = controller; } });
    const encoder = new TextEncoder();
    window.__push = (event) => feed.enqueue(encoder.encode("data: " + JSON.stringify(event) + "\\n\\n"));
    window.__close = () => feed.close();
    return Promise.resolve(new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } }));
  };
})();
"""


def _reply(text: str) -> dict:
    return {"event": "reply", "reply": text, "basis": "general", "sources": [], "handover": None}


@pytest.fixture
def held(page: Page, service: str, stage):
    stage.reset()
    complaints: list[str] = []
    page.on("console", lambda message: complaints.append(message.text) if message.type in ("error", "warning") else None)
    page.on("pageerror", lambda error: complaints.append(str(error)))
    page.add_init_script(HELD_STREAM)
    page.goto(service + "/")
    page.complaints = complaints
    return page


def _ask(page: Page, text: str) -> None:
    page.fill(BOX, text)
    page.click("#send")
    page.wait_for_function("typeof window.__push === 'function' && window.__asked.length > 0")


def _push(page: Page, event: dict) -> None:
    page.evaluate("(event) => window.__push(event)", event)


def _no_sideways_scroll(page: Page) -> bool:
    return page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


LONG_WORD = "C:\\Users\\student\\AppData\\Local\\Microsoft\\Outlook\\RoamCache\\Stream_Autocomplete_0_ABCDEF0123456789ABCDEF0123456789.dat"


def test_a_draft_with_a_long_unbroken_path_fits_a_320_pixel_screen_and_so_does_the_reply(held: Page):
    held.set_viewport_size({"width": 320, "height": 640})
    _ask(held, "outlook keeps crashing")
    _push(held, {"event": "stage", "stage": "writing"})
    _push(held, {"event": "text", "text": f"Delete `{LONG_WORD}` and **{LONG_WORD}** then "})
    expect(held.locator(DRAFT)).to_be_visible()
    assert _no_sideways_scroll(held), "the draft makes the page scroll sideways at 320 px"
    _push(held, _reply(f"Delete `{LONG_WORD}` and **{LONG_WORD}** then restart Outlook."))
    expect(held.locator(FINISHED)).to_have_count(1)
    assert _no_sideways_scroll(held), "the finished reply makes the page scroll sideways at 320 px"
    assert held.complaints == []


def test_while_a_draft_arrives_the_keyboard_stays_in_the_box_and_enter_sends_nothing_more(held: Page):
    _ask(held, "my wifi will not connect")
    held.focus(BOX)
    _push(held, {"event": "text", "text": "Open the Wi-Fi settings "})
    expect(held.locator(DRAFT)).to_be_visible()
    held.keyboard.type("and also")
    held.keyboard.press("Enter")
    expect(held.locator(BOX)).to_be_focused()
    assert held.evaluate("window.__asked.length") == 1, "a second message was sent while the first was still being answered"
    # Nothing in the draft can take the keyboard.
    assert held.locator(f"{DRAFT} a, {DRAFT} button, {DRAFT} [tabindex]").count() == 0
    held.keyboard.press("Tab")
    assert held.evaluate("document.activeElement.closest('.draft') === null")
    _push(held, _reply("Open the Wi-Fi settings and join again."))
    expect(held.locator(FINISHED)).to_have_count(1)
    # What the student typed while waiting is still there, and the box has the keyboard back.
    expect(held.locator(BOX)).to_have_value("and also")


def test_a_screen_reader_is_given_no_heading_or_text_from_the_draft_and_the_reply_once(held: Page):
    _ask(held, "my wifi will not connect")
    _push(held, {"event": "text", "text": "Open the Wi-Fi settings "})
    expect(held.locator(DRAFT)).to_be_visible()
    # get_by_role leaves out what is hidden from assistive technology.
    expect(held.get_by_role("log").get_by_role("heading", name="IT Help Assistant", exact=True)).to_have_count(0)
    assert "Open the Wi-Fi settings" not in held.get_by_role("log").aria_snapshot()
    _push(held, _reply("Open the Wi-Fi settings and join again."))
    expect(held.get_by_role("log").get_by_role("heading", name="IT Help Assistant", exact=True)).to_have_count(1)
    assert held.get_by_role("log").aria_snapshot().count("Open the Wi-Fi settings and join again.") == 1


def test_words_taken_back_and_written_again_leave_one_draft_then_one_reply(held: Page):
    _ask(held, "my wifi will not connect")
    _push(held, {"event": "text", "text": "Let me look that "})
    expect(held.locator(DRAFT)).to_have_count(1)
    _push(held, {"event": "retract"})
    expect(held.locator(DRAFT)).to_have_count(0)
    _push(held, {"event": "stage", "stage": "searching"})
    expect(held.locator("#status")).to_have_text("Searching the help library…")
    _push(held, {"event": "text", "text": "Forget the network "})
    expect(held.locator(DRAFT)).to_have_count(1)
    expect(held.locator(DRAFT)).not_to_contain_text("Let me look")
    _push(held, _reply("Forget the network, then join again."))
    expect(held.locator(ASSISTANT)).to_have_count(1)
    expect(held.locator(FINISHED)).to_have_text(re.compile("Forget the network, then join again."))


def test_an_error_after_words_were_taken_back_leaves_nothing_and_gives_the_message_back(held: Page):
    _ask(held, "my wifi will not connect")
    _push(held, {"event": "text", "text": "Go to "})
    _push(held, {"event": "retract"})
    _push(held, {"event": "text", "text": "Open "})
    _push(held, {"event": "error", "code": "unavailable", "message": "Not available."})
    expect(held.locator(NOTICE)).to_have_text("Not available.")
    expect(held.locator(f"{ASSISTANT}, {STUDENT}")).to_have_count(0)
    expect(held.locator(BOX)).to_have_value("my wifi will not connect")


def _end_of_draft_on_screen(page: Page) -> bool:
    return page.evaluate("document.querySelector('.draft').getBoundingClientRect().bottom <= window.innerHeight + 1")


def test_a_student_at_the_bottom_is_kept_with_the_newest_words_and_one_who_scrolls_up_is_left_alone(held: Page):
    held.set_viewport_size({"width": 360, "height": 480})
    _ask(held, "my wifi will not connect")
    line = "Open the settings, choose the network and look at what it says there. "
    _push(held, {"event": "text", "text": line})
    for _ in range(12):
        _push(held, {"event": "text", "text": "\n" + line})
        held.wait_for_timeout(30)
        assert _end_of_draft_on_screen(held), "the newest words of the draft went below the screen"
    held.evaluate("window.scrollTo(0, 0)")
    held.wait_for_timeout(50)
    for _ in range(4):
        _push(held, {"event": "text", "text": "\n" + line})
        held.wait_for_timeout(30)
        assert held.evaluate("window.scrollY") == 0, "a student reading above was pulled down by the draft"


def test_the_writing_mark_stands_still_for_a_student_who_asked_for_less_motion(held: Page):
    held.emulate_media(reduced_motion="reduce")
    _ask(held, "my wifi will not connect")
    _push(held, {"event": "text", "text": "Open the Wi-Fi settings "})
    expect(held.locator(DRAFT)).to_be_visible()
    animation = held.evaluate("getComputedStyle(document.querySelector('.draft > :last-child'), '::after').animationName")
    assert animation == "none"


def test_the_writing_mark_is_there_after_a_list_as_well_as_after_a_paragraph(held: Page):
    _ask(held, "my wifi will not connect")
    _push(held, {"event": "text", "text": "Try this:\n1. Open Settings\n2. Choose "})
    expect(held.locator(f"{DRAFT} ol > li")).to_have_count(2)
    # The mark belongs after the last words; drawn after the list, it sits on a line of its own below it.
    on_the_list, on_its_last_item, on_its_first_item = held.evaluate("""() => {
      const list = document.querySelector('.draft > :last-child');
      const drawn = (node) => getComputedStyle(node, '::after').content !== 'none';
      return [drawn(list), drawn(list.lastElementChild), drawn(list.firstElementChild)];
    }""")
    assert on_its_last_item and not on_the_list and not on_its_first_item
