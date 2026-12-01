"""More ways a student, a network or an odd answer can push the hand-over form, from testing.

Answers from /api/chat and /api/tickets are replaced where a test needs an exact body or a delay
(page.route); everything else goes to the stand-in service in conftest.py.

Since 2026-11-29 the form opens only after the student answers "Yes, pass it on". The helpers here
press it, so these tests still push at the form; the Yes / No choice has test_hand_over_choice.py.
"""

import json

import pytest
from playwright.sync_api import Page, expect

ASSISTANT = ".message.assistant"
CARD = ".handover"
EMAIL = "Email address for IT staff to reply to"
INCLUDE = "Include this conversation, so I do not have to explain again"
SEND = "Send to IT staff"
YES = "Yes, pass it on"
NO = "No, keep trying"
FITS = "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
ADDRESS = "jo.bloggs@example.test"


def ask(page: Page, text: str) -> None:
    page.fill("#message", text)
    page.click("#send")


def offer(page: Page, count: int = 1, accept: bool = True) -> None:
    """Get one more offer of IT staff and, unless told not to, say Yes to it, which opens its form."""
    ask(page, "my account is locked")
    expect(page.locator(CARD)).to_have_count(count)
    if accept:
        page.locator(CARD).nth(count - 1).get_by_role("button", name=YES).click()


def offer_this(page: Page, handover: dict, accept: bool = True) -> None:
    """Have the page shown an offer with exactly this content, as the service would send it."""
    body = json.dumps({"reply": "I can pass this to IT staff.", "basis": "none", "sources": [], "handover": handover})
    page.route("**/api/chat", lambda route: route.fulfill(status=200, content_type="application/json", body=body))
    ask(page, "help")
    expect(page.locator(CARD)).to_have_count(1)
    page.unroute("**/api/chat")
    if accept:
        page.locator(CARD).get_by_role("button", name=YES).click()


def tickets_answer(page: Page, status: int, body: str) -> None:
    page.route("**/api/tickets", lambda route: route.fulfill(status=status, content_type="application/json", body=body))


def fill_and_send(card, address: str = ADDRESS, include: bool = False) -> None:
    card.get_by_label(EMAIL).fill(address)
    if include:
        card.get_by_label(INCLUDE).check()
    card.get_by_role("button", name=SEND).click()


def focused(page: Page) -> str:
    return page.evaluate("document.activeElement ? document.activeElement.localName + '#' + document.activeElement.id : 'none'")


# ---- Defects -------------------------------------------------------------------------------------

def test_new_chat_while_a_ticket_is_sending_does_not_lose_the_reference(chat: Page, stage):
    held = []
    chat.route("**/api/tickets", lambda route: held.append(route))
    offer(chat)
    fill_and_send(chat.locator(CARD))
    expect(chat.locator(CARD)).to_contain_text("Sending")
    chat.click("#new-chat", timeout=2000, force=True)
    held[0].continue_()
    chat.wait_for_timeout(500)
    assert len(stage.tickets) == 1          # the ticket was stored...
    # ...so the student must still be able to see its reference.
    expect(chat.get_by_text("Your reference is IT-7K3F-Q9XD")).to_be_visible(timeout=2000)


@pytest.mark.parametrize("outcome", ["sent", "cancelled", "declined"])
def test_keyboard_focus_is_not_lost_after_the_buttons_go(chat: Page, outcome):
    offer(chat, accept=outcome != "declined")
    card = chat.locator(CARD)
    if outcome == "sent":
        card.get_by_label(EMAIL).fill(ADDRESS)
        card.get_by_role("button", name=SEND).focus()
        chat.keyboard.press("Enter")
        expect(card.locator(".sent")).to_be_visible()
    elif outcome == "cancelled":
        card.get_by_role("button", name="Cancel").focus()
        chat.keyboard.press("Enter")
        expect(card).to_contain_text("Not sent to IT staff.")
    else:
        card.get_by_role("button", name=NO).focus()
        chat.keyboard.press("Enter")
        expect(card).to_contain_text("Not passed to IT staff.")
    assert focused(chat) not in ("body#", "none")
    assert chat.evaluate("document.activeElement.closest('.handover') !== null")


# ---- Behaviour that holds ------------------------------------------------------------------------

def test_enter_in_the_address_field_sends_once(chat: Page, stage):
    offer(chat)
    card = chat.locator(CARD)
    card.get_by_label(EMAIL).fill(ADDRESS)
    card.get_by_label(EMAIL).press("Enter")
    expect(card.locator(".sent")).to_be_visible()
    assert len(stage.tickets) == 1


def test_while_sending_both_buttons_are_disabled_and_enter_sends_nothing_more(chat: Page, stage):
    held = []
    chat.route("**/api/tickets", lambda route: held.append(route))
    offer(chat)
    card = chat.locator(CARD)
    fill_and_send(card)
    expect(card.get_by_role("status")).to_have_text("Sending…")
    expect(card.get_by_role("button", name=SEND)).to_be_disabled()
    expect(card.get_by_role("button", name="Cancel")).to_be_disabled()
    card.get_by_label(EMAIL).press("Enter")
    chat.wait_for_timeout(300)
    assert len(held) == 1
    held[0].continue_()
    expect(card.locator(".sent")).to_be_visible()
    assert len(stage.tickets) == 1


@pytest.mark.parametrize("refusal", [NO, "Cancel"])
def test_declining_then_asking_again_gives_a_fresh_form_that_sends(chat: Page, stage, refusal):
    offer(chat, accept=refusal == "Cancel")
    chat.locator(CARD).get_by_role("button", name=refusal).click()
    expect(chat.locator(CARD).locator("button")).to_have_count(0)      # the first offer is closed for good
    offer(chat, count=2)
    second = chat.locator(CARD).nth(1)
    expect(second.get_by_label(INCLUDE)).not_to_be_checked()
    fill_and_send(second)
    expect(second.locator(".sent")).to_be_visible()
    expect(chat.locator(CARD).first.locator("form")).to_have_count(0)
    assert len(stage.tickets) == 1


def test_two_offers_in_one_chat_each_send_their_own_ticket(chat: Page, stage):
    offer(chat)
    offer(chat, count=2)
    first, second = chat.locator(CARD).nth(0), chat.locator(CARD).nth(1)
    ids = chat.evaluate("[...document.querySelectorAll('.handover input')].map(e => e.id)")
    assert len(ids) == len(set(ids)) == 4      # each label points at its own field
    every_id = chat.evaluate("[...document.querySelectorAll('[id]')].map(e => e.id)")
    assert len(every_id) == len(set(every_id))
    fill_and_send(first, "first@example.test")
    fill_and_send(second, "second@example.test", include=True)
    expect(chat.locator(f"{CARD} .sent")).to_have_count(2)
    assert [t.contact_email for t in stage.tickets] == ["first@example.test", "second@example.test"]
    assert stage.tickets[0].conversation is None and len(stage.tickets[1].conversation) == 4


def test_the_tick_box_sends_the_conversation_as_it_stands_when_send_is_pressed(chat: Page, stage):
    offer(chat)
    ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(2)
    fill_and_send(chat.locator(CARD), include=True)
    expect(chat.locator(f"{CARD} .sent")).to_be_visible()
    texts = [m.text for m in stage.tickets[0].conversation]
    assert len(texts) == 4 and texts[2] == "my wifi will not connect"


def test_a_ticket_can_be_sent_from_the_longest_chat_the_page_allows(chat: Page, stage):
    for _ in range(9):
        ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(9)
    offer(chat)         # the 19th message, and the 20th is the offer
    fill_and_send(chat.locator(CARD), include=True)
    expect(chat.locator(f"{CARD} .sent")).to_be_visible()
    assert len(stage.tickets[0].conversation) == 20


def test_when_the_network_fails_the_form_stays_and_nothing_is_stored(chat: Page, stage):
    chat.route("**/api/tickets", lambda route: route.abort("connectionreset"))
    offer(chat)
    card = chat.locator(CARD)
    fill_and_send(card)
    expect(card.locator("[role=status] .notice")).to_have_text("Could not reach the IT help assistant. Check your connection and try again.")
    expect(card.get_by_role("button", name=SEND)).to_be_enabled()
    expect(card.get_by_role("button", name="Cancel")).to_be_enabled()
    assert stage.tickets == []


@pytest.mark.parametrize(("status", "body"), [
    (201, "{}"), (200, '{"ref": "IT-7K3F-Q9XD"}'), (201, '{"reference": 42}'), (201, "not json"), (500, "<html>proxy</html>"),
])
def test_an_answer_without_a_reference_is_not_shown_as_sent(chat: Page, status, body):
    tickets_answer(chat, status, body)
    offer(chat)
    card = chat.locator(CARD)
    fill_and_send(card)
    expect(card.locator("[role=status] .notice")).to_have_text("Something went wrong. Please try again.")
    expect(card.locator(".sent")).to_have_count(0)
    expect(card.get_by_role("button", name=SEND)).to_be_enabled()


def test_a_reference_carrying_markup_is_shown_as_text(chat: Page):
    tickets_answer(chat, 201, json.dumps({"reference": "<img src=x onerror=\"window.attacked=true\">"}))
    offer(chat)
    fill_and_send(chat.locator(CARD))
    expect(chat.locator(f"{CARD} .sent")).to_contain_text("<img src=x")
    assert chat.evaluate("window.attacked") is None and chat.locator(f"{CARD} img").count() == 0


def test_the_page_shows_the_services_own_refusal(chat: Page, stage):
    tickets_answer(chat, 422, json.dumps({"code": "invalid_request", "message": "Please enter a valid email address."}))
    offer(chat)
    card = chat.locator(CARD)
    fill_and_send(card)
    expect(card.locator("[role=status] .notice")).to_have_text("Please enter a valid email address.")


@pytest.mark.parametrize(("typed", "sent"), [("\t jo.bloggs@example.test \n", "jo.bloggs@example.test"), ("JO@EXAMPLE.TEST", "JO@EXAMPLE.TEST")])
def test_a_pasted_address_is_sent_without_its_surrounding_space(chat: Page, stage, typed, sent):
    offer(chat)
    fill_and_send(chat.locator(CARD), typed)
    expect(chat.locator(f"{CARD} .sent")).to_be_visible()
    assert stage.tickets[0].contact_email == sent


def test_an_invisible_character_in_the_address_is_refused_by_the_service_and_shown(chat: Page, stage):
    # The page's own check lets a zero-width space through (JavaScript's \s does not include it);
    # the service refuses any address not written in plain ASCII, and its message reaches the student.
    offer(chat)
    card = chat.locator(CARD)
    fill_and_send(card, "jo" + chr(0x200B) + "@example.test")
    expect(card.locator("[role=status] .notice")).to_have_text("Please use an email address written in plain English letters; this pilot cannot take others.")
    assert stage.tickets == []


def test_an_international_address_reaches_the_service_in_a_form_it_accepts(chat: Page, stage):
    offer(chat)
    fill_and_send(chat.locator(CARD), "jo@例え.テスト")
    expect(chat.locator(f"{CARD} .sent")).to_be_visible()
    assert stage.tickets[0].contact_email in ("jo@例え.テスト", "jo@xn--r8jz45g.xn--zckzah")


@pytest.mark.parametrize("typed", ["jo @example.test", "jo@exam ple.test", "jo@example.test.", "jo@@example.test"])
def test_an_address_with_a_space_or_stray_character_inside_is_caught_on_the_page(chat: Page, stage, typed):
    requests = []
    chat.on("request", lambda request: requests.append(request.url) if request.url.endswith("/api/tickets") else None)
    offer(chat)
    card = chat.locator(CARD)
    fill_and_send(card, typed)
    expect(card.locator("[role=status] .notice")).to_have_text("Please enter a valid email address.")
    expect(card.get_by_label(EMAIL)).to_be_focused()
    assert requests == [] and stage.tickets == []


def test_a_long_unbroken_right_to_left_summary_fits_a_phone_and_keeps_its_direction(chat: Page):
    chat.set_viewport_size({"width": 320, "height": 640})
    summary = "‮" + "لا يمكنني الاتصال بالشبكة اللاسلكية " + "x" * 400
    offer_this(chat, {"category": "wifi", "problem_summary": summary, "steps_tried": ["ש" * 200, "y" * 200]})
    card = chat.locator(CARD)
    assert chat.evaluate(FITS)
    summary_shown = card.locator(":scope > p:not(.hint)")
    expect(summary_shown).to_contain_text("لا يمكنني الاتصال")
    assert summary_shown.get_attribute("dir") == "auto" and card.locator("li").first.get_attribute("dir") == "auto"
    # The override inside the summary stays inside it: the form's own words are not turned round.
    expect(card.get_by_label(EMAIL)).to_be_visible()
    assert card.locator("label").first.evaluate("e => getComputedStyle(e).direction") == "ltr"


@pytest.mark.parametrize(("accept", "controls"), [(False, [NO, YES]), (True, ["email", "Cancel", SEND])], ids=["the choice", "the form"])
def test_in_forced_colours_the_buttons_and_address_box_keep_an_edge(chat: Page, accept, controls):
    chat.emulate_media(forced_colors="active")
    offer(chat, accept=accept)
    edges = chat.evaluate("""[...document.querySelectorAll('.handover button, .handover input[type=email]')].map(e => {
        const s = getComputedStyle(e); return [e.textContent || e.type, s.borderTopStyle, s.borderTopWidth, s.borderTopColor]; })""")
    assert [name for name, *_ in edges] == controls
    assert all(style == "solid" and width != "0px" and color not in ("rgba(0, 0, 0, 0)", "transparent") for _, style, width, color in edges), edges
