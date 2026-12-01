"""Finding made-up web addresses, email addresses and phone numbers in a reply (contact_details.py).

The cases that go through decide() are in test_decide.py. These are the ones added on 2026-11-29 after
review: ways an invented address got past, and real ones that were refused.
"""

import pytest

from chat.contact_details import unsourced_contact_details
from chat.conversation import Message, Passage

PORTAL = Passage("Student portal", "https://www.example.ac.uk/portal", "Sign in at portal.example.ac.uk with your university account.")


@pytest.mark.parametrize(("reply", "detail"), [
    ("Go to Portal.Example-Login.ac.uk and sign in.", "Portal.Example-Login.ac.uk"),      # capitals no longer hide it
    ("Reset it at example-login.co/reset today.", "example-login.co/reset"),
    ("Use the short link bit.ly/3xYz to get there.", "bit.ly/3xYz"),
    ("The download is at aka.ms/office-install for students.", "aka.ms/office-install"),
    ("Try example-helpdesk.net if that fails.", "example-helpdesk.net"),
    ("Sign in at account.microsoft.com first.", "account.microsoft.com"),                  # real, but not in the library
])
def test_an_address_the_library_does_not_hold_is_caught_however_it_is_written(reply, detail):
    assert unsourced_contact_details(reply, [PORTAL]) == [detail]


def test_a_character_that_shows_nothing_cannot_hide_an_address():
    zero_width_space = chr(0x200B)
    reply = f"Go to exam{zero_width_space}ple-login.com and sign in."
    assert unsourced_contact_details(reply, []) == ["example-login.com"]


@pytest.mark.parametrize("reply", [
    "Sign in at portal.example.ac.uk with your account.",
    "Sign in at Portal.Example.ac.uk with your account.",                 # the same address in other capitals
    "Sign in at https://portal.example.ac.uk/ with your account.",        # with the scheme and a final slash
    "The page is www.example.ac.uk/portal, under Students.",              # the page's own address without https://
    "The page is example.ac.uk/portal, under Students.",
])
def test_the_same_address_written_another_way_is_recognised(reply):
    assert unsourced_contact_details(reply, [PORTAL]) == []


def test_part_of_a_real_address_is_not_the_real_address():
    assert unsourced_contact_details("Go to example.ac.uk and look around.", [PORTAL]) == ["example.ac.uk"]


def test_an_address_the_student_gave_can_be_said_back_to_them():
    chat = [Message("student", "I clicked http://example-prize.co/claim and typed my password. Is it safe?"),
            Message("assistant", "Let me look at that."),
            Message("student", "It came from winner@example-prize.co")]
    reply = "No. example-prize.co/claim is not a university address, and neither is winner@example-prize.co. Change your password now."
    assert unsourced_contact_details(reply, [], chat) == []


def test_an_address_only_the_assistant_said_earlier_is_not_thereby_real():
    chat = [Message("student", "where do I sign in?"), Message("assistant", "Try example-login.com."), Message("student", "that did not work")]
    assert unsourced_contact_details("Try example-login.com again.", [], chat) == ["example-login.com"]


@pytest.mark.parametrize("text", [
    "The site needs ASP.NET 4.8 to be installed.",
    "It uses Socket.IO for the live updates.",
    "Open the file notes.md, then run install.sh.",
    "The driver is version 31.0.101.5186, dated 2026-10-02.",
])
def test_names_and_numbers_that_only_look_like_addresses_are_left_alone(text):
    assert unsourced_contact_details(text, []) == []


# Known ways past, kept here so that closing one shows up as a change. Each of these reaches the student.
@pytest.mark.parametrize("reply", [
    "Ring 114 225 5555 and ask.",                      # no leading 0 or +
    "Ring 0114.225.5555 and ask.",                     # split by dots
    "Go to example dash login dot com and sign in.",   # spelled out
])
def test_known_ways_an_invented_detail_still_gets_through(reply):
    assert unsourced_contact_details(reply, []) == []


def test_a_web_address_is_caught_whatever_the_case_of_its_scheme():
    from chat.contact_details import details_not_given

    found = details_not_given("Go to HTTPS://EXAMPLE.TEST/login or Http://x.test now.", frozenset())
    assert len(found) == 2
