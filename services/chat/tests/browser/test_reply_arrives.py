"""A reply appearing on the page while it is written, in real browsers.

The stand-in model (conftest.py) writes its replies a word at a time and can be stopped half way
(`stage.midway`), so a test can look at the page while a reply is still arriving. Streams the service
would never send (one that takes its words back, one that is cut off) are given to the page by
intercepting /api/chat.
"""

import json
import re

from playwright.sync_api import Page, expect

from test_chat_page import ASSISTANT, BOX, NOTICE, STUDENT, ask

DRAFT = f"{ASSISTANT}.draft"
FINISHED = f"{ASSISTANT}:not(.draft)"
WIFI = {"title": "Connect to Wi-Fi", "url": "https://help.example.test/wifi", "licence": "CC BY-SA 3.0"}


def stream_of(*events: dict) -> str:
    return "".join(f"data: {json.dumps(event)}\n\n" for event in events)


def reply(text: str, **fields) -> dict:
    return {"event": "reply", "reply": text, "basis": "general", "sources": [], "handover": None, **fields}


def answer_with(page: Page, body: str, status: int = 200) -> None:
    page.route("**/api/chat", lambda route: route.fulfill(status=status, content_type="text/event-stream", body=body))


def test_the_first_words_are_on_the_page_before_the_reply_is_finished(chat: Page, stage):
    stage.midway.clear()
    ask(chat, "my wifi will not connect")
    draft = chat.locator(DRAFT)
    # The first half of the reply, already laid out as the steps it will be.
    expect(draft.locator("ol > li").first).to_contain_text("Open Settings")
    expect(draft).not_to_contain_text("Join the network again")
    expect(chat.locator("#status")).to_have_text("Writing a reply…")
    # Not yet a reply: nothing says what it rests on, and it cannot be sent on or added to.
    expect(draft.locator(".basis, .sources, .handover")).to_have_count(0)
    expect(chat.locator(FINISHED)).to_have_count(0)
    expect(chat.locator("#send")).to_be_disabled()

    stage.midway.set()
    finished = chat.locator(FINISHED)
    expect(finished.locator("ol > li")).to_have_count(3)
    expect(finished.locator(".basis")).to_be_visible()
    expect(finished.locator(".sources a")).to_have_attribute("href", WIFI["url"])
    expect(chat.locator(DRAFT)).to_have_count(0)
    expect(chat.locator(ASSISTANT)).to_have_count(1)
    expect(chat.locator("#status")).to_have_text("")
    assert chat.complaints == []


def test_the_draft_is_hidden_from_screen_readers_and_the_finished_reply_is_not(chat: Page, stage):
    stage.midway.clear()
    ask(chat, "my wifi will not connect")
    expect(chat.locator(DRAFT)).to_have_attribute("aria-hidden", "true")
    stage.midway.set()
    finished = chat.locator(FINISHED)
    expect(finished).to_have_count(1)
    assert finished.get_attribute("aria-hidden") is None
    # It is in the part of the page that is read out as it changes.
    assert finished.evaluate("node => node.parentElement.getAttribute('aria-live')") == "polite"


def test_words_that_arrive_early_are_shown_as_text_and_never_run(chat: Page, stage):
    stage.midway.clear()
    ask(chat, "something hostile")
    draft = chat.locator(DRAFT)
    expect(draft).to_contain_text("<script>window.attacked=true</script>")
    expect(draft.locator("script, img, i, b, a")).to_have_count(0)
    assert chat.evaluate("window.attacked") is None
    stage.midway.set()
    expect(chat.locator(FINISHED)).to_have_count(1)
    assert chat.evaluate("window.attacked") is None


def test_the_reply_that_is_kept_and_sent_back_is_the_finished_one(chat: Page, stage):
    answer_with(chat, stream_of(
        {"event": "stage", "stage": "writing"},
        {"event": "text", "text": "An early version "},
        {"event": "text", "text": "of the reply."},
        reply("The finished reply."),
    ))
    ask(chat, "my wifi will not connect")
    expect(chat.locator(FINISHED)).to_have_text(re.compile("The finished reply."))
    expect(chat.locator("#messages")).not_to_contain_text("An early version")
    chat.unroute("**/api/chat")
    ask(chat, "it still will not connect")
    expect(chat.locator(FINISHED)).to_have_count(2)
    assert stage.conversations == [["my wifi will not connect", "The finished reply.", "it still will not connect"]]


def test_words_the_service_takes_back_are_gone_from_the_page(chat: Page):
    answer_with(chat, stream_of(
        {"event": "text", "text": "Go to the portal at "},
        {"event": "retract"},
        {"event": "stage", "stage": "checking"},
        reply("Open the Wi-Fi settings and join again."),
    ))
    ask(chat, "my wifi will not connect")
    expect(chat.locator(FINISHED)).to_have_text(re.compile("Open the Wi-Fi settings and join again."))
    expect(chat.locator("#messages")).not_to_contain_text("portal")
    expect(chat.locator(ASSISTANT)).to_have_count(1)


def test_a_stream_that_ends_in_an_error_leaves_no_half_reply_and_gives_the_message_back(chat: Page):
    answer_with(chat, stream_of(
        {"event": "text", "text": "Open the Wi-Fi settings and "},
        {"event": "error", "code": "unavailable", "message": "The IT help assistant is not available at the moment. Please try again in a minute."},
    ))
    ask(chat, "my wifi will not connect")
    expect(chat.locator(NOTICE)).to_have_text("The IT help assistant is not available at the moment. Please try again in a minute.")
    expect(chat.locator(ASSISTANT)).to_have_count(0)
    expect(chat.locator(STUDENT)).to_have_count(0)
    expect(chat.locator(BOX)).to_have_value("my wifi will not connect")
    expect(chat.locator("#send")).to_be_enabled()


def test_a_stream_that_is_cut_off_says_so_and_leaves_no_half_reply(chat: Page):
    answer_with(chat, stream_of({"event": "stage", "stage": "writing"}, {"event": "text", "text": "Open the Wi-Fi settings and "}))
    ask(chat, "my wifi will not connect")
    expect(chat.locator(NOTICE)).to_have_text("The reply was cut off before it finished. Please try again.")
    expect(chat.locator(ASSISTANT)).to_have_count(0)
    expect(chat.locator(BOX)).to_have_value("my wifi will not connect")


def test_events_the_page_does_not_know_are_passed_over(chat: Page):
    answer_with(chat, "".join([
        ": a comment line, as proxies sometimes add\n\n",
        "data: not json\n\n",
        "data: 42\n\n",
        "data: null\n\n",
        stream_of({"event": "stage", "stage": "constructor"}, {"event": "text", "text": 7}, {"event": "new-kind"}, reply("Still here.")),
    ]))
    ask(chat, "my wifi will not connect")
    expect(chat.locator(FINISHED)).to_have_text(re.compile("Still here."))
    assert chat.complaints == []


def test_a_last_event_without_a_reply_in_it_is_not_trusted(chat: Page):
    answer_with(chat, stream_of({"event": "text", "text": "Half a reply "}, {"event": "reply", "reply": 7, "sources": "none"}))
    ask(chat, "my wifi will not connect")
    expect(chat.locator(NOTICE)).to_have_text("Something went wrong. Please try again.")
    expect(chat.locator(ASSISTANT)).to_have_count(0)


def test_a_student_who_has_scrolled_up_to_read_is_not_pulled_back_down(chat: Page, stage):
    chat.set_viewport_size({"width": 400, "height": 500})
    for number in range(3):
        ask(chat, f"my wifi will not connect {number}")
        expect(chat.locator(FINISHED)).to_have_count(number + 1)
    stage.midway.clear()
    ask(chat, "my wifi will not connect again")
    expect(chat.locator(DRAFT)).to_be_visible()
    chat.evaluate("window.scrollTo(0, 0)")
    stage.midway.set()
    expect(chat.locator(FINISHED)).to_have_count(4)
    assert chat.evaluate("window.scrollY") == 0
