import pytest

from chat.llm.base import ToolCall
from chat.privacy import personal_detail_in
from chat.tools import HANDOVER, ToolCallRejected, check_tool_call


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Student at b1234567@student.shu.ac.uk cannot sign in.", "an email address"),
        ("Asked for a call back on 07700 900123.", "a phone number"),
        ("Call +44 (0)114 225-5555 after 3pm.", "a phone number"),
        ("Account b9012345 is locked.", "a username"),
        ("Student number 31045566 cannot print.", "a student number"),
        ("The password is Hallam2026! and it still fails.", "a password"),
    ],
)
def test_personal_details_are_spotted(text, kind):
    assert personal_detail_in(text) == kind


@pytest.mark.parametrize(
    "text",
    [
        "Cannot join eduroam on Android 15 after following the guide.",
        "Print job failed twice in room 9130 on level 2.",
        "Error 0x80070005 when launching SPSS 29 through AppsAnywhere.",
        "OneDrive stuck for 20 minutes; 1 TB quota, 300 GB used.",
        "Tried at 10:30 and again at 14:45 on 23/11/2026.",
    ],
)
def test_ordinary_technical_text_is_left_alone(text):
    assert personal_detail_in(text) is None


def test_a_handover_summary_with_a_phone_number_is_sent_back():
    arguments = {"problem_summary": "Student wants a call on 07700 900123 about Wi-Fi.", "category": "wifi"}
    with pytest.raises(ToolCallRejected) as rejected:
        check_tool_call(ToolCall("offer_handover", arguments), HANDOVER)
    assert "phone number" in str(rejected.value)


def test_a_step_tried_with_an_email_address_is_sent_back():
    arguments = {"problem_summary": "Cannot sign in to email on a phone.", "steps_tried": ["emailed a.student@shu.ac.uk"], "category": "email"}
    with pytest.raises(ToolCallRejected) as rejected:
        check_tool_call(ToolCall("offer_handover", arguments), HANDOVER)
    assert "email address" in str(rejected.value)
