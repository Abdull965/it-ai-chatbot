"""One step of the chatbot's thinking: a reply in the model's words, or one more search.

"""

import pytest

from chat.conversation import Message, Passage
from chat.contact_details import unsourced_contact_details
from chat.decide import FALLBACK_REPLY, decide
from chat.llm.base import ModelReply, ModelUnavailable, ToolCall
from fakes import DownModel, ScriptedModel

QUESTION = [Message("student", "I can't connect to eduroam on my phone.")]
PASSAGES = [Passage("Connect to eduroam", "https://example.test/eduroam", "Forget the network, then join again.")]
CONTACTS = Passage("Get IT help", "https://help.example.test/contact", "Call 0114 225 5555, email it-help@example.test or visit portal.example.org/help.")
SEARCH = ToolCall("search_help_pages", {"query": "eduroam android setup"})
BAD_SEARCH = ToolCall("search_help_pages", {"query": "ab"})
HANDOVER = ToolCall("offer_handover", {"problem_summary": "Cannot join eduroam after following the guide.", "category": "wifi"})
OWN_KNOWLEDGE = "Switch Wi-Fi off and on, then forget the network and join it again. Did that work?"


async def test_a_text_reply_becomes_a_reply():
    decision = await decide(ScriptedModel(ModelReply(text="1. Forget the network.")), QUESTION, PASSAGES)
    assert decision.reply.text == "1. Forget the network."
    assert decision.search is None and not decision.needed_repair and not decision.gave_up


async def test_with_no_passages_the_model_may_answer_from_what_it_knows():
    model = ScriptedModel(ModelReply(text=OWN_KNOWLEDGE))      # one reply prepared: it is not sent back
    decision = await decide(model, QUESTION, [])
    assert decision.reply.text == OWN_KNOWLEDGE and not decision.needed_repair


async def test_a_search_request_becomes_a_search():
    decision = await decide(ScriptedModel(ModelReply(tool_calls=[SEARCH])), QUESTION, [])
    assert decision.search.query == "eduroam android setup"
    assert decision.reply is None and not decision.needed_repair


async def test_the_only_tool_on_offer_is_one_more_search_and_after_that_search_none():
    model = ScriptedModel(ModelReply(text="Join again."), ModelReply(text="Join again."))
    await decide(model, QUESTION, PASSAGES)
    await decide(model, QUESTION, PASSAGES, searched_again=True)
    assert model.tool_names == [["search_help_pages"], []]


async def test_a_malformed_request_is_sent_back_once_and_the_correction_used():
    model = ScriptedModel(ModelReply(tool_calls=[BAD_SEARCH]), ModelReply(tool_calls=[SEARCH]))
    decision = await decide(model, QUESTION, PASSAGES)
    assert decision.search.query == "eduroam android setup" and decision.needed_repair and not decision.gave_up
    # The second request must show the model its attempt and say what was wrong, or it has nothing to correct from.
    attempt, problem = model.requests[1][-2:]
    assert attempt["role"] == "assistant" and "search_help_pages" in attempt["content"]
    assert problem["role"] == "user" and "query" in problem["content"]


async def test_two_malformed_requests_end_in_a_safe_reply_not_an_action():
    model = ScriptedModel(ModelReply(tool_calls=[BAD_SEARCH]), ModelReply(tool_calls=[BAD_SEARCH]))
    decision = await decide(model, QUESTION, PASSAGES)
    assert decision.reply.text == FALLBACK_REPLY
    assert decision.search is None and decision.needed_repair and decision.gave_up
    assert len(model.requests) == 2


async def test_two_tools_at_once_is_treated_as_malformed():
    model = ScriptedModel(ModelReply(tool_calls=[SEARCH, SEARCH]), ModelReply(tool_calls=[SEARCH]))
    decision = await decide(model, QUESTION, PASSAGES)
    assert decision.search is not None and decision.needed_repair
    assert "one tool at a time" in model.requests[1][-1]["content"]


@pytest.mark.parametrize("not_on_offer", [HANDOVER, ToolCall("decline_not_it", {}), ToolCall("ask_student", {"about": "device"})],
                         ids=["offer_handover", "decline_not_it", "ask_student"])
async def test_a_tool_that_is_not_on_offer_is_refused_and_the_model_told_which_are(not_on_offer):
    # offer_handover exists, but the note for staff is a separate job (handover.py). The other two are gone.
    model = ScriptedModel(ModelReply(tool_calls=[not_on_offer]), ModelReply(text="Would you like me to pass this to IT staff?"))
    decision = await decide(model, QUESTION, PASSAGES)
    assert decision.reply.text == "Would you like me to pass this to IT staff?" and decision.needed_repair
    assert f"no tool called '{not_on_offer.name}'" in model.requests[1][-1]["content"]
    assert "search_help_pages" in model.requests[1][-1]["content"]


async def test_an_empty_reply_is_treated_as_malformed():
    model = ScriptedModel(ModelReply(), ModelReply(text="Which device are you using?"))
    decision = await decide(model, QUESTION, PASSAGES)
    assert decision.reply.text == "Which device are you using?" and decision.needed_repair


async def test_a_tool_request_after_a_second_search_is_rejected_and_the_model_told_to_write():
    model = ScriptedModel(ModelReply(tool_calls=[SEARCH]), ModelReply(text=OWN_KNOWLEDGE))
    decision = await decide(model, QUESTION, [], searched_again=True)
    assert decision.search is None and decision.reply.text == OWN_KNOWLEDGE and decision.needed_repair
    assert "already searched" in model.requests[0][0]["content"]
    assert "no tool to use now" in model.requests[1][-1]["content"]


async def test_an_unreachable_model_is_reported_not_hidden():
    with pytest.raises(ModelUnavailable):
        await decide(DownModel(), QUESTION, PASSAGES)


# ---- Web addresses, email addresses and phone numbers the model was not given ----------------------

INVENTED = {
    "a web address with https": ("Sign in at https://login.example-university.com/reset and follow the steps.", "https://login.example-university.com/reset"),
    "a web address with www": ("Go to www.fix-wifi.example and run the tool.", "www.fix-wifi.example"),
    "a bare web address": ("Open portal.example.ac.uk and choose Password.", "portal.example.ac.uk"),
    "an email address": ("Email servicedesk@example.ac.uk and ask for a reset.", "servicedesk@example.ac.uk"),
    "a phone number": ("Ring the help desk on 0114 225 5555 and ask for a reset.", "0114 225 5555"),
    "an international phone number": ("Ring +44 114 225 5555 between 9 and 5.", "+44 114 225 5555"),
}


@pytest.mark.parametrize(("reply", "detail"), INVENTED.values(), ids=INVENTED.keys())
@pytest.mark.parametrize("passages", [[], PASSAGES], ids=["no passages", "passages without it"])
async def test_a_reply_with_an_invented_contact_detail_is_sent_back_with_a_message_naming_it(passages, reply, detail):
    model = ScriptedModel(ModelReply(text=reply), ModelReply(text="Open the password page from the university's home page."))
    decision = await decide(model, QUESTION, passages)
    assert decision.reply.text == "Open the password page from the university's home page." and decision.needed_repair
    told = model.requests[1][-1]["content"]
    assert detail in told and "not in any library passage" in told


@pytest.mark.parametrize(("reply", "detail"), INVENTED.values(), ids=INVENTED.keys())
async def test_a_reply_that_invents_a_contact_detail_twice_never_reaches_the_student(reply, detail):
    decision = await decide(ScriptedModel(ModelReply(text=reply), ModelReply(text=reply)), QUESTION, PASSAGES)
    assert decision.reply.text == FALLBACK_REPLY and decision.gave_up and detail not in decision.reply.text


SOURCED = [
    "Ring the help desk on 0114 225 5555 and ask for a reset.",
    "Email it-help@example.test and ask for a reset.",
    "Email IT-Help@Example.test and ask for a reset.",                     # the same address in other capitals
    "The form is at portal.example.org/help, under Passwords.",
    "The full guide is at https://help.example.test/contact.",             # the page's own address, with a full stop after it
    "See the guide (https://help.example.test/contact), then try again.",
]


@pytest.mark.parametrize("reply", SOURCED)
async def test_a_contact_detail_that_is_in_a_passages_text_or_its_address_is_accepted(reply):
    model = ScriptedModel(ModelReply(text=reply))      # one reply prepared: it is not sent back
    decision = await decide(model, QUESTION, [PASSAGES[0], CONTACTS])
    assert decision.reply.text == reply and not decision.needed_repair


async def test_one_invented_detail_among_sourced_ones_is_the_only_one_named():
    reply = "Call 0114 225 5555 or 0114 999 0000 today, or email it-help@example.test."
    assert unsourced_contact_details(reply, [CONTACTS]) == ["0114 999 0000"]


async def test_an_address_longer_than_the_one_in_the_passage_is_not_taken_as_sourced():
    assert unsourced_contact_details("Go to https://help.example.test/contact/reset-now today.", [CONTACTS]) == ["https://help.example.test/contact/reset-now"]
    assert unsourced_contact_details("Email it-help@example.test.evil.example today.", [CONTACTS]) != []


ORDINARY_IT_TEXT = [
    "Set the DNS server to 8.8.8.8 or 1.1.1.1 and try again.",
    "Your laptop should get an address like 192.168.0.12; the router is usually 192.168.0.1.",
    "Error 0x80070005 means Windows was refused access to the folder.",
    "Error 0x800704cf after the 24H2 update on build 26100 is usually the network adapter.",
    "That needs Windows 11 version 22H2 or later.",
    "Your router needs to support 802.11ax (Wi-Fi 6) on the 5 GHz band.",
    "Open Settings > Network & Internet > Wi-Fi and choose Forget.",
    "Run setup.exe as an administrator, then restart.",
    "Open the file report-final.docx from C:\\Users\\Public\\Documents.",
    "Run ipconfig /all, then ping -n 10 8.8.8.8 and tell me what it says.",
    "Install update KB5032190, then check Outlook 16.0.17928.20114 opens.",
    "The adapter's address looks like 00:1A:2B:3C:4D:5E in the list.",
    "Port 443 is open, so try port 8080 next.",
    "Use WPA2-Enterprise with PEAP and MSCHAPv2.",
    "Mentions in Teams (@name) only notify people in the channel.",
    "It can take 10 - 15 minutes, so try 2 or 3 times.",
    "Did the error first appear on 29/11/2026 at about 10:15?",
]


@pytest.mark.parametrize("text", ORDINARY_IT_TEXT)
async def test_ordinary_it_advice_is_not_taken_for_a_contact_detail(text):
    assert unsourced_contact_details(text, []) == []
    model = ScriptedModel(ModelReply(text=text))       # one reply prepared: it is not sent back
    decision = await decide(model, QUESTION, [])
    assert decision.reply.text == text and not decision.needed_repair


# Regression, 2026-11-29: the first phone-number pattern needed the character after the number to be
# something other than a full stop, so a number that ended a sentence was missed, or caught only up
# to its last space.
@pytest.mark.parametrize(("reply", "number"), [
    ("Ring the help desk on 0114 225 5555.", "0114 225 5555"),
    ("The number is 0114 225 5555. They are open until 5.", "0114 225 5555"),
    ("Call +44 114 225 5555.", "+44 114 225 5555"),
])
def test_an_invented_phone_number_at_the_end_of_a_sentence_is_caught_whole(reply, number):
    assert unsourced_contact_details(reply, []) == [number]


# Regression, 2026-11-29: each of these was sent back to the model as if it were a phone number or a
# web address. Twice running, the student would have had the give-up reply instead of the advice.
@pytest.mark.parametrize("text", [
    "The adapter's physical address looks like 00-50-56-12-34-56 in ipconfig.",     # a hardware address as Windows prints it
    "Has it failed since 2026-11-29 10:15, or earlier?",                             # a date and time
    "Error 2147942405 is the same code written as a plain number.",
    "A Windows product key looks like 12345-67890-12345 and is on the sticker.",
    "Dial *#06# and the phone shows a number like 356938035643809 on the screen.",
    "The site needs ASP.NET 4.8 to be installed.",
])
def test_numbers_and_names_that_only_look_like_contact_details_are_left_alone(text):
    assert unsourced_contact_details(text, []) == []


# Regression, 2026-11-29: a sourced address written the way models often write one was not
# recognised, because the character after it was kept as part of the address.
@pytest.mark.parametrize("reply", [
    "See **https://help.example.test/contact** for the form.",
    "See <https://help.example.test/contact> for the form.",
    "See `https://help.example.test/contact` for the form.",
    'The page is "https://help.example.test/contact".',
])
def test_a_sourced_address_inside_emphasis_brackets_or_quotes_is_accepted(reply):
    assert unsourced_contact_details(reply, [CONTACTS]) == []
