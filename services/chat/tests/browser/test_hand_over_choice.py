"""The offer of IT staff as the student first sees it: what staff would be told, and a Yes / No choice.

The assistant can offer; only the student can accept. "Yes, pass it on" opens the form (tested in
test_hand_over.py) and still sends nothing. "No, keep trying" closes the offer and the chat carries on.
"""

import json

import pytest
from playwright.sync_api import Page, expect

from test_chat_page_accessibility import AA_NORMAL_TEXT, CONTRAST

ASSISTANT = ".message.assistant"
CARD = ".handover"
QUESTION = "Pass this to IT staff?"
YES = "Yes, pass it on"
NO = "No, keep trying"
DECLINED = "Not passed to IT staff. Carry on with your question below."
EMAIL = "Email address for IT staff to reply to"
FITS = "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
HOSTILE = "<img src=x onerror=\"window.attacked=true\"><script>window.attacked=true</script>"

# For each button on the card: its words, its height, whether it lies wholly inside the card, and
# whether any word in it has been broken across two lines.
BUTTONS = """
() => {
  const card = document.querySelector('.handover').getBoundingClientRect();
  return [...document.querySelectorAll('.handover button')].map((button) => {
    const box = button.getBoundingClientRect();
    const words = button.firstChild;
    let broken = false;
    for (const match of words.data.matchAll(/\\S+/g)) {
      const range = document.createRange();
      range.setStart(words, match.index);
      range.setEnd(words, match.index + match[0].length);
      broken = broken || range.getClientRects().length > 1;
    }
    return { name: button.textContent, height: box.height, inside: box.left >= card.left && box.right <= card.right + 0.5, broken };
  });
}
"""


def ask(page: Page, text: str) -> None:
    page.fill("#message", text)
    page.click("#send")


def offer(page: Page, count: int = 1) -> None:
    ask(page, "my account is locked")
    expect(page.locator(CARD)).to_have_count(count)


def offer_this(page: Page, handover: dict) -> None:
    """Have the page shown an offer with exactly this content, as the service would send it."""
    body = json.dumps({"reply": "I can pass this to IT staff.", "basis": "none", "sources": [], "handover": handover})
    page.route("**/api/chat", lambda route: route.fulfill(status=200, content_type="application/json", body=body))
    ask(page, "help")
    expect(page.locator(CARD)).to_have_count(1)
    page.unroute("**/api/chat")


def ticket_requests(page: Page) -> list:
    """Every request the page makes to send a ticket, from now on."""
    made: list = []
    page.on("request", lambda request: made.append(request.url) if request.url.endswith("/api/tickets") else None)
    return made


def focused(page: Page) -> str:
    return page.evaluate("document.activeElement ? document.activeElement.localName + '#' + document.activeElement.id : 'none'")


# ---- The offer -----------------------------------------------------------------------------------

def test_the_offer_shows_what_staff_would_be_told_and_asks_yes_or_no(chat: Page, stage):
    made = ticket_requests(chat)
    offer(chat)
    card = chat.locator(CARD)
    expect(card.get_by_role("heading", name=QUESTION, level=3)).to_be_visible()
    expect(card.locator(".hint")).to_have_text(["What IT staff would be told:", "Already tried:"])
    expect(card.locator(":scope > p:not(.hint)")).to_have_text("The student's university account is locked.")
    expect(card.locator("li")).to_have_text(["Waited 30 minutes"])
    expect(card.get_by_role("button")).to_have_text([NO, YES])
    # No address is asked for, and nothing has gone anywhere, until the student says Yes.
    expect(card.locator("form, input")).to_have_count(0)
    # The message box keeps the keyboard: the offer does not pull the student away from typing.
    expect(chat.locator("#message")).to_be_focused()
    assert stage.tickets == [] and made == [] and chat.complaints == []


def test_an_offer_with_nothing_tried_leaves_that_part_out(chat: Page):
    offer_this(chat, {"category": "other", "problem_summary": "The student asked to speak to a person.", "steps_tried": []})
    card = chat.locator(CARD)
    expect(card.locator(".hint")).to_have_text(["What IT staff would be told:"])
    expect(card.locator("ul")).to_have_count(0)
    expect(card.get_by_role("button")).to_have_text([NO, YES])


def test_the_card_is_a_region_named_by_its_heading(chat: Page):
    offer(chat)
    offer(chat, 2)
    regions = chat.get_by_role("region", name=QUESTION)
    expect(regions).to_have_count(2)
    # Each card points at its own heading, not at the other card's.
    own = chat.evaluate("""[...document.querySelectorAll('.handover')].map(card => {
        const title = document.getElementById(card.getAttribute('aria-labelledby'));
        return title !== null && title.localName === 'h3' && card.contains(title); })""")
    assert own == [True, True]
    ids = chat.evaluate("[...document.querySelectorAll('.handover h3')].map(title => title.id)")
    assert len(set(ids)) == 2
    tree = chat.get_by_role("log", name="Conversation").aria_snapshot()
    assert f'region "{QUESTION}"' in tree and f'button "{YES}"' in tree and f'button "{NO}"' in tree, tree


def test_text_written_to_attack_the_browser_is_shown_as_text_on_the_card(chat: Page):
    offer_this(chat, {"category": "other", "problem_summary": HOSTILE, "steps_tried": [HOSTILE, "[x](javascript:window.attacked=true)"]})
    card = chat.locator(CARD)
    expect(card.locator(":scope > p:not(.hint)")).to_have_text(HOSTILE)
    expect(card.locator("li").first).to_have_text(HOSTILE)
    card.get_by_role("button", name=YES).click()
    expect(card.get_by_label(EMAIL)).to_be_focused()
    expect(card.locator("img, script, a")).to_have_count(0)
    assert chat.evaluate("window.attacked") is None


# ---- Yes -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["click", "Enter", "Space"])
def test_yes_opens_the_form_at_the_address_box_and_sends_nothing(chat: Page, stage, how):
    made = ticket_requests(chat)
    offer(chat)
    card = chat.locator(CARD)
    if how == "click":
        card.get_by_role("button", name=YES).click()
    else:
        card.get_by_role("button", name=YES).focus()
        chat.keyboard.press(how)
    expect(card.locator("form")).to_have_count(1)
    expect(card.get_by_label(EMAIL)).to_be_focused()
    expect(card.get_by_label(EMAIL)).to_have_value("")
    # The question's buttons have gone; the form's own have taken their place.
    expect(card.get_by_role("button")).to_have_text(["Cancel", "Send to IT staff"])
    # What would be sent is still in view above the form.
    expect(card.get_by_role("heading", name=QUESTION)).to_be_visible()
    expect(card.locator(":scope > p:not(.hint)")).to_have_text("The student's university account is locked.")
    chat.wait_for_timeout(300)
    assert stage.tickets == [] and made == []


def test_the_address_box_the_student_lands_on_says_what_it_is_for(chat: Page):
    offer(chat)
    card = chat.locator(CARD)
    card.get_by_role("button", name=YES).click()
    box = chat.locator(":focus")
    expect(box).to_have_accessible_name(EMAIL)
    expect(box).to_have_accessible_description("Kept with this request and deleted when the request is closed.")
    # Read before the box in the page, so a screen reader meets it on the way down too.
    expect(card.locator("form .notice")).to_contain_text("not yet read by the university's IT Help Desk")


def test_a_double_click_on_yes_opens_one_form_and_presses_nothing_in_it(chat: Page, stage):
    made = ticket_requests(chat)
    offer(chat)
    card = chat.locator(CARD)
    card.get_by_role("button", name=YES).dblclick()
    expect(card.locator("form")).to_have_count(1)
    chat.wait_for_timeout(300)
    # The second click lands where the button was. It must not send, cancel or complain about the address.
    expect(card.get_by_role("button", name="Send to IT staff")).to_be_enabled()
    expect(card.get_by_label("Include this conversation, so I do not have to explain again")).not_to_be_checked()
    expect(card.locator("[role=status]")).to_be_empty()
    assert stage.tickets == [] and made == []


# ---- No ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["click", "Enter", "Space"])
def test_no_sends_nothing_says_so_and_keeps_keyboard_focus(chat: Page, stage, how):
    made = ticket_requests(chat)
    offer(chat)
    card = chat.locator(CARD)
    if how == "click":
        card.get_by_role("button", name=NO).click()
    else:
        card.get_by_role("button", name=NO).focus()
        chat.keyboard.press(how)
    said = card.get_by_role("status")
    expect(said).to_have_text(DECLINED)
    expect(said).to_be_visible()
    expect(said).to_be_focused()
    expect(card.locator("button, form, input")).to_have_count(0)
    # Tab from there goes on to the message box, where the student was told to carry on.
    chat.keyboard.press("Tab")
    assert focused(chat) == "textarea#message"
    chat.wait_for_timeout(300)
    assert stage.tickets == [] and made == [] and chat.complaints == []


def test_after_no_the_chat_carries_on_with_everything_said_so_far(chat: Page, stage):
    made = ticket_requests(chat)
    offer(chat)
    chat.locator(CARD).get_by_role("button", name=NO).click()
    ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(2)
    expect(chat.locator(ASSISTANT).last.locator("ol > li")).to_have_count(3)
    asked = stage.conversations[-1]
    assert asked[0] == "my account is locked" and "I can pass it to them for you." in asked[1] and asked[2] == "my wifi will not connect"
    # The closed offer stays as it was left, and New chat was never held back by it.
    expect(chat.locator(CARD).get_by_role("status")).to_have_text(DECLINED)
    expect(chat.locator("#new-chat")).to_be_enabled()
    assert stage.tickets == [] and made == []


def test_a_double_click_on_no_closes_the_offer_once(chat: Page, stage):
    offer(chat)
    card = chat.locator(CARD)
    card.get_by_role("button", name=NO).dblclick()
    expect(card.get_by_role("status")).to_have_count(1)
    expect(card.get_by_text(DECLINED)).to_have_count(1)
    assert stage.tickets == []


def test_no_on_one_offer_leaves_another_open(chat: Page, stage):
    offer(chat)
    offer(chat, 2)
    first, second = chat.locator(CARD).nth(0), chat.locator(CARD).nth(1)
    first.get_by_role("button", name=NO).click()
    expect(first.get_by_role("status")).to_have_text(DECLINED)
    expect(second.get_by_role("button")).to_have_text([NO, YES])
    second.get_by_role("button", name=YES).click()
    expect(second.get_by_label(EMAIL)).to_be_focused()
    expect(first.locator("form")).to_have_count(0)


def test_new_chat_clears_an_unanswered_offer(chat: Page, stage):
    offer(chat)
    chat.click("#new-chat")
    expect(chat.locator(CARD)).to_have_count(0)
    expect(chat.locator(".welcome")).to_be_visible()
    assert stage.tickets == []


# ---- Seeing it and reaching it ---------------------------------------------------------------------

def test_the_keyboard_reaches_no_then_yes_and_each_shows_a_focus_ring(chat: Page):
    ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    offer(chat)
    # From the link in the first answer, forwards: No, Yes, then the message box.
    chat.locator(f"{ASSISTANT} .sources a").focus()
    seen = []
    for _ in range(3):
        chat.keyboard.press("Tab")
        seen.append(chat.evaluate("""() => { const e = document.activeElement, s = getComputedStyle(e);
            return [e.id || e.textContent, s.outlineStyle, parseFloat(s.outlineWidth)]; }"""))
    assert [name for name, _, _ in seen] == [NO, YES, "message"]
    assert all(style == "solid" and width >= 2 for _, style, width in seen), seen


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_choice_its_focus_ring_and_the_answer_to_no_are_readable(chat: Page, scheme):
    chat.emulate_media(color_scheme=scheme)
    offer(chat)
    showing = [f"{CARD} h3", f"{CARD} .hint", f"{CARD} > p:not(.hint)", f"{CARD} li", f"{CARD} button.quiet", f"{CARD} button:not(.quiet)"]
    ratios = {selector: chat.evaluate(CONTRAST, selector) for selector in showing}
    chat.locator(CARD).get_by_role("button", name=YES).focus()
    chat.keyboard.press("Shift+Tab")        # keyboard focus, so the ring is drawn, on No
    ring = chat.evaluate("""() => {
      const parse = c => c.match(/[\\d.]+/g).map(Number);
      const lum = ([r, g, b]) => [r, g, b].map(v => v / 255).map(v => v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
        .reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
      const [x, y] = [getComputedStyle(document.activeElement).outlineColor, getComputedStyle(document.querySelector('#messages')).backgroundColor]
        .map(c => lum(parse(c))).sort((p, q) => q - p);
      return [document.activeElement.textContent, (x + 0.05) / (y + 0.05)];
    }""")
    chat.keyboard.press("Enter")
    expect(chat.locator(f"{CARD} [role=status]")).to_have_text(DECLINED)
    ratios[f"{CARD} [role=status]"] = chat.evaluate(CONTRAST, f"{CARD} [role=status]")
    assert all(ratio is not None for ratio in ratios.values()), ratios
    assert {selector: round(ratio, 2) for selector, ratio in ratios.items() if ratio < AA_NORMAL_TEXT} == {}
    assert ring[0] == NO and ring[1] >= 3, ring


@pytest.mark.parametrize("width", [320, 640], ids=["phone", "double size"])
def test_the_choice_fits_a_narrow_screen_with_buttons_big_enough_to_press(chat: Page, width):
    # 320 is a small phone. 640 is how a 1280-pixel window lays out when enlarged to 200%.
    chat.set_viewport_size({"width": width, "height": 640})
    offer(chat)
    assert chat.evaluate(FITS)
    buttons = chat.evaluate(BUTTONS)
    assert [button["name"] for button in buttons] == [NO, YES]
    assert all(button["height"] >= 44 and button["inside"] for button in buttons), buttons


@pytest.mark.parametrize("width", [
    # Regression, 2026-11-29: at 320 wide the two buttons shared one row, "Yes, pass it on" was left 56
    # pixels, and its words broke after every letter or two.
    pytest.param(320, id="phone"),
    pytest.param(640, id="double size"),
])
def test_no_word_on_the_choice_buttons_is_broken_across_lines(chat: Page, width):
    chat.set_viewport_size({"width": width, "height": 640})
    offer(chat)
    buttons = chat.evaluate(BUTTONS)
    assert [button["name"] for button in buttons if button["broken"]] == [], buttons


def test_the_answer_to_no_fits_a_phone_screen(chat: Page):
    chat.set_viewport_size({"width": 320, "height": 640})
    offer(chat)
    chat.locator(CARD).get_by_role("button", name=NO).click()
    expect(chat.locator(CARD).get_by_role("status")).to_be_in_viewport(ratio=1)
    assert chat.evaluate(FITS)


def test_the_card_says_staff_reply_by_email_whatever_the_assistant_wrote(chat: Page):
    """Found 2026-11-29: asked for a call back, the assistant said it could arrange one. The card
    states how staff reply itself, so the student is told the truth whatever the reply says."""
    chat.fill("#message", "my account is locked")
    chat.click("#send")
    card = chat.locator(".message.assistant .handover")
    expect(card.locator(".staff-reply")).to_have_text("IT staff reply by email. A phone call cannot be arranged from this chat.")
    # It comes before the choice, so it is read before Yes is pressed.
    assert card.evaluate("card => card.querySelector('.staff-reply').compareDocumentPosition(card.querySelector('.choice')) & Node.DOCUMENT_POSITION_FOLLOWING") != 0
