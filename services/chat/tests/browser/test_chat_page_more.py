"""More ways a student, a network or an odd reply can push the chat page, from testing.

Replies with awkward content are given to the page by intercepting /api/chat (page.route), so the
page's own handling is tested with exactly the body under test.
"""

import json
import re
import time

import pytest
from playwright.sync_api import Page, expect

BOX = "#message"
STUDENT = ".message.student"
ASSISTANT = ".message.assistant"
NOTICE = "#messages > .notice"
FITS = "document.documentElement.scrollWidth <= document.documentElement.clientWidth"


def ask(page: Page, text: str) -> None:
    page.fill(BOX, text)
    page.click("#send")


def answer_with(page: Page, body, status: int = 200, content_type: str = "application/json") -> None:
    """Make the next requests get this body instead of the service's answer."""
    text = body if isinstance(body, str) else json.dumps(body)
    page.route("**/api/chat", lambda route: route.fulfill(status=status, content_type=content_type, body=text))


def reply(text: str, sources=None, handover=None, basis: str = "none") -> dict:
    return {"reply": text, "basis": basis, "sources": sources or [], "handover": handover}


# ---- Defects -------------------------------------------------------------------------------------

def test_text_typed_while_waiting_survives_a_failed_request(chat: Page, stage):
    stage.gate.clear()
    ask(chat, "outage please")
    expect(chat.locator("#status")).not_to_be_empty()
    chat.fill(BOX, "a second thought typed while waiting")
    stage.gate.set()
    expect(chat.locator(NOTICE)).to_have_count(1)
    assert "a second thought typed while waiting" in chat.input_value(BOX)


def test_a_reply_that_cannot_be_shown_does_not_join_the_conversation(chat: Page, stage):
    # A handover without steps_tried: the drawing code throws after the exchange was recorded.
    answer_with(chat, reply("ok", handover={"category": "x", "problem_summary": "y"}))
    ask(chat, "first question")
    expect(chat.locator(NOTICE)).to_have_count(1)
    expect(chat.locator(ASSISTANT)).to_have_count(0)
    chat.unroute("**/api/chat")
    ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    assert stage.conversations[-1] == ["my wifi will not connect"]


def test_right_to_left_text_is_laid_out_right_to_left(chat: Page):
    answer_with(chat, reply("لا يمكنني الاتصال بالشبكة؟"))
    ask(chat, "لا يمكنني الاتصال بالشبكة؟")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    directions = chat.evaluate("[...document.querySelectorAll('.message p')].map(p => getComputedStyle(p).direction)")
    assert directions == ["rtl", "rtl"]


def test_buttons_keep_a_visible_boundary_in_forced_colours(chat: Page):
    chat.emulate_media(forced_colors="active")
    width = chat.evaluate("parseFloat(getComputedStyle(document.querySelector('#send')).borderTopWidth)")
    assert width >= 1


# ---- What holds up -------------------------------------------------------------------------------

AWKWARD = (
    "1. Open **Settings\n"
    "   - nested bullet\n"
    "2. Use `ipconfig\n"
    "10) Restart the laptop\n"
    "1.5 GB is the limit\n"
    "-5 degrees is not a bullet\n"
    "&lt;script&gt;alert(1)&lt;/script&gt;\n"
    "[click](javascript:alert(1)) ![x](https://evil.example/x.png)\n"
    "<img src=x onerror=\"window.attacked=true\">\n"
    "Emoji 😀👍🏽 and ** stray"
)


def test_awkward_markdown_is_drawn_as_text_and_lists_without_running_or_loading_anything(chat: Page):
    outside = []
    chat.on("request", lambda request: outside.append(request.url) if "127.0.0.1" not in request.url else None)
    answer_with(chat, reply(AWKWARD))
    ask(chat, "anything")
    answer = chat.locator(ASSISTANT)
    expect(answer).to_have_count(1)
    assert answer.locator("ol").evaluate_all("lists => lists.map(l => l.start)") == [1, 2]
    expect(answer.locator("ul > li")).to_have_text(["nested bullet"])
    expect(answer.locator("p", has_text="1.5 GB is the limit")).to_have_count(1)
    expect(answer.locator("p", has_text="-5 degrees is not a bullet")).to_have_count(1)
    # Unbalanced marks stay as typed; entities are shown literally, not decoded into tags.
    expect(answer).to_contain_text("**Settings")
    expect(answer).to_contain_text("`ipconfig")
    expect(answer).to_contain_text("&lt;script&gt;alert(1)&lt;/script&gt;")
    expect(answer).to_contain_text("😀👍🏽")
    expect(answer.locator("a, img, script")).to_have_count(0)
    assert chat.evaluate("window.attacked") is None and outside == []


def test_a_reply_that_is_only_a_list_is_one_list(chat: Page):
    answer_with(chat, reply("- one\n- two\n- three"))
    ask(chat, "anything")
    expect(chat.locator(f"{ASSISTANT} ul > li")).to_have_count(3)
    expect(chat.locator(f"{ASSISTANT} ul")).to_have_count(1)
    expect(chat.locator(f"{ASSISTANT} p")).to_have_count(0)


@pytest.mark.parametrize("width", [320, 640])
def test_long_unbroken_text_long_titles_and_big_numbers_fit_a_narrow_screen(chat: Page, width):
    chat.set_viewport_size({"width": width, "height": 600})
    long = "x" * 4000
    sources = [{"title": "T" * 600, "url": "https://help.example.test/" + "p" * 500, "licence": "L" * 300}]
    handover = {"category": "other", "problem_summary": "s" * 1500, "steps_tried": ["t" * 900]}
    answer_with(chat, reply(f"{long}\n`{long}`\n123456789012. **{long}**", sources, handover))
    ask(chat, "y" * 2000)
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    assert chat.evaluate(FITS)


def test_thousands_of_lines_are_drawn_without_freezing_the_page(chat: Page):
    lines = "\n".join(f"{n}. step {n}" if n % 3 else f"note {n}" for n in range(1, 5001))
    answer_with(chat, reply(lines))
    started = time.monotonic()
    ask(chat, "anything")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    took = time.monotonic() - started
    assert chat.locator(f"{ASSISTANT} li").count() == 3334 and took < 5


@pytest.mark.parametrize(("url", "is_link"), [
    ("https://help.example.test/a", True),
    ("http://help.example.test/a", False),
    ("data:text/html,<script>alert(1)</script>", False),
    ("JavaScript:alert(1)", False),
    ("  javascript:alert(1)", False),
    ("HTTPS://help.example.test/a", False),
])
def test_only_https_sources_become_links(chat: Page, url, is_link):
    answer_with(chat, reply("ok", [{"title": "Page", "url": url, "licence": ""}]))
    ask(chat, "anything")
    expect(chat.locator(f"{ASSISTANT} .sources li")).to_have_count(1)
    expect(chat.locator(f"{ASSISTANT} .sources a")).to_have_count(1 if is_link else 0)


def test_a_source_with_no_title_shows_its_address(chat: Page):
    answer_with(chat, reply("ok", [{"title": "", "url": "https://help.example.test/a", "licence": ""}]))
    ask(chat, "anything")
    expect(chat.locator(f"{ASSISTANT} .sources a")).to_have_text(re.compile(r"^https://help\.example\.test/a"))


@pytest.mark.parametrize(("status", "body", "content_type", "shown"), [
    (502, "<html>Bad gateway</html>", "text/html", "Something went wrong. Please try again."),
    (500, "", "text/plain", "Something went wrong. Please try again."),
    (200, json.dumps({"answer": "wrong field"}), "application/json", "Something went wrong. Please try again."),
    (200, json.dumps({"reply": 5, "basis": "none", "sources": []}), "application/json", "Something went wrong. Please try again."),
    (503, json.dumps({"message": "<b>plain</b>"}), "application/json", "<b>plain</b>"),
])
def test_bad_answers_leave_the_conversation_as_it_was(chat: Page, stage, status, body, content_type, shown):
    answer_with(chat, body, status, content_type)
    ask(chat, "first question")
    expect(chat.locator(NOTICE)).to_have_text(shown)
    expect(chat.locator(".message")).to_have_count(0)
    expect(chat.locator(BOX)).to_have_value("first question")
    expect(chat.locator(f"{NOTICE} b")).to_have_count(0)
    chat.unroute("**/api/chat")
    ask(chat, "first question")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    assert stage.conversations == [["first question"]]


def test_an_answer_that_never_arrives_is_given_up_with_a_plain_message(chat: Page, service: str):
    chat.clock.install()
    chat.goto(service + "/")
    chat.route("**/api/chat", lambda route: None)     # held for ever
    ask(chat, "my wifi will not connect")
    expect(chat.locator("#status")).not_to_be_empty()
    chat.clock.run_for(91_000)
    expect(chat.locator(NOTICE)).to_have_text("The IT help assistant took too long to answer. Please try again.")
    expect(chat.locator(BOX)).to_have_value("my wifi will not connect")
    expect(chat.locator("#send")).to_be_enabled()


def test_offline_is_reported_and_the_message_kept(chat: Page):
    chat.context.set_offline(True)
    try:
        ask(chat, "my wifi will not connect")
        expect(chat.locator(NOTICE)).to_have_text("Could not reach the IT help assistant. Check your connection and try again.")
        expect(chat.locator(BOX)).to_have_value("my wifi will not connect")
    finally:
        chat.context.set_offline(False)


def test_double_clicks_and_a_held_enter_send_once(chat: Page, stage):
    stage.gate.clear()
    chat.fill(BOX, "my wifi will not connect")
    chat.dblclick("#send")
    chat.locator(BOX).focus()
    for _ in range(30):
        chat.keyboard.down("Enter")
    chat.keyboard.up("Enter")
    stage.gate.set()
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    chat.wait_for_timeout(300)
    assert len(stage.conversations) == 1
    expect(chat.locator(STUDENT)).to_have_count(1)


def test_text_typed_while_waiting_survives_a_successful_reply(chat: Page, stage):
    stage.gate.clear()
    ask(chat, "my wifi will not connect")
    expect(chat.locator("#status")).not_to_be_empty()
    chat.fill(BOX, "next question")
    stage.gate.set()
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    expect(chat.locator(BOX)).to_have_value("next question")


def test_new_chat_cannot_be_pressed_while_a_reply_is_pending(chat: Page, stage):
    stage.gate.clear()
    ask(chat, "my wifi will not connect")
    expect(chat.locator("#new-chat")).to_be_disabled()
    chat.locator("#new-chat").click(force=True)
    stage.gate.set()
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    expect(chat.locator(STUDENT)).to_have_count(1)


def test_going_back_to_the_page_does_not_bring_the_chat_back(chat: Page, service: str):
    ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    chat.goto(service + "/healthz")
    chat.go_back()
    expect(chat.locator(".welcome")).to_be_visible()
    expect(chat.locator(".message")).to_have_count(0)


def test_going_back_to_the_page_does_not_bring_a_draft_back(chat: Page, service: str):
    ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    chat.fill(BOX, "a draft not sent")
    chat.goto(service + "/healthz")
    chat.go_back()
    expect(chat.locator(".welcome")).to_be_visible()
    expect(chat.locator(".message")).to_have_count(0)
    expect(chat.locator(BOX)).to_have_value("")


def test_a_blank_message_is_stopped_by_the_page_itself(chat: Page):
    # test_an_empty_message_is_not_sent passes even without the page's check, because the service
    # refuses the blank message and the page then removes it. This one looks at the network.
    posts = []
    chat.on("request", lambda request: posts.append(request.url) if request.url.endswith("/api/chat") else None)
    ask(chat, "  \n\t ")
    chat.keyboard.press("Enter")
    chat.wait_for_timeout(300)
    assert posts == []
    expect(chat.locator(NOTICE)).to_have_count(0)


def test_pasting_more_than_the_limit_keeps_only_the_limit(chat: Page):
    chat.locator(BOX).focus()
    chat.keyboard.insert_text("p" * 2500)
    assert len(chat.input_value(BOX)) == 2000
    expect(chat.locator("#count")).to_have_text("2000 / 2000")


def test_enter_that_confirms_an_input_method_composition_does_not_send(chat: Page, stage):
    chat.fill(BOX, "にほんご")
    chat.evaluate("""() => document.querySelector('#message').dispatchEvent(
        new KeyboardEvent('keydown', {key: 'Enter', isComposing: true, bubbles: true, cancelable: true}))""")
    chat.wait_for_timeout(300)
    expect(chat.locator(STUDENT)).to_have_count(0)
    assert stage.conversations == []


def test_the_length_limit_keeps_the_message_and_new_chat_lets_the_student_carry_on(chat: Page, stage):
    for number in range(10):
        ask(chat, f"question {number}")
        expect(chat.locator(ASSISTANT)).to_have_count(number + 1)
    ask(chat, "one too many")
    expect(chat.locator(NOTICE)).to_have_count(1)
    expect(chat.locator(BOX)).to_have_value("one too many")
    chat.click("#new-chat")
    chat.click("#send")
    expect(chat.locator(ASSISTANT)).to_have_count(0)    # New chat empties the box too
    ask(chat, "one too many")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    assert stage.conversations[-1] == ["one too many"]


def test_new_messages_and_errors_reach_the_accessibility_tree_inside_the_log(chat: Page):
    ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    ask(chat, "outage please")
    expect(chat.locator(NOTICE)).to_have_count(1)
    tree = chat.get_by_role("log", name="Conversation").aria_snapshot()
    for expected in ['heading "You"', 'heading "IT Help Assistant"', "listitem", 'link "Connect to Wi-Fi (opens in a new tab)"',
                     "The IT help assistant is not available at the moment"]:
        assert expected in tree, expected


def test_every_focusable_control_shows_a_focus_ring(chat: Page):
    ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    chat.locator("#new-chat").focus()
    chat.keyboard.press("Shift+Tab")     # back to the start of the page, then forwards through everything
    seen = []
    for _ in range(5):
        chat.keyboard.press("Tab")
        seen.append(chat.evaluate("""() => { const e = document.activeElement, s = getComputedStyle(e);
            return [e.id || e.localName, s.outlineStyle, parseFloat(s.outlineWidth)]; }"""))
    assert [name for name, _, _ in seen] == ["new-chat", "a", "message", "ask-staff", "send"]
    assert all(style == "solid" and width >= 2 for _, style, width in seen)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_error_notices_and_the_focus_ring_are_readable(chat: Page, scheme):
    chat.emulate_media(color_scheme=scheme)
    ask(chat, "outage please")
    expect(chat.locator(NOTICE)).to_have_count(1)
    chat.keyboard.press("Tab")
    chat.keyboard.press("Tab")
    expect(chat.locator("#send")).to_be_focused()
    ratio = chat.evaluate("""() => {
      const parse = c => c.match(/[\\d.]+/g).map(Number);
      const lum = ([r, g, b]) => [r, g, b].map(v => v / 255).map(v => v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
        .reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
      const pair = (a, b) => { const [x, y] = [lum(parse(a)), lum(parse(b))].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
      const n = getComputedStyle(document.querySelector('#messages > .notice'));
      const send = getComputedStyle(document.querySelector('#send'));
      return [pair(n.color, n.backgroundColor), pair(send.outlineColor, getComputedStyle(document.body).backgroundColor)];
    }""")
    assert ratio[0] >= 4.5 and ratio[1] >= 3


def test_controls_are_big_enough_to_tap(chat: Page):
    chat.set_viewport_size({"width": 320, "height": 640})
    for selector in ("#send", "#ask-staff", "#new-chat", "#message"):
        box = chat.locator(selector).bounding_box()
        assert box["width"] >= 44 and box["height"] >= 44, selector


def test_nothing_moves_for_a_student_who_asked_for_reduced_motion(chat: Page):
    chat.emulate_media(reduced_motion="reduce")
    ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    assert chat.evaluate("document.getAnimations().length") == 0
    assert chat.evaluate("getComputedStyle(document.documentElement).scrollBehavior") != "smooth"


def test_forced_colours_keep_the_focus_ring(chat: Page):
    chat.emulate_media(forced_colors="active")
    chat.keyboard.press("Tab")
    outline = chat.evaluate("() => { const s = getComputedStyle(document.activeElement); return [s.outlineStyle, parseFloat(s.outlineWidth)]; }")
    assert outline[0] == "solid" and outline[1] >= 2
