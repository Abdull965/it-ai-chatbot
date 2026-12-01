"""Regression test for a fault found by the end-to-end set cases-3 on 2026-11-24 (case u3-ho-03).

The model's hand-over summary "Student's university password is not working ..." was refused twice as
"a password", so the student got the give-up reply instead of the hand-over. Ordinary words after
"password is/was" describe the problem; they are not the password.
"""

import pytest

from chat.privacy import personal_detail_in


@pytest.mark.parametrize("summary", [
    "Student's university password is not working and they are requesting a reset.",
    "The password was rejected after the change last week.",
    "University password is expired and the student cannot sign in.",
])
def test_describing_a_password_problem_is_not_a_password(summary):
    assert personal_detail_in(summary) is None


def test_a_written_out_password_is_still_caught():
    # The control: the fix must not stop the check catching the real thing.
    assert personal_detail_in("Student's password is Tr0ub4dor&3 and it fails.") == "a password"
