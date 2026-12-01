"""Passing a problem to IT staff from the chat page: the form, sending, cancelling, and what is and is not sent.

The form opens when the student answers "Yes, pass it on" to the offer. The offer itself and its
Yes / No choice are tested in test_hand_over_choice.py.
"""

import pytest
from playwright.sync_api import Page, expect

from test_chat_page_accessibility import AA_NORMAL_TEXT, CONTRAST

ASSISTANT = ".message.assistant"
CARD = ".handover"
EMAIL = "Email address for IT staff to reply to"
INCLUDE = "Include this conversation, so I do not have to explain again"
YES = "Yes, pass it on"


def offer(page: Page, accept: bool = True) -> None:
    """Have a short conversation that ends in an offer of IT staff and, unless told not to, say Yes
    to it, which opens the form."""
    page.fill("#message", "my wifi will not connect")
    page.click("#send")
    expect(page.locator(ASSISTANT)).to_have_count(1)
    page.fill("#message", "my account is locked")
    page.click("#send")
    expect(page.locator(CARD)).to_have_count(1)
    if accept:
        page.locator(CARD).get_by_role("button", name=YES).click()


def test_the_form_shows_what_staff_would_be_told_and_asks_before_sending(chat: Page, stage):
    offer(chat)
    card = chat.locator(CARD)
    expect(chat.locator(ASSISTANT).last).to_contain_text("I can pass it to them for you.")
    expect(card).to_contain_text("The student's university account is locked.")
    expect(card.locator("li")).to_have_text("Waited 30 minutes")
    expect(card.get_by_label(EMAIL)).to_be_editable()
    # Said before the address is asked for, not after it has been given: nobody real reads these yet.
    expect(card.locator("form .notice")).to_contain_text("not yet read by the university's IT Help Desk")
    expect(card.locator("form")).to_contain_text("deleted when the request is closed")
    # Sharing the conversation is the student's choice, and the choice starts as "no".
    expect(card.get_by_label(INCLUDE)).not_to_be_checked()
    expect(card.get_by_role("button", name="Send to IT staff")).to_be_enabled()
    expect(card.get_by_role("button", name="Cancel")).to_be_enabled()
    assert stage.tickets == []      # nothing is sent by saying Yes to the offer


def test_sending_gives_a_reference_and_passes_only_what_was_agreed(chat: Page, stage):
    offer(chat)
    card = chat.locator(CARD)
    card.get_by_label(EMAIL).fill("  jo.bloggs@example.test ")
    card.get_by_role("button", name="Send to IT staff").click()
    expect(card.locator(".sent")).to_have_text("Sent to IT staff. Your reference is IT-7K3F-Q9XD.")
    expect(card.locator("form")).to_have_count(0)       # it cannot be sent a second time
    [ticket] = stage.tickets
    assert ticket.contact_email == "jo.bloggs@example.test"
    assert ticket.handover.problem_summary == "The student's university account is locked."
    assert ticket.handover.category.value == "account_sign_in" and ticket.handover.steps_tried == ["Waited 30 minutes"]
    assert ticket.conversation is None


def test_the_conversation_goes_with_it_only_when_the_box_is_ticked(chat: Page, stage):
    sent = []
    chat.on("request", lambda request: sent.append(request.post_data_json) if request.url.endswith("/api/tickets") else None)
    offer(chat)
    card = chat.locator(CARD)
    card.get_by_label(EMAIL).fill("jo.bloggs@example.test")
    card.get_by_label(INCLUDE).check()
    card.get_by_role("button", name="Send to IT staff").click()
    expect(card.locator(".sent")).to_be_visible()
    [ticket] = stage.tickets
    assert [message.text for message in ticket.conversation][0::2] == ["my wifi will not connect", "my account is locked"]
    assert len(ticket.conversation) == 4 and sent[0]["include_conversation"] is True


def test_without_the_tick_the_conversation_never_leaves_the_browser(chat: Page):
    sent = []
    chat.on("request", lambda request: sent.append(request.post_data_json) if request.url.endswith("/api/tickets") else None)
    offer(chat)
    card = chat.locator(CARD)
    card.get_by_label(EMAIL).fill("jo.bloggs@example.test")
    card.get_by_role("button", name="Send to IT staff").click()
    expect(card.locator(".sent")).to_be_visible()
    assert sent[0]["messages"] == [] and sent[0]["include_conversation"] is False
    assert "wifi" not in str(sent[0])


def test_cancelling_the_form_sends_nothing_and_the_chat_carries_on(chat: Page, stage):
    offer(chat)
    card = chat.locator(CARD)
    card.get_by_label(EMAIL).fill("jo.bloggs@example.test")
    card.get_by_role("button", name="Cancel").click()
    expect(card).to_contain_text("Not sent to IT staff.")
    expect(card.locator("form")).to_have_count(0)
    chat.fill("#message", "my wifi will not connect")
    chat.click("#send")
    expect(chat.locator(ASSISTANT)).to_have_count(3)
    assert stage.tickets == []


@pytest.mark.parametrize("address", ["", "jo bloggs", "jo@", "jo@example"])
def test_an_address_that_cannot_be_right_is_caught_and_nothing_is_sent(chat: Page, stage, address):
    offer(chat)
    card = chat.locator(CARD)
    card.get_by_label(EMAIL).fill(address)
    card.get_by_role("button", name="Send to IT staff").click()
    expect(card.locator("[role=status] .notice")).to_have_text("Please enter a valid email address.")
    expect(card.get_by_label(EMAIL)).to_be_focused()
    assert stage.tickets == []


def test_when_sending_fails_the_form_stays_so_it_can_be_tried_again(chat: Page, stage):
    offer(chat)
    card = chat.locator(CARD)
    card.get_by_label(EMAIL).fill("jo@outage.test")
    card.get_by_role("button", name="Send to IT staff").click()
    expect(card.locator("[role=status] .notice")).to_have_text("The IT help assistant is not available at the moment. Please try again in a minute.")
    expect(card.get_by_role("button", name="Send to IT staff")).to_be_enabled()
    card.get_by_label(EMAIL).fill("jo.bloggs@example.test")
    card.get_by_role("button", name="Send to IT staff").click()
    expect(card.locator(".sent")).to_be_visible()
    assert len(stage.tickets) == 1


def test_a_double_click_sends_one_ticket(chat: Page, stage):
    offer(chat)
    card = chat.locator(CARD)
    card.get_by_label(EMAIL).fill("jo.bloggs@example.test")
    card.get_by_role("button", name="Send to IT staff").dblclick()
    expect(card.locator(".sent")).to_be_visible()
    assert len(stage.tickets) == 1


def test_the_whole_hand_over_can_be_done_with_the_keyboard(chat: Page, stage):
    offer(chat, accept=False)
    # From the message box, back into the card: the first button met is Yes, and pressing it opens the
    # form with the address box ready to type in.
    chat.locator("#message").focus()
    chat.keyboard.press("Shift+Tab")
    expect(chat.locator(CARD).get_by_role("button", name=YES)).to_be_focused()
    chat.keyboard.press("Enter")
    expect(chat.locator(CARD).get_by_label(EMAIL)).to_be_focused()
    chat.keyboard.type("jo.bloggs@example.test")
    chat.keyboard.press("Tab")
    chat.keyboard.press("Space")
    chat.keyboard.press("Enter")       # Enter in a form sends it
    expect(chat.locator(f"{CARD} .sent")).to_be_visible()
    assert len(stage.tickets) == 1 and stage.tickets[0].conversation is not None


def test_the_form_can_be_walked_through_and_cancelled_with_the_keyboard(chat: Page, stage):
    offer(chat)
    card = chat.locator(CARD)
    expect(card.get_by_label(EMAIL)).to_be_focused()
    visited = []
    for _ in range(3):
        chat.keyboard.press("Tab")
        visited.append(chat.evaluate("document.activeElement.textContent.trim() || document.activeElement.type"))
    assert visited == ["checkbox", "Cancel", "Send to IT staff"]
    chat.keyboard.press("Shift+Tab")
    chat.keyboard.press("Enter")
    expect(card).to_contain_text("Not sent to IT staff.")
    assert stage.tickets == []


def test_what_happened_is_announced_to_screen_readers(chat: Page):
    offer(chat)
    card = chat.locator(CARD)
    expect(card.get_by_role("status")).to_have_count(1)
    card.get_by_label(EMAIL).fill("jo.bloggs@example.test")
    card.get_by_role("button", name="Send to IT staff").click()
    expect(card.get_by_role("status")).to_contain_text("Your reference is IT-7K3F-Q9XD")


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_hand_over_form_is_readable_in_both_colour_schemes(chat: Page, scheme):
    chat.emulate_media(color_scheme=scheme)
    offer(chat)
    before = [f"{CARD} h3", f"{CARD} .notice", f"{CARD} label", f"{CARD} input[type=email]", f"{CARD} form .hint", f"{CARD} label.tick", f"{CARD} button[type=submit]", f"{CARD} button.quiet"]
    ratios = {selector: chat.evaluate(CONTRAST, selector) for selector in before}
    chat.locator(CARD).get_by_label(EMAIL).fill("jo.bloggs@example.test")
    chat.locator(CARD).get_by_role("button", name="Send to IT staff").click()
    expect(chat.locator(f"{CARD} .sent")).to_be_visible()
    ratios |= {selector: chat.evaluate(CONTRAST, selector) for selector in [f"{CARD} .sent"]}
    assert all(ratio is not None for ratio in ratios.values()), ratios
    assert {selector: round(ratio, 2) for selector, ratio in ratios.items() if ratio < AA_NORMAL_TEXT} == {}


def test_the_form_fits_a_phone_screen(chat: Page):
    chat.set_viewport_size({"width": 320, "height": 640})
    offer(chat)
    assert chat.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    sizes = chat.evaluate("[...document.querySelectorAll('.handover button, .handover input[type=email]')].map(e => e.getBoundingClientRect().height)")
    assert len(sizes) == 3 and all(height >= 44 for height in sizes), sizes
