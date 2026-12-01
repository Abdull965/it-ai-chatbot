"""The two requests the model may make of the service, and the check on every such request.

The model never does anything itself. It asks; this module decides whether the request is well formed.
Keeping the list this short is deliberate: every extra tool is another way to choose wrongly.

Until 2026-11-29 there were four. The other two let the model decline or ask a question without
writing a word itself, back when it was not allowed to speak unless a help page backed it. It now
talks to the student in its own words (decision D-037), so those are ordinary replies.
"""

import unicodedata
from enum import Enum
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator

from chat.conversation import JOINERS, control_character_in, has_something_to_read
from chat.llm.base import ToolCall
from chat.privacy import personal_detail_in

# One thing the student tried: short, and never empty.
Step = Annotated[str, StringConstraints(min_length=1, max_length=200)]


class Category(str, Enum):
    """The kinds of IT problem we count. Each hand-over ticket is stored with one."""

    WIFI = "wifi"
    ACCOUNT_SIGN_IN = "account_sign_in"
    MULTI_FACTOR = "multi_factor"
    SOFTWARE = "software"
    PRINTING = "printing"
    EMAIL = "email"
    STORAGE_FILES = "storage_files"
    HARDWARE = "hardware"
    SECURITY = "security"       # phishing, an account that may have been broken into, a lost or stolen device
    OTHER = "other"


class _Arguments(BaseModel):
    # A request with a field we did not ask for is treated as malformed, not quietly trimmed.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SearchHelpPages(_Arguments):
    """Search the help library again with different wording."""

    query: str = Field(min_length=3, max_length=200, description="What to look for, in a few plain words.")

    @field_validator("query", mode="before")
    @classmethod
    def _on_one_line(cls, query: object) -> object:
        return one_plain_line(query) if isinstance(query, str) else query

    @field_validator("query")
    @classmethod
    def _has_real_words(cls, query: str) -> str:
        # Three invisible or control characters would pass a length check and search for nothing.
        if sum(character.isalnum() for character in query) < 3:
            raise ValueError("must contain at least three letters or digits")
        return query


class OfferHandover(_Arguments):
    """Offer to pass the student to a member of IT staff."""

    problem_summary: str = Field(min_length=10, max_length=500, description="The problem in one or two sentences, without personal details.")
    steps_tried: list[Step] = Field(default_factory=list, max_length=10, description="What the student has already tried.")
    category: Category = Field(description="The kind of problem.")

    @field_validator("problem_summary", mode="before")
    @classmethod
    def _summary_on_one_line(cls, summary: object) -> object:
        return one_plain_line(summary) if isinstance(summary, str) else summary

    @field_validator("steps_tried", mode="before")
    @classmethod
    def _steps_on_one_line(cls, steps: object) -> object:
        return [one_plain_line(step) if isinstance(step, str) else step for step in steps] if isinstance(steps, list) else steps

    @field_validator("problem_summary")
    @classmethod
    def _summary_is_fit_to_store(cls, summary: str) -> str:
        return _fit_to_store(summary)

    @field_validator("steps_tried")
    @classmethod
    def _steps_are_fit_to_store(cls, steps: list[str]) -> list[str]:
        return [_fit_to_store(step) for step in steps]


def one_plain_line(text: str) -> str:
    """The text on one line: every run of spaces, tabs and line breaks becomes a single space, and
    characters that show nothing (including the ones that make text read backwards) are dropped.

    A model quite reasonably writes a two-sentence summary on two lines. That is tidied here, not
    refused: refusing it cost students their hand-over (found 2026-11-24). Tidying also defeats a
    line break put there to forge a second line in a list of tickets.
    """
    # The two joiners are kept: emoji made of several parts and words in Persian are built with them.
    visible = "".join(character for character in text if unicodedata.category(character) != "Cf" or character in JOINERS)
    return " ".join(visible.split())


def _fit_to_store(text: str) -> str:
    """Refuse text that should not be kept with a ticket and shown to the student and to staff."""
    # A hand-over can also arrive from a browser (when a student accepts the offer), so this is where
    # text written to attack whoever reads the ticket is stopped. Line breaks have already been
    # turned into spaces; what is left to refuse is the rest, such as the "escape" character that
    # can rewrite a terminal screen.
    if control_character_in(text):
        raise ValueError("must not contain control characters")
    if not has_something_to_read(text):
        raise ValueError("must say something")
    found = personal_detail_in(text)
    if found:
        raise ValueError(f"contains {found}; describe the problem without identifying the student")
    return text


TOOLS: dict[str, type[_Arguments]] = {
    "search_help_pages": SearchHelpPages,
    "offer_handover": OfferHandover,
}

# The model's reply step may ask for one more search. offer_handover is never offered there: the
# model writes its offer to the student in words, and handover.py then asks it, as a job of its own,
# for the summary staff would be given. Tried as one step on 2026-11-29, the model wrote the offer
# and left the tool uncalled, six times in six.
#
# offer_handover carries the model's own words to the page: its summary and "already tried" list are
# shown on the hand-over card. They are checked (one line each, no control characters, no personal
# details) but not for truth: the model has been seen to list a step the student never mentioned. The
# card is headed "Pass this to IT staff?" and is shown before anything is sent. An accepted
# limit, recorded in D-028.
SEARCH_AGAIN = ("search_help_pages",)
HANDOVER = ("offer_handover",)

_WHEN_TO_USE = {
    "search_help_pages": (
        "Search the help library a second time with different words. A first search has already been run "
        "and its results are the passages you were given. Use this ONLY when those results are about a "
        "different topic and better search words could find the right page. Never use it when the results "
        "already cover the problem, and never just to look busy: if the library has nothing, answer from "
        "what you know."
    ),
    "offer_handover": "Record what a member of IT staff would be told about this student's problem.",
}


def tool_schemas(names: tuple[str, ...]) -> list[dict[str, Any]]:
    """The named tools, in the form language models expect."""
    return [
        {
            "type": "function",
            "function": {"name": name, "description": _WHEN_TO_USE[name], "parameters": TOOLS[name].model_json_schema()},
        }
        for name in names
    ]


class ToolCallRejected(Exception):
    """The model's request cannot be acted on. The message says why, in words the model can use to fix it."""


def check_tool_call(call: ToolCall, allowed: tuple[str, ...]) -> _Arguments:
    """Turn the model's raw request into a checked one, or say exactly what is wrong with it."""
    arguments = TOOLS.get(call.name) if call.name in allowed else None
    if arguments is None:
        raise ToolCallRejected(f"There is no tool called '{call.name}' here. The tools are: {', '.join(allowed)}.")
    try:
        return arguments.model_validate(call.arguments)
    except ValidationError as error:
        problems = "; ".join(f"{'.'.join(str(part) for part in issue['loc']) or 'arguments'}: {issue['msg']}" for issue in error.errors())
        raise ToolCallRejected(f"The arguments for '{call.name}' are not valid. {problems}") from error
