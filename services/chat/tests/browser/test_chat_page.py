"""The chat page as a student uses it, in real browsers, against the real service.

Run with the rest of the tests. Each test runs once per browser named in pyproject.toml.
"""

import re

from playwright.sync_api import Page, expect

from chat.conversation import MAX_MESSAGE_CHARS, MAX_MESSAGES

BOX = "#message"
STUDENT = ".message.student"
ASSISTANT = ".message.assistant"
NOTICE = "#messages > .notice"


def ask(page: Page, text: str) -> None:
    page.fill(BOX, text)
    page.click("#send")


def test_the_page_opens_ready_to_type_with_no_complaints_from_the_browser(chat: Page):
    expect(chat).to_have_title("IT Help Assistant (pilot)")
    expect(chat.locator(BOX)).to_be_focused()
    expect(chat.locator(".welcome")).to_be_visible()
    expect(chat.get_by_text("not an official university service")).to_be_visible()
    assert chat.complaints == []


def test_a_question_gets_an_answer_laid_out_as_steps_with_its_source(chat: Page, stage):
    ask(chat, "my wifi will not connect")
    expect(chat.locator(STUDENT)).to_have_text(re.compile("my wifi will not connect"))
    answer = chat.locator(ASSISTANT)
    expect(answer.locator("ol > li")).to_have_count(3)
    # The note between steps 2 and 3 does not send the numbering back to 1.
    assert answer.locator("ol").evaluate_all("lists => lists.map(list => list.start)") == [1, 3]
    expect(answer.locator("ol").first.locator("strong")).to_have_text(["Settings", "Forget"])
    expect(answer.locator("code")).to_have_text("Wi-Fi")
    expect(answer.locator("ul > li").first).to_have_text("Use your full username.")
    assert "**" not in answer.inner_text()

    source = answer.locator(".sources a")
    expect(source).to_have_attribute("href", "https://help.example.test/wifi")
    expect(source).to_have_attribute("target", "_blank")
    expect(source).to_have_attribute("rel", "noopener noreferrer")
    expect(answer.locator(".sources li")).to_contain_text("CC BY-SA 3.0")
    expect(chat.locator(BOX)).to_have_value("")
    expect(chat.locator(BOX)).to_be_focused()
    assert stage.conversations == [["my wifi will not connect"]] and chat.complaints == []


def test_enter_sends_and_shift_enter_starts_a_new_line(chat: Page):
    chat.locator(BOX).press_sequentially("first line")
    chat.keyboard.press("Shift+Enter")
    chat.locator(BOX).press_sequentially("second line")
    expect(chat.locator(STUDENT)).to_have_count(0)
    chat.keyboard.press("Enter")
    expect(chat.locator(f"{STUDENT} .as-typed")).to_have_text("first line\nsecond line")
    expect(chat.locator(ASSISTANT)).to_have_count(1)


def test_an_empty_message_is_not_sent(chat: Page, stage):
    ask(chat, "   ")
    chat.keyboard.press("Enter")
    expect(chat.locator(STUDENT)).to_have_count(0)
    assert stage.conversations == []


def test_a_follow_up_is_sent_with_the_conversation_so_far(chat: Page, stage):
    ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    ask(chat, "it is an android phone")
    expect(chat.locator(ASSISTANT)).to_have_count(2)
    first, second = stage.conversations
    assert first == ["my wifi will not connect"]
    assert second[0] == "my wifi will not connect" and second[1].startswith("Here is how to reconnect") and second[2] == "it is an android phone"


def test_a_hand_over_has_no_button_that_is_not_accounted_for(chat: Page):
    # The hand-over itself is tested in test_hand_over.py and test_hand_over_choice.py, button by
    # button. This guards one rule: no control appears on the card that those tests do not know about.
    ask(chat, "my account is locked")
    card = chat.locator(f"{ASSISTANT} .handover")
    expect(card.locator("button")).to_have_text(["No, keep trying", "Yes, pass it on"])
    card.get_by_role("button", name="Yes, pass it on").click()
    expect(card.locator("button")).to_have_text(["Cancel", "Send to IT staff"])


def test_hostile_text_from_the_model_or_a_help_page_is_shown_as_text_and_runs_nothing(chat: Page):
    ask(chat, "hostile")
    answer = chat.locator(ASSISTANT)
    expect(answer).to_contain_text("<script>window.attacked=true</script>")
    expect(answer.locator(".sources li")).to_contain_text('<img src=x onerror="window.attacked=true">')
    # Nothing was turned into an element, no link was made from a javascript: address, nothing ran.
    expect(answer.locator("script, img, i, b, a")).to_have_count(0)
    assert chat.evaluate("window.attacked") is None


def test_while_an_answer_is_awaited_the_page_says_so_and_cannot_send_twice(chat: Page, stage):
    stage.gate.clear()
    ask(chat, "my wifi will not connect")
    expect(chat.locator("#status")).to_have_text("Writing a reply…")
    expect(chat.locator("#send")).to_be_disabled()
    expect(chat.locator("#new-chat")).to_be_disabled()
    chat.fill(BOX, "second message typed while waiting")
    chat.keyboard.press("Enter")
    stage.gate.set()
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    expect(chat.locator("#status")).to_have_text("")
    expect(chat.locator("#send")).to_be_enabled()
    expect(chat.locator(STUDENT)).to_have_count(1)
    assert len(stage.conversations) == 1


def test_when_the_service_cannot_answer_the_message_is_kept_for_another_try(chat: Page, stage):
    ask(chat, "outage please")
    expect(chat.locator(NOTICE)).to_have_text("The IT help assistant is not available at the moment. Please try again in a minute.")
    expect(chat.locator(STUDENT)).to_have_count(0)
    expect(chat.locator(BOX)).to_have_value("outage please")
    # The failed message did not join the conversation: the next one is sent alone, and the notice goes.
    ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    expect(chat.locator(NOTICE)).to_have_count(0)
    assert stage.conversations[-1] == ["my wifi will not connect"]


def test_when_the_service_is_busy_the_student_is_told_so(chat: Page, stage, service: str):
    # Two requests are held in progress, which is this test server's limit; the page's own is the third.
    stage.gate.clear()
    held = [chat.context.new_page() for _ in range(2)]
    for other in held:
        other.goto(service + "/")
        ask(other, "my wifi will not connect")
    expect(held[1].locator("#send")).to_be_disabled()
    while len(stage.conversations) < 2:
        chat.wait_for_timeout(20)
    ask(chat, "my wifi will not connect")
    expect(chat.locator(NOTICE)).to_have_text("The IT help assistant is very busy at the moment. Please try again in a few seconds.")
    stage.gate.set()
    for other in held:
        expect(other.locator(ASSISTANT)).to_have_count(1)


def test_when_the_network_is_gone_the_page_says_so(chat: Page):
    chat.route("**/api/chat", lambda route: route.abort())
    ask(chat, "my wifi will not connect")
    expect(chat.locator(NOTICE)).to_have_text("Could not reach the IT help assistant. Check your connection and try again.")
    expect(chat.locator(BOX)).to_have_value("my wifi will not connect")


def test_an_answer_that_is_not_from_the_service_is_not_trusted(chat: Page):
    # A Wi-Fi sign-in page or a proxy answering in place of the service.
    chat.route("**/api/chat", lambda route: route.fulfill(status=200, content_type="text/html", body="<html>Sign in to Wi-Fi</html>"))
    ask(chat, "my wifi will not connect")
    expect(chat.locator(NOTICE)).to_have_text("Something went wrong. Please try again.")
    expect(chat.locator(ASSISTANT)).to_have_count(0)


def test_new_chat_and_reloading_both_forget_everything(chat: Page, stage):
    ask(chat, "my wifi will not connect")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    chat.click("#new-chat")
    expect(chat.locator(".message")).to_have_count(0)
    expect(chat.locator(".welcome")).to_be_visible()
    ask(chat, "printing")
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    assert stage.conversations[-1] == ["printing"]

    chat.reload()
    expect(chat.locator(".message")).to_have_count(0)
    # Nothing was kept by the browser either.
    assert chat.evaluate("[localStorage.length, sessionStorage.length, document.cookie]") == [0, 0, ""]


def test_the_typing_limit_and_counter_match_the_service(chat: Page):
    chat.fill(BOX, "x" * (MAX_MESSAGE_CHARS + 50))
    assert len(chat.input_value(BOX)) == MAX_MESSAGE_CHARS
    expect(chat.locator("#count")).to_have_text(f"{MAX_MESSAGE_CHARS} / {MAX_MESSAGE_CHARS}")


def test_a_chat_at_the_length_limit_asks_for_a_new_one_instead_of_sending(chat: Page, stage):
    exchanges = MAX_MESSAGES // 2
    for number in range(exchanges):
        ask(chat, f"question {number}")
        expect(chat.locator(ASSISTANT)).to_have_count(number + 1)
    ask(chat, "one too many")
    expect(chat.locator(NOTICE)).to_have_text("This chat has become very long. Please start a new chat to carry on.")
    assert len(stage.conversations) == exchanges and chat.complaints == []
