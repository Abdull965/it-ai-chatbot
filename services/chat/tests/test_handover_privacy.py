"""Personal details on their way into a hand-over, written the way people actually write them.

Added in testing on 2026-11-24; brought into line with decision D-037 on 2026-11-29. A hand-over
note reaches staff and is stored with the ticket, so the check in privacy.py is the last thing between
a student's password and a database row. The note is the model's (handover.py): one that carries a
personal detail is sent back, and if the model does it again the service's own note is used instead.
"""

import pytest

from chat.conversation import Message
from chat.handover import handover_for
from chat.llm.base import ToolCall
from chat.privacy import personal_detail_in
from chat.tools import HANDOVER, ToolCallRejected, check_tool_call
from fakes import ScriptedModel, handover_note

CHAT = [Message("student", "cant sign in")]
OFFER = "Would you like me to pass this to IT staff?"
CLEAN = handover_note("The student cannot sign in to the portal.", "account_sign_in")


async def _note_when_the_model_writes(text: str, *, as_a_step: bool = False):
    """The note used when the model puts `text` in its note both times it is asked."""
    bad = handover_note("The student cannot sign in.", "account_sign_in", [text]) if as_a_step else handover_note(text, "account_sign_in")
    model = ScriptedModel(bad, bad)
    note = await handover_for(model, CHAT, OFFER)
    assert len(model.requests) == 2, "the first note should have been sent back"
    return note


# (what the model wrote, the personal detail in it) in the forms the check was first written for.
CAUGHT = [
    ("sign in fails for jo.bloggs@shu.ac.uk", "jo.bloggs@shu.ac.uk"),
    ("call 07700 900123 about locked account", "07700 900123"),
    ("my password is Hunter22 not working", "Hunter22"),
    ("student number 31234567 locked out", "31234567"),
    ("B1234567 cannot sign in", "B1234567"),
]

# Written in ways the check first missed (found in testing, 2026-11-24). Each is how a student or a model could plausibly put it.
MISSED = [
    ("password Summer2026! rejected at sign in", "Summer2026!"),
    ("my pw is Hunter22 not working", "Hunter22"),
    ("passwd: Hunter22 not accepted", "Hunter22"),
    ("jo.bloggs at shu.ac.uk cannot sign in", "jo.bloggs"),
    ("jo.bloggs @ shu.ac.uk locked out", "jo.bloggs"),
    ("jo.bloggs(at)shu.ac.uk locked out", "jo.bloggs"),
]


@pytest.mark.parametrize("as_a_step", [False, True], ids=["in the summary", "in a step tried"])
@pytest.mark.parametrize(("text", "detail"), CAUGHT + MISSED)
async def test_a_personal_detail_the_model_keeps_writing_never_reaches_the_hand_over(text, detail, as_a_step):
    note = await _note_when_the_model_writes(text, as_a_step=as_a_step)
    kept = " ".join([note.problem_summary, *note.steps_tried])
    assert detail not in kept and personal_detail_in(kept) is None
    assert len(note.problem_summary) >= 10 and note.category.value == "other"


@pytest.mark.parametrize(("text", "detail"), CAUGHT + MISSED)
async def test_a_note_with_a_personal_detail_is_replaced_by_the_models_corrected_one(text, detail):
    model = ScriptedModel(handover_note(text, "account_sign_in"), CLEAN)
    note = await handover_for(model, CHAT, OFFER)
    assert note.problem_summary == "The student cannot sign in to the portal." and note.category.value == "account_sign_in"
    # The reason given names the kind of detail, never the detail itself: it is on its way back to a model.
    assert detail not in model.requests[1][-1]["content"]


async def test_a_clean_note_is_used_as_the_model_wrote_it():
    # The control for the tests above: one reply is prepared, so a note sent back would fail here.
    note = await handover_for(ScriptedModel(handover_note("eduroam certificate prompt on android keeps returning.")), CHAT, OFFER)
    assert note.problem_summary == "eduroam certificate prompt on android keeps returning."


@pytest.mark.parametrize(("summary", "detail"), [
    ("Student's password Summer2026! is rejected at every sign-in.", "Summer2026!"),
    ("Cannot sign in; account is jo.bloggs at shu.ac.uk according to the student.", "jo.bloggs"),
])
def test_a_model_summary_with_an_awkwardly_written_detail_is_sent_back(summary, detail):
    with pytest.raises(ToolCallRejected):
        check_tool_call(ToolCall("offer_handover", {"problem_summary": summary, "category": "account_sign_in"}), HANDOVER)


@pytest.mark.parametrize("text", [
    "Error 0x800704cf after the 24H2 update on build 26100.",
    "Printer at 10.50.0.12 shows code 59.4F.",
    "Password reset page shows 'Something went wrong'.",
    "Account sign in fails at the passcode screen.",
])
def test_ordinary_sign_in_problems_are_not_mistaken_for_personal_details(text):
    # The control for the tests above: words like "password" alone must not trip the check.
    assert personal_detail_in(text) is None
