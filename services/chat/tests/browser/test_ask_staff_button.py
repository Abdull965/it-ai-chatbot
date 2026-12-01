"""The "Ask IT staff" button beside Send: a way to ask for a person that does not depend on the assistant offering one.

It says so in the chat, as the student, and tells the service (`wants_staff`), which makes the offer
itself: its own sentence and the Yes / No card, whatever the model would have said and even with the
model down. The stand-in model here (conftest.py) answers that sentence with a question and no offer,
so a card in these tests can only have come from the service. Pressing the button sends nothing to
IT staff by itself.
"""

import pytest
from playwright.sync_api import Page, expect

from chat.answer import STAFF_REQUESTED_REPLY
from chat.conversation import MAX_MESSAGES
from chat.handover import FALLBACK_NOTE

BOX = "#message"
BUTTON = "#ask-staff"
STUDENT = ".message.student"
ASSISTANT = ".message.assistant"
NOTICE = "#messages > .notice"
CARD = ".handover"
ASKED = "I would like to pass this to a member of IT staff, please."
TOO_LONG = "This chat has become very long. Please start a new chat to carry on."


def ask(page: Page, text: str) -> None:
    page.fill(BOX, text)
    page.click("#send")


def chat_requests(page: Page) -> list:
    """What the page sends to the chat service, from now on."""
    made: list = []
    page.on("request", lambda request: made.append(request.post_data_json) if request.url.endswith("/api/chat") else None)
    return made


def test_it_asks_for_staff_in_the_chat_as_the_student_and_gets_the_choice(chat: Page, stage):
    made = chat_requests(chat)
    expect(chat.locator(BUTTON)).to_have_text("Ask IT staff")
    expect(chat.locator(BUTTON)).to_have_attribute("type", "button")
    chat.click(BUTTON)
    expect(chat.locator(f"{STUDENT} .as-typed")).to_have_text([ASKED])
    answer = chat.locator(ASSISTANT)
    expect(answer.locator(CARD).get_by_role("button")).to_have_text(["No, keep trying", "Yes, pass it on"])
    expect(answer.locator(f"{CARD} > p:not(.hint)")).to_have_text("The student's university account is locked.")
    # The reply is the service's own sentence. It gives no advice, so it carries no line about where advice came from.
    expect(answer.locator(":scope > p")).to_have_text([STAFF_REQUESTED_REPLY])
    expect(answer.locator(".basis, .sources")).to_have_count(0)
    expect(chat.locator(".welcome")).to_have_count(0)
    expect(chat.locator(BOX)).to_be_focused()
    # The flag is what makes the service offer staff itself, whatever the model would have said.
    assert made == [{"messages": [{"role": "student", "text": ASKED}], "wants_staff": True}]
    # The model was asked for the note and nothing else: not for a reply, not for a second reading.
    assert stage.conversations == [] and stage.readings == 0 and len(stage.notes) == 1
    # Asking is not sending: IT staff get nothing until the student says Yes and presses Send.
    assert stage.tickets == [] and chat.complaints == []


def test_the_same_sentence_typed_by_hand_is_an_ordinary_message(chat: Page, stage):
    made = chat_requests(chat)
    ask(chat, ASKED)
    expect(chat.locator(ASSISTANT)).to_contain_text("could you tell me a bit more about the problem?")
    # Only the button sets the flag. Typed, the sentence goes to the model like any other, and this
    # model does not offer staff, so there is no card.
    assert made == [{"messages": [{"role": "student", "text": ASKED}]}]
    expect(chat.locator(CARD)).to_have_count(0)
    assert stage.conversations == [[ASKED]] and stage.readings == 1 and stage.notes == []
    # The button, in the same chat, with the model unchanged, does get the card.
    chat.click(BUTTON)
    expect(chat.locator(CARD)).to_have_count(1)
    expect(chat.locator(ASSISTANT).last.locator(":scope > p")).to_have_text([STAFF_REQUESTED_REPLY])
    assert made[1]["wants_staff"] is True and len(stage.conversations) == 1


def test_the_card_appears_with_the_model_down_and_shows_a_plain_note(chat: Page, stage):
    stage.model_down = True
    ask(chat, "my wifi will not connect")
    expect(chat.locator(NOTICE)).to_have_text("The IT help assistant is not available at the moment. Please try again in a minute.")
    chat.fill(BOX, "")
    chat.click(BUTTON)
    card = chat.locator(CARD)
    expect(card.locator(":scope > p:not(.hint)")).to_have_text(FALLBACK_NOTE.problem_summary)
    expect(card.locator("ul")).to_have_count(0)
    expect(chat.locator(ASSISTANT).locator(":scope > p")).to_have_text([STAFF_REQUESTED_REPLY])
    expect(chat.locator(NOTICE)).to_have_count(0)
    # And it can be sent: the note the service wrote is one its own ticket check accepts.
    card.get_by_role("button", name="Yes, pass it on").click()
    card.get_by_label("Email address for IT staff to reply to").fill("jo.bloggs@example.test")
    card.get_by_role("button", name="Send to IT staff").click()
    expect(card.locator(".sent")).to_be_visible()
    assert len(stage.notes) == 1 and stage.tickets[0].handover.problem_summary == FALLBACK_NOTE.problem_summary


def test_it_goes_with_the_conversation_so_far_and_joins_it(chat: Page, stage):
    made = chat_requests(chat)
    ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    chat.click(BUTTON)
    expect(chat.locator(CARD)).to_have_count(1)
    ask(chat, "it is an android phone")
    expect(chat.locator(ASSISTANT)).to_have_count(3)
    assert [message["role"] for message in made[1]["messages"]] == ["student", "assistant", "student"]
    assert made[1]["messages"][0]["text"] == "my wifi will not connect" and made[1]["messages"][2]["text"] == ASKED
    assert made[1]["wants_staff"] is True
    # The model wrote the note from the whole chat, the request for staff included.
    [note] = stage.notes
    assert "Student: my wifi will not connect" in note and "Assistant: Here is how to reconnect" in note and f"Student: {ASKED}" in note
    # Afterwards the request and the service's sentence are part of the chat, and an ordinary message is ordinary again.
    assert "wants_staff" not in made[0] and "wants_staff" not in made[2]
    third = stage.conversations[-1]
    assert len(stage.conversations) == 2 and third[2:] == [ASKED, STAFF_REQUESTED_REPLY, "it is an android phone"]


def test_what_the_student_was_typing_stays_in_the_box(chat: Page, stage):
    made = chat_requests(chat)
    chat.fill(BOX, "half a thought")
    chat.click(BUTTON)
    expect(chat.locator(CARD)).to_have_count(1)
    # The draft was neither sent in place of the request nor along with it, and it is still there.
    expect(chat.locator(f"{STUDENT} .as-typed")).to_have_text([ASKED])
    expect(chat.locator(BOX)).to_have_value("half a thought")
    expect(chat.locator("#count")).to_have_text("14 / 2000")
    expect(chat.locator(BOX)).to_be_focused()
    assert made == [{"messages": [{"role": "student", "text": ASKED}], "wants_staff": True}]
    chat.click("#send")
    expect(chat.locator(f"{STUDENT} .as-typed")).to_have_text([ASKED, "half a thought"])
    expect(chat.locator(BOX)).to_have_value("")


def test_it_is_switched_off_while_a_reply_is_awaited_and_back_on_after(chat: Page, stage):
    stage.gate.clear()
    chat.click(BUTTON)
    expect(chat.locator("#status")).to_have_text("Writing a note for IT staff…")
    for control in (BUTTON, "#send", "#new-chat"):
        expect(chat.locator(control)).to_be_disabled()
    stage.gate.set()
    expect(chat.locator(CARD)).to_have_count(1)
    expect(chat.locator("#status")).to_have_text("")
    for control in (BUTTON, "#send", "#new-chat"):
        expect(chat.locator(control)).to_be_enabled()


def test_it_sends_nothing_while_an_ordinary_message_is_awaited(chat: Page, stage):
    stage.gate.clear()
    ask(chat, "my wifi will not connect")
    expect(chat.locator(BUTTON)).to_be_disabled()
    chat.locator(BUTTON).click(force=True)
    # And pressed by script, which goes round the pointer but not round the button being switched off.
    chat.evaluate("document.querySelector('#ask-staff').click()")
    stage.gate.set()
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    chat.wait_for_timeout(300)
    expect(chat.locator(STUDENT)).to_have_count(1)
    assert stage.conversations == [["my wifi will not connect"]]


def test_a_double_click_asks_once(chat: Page, stage):
    made = chat_requests(chat)
    stage.gate.clear()
    chat.dblclick(BUTTON)
    expect(chat.locator(STUDENT)).to_have_count(1)
    stage.gate.set()
    expect(chat.locator(CARD)).to_have_count(1)
    chat.wait_for_timeout(300)
    expect(chat.locator(STUDENT)).to_have_count(1)
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    assert len(made) == 1 and len(stage.notes) == 1 and stage.conversations == []


def test_it_works_from_the_keyboard_and_gives_focus_back_to_the_box(chat: Page, stage):
    made = chat_requests(chat)
    chat.keyboard.type("half a thought")
    chat.keyboard.press("Tab")
    expect(chat.locator(BUTTON)).to_be_focused()
    chat.keyboard.press("Enter")
    expect(chat.locator(CARD)).to_have_count(1)
    expect(chat.locator(BOX)).to_be_focused()
    expect(chat.locator(BOX)).to_have_value("half a thought")
    assert made == [{"messages": [{"role": "student", "text": ASKED}], "wants_staff": True}]


def test_it_counts_towards_the_length_limit(chat: Page, stage):
    made = chat_requests(chat)
    exchanges = MAX_MESSAGES // 2
    for number in range(exchanges - 1):
        ask(chat, f"question {number}")
        expect(chat.locator(ASSISTANT)).to_have_count(number + 1)
    chat.click(BUTTON)          # the 19th message; the reply to it is the 20th
    expect(chat.locator(CARD)).to_have_count(1)
    assert len(made[-1]["messages"]) == MAX_MESSAGES - 1 and made[-1]["messages"][-1]["text"] == ASKED

    chat.fill(BOX, "a draft")
    chat.click(BUTTON)
    expect(chat.locator(NOTICE)).to_have_text(TOO_LONG)
    expect(chat.locator(STUDENT)).to_have_count(exchanges)
    expect(chat.locator(BOX)).to_have_value("a draft")
    # The offer already made can still be taken up: the limit stops new messages, not the hand-over.
    expect(chat.locator(CARD).get_by_role("button", name="Yes, pass it on")).to_be_enabled()
    assert len(made) == exchanges and len(stage.notes) == 1 and chat.complaints == []


def test_at_the_length_limit_it_asks_for_a_new_chat_and_then_works_in_one(chat: Page, stage):
    made = chat_requests(chat)
    exchanges = MAX_MESSAGES // 2
    for number in range(exchanges):
        ask(chat, f"question {number}")
        expect(chat.locator(ASSISTANT)).to_have_count(number + 1)
    chat.click(BUTTON)
    expect(chat.locator(NOTICE)).to_have_text(TOO_LONG)
    expect(chat.locator(CARD)).to_have_count(0)
    assert len(made) == exchanges and stage.notes == []
    chat.click("#new-chat")
    chat.click(BUTTON)
    expect(chat.locator(CARD)).to_have_count(1)
    assert made[-1] == {"messages": [{"role": "student", "text": ASKED}], "wants_staff": True}


def test_when_the_request_fails_it_says_so_and_the_draft_is_left_alone(chat: Page, stage):
    chat.fill(BOX, "half a thought")
    chat.route("**/api/chat", lambda route: route.abort())
    made = chat_requests(chat)
    chat.click(BUTTON)
    expect(chat.locator(NOTICE)).to_have_text("Could not reach the IT help assistant. Check your connection and try again.")
    # The request the button wrote is not put in the box on top of the student's own words.
    expect(chat.locator(BOX)).to_have_value("half a thought")
    expect(chat.locator(STUDENT)).to_have_count(0)
    expect(chat.locator(BUTTON)).to_be_enabled()
    expect(chat.locator(BOX)).to_be_focused()
    chat.unroute("**/api/chat")
    chat.click(BUTTON)
    expect(chat.locator(CARD)).to_have_count(1)
    expect(chat.locator(NOTICE)).to_have_count(0)
    # The failed request did not join the conversation.
    assert len(made) == 2 and made[1] == {"messages": [{"role": "student", "text": ASKED}], "wants_staff": True}


@pytest.mark.parametrize("width", [320, 640], ids=["phone", "double size"])
def test_the_row_of_buttons_fits_a_narrow_screen_with_the_counter_full(chat: Page, width):
    # 320 is a small phone. 640 is how a 1280-pixel window lays out when enlarged to 200%.
    chat.set_viewport_size({"width": width, "height": 640})
    chat.fill(BOX, "x" * 2000)
    expect(chat.locator("#count")).to_have_text("2000 / 2000")
    assert chat.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    row = chat.evaluate("""() => {
      const box = (selector) => document.querySelector(selector).getBoundingClientRect();
      const [count, staff, send, form] = ['#count', '#ask-staff', '#send', '#ask'].map(box);
      const lines = (selector) => { const range = document.createRange(); range.selectNodeContents(document.querySelector(selector));
        return new Set([...range.getClientRects()].map(r => Math.round(r.top))).size; };
      return { heights: [staff.height, send.height], widths: [staff.width, send.width],
               order: count.right <= staff.left && staff.right <= send.left, inside: count.left >= form.left && send.right <= form.right + 0.5,
               lines: { count: lines('#count'), staff: lines('#ask-staff'), send: lines('#send') } };
    }""")
    assert all(height >= 44 for height in row["heights"]) and all(width >= 44 for width in row["widths"]), row
    assert row["order"] and row["inside"], row
    assert row["lines"] == {"count": 1, "staff": 1, "send": 1}, row
