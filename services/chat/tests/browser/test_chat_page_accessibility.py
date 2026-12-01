"""Whether the chat page can be used without a mouse, without sight, on a small screen and in dark mode.

These are specific checks written by hand, not a full audit. They cover the things most likely to shut
someone out: unlabelled controls, a keyboard trap, announcements that never come, text that is too
faint, and a layout that needs sideways scrolling.
"""

import pytest
from playwright.sync_api import Page, expect

# WCAG 2.1 level AA: normal-size text needs a contrast ratio of at least 4.5 to 1 with its background.
AA_NORMAL_TEXT = 4.5

READABLE_TEXT = ["h1", ".pilot", "label", "#message", "#count", "#privacy", "#send", "#ask-staff", "#new-chat",
                 ".message.student p", ".message.assistant li", ".speaker", ".basis", ".sources h3", ".sources a", ".sources li",
                 ".handover h3", ".handover .hint", ".handover > p:not(.hint)", ".handover li",
                 ".handover button.quiet", ".handover button:not(.quiet)", "#status"]

# Works out the contrast between an element's text and the first solid background behind it.
CONTRAST = """
(selector) => {
  const node = document.querySelector(selector);
  if (!node) return null;
  const parse = (colour) => colour.match(/[\\d.]+/g).map(Number);
  const luminance = ([r, g, b]) => [r, g, b].map((v) => v / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
    .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
  let behind = node;
  let background = [0, 0, 0, 0];
  while (behind && (background.length === 4 && background[3] === 0)) {
    background = parse(getComputedStyle(behind).backgroundColor);
    behind = behind.parentElement;
  }
  if (background.length === 4 && background[3] === 0) background = [255, 255, 255];
  const [light, dark] = [luminance(parse(getComputedStyle(node).color)), luminance(background)].sort((a, b) => b - a);
  return (light + 0.05) / (dark + 0.05);
}
"""


def _fill_the_page(page: Page) -> None:
    """Put one of everything on the page: an answer with its basis and sources, and an offer of IT staff."""
    page.fill("#message", "my wifi will not connect")
    page.click("#send")
    expect(page.locator(".message.assistant")).to_have_count(1)
    page.fill("#message", "my account is locked")
    page.click("#send")
    expect(page.locator(".handover")).to_have_count(1)
    page.fill("#message", "typed but not sent")


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_all_text_is_dark_or_light_enough_to_read(chat: Page, stage, scheme):
    chat.emulate_media(color_scheme=scheme)
    welcome = chat.evaluate(CONTRAST, ".welcome")      # only on the page until the first message
    _fill_the_page(chat)
    stage.gate.clear()      # hold the next answer so the status line ("Writing a reply…") is on screen too
    chat.click("#send")
    expect(chat.locator("#status")).not_to_be_empty()
    ratios = {".welcome": welcome} | {selector: chat.evaluate(CONTRAST, selector) for selector in READABLE_TEXT}
    stage.gate.set()
    assert all(ratio is not None for ratio in ratios.values()), f"not on the page: {[s for s, r in ratios.items() if r is None]}"
    too_faint = {selector: round(ratio, 2) for selector, ratio in ratios.items() if ratio < AA_NORMAL_TEXT}
    assert too_faint == {}


def test_the_dark_scheme_really_is_different(chat: Page):
    # Guards the test above: if dark mode silently stopped applying, both runs would measure the same page.
    background = "() => getComputedStyle(document.body).backgroundColor"
    chat.emulate_media(color_scheme="light")
    light = chat.evaluate(background)
    chat.emulate_media(color_scheme="dark")
    assert chat.evaluate(background) != light


def test_every_control_has_a_name_a_screen_reader_can_say(chat: Page):
    expect(chat.get_by_label("Your message")).to_be_visible()
    expect(chat.get_by_role("button", name="Send", exact=True)).to_be_visible()
    expect(chat.get_by_role("button", name="Ask IT staff", exact=True)).to_be_visible()
    expect(chat.get_by_role("button", name="New chat")).to_be_visible()
    expect(chat.get_by_role("log", name="Conversation")).to_be_visible()
    assert chat.evaluate("document.documentElement.lang") == "en"
    assert chat.locator("h1").count() == 1


def test_new_messages_are_announced_and_say_who_is_speaking(chat: Page):
    log = chat.get_by_role("log")
    expect(log).to_have_attribute("aria-live", "polite")
    _fill_the_page(chat)
    expect(log.get_by_role("heading", name="You")).to_have_count(2)
    expect(log.get_by_role("heading", name="IT Help Assistant")).to_have_count(2)
    # One status line for the page ("Working on it…"). The hand-over card gets one of its own, for what
    # happened to it, once the student has answered Yes or No (test_hand_over_choice.py).
    expect(chat.locator("main > [role=status]")).to_have_count(1)
    expect(log.get_by_role("status")).to_have_count(0)
    log.get_by_role("button", name="Yes, pass it on").click()
    expect(log.get_by_role("status")).to_have_count(1)
    expect(log.get_by_role("link", name="Connect to Wi-Fi (opens in a new tab)")).to_be_visible()


def test_a_whole_conversation_can_be_had_with_the_keyboard_alone(chat: Page):
    chat.keyboard.type("my wifi will not connect")
    chat.keyboard.press("Enter")
    expect(chat.locator(".message.assistant")).to_have_count(1)
    expect(chat.locator("#message")).to_be_focused()

    # Tab goes on to Ask IT staff and Send; Shift+Tab goes back through the box to the link in the answer and New chat.
    chat.keyboard.press("Tab")
    expect(chat.locator("#ask-staff")).to_be_focused()
    chat.keyboard.press("Tab")
    expect(chat.locator("#send")).to_be_focused()
    visited = []
    for _ in range(4):
        chat.keyboard.press("Shift+Tab")
        visited.append(chat.evaluate("document.activeElement.id || document.activeElement.localName"))
    assert visited == ["ask-staff", "message", "a", "new-chat"]
    chat.keyboard.press("Enter")
    expect(chat.locator(".message")).to_have_count(0)
    expect(chat.locator("#message")).to_be_focused()


def test_keyboard_focus_can_be_seen(chat: Page):
    chat.keyboard.press("Tab")
    outline = chat.evaluate("() => { const s = getComputedStyle(document.activeElement); return [s.outlineStyle, parseFloat(s.outlineWidth)]; }")
    assert outline[0] == "solid" and outline[1] >= 2


@pytest.mark.parametrize("width", [320, 768])
def test_the_page_fits_a_narrow_screen_without_sideways_scrolling(chat: Page, width):
    chat.set_viewport_size({"width": width, "height": 640})
    chat.fill("#message", "wifi " + "averyveryverylongwordwithnospaces" * 6)
    chat.click("#send")
    expect(chat.locator(".message.assistant")).to_have_count(1)
    assert chat.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    expect(chat.locator("#send")).to_be_in_viewport(ratio=1)
    expect(chat.locator("#ask-staff")).to_be_in_viewport(ratio=1)


def test_the_page_can_be_enlarged_to_double_size(chat: Page):
    # A 1280-pixel window zoomed to 200% lays out like a 640-pixel one.
    chat.set_viewport_size({"width": 640, "height": 480})
    _fill_the_page(chat)
    assert chat.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
