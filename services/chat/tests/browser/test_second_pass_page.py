"""Second pass on the page fixes of 2026-11-24, from testing.

Each fix (text kept on failure, a reply that cannot be drawn, Back, forced colours, right-to-left text,
line endings, busy, New chat held while a ticket is sending, focus after the form, a refused address,
the notice before the address) is pushed at its neighbouring cases here.
"""

import json

import pytest
from playwright.sync_api import Page, expect

BOX = "#message"
STUDENT = ".message.student"
ASSISTANT = ".message.assistant"
NOTICE = "#messages > .notice"
CARD = ".handover"
EMAIL = "Email address for IT staff to reply to"
SEND = "Send to IT staff"
YES = "Yes, pass it on"
NO = "No, keep trying"
ADDRESS = "jo.bloggs@example.test"
BUSY = "The IT help assistant is very busy at the moment. Please try again in a few seconds."
UNEXPECTED = "Something went wrong. Please try again."


def ask(page: Page, text: str) -> None:
    page.fill(BOX, text)
    page.click("#send")


def reply(text: str, sources=None, handover=None) -> dict:
    return {"reply": text, "basis": "none", "sources": sources or [], "handover": handover}


def answer_with(page: Page, body, status: int = 200, content_type: str = "application/json") -> None:
    text = body if isinstance(body, str) else json.dumps(body)
    page.route("**/api/chat", lambda route: route.fulfill(status=status, content_type=content_type, body=text))


def offer(page: Page, count: int = 1, accept: bool = True) -> None:
    """Get one more offer of IT staff and, unless told not to, say Yes to it, which opens its form."""
    ask(page, "my account is locked")
    expect(page.locator(CARD)).to_have_count(count)
    if accept:
        page.locator(CARD).nth(count - 1).get_by_role("button", name=YES).click()


def hold_tickets(page: Page) -> list:
    held: list = []
    page.route("**/api/tickets", lambda route: held.append(route))
    return held


def focused(page: Page) -> str:
    return page.evaluate("document.activeElement ? document.activeElement.localName + '#' + document.activeElement.id : 'none'")


# ---- Defects -------------------------------------------------------------------------------------

def test_text_typed_while_waiting_survives_when_the_failed_message_was_long(chat: Page, stage):
    stage.gate.clear()
    ask(chat, "outage " + "x" * 1990)
    expect(chat.locator("#status")).not_to_be_empty()
    chat.fill(BOX, "a second thought")
    stage.gate.set()
    expect(chat.locator(NOTICE)).to_have_count(1)
    assert "a second thought" in chat.input_value(BOX)


@pytest.mark.parametrize("ending", ["\x85", "\x0b", "\x0c"], ids=["NEL", "VT", "FF"])
def test_rarer_line_endings_also_split_a_reply_into_steps(chat: Page, ending):
    answer_with(chat, reply(ending.join(["1. Open Settings.", "2. Choose Wi-Fi.", "3. Forget the network."])))
    ask(chat, "wifi")
    expect(chat.locator(f"{ASSISTANT} ol li")).to_have_count(3)


def test_after_a_failed_send_keyboard_focus_is_still_on_the_form(chat: Page):
    chat.route("**/api/tickets", lambda route: route.fulfill(
        status=503, content_type="application/json", body=json.dumps({"code": "unavailable", "message": "Not available."})))
    offer(chat)
    card = chat.locator(CARD)
    card.get_by_label(EMAIL).fill(ADDRESS)
    card.get_by_role("button", name=SEND).focus()
    chat.keyboard.press("Enter")
    expect(card.locator("[role=status] .notice")).to_have_text("Not available.")
    assert focused(chat) not in ("body#", "none")


# ---- The fixes, and their neighbours, that hold ----------------------------------------------------

@pytest.mark.parametrize("failure", ["503 empty", "503 html", "abort", "500 json"])
def test_text_typed_while_waiting_survives_each_kind_of_failure(chat: Page, failure):
    held = []
    chat.route("**/api/chat", lambda route: held.append(route))
    ask(chat, "first question")
    expect(chat.locator("#status")).not_to_be_empty()
    chat.fill(BOX, "typed while waiting")
    route = held[0]
    if failure == "abort":
        route.abort()
    elif failure == "503 empty":
        route.fulfill(status=503, body="")
    elif failure == "503 html":
        route.fulfill(status=503, content_type="text/html", body="<html>Service Unavailable</html>")
    else:
        route.fulfill(status=500, content_type="application/json", body=json.dumps({"code": "internal_error", "message": "Oops."}))
    expect(chat.locator(NOTICE)).to_have_count(1)
    expect(chat.locator(BOX)).to_have_value("first question\ntyped while waiting")


@pytest.mark.parametrize(("status", "body", "content_type", "shown"), [
    (503, "", "text/plain", BUSY),
    (503, "<html>Service Unavailable</html>", "text/html", BUSY),
    (503, json.dumps({"code": "busy"}), "application/json", BUSY),
    (502, "", "text/plain", UNEXPECTED),
    (504, "<html>Gateway Timeout</html>", "text/html", UNEXPECTED),
])
def test_a_503_without_a_message_of_ours_is_shown_as_busy_and_others_as_unexpected(chat: Page, status, body, content_type, shown):
    answer_with(chat, body, status, content_type)
    ask(chat, "first question")
    expect(chat.locator(NOTICE)).to_have_text(shown)


def test_a_ticket_turned_away_with_a_bare_503_is_shown_as_busy(chat: Page):
    chat.route("**/api/tickets", lambda route: route.fulfill(status=503, body=""))
    offer(chat)
    card = chat.locator(CARD)
    card.get_by_label(EMAIL).fill(ADDRESS)
    card.get_by_role("button", name=SEND).click()
    expect(card.locator("[role=status] .notice")).to_have_text(BUSY)


@pytest.mark.parametrize("answer", [
    reply("ok", sources=[None]),
    reply("ok", handover="not an object"),
    reply("ok", handover={"category": "wifi", "problem_summary": "x", "steps_tried": None}),
], ids=["null source", "handover a string", "steps null"])
def test_other_replies_that_cannot_be_drawn_do_not_join_the_conversation(chat: Page, stage, answer):
    answer_with(chat, answer)
    ask(chat, "first question")
    expect(chat.locator(NOTICE)).to_have_count(1)
    expect(chat.locator(ASSISTANT)).to_have_count(0)
    chat.unroute("**/api/chat")
    ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    assert stage.conversations[-1] == ["my wifi will not connect"]


def test_going_back_does_not_bring_back_an_address_typed_into_a_hand_over(chat: Page, service: str):
    offer(chat)
    chat.locator(CARD).get_by_label(EMAIL).fill(ADDRESS)
    chat.goto(service + "/healthz")
    chat.go_back()
    expect(chat.locator(".welcome")).to_be_visible()
    expect(chat.locator(CARD)).to_have_count(0)
    assert ADDRESS not in chat.content()


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\r", " ", " "], ids=["LF", "CRLF", "CR", "LS", "PS"])
def test_each_common_line_ending_splits_a_reply_into_steps(chat: Page, ending):
    answer_with(chat, reply(ending.join(["Try this:", "1. Open Settings.", "2. Choose Wi-Fi.", "3. Forget the network."])))
    ask(chat, "wifi")
    expect(chat.locator(f"{ASSISTANT} ol li")).to_have_count(3)
    expect(chat.locator(f"{ASSISTANT} p").first).to_have_text("Try this:")


def test_right_to_left_steps_and_hand_over_text_are_laid_out_right_to_left(chat: Page):
    arabic = "افتح الإعدادات"
    answer_with(chat, reply(f"1. {arabic}\n2. {arabic}", handover={"category": "wifi", "problem_summary": arabic, "steps_tried": [arabic]}))
    ask(chat, "wifi")
    expect(chat.locator(CARD)).to_have_count(1)
    # Two steps in the reply, then the summary and the one step on the card.
    directions = chat.evaluate("[...document.querySelectorAll('.message.assistant li, .handover > p:not(.hint)')].map(e => getComputedStyle(e).direction)")
    assert directions == ["rtl"] * 4, directions
    assert chat.locator(f"{CARD} .hint").evaluate_all("hints => hints.map(e => getComputedStyle(e).direction)") == ["ltr", "ltr"]
    # The page's own English words around them stay left to right.
    assert chat.locator(f"{CARD} h3").evaluate("e => getComputedStyle(e).direction") == "ltr"


def test_in_forced_colours_every_button_has_an_edge_enabled_or_disabled(chat: Page, stage):
    chat.emulate_media(forced_colors="active")
    offer(chat, accept=False)
    offer(chat, 2)                               # one card showing Yes and No, one showing the form
    stage.gate.clear()
    ask(chat, "my wifi will not connect")        # Send, Ask IT staff and New chat are now disabled
    edges = chat.evaluate("""[...document.querySelectorAll('button')].map(e => {
        const s = getComputedStyle(e);
        return [e.textContent, e.disabled, s.borderTopStyle, parseFloat(s.borderTopWidth), s.borderTopColor, s.backgroundColor]; })""")
    stage.gate.set()
    assert sorted(name for name, *_ in edges) == sorted(["New chat", NO, YES, "Cancel", SEND, "Ask IT staff", "Send"])
    assert sorted(name for name, disabled, *_ in edges if disabled) == ["Ask IT staff", "New chat", "Send"]
    for name, _, style, width, colour, background in edges:
        assert style == "solid" and width >= 1 and colour not in ("rgba(0, 0, 0, 0)", background), (name, colour, background)


# New chat while tickets are sending

def _send(card) -> None:
    card.get_by_label(EMAIL).fill(ADDRESS)
    card.get_by_role("button", name=SEND).click()


@pytest.mark.parametrize("failure", ["503", "422 address", "abort", "200 without reference", "200 not json"])
def test_new_chat_comes_back_after_each_way_a_ticket_can_fail(chat: Page, failure):
    held = hold_tickets(chat)
    offer(chat)
    _send(chat.locator(CARD))
    expect(chat.locator("#new-chat")).to_be_disabled()
    route = held[0]
    if failure == "abort":
        route.abort()
    elif failure == "503":
        route.fulfill(status=503, content_type="application/json", body=json.dumps({"code": "unavailable", "message": "Not available."}))
    elif failure == "422 address":
        route.fulfill(status=422, content_type="application/json", body=json.dumps({"code": "invalid_request", "message": "Please enter a valid email address."}))
    elif failure == "200 without reference":
        route.fulfill(status=201, content_type="application/json", body=json.dumps({"ref": "x"}))
    else:
        route.fulfill(status=201, content_type="text/html", body="<html>captive portal</html>")
    expect(chat.locator(f"{CARD} [role=status] .notice")).to_be_visible()
    expect(chat.locator("#new-chat")).to_be_enabled()
    chat.click("#new-chat")
    expect(chat.locator(".welcome")).to_be_visible()


def test_new_chat_is_held_until_both_of_two_tickets_have_come_back(chat: Page):
    held = hold_tickets(chat)
    offer(chat)
    offer(chat, 2)
    first, second = chat.locator(CARD).nth(0), chat.locator(CARD).nth(1)
    _send(first)
    _send(second)
    expect(chat.locator("#new-chat")).to_be_disabled()
    held[0].continue_()
    expect(first.locator(".sent")).to_be_visible()
    expect(chat.locator("#new-chat")).to_be_disabled()
    held[1].abort()
    expect(second.locator("[role=status] .notice")).to_be_visible()
    expect(chat.locator("#new-chat")).to_be_enabled()


@pytest.mark.parametrize(("refusal", "said"), [(NO, "Not passed to IT staff."), ("Cancel", "Not sent to IT staff.")])
def test_declining_one_offer_while_another_sends_keeps_new_chat_held_then_frees_it(chat: Page, refusal, said):
    held = hold_tickets(chat)
    offer(chat)
    offer(chat, 2, accept=refusal == "Cancel")
    _send(chat.locator(CARD).nth(0))
    chat.locator(CARD).nth(1).get_by_role("button", name=refusal).click()
    expect(chat.locator(CARD).nth(1)).to_contain_text(said)
    expect(chat.locator("#new-chat")).to_be_disabled()
    held[0].continue_()
    expect(chat.locator(CARD).nth(0).locator(".sent")).to_be_visible()
    expect(chat.locator("#new-chat")).to_be_enabled()


def test_a_ticket_whose_answer_never_comes_frees_new_chat_when_the_page_gives_up(chat: Page, service: str):
    chat.clock.install()
    chat.goto(service + "/")
    hold_tickets(chat)
    offer(chat)
    _send(chat.locator(CARD))
    expect(chat.locator("#new-chat")).to_be_disabled()
    chat.clock.run_for(91_000)
    expect(chat.locator(f"{CARD} [role=status] .notice")).to_have_text("The IT help assistant took too long to answer. Please try again.")
    expect(chat.locator("#new-chat")).to_be_enabled()
    expect(chat.locator(CARD).get_by_role("button", name=SEND)).to_be_enabled()


def test_new_chat_stays_held_while_a_ticket_sends_even_after_a_chat_reply_arrives(chat: Page, stage):
    held = hold_tickets(chat)
    offer(chat)
    _send(chat.locator(CARD))
    ask(chat, "my wifi will not connect")          # a chat request starts and ends while the ticket is out
    expect(chat.locator(ASSISTANT)).to_have_count(2)
    expect(chat.locator("#new-chat")).to_be_disabled()
    held[0].continue_()
    expect(chat.locator(f"{CARD} .sent")).to_be_visible()
    expect(chat.locator("#new-chat")).to_be_enabled()


# Focus, refusals and the notice

@pytest.mark.parametrize(("how", "said"), [
    ("sent", "Sent to IT staff. Your reference is IT-7K3F-Q9XD."),
    ("cancelled", "Not sent to IT staff."),
    ("declined", "Not passed to IT staff. Carry on with your question below."),
])
def test_focus_lands_on_the_outcome_which_is_a_status_with_the_result(chat: Page, how, said):
    offer(chat, accept=how != "declined")
    card = chat.locator(CARD)
    if how == "sent":
        card.get_by_label(EMAIL).fill(ADDRESS)
        card.get_by_label(EMAIL).press("Enter")
    else:
        card.get_by_role("button", name="Cancel" if how == "cancelled" else NO).focus()
        chat.keyboard.press("Space")
    status = card.get_by_role("status")
    expect(status).to_have_count(1)
    expect(status).to_be_focused()
    expect(status).to_have_text(said)
    # Tab from there goes on through the page, not back to the top.
    chat.keyboard.press("Tab")
    assert focused(chat) == "textarea#message"


def test_an_address_refused_by_the_service_is_marked_invalid_focused_and_cleared_once_corrected(chat: Page, stage):
    offer(chat)
    card = chat.locator(CARD)
    box = card.get_by_label(EMAIL)
    box.fill("jö@example.test")           # passes the page's own check; the service refuses non-ASCII local parts
    card.get_by_role("button", name=SEND).click()
    expect(card.locator("[role=status] .notice")).to_have_text("Please use an email address written in plain English letters; this pilot cannot take others.")
    expect(box).to_have_attribute("aria-invalid", "true")
    expect(box).to_be_focused()
    box.fill(ADDRESS)
    box.press("Enter")
    expect(card.locator(".sent")).to_be_visible()
    assert len(stage.tickets) == 1


def test_the_pilot_notice_and_what_is_kept_are_read_before_the_address_box(chat: Page):
    offer(chat)
    order = chat.evaluate("""[...document.querySelectorAll('.handover form *')]
        .filter(e => e.matches('.notice, input[type=email], .hint, label'))
        .map(e => e.matches('input[type=email]') ? 'INPUT' : e.textContent.trim())""")
    assert order.index("INPUT") > order.index(next(t for t in order if t.startswith("This is a pilot")))
    pilot = chat.locator(f"{CARD} .notice")
    expect(pilot).to_be_visible()
    expect(chat.locator(CARD).get_by_text("Kept with this request and deleted when the request is closed.")).to_be_visible()
    # The address box is described by the keeping note, so a screen reader reads it on arrival.
    described = chat.locator(CARD).get_by_label(EMAIL).get_attribute("aria-describedby").split()
    assert chat.locator(f"#{described[0]}").inner_text() == "Kept with this request and deleted when the request is closed."
