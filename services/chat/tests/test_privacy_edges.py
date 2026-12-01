"""Where the personal-detail check is wrong: ordinary IT text it refuses, and personal details it misses.

A false positive matters: a hand-over summary that trips the check is sent back to the model, and if the
model repeats it the student gets a fallback reply instead of the hand-over.
"""

import pytest

from chat.privacy import personal_detail_in


@pytest.mark.parametrize("text", [
    "Room 9130 in Cantor, level 2.",
    "Update KB5034441 failed to install.",
    "Ticket INC0012345 was closed.",
    "MAC address 00:1A:2B:3C:4D:5E.",
    "Error 0x80070005 when saving.",
])
def test_technical_text_that_is_correctly_left_alone(text):
    assert personal_detail_in(text) is None


@pytest.mark.parametrize("text", [
    "Windows upgrade fails with error C1900101.",          # letter + 7 digits, a well-known Windows error
    "Error 80070005 when opening the file.",                # 8 digits read as a student number
    "Running Windows version 10.0.26100.2033.",             # read as a phone number
    "Laptop shows IP address 192.168.1.254.",               # read as a phone number
    "It started on 2026-11-23 after the update.",           # an ISO date read as a phone number
    "It started on 23.11.2026.",
    "Installer exit code -2147024891.",
    "Disk shows 1 048 576 bytes free.",
])
def test_ordinary_it_text_is_not_refused(text):
    assert personal_detail_in(text) is None


@pytest.mark.parametrize(("text", "kind"), [
    ("Call me on 0114 225 5555.", "a phone number"),
    ("Mobile 07700900123.", "a phone number"),
    ("Ring +44 7700 900123.", "a phone number"),
    ("Office (0114) 225 5555.", "a phone number"),
    ("US number +1 (555) 010-9999.", "a phone number"),
    ("Paris +33 1 23 45 67 89.", "a phone number"),
    ("Non-breaking spaces +44 7700 900123.", "a phone number"),
    ("Spaced out 0 7 7 0 0 9 0 0 1 2 3.", "a phone number"),
    ("Mail o'brien@shu.ac.uk please.", "an email address"),
    ("Mail first.last+tag@my.shu.ac.uk please.", "an email address"),
    ("Upper-case username B1234567.", "a username"),
])
def test_personal_details_in_unusual_forms_are_caught(text, kind):
    assert personal_detail_in(text) == kind


@pytest.mark.parametrize("text", [
    "Call 0114–225–5555.",                       # en-dashes, as typed by phones and word processors
    "Email \"john doe\"@shu.ac.uk.",                        # quoted local part
    "Email a.student at shu dot ac dot uk.",                # written out to dodge filters
])
def test_personal_details_in_these_forms_are_caught(text):
    assert personal_detail_in(text) is not None
