import pytest

from chat.llm.base import ToolCall
from chat.tools import HANDOVER, SEARCH_AGAIN, TOOLS, Category, OfferHandover, SearchHelpPages, ToolCallRejected, check_tool_call, tool_schemas

NOTE = {"problem_summary": "Account locked after too many sign-in attempts.", "steps_tried": ["waited 30 minutes"], "category": "account_sign_in"}
# Which tools are on offer is the caller's choice. These tests are about what each tool accepts, so both are.
BOTH = SEARCH_AGAIN + HANDOVER


def test_valid_search_is_accepted_and_trimmed():
    request = check_tool_call(ToolCall("search_help_pages", {"query": "  eduroam android certificate  "}), SEARCH_AGAIN)
    assert isinstance(request, SearchHelpPages)
    assert request.query == "eduroam android certificate"


def test_valid_handover_is_accepted():
    request = check_tool_call(ToolCall("offer_handover", NOTE), HANDOVER)
    assert isinstance(request, OfferHandover)
    assert request.category is Category.ACCOUNT_SIGN_IN
    assert request.steps_tried == ["waited 30 minutes"]


def test_steps_tried_may_be_left_out():
    arguments = {key: value for key, value in NOTE.items() if key != "steps_tried"}
    assert check_tool_call(ToolCall("offer_handover", arguments), HANDOVER).steps_tried == []


def test_a_security_problem_has_a_category_of_its_own():
    request = check_tool_call(ToolCall("offer_handover", {**NOTE, "category": "security"}), HANDOVER)
    assert request.category is Category.SECURITY


@pytest.mark.parametrize(
    ("name", "arguments", "expected_in_message"),
    [
        ("delete_account", {}, "no tool called 'delete_account'"),
        ("decline_not_it", {}, "no tool called 'decline_not_it'"),
        ("ask_student", {"about": "device"}, "no tool called 'ask_student'"),
        ("search_help_pages", {}, "query"),
        ("search_help_pages", {"query": "ab"}, "query"),
        ("search_help_pages", {"query": "x" * 201}, "query"),
        ("search_help_pages", {"query": "wifi", "limit": 5}, "limit"),
        ("offer_handover", {**NOTE, "category": "billing"}, "category"),
        ("offer_handover", {**NOTE, "problem_summary": "short"}, "problem_summary"),
        ("offer_handover", {**NOTE, "student_id": "b1234567"}, "student_id"),
        ("offer_handover", {**NOTE, "steps_tried": "restarted"}, "steps_tried"),
    ],
)
def test_malformed_requests_are_rejected_with_a_reason(name, arguments, expected_in_message):
    with pytest.raises(ToolCallRejected) as rejected:
        check_tool_call(ToolCall(name, arguments), BOTH)
    assert expected_in_message in str(rejected.value)


@pytest.mark.parametrize(("call", "on_offer"), [
    (ToolCall("offer_handover", NOTE), SEARCH_AGAIN),
    (ToolCall("search_help_pages", {"query": "eduroam android"}), HANDOVER),
    (ToolCall("search_help_pages", {"query": "eduroam android"}), ()),
], ids=["hand-over while replying", "search while writing the note", "anything when nothing is on offer"])
def test_a_well_formed_request_for_a_tool_that_is_not_on_offer_is_rejected(call, on_offer):
    with pytest.raises(ToolCallRejected, match=f"no tool called '{call.name}'"):
        check_tool_call(call, on_offer)


def test_there_are_exactly_two_tools_and_each_is_offered_at_its_own_step():
    assert list(TOOLS) == ["search_help_pages", "offer_handover"]
    assert SEARCH_AGAIN == ("search_help_pages",) and HANDOVER == ("offer_handover",)
    assert [schema["function"]["name"] for schema in tool_schemas(SEARCH_AGAIN)] == ["search_help_pages"]
    assert [schema["function"]["name"] for schema in tool_schemas(HANDOVER)] == ["offer_handover"]
    assert tool_schemas(()) == []


def test_the_schemas_say_what_is_required_and_refuse_unknown_fields():
    search, handover = (schema["function"]["parameters"] for schema in tool_schemas(BOTH))
    assert search["required"] == ["query"] and search["additionalProperties"] is False
    assert set(handover["required"]) == {"problem_summary", "category"}
    # Unknown fields are refused by the schema too, not only by our own check.
    assert handover["additionalProperties"] is False
    assert "security" in handover["$defs"]["Category"]["enum"]
