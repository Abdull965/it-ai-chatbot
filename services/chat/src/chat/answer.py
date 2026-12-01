"""Handles one message from a student, start to finish: search, reply, and say what the reply rests on.

The language model holds the conversation and may use its own knowledge of IT (decision D-037). This
module keeps for ordinary code what ordinary code can do:

- Search always runs first. The model is never asked whether to search to begin with.
- Only passages close enough in meaning are given to the model. "Nothing relevant" is decided by
  distance, not by the model's opinion of the passages.
- The model may ask for one more search with its own words, and no more than one.
- Every reply the model writes is then read a second time, apart from the chat (second_reading.py),
  and labelled: from the help library, from the model's general knowledge, both, or neither. Only the
  passages the reply actually used are shown as its sources.
- When that reading finds the reply offers IT staff, the note staff would be given is written as a
  third, separate job (handover.py), and the page shows it under a Yes / No choice.
- When that reading finds the student's situation is one for IT staff (an account that may have been
  broken into, a lost device) and the reply did not offer them, the service adds the offer itself,
  once in a chat.
- A student who presses "Ask IT staff" gets that choice whatever the model thinks: the reply is the
  service's own sentence, and if the model cannot even write the note, a plain one is used.
- Once the model has written a reply, the student gets it. If the second reading then fails, the reply
  is shown labelled as general knowledge, the cautious label, and without an offer of staff.

A passage that is close in meaning but about something slightly different (a personal-computer password
page for a university-password question) is not this module's business. The service hands it a search
that tries to remove those first (page_check.py); that is a model's judgement and lets some through.

Nothing here checks that advice from the model's own knowledge is correct. It is labelled as such so
the student can weigh it; that is the trade this design makes for a chatbot that can actually help.
"""

from dataclasses import dataclass, field
from typing import Protocol

from chat.conversation import MAX_REPLY_CHARS, Message, Passage, check_conversation
from chat.decide import Shown, decide
from chat.handover import FALLBACK_NOTE, handover_for
from chat.llm.base import ChatModel, ModelUnavailable
from chat.retrieval import HelpSearch, search_text_for
from chat.second_reading import Basis, read_again
from chat.tools import OfferHandover


@dataclass(frozen=True)
class Source:
    """A help page an answer was drawn from, shown to the student so they can check it."""

    title: str
    url: str
    licence: str = ""


@dataclass(frozen=True)
class Outcome:
    """What the student is shown. There is always a reply; a hand-over offer may come with it."""

    reply: str
    basis: Basis = Basis.NONE
    sources: list[Source] = field(default_factory=list)
    handover: OfferHandover | None = None
    searches: int = 1


class Progress(Shown, Protocol):
    """Told what is happening while a reply is made, for a page that shows it. On top of the reply's
    text as it is written (decide.Shown), it is told which step has begun."""

    def stage(self, name: str) -> None:
        """One of: "searching", "writing", "checking", "note"."""
        ...


# What the student is told when they ask for staff with the page's own button.
STAFF_REQUESTED_REPLY = "Of course. This is what I would pass to IT staff. Would you like me to send it?"
# Added by the service to a reply when the student's situation is one for IT staff and the model did
# not offer them (second_reading.py says when).
STAFF_SHOULD_KNOW = "This is also something IT staff should know about. Would you like me to pass it to them?"


async def respond(
    model: ChatModel, retriever: HelpSearch, conversation: list[Message], *, wants_staff: bool = False, progress: Progress | None = None,
) -> Outcome:
    """Raises ConversationError for unusable input, and ModelUnavailable, EmbeddingUnavailable or
    StoreUnavailable when a part of the system cannot be reached before there is a reply to give.

    With `progress`, each step is announced as it begins and the reply is passed on as it is written.
    What is returned is still the whole outcome, and is the final word on what the reply is.
    """
    def stage(name: str) -> None:
        if progress:
            progress.stage(name)

    check_conversation(conversation)
    if wants_staff:
        stage("note")
        return Outcome(reply=STAFF_REQUESTED_REPLY, handover=await _note_for_staff(model, conversation, STAFF_REQUESTED_REPLY), searches=0)

    stage("searching")
    found = await retriever.search(search_text_for(conversation))
    stage("writing")
    decision, passages, searches = await decide(model, conversation, found.passages, shown=progress), found.passages, 1
    if decision.search is not None:
        stage("searching")
        again = await retriever.search(decision.search.query)
        stage("writing")
        decision, passages, searches = await decide(model, conversation, again.passages, searched_again=True, shown=progress), again.passages, 2
    if decision.gave_up:
        # The service's own words, so there is nothing of the model's to read again.
        return Outcome(reply=decision.reply.text, searches=searches)

    reply = decision.reply.text
    stage("checking")
    try:
        verdict = await read_again(model, reply, passages, search_text_for(conversation))
    except ModelUnavailable:
        return Outcome(reply=reply, basis=Basis.GENERAL, searches=searches)
    offers_staff = verdict.offers_staff
    if verdict.needs_staff and not offers_staff and _may_add_the_offer(reply, conversation):
        reply, offers_staff = f"{reply}\n\n{STAFF_SHOULD_KNOW}", True
    if offers_staff:
        stage("note")
    handover = await _note_for_staff(model, conversation, reply) if offers_staff else None
    return Outcome(reply=reply, basis=verdict.basis, sources=_sources(verdict.used), handover=handover, searches=searches)


def _may_add_the_offer(reply: str, conversation: list[Message]) -> bool:
    """Once in a chat, and only if the reply has room for it. A student who has said no is not asked
    again at every turn; the "Ask IT staff" button stays there if they change their mind."""
    asked_before = any(message.role == "assistant" and STAFF_SHOULD_KNOW in message.text for message in conversation)
    return not asked_before and len(reply) + len(STAFF_SHOULD_KNOW) + 2 <= MAX_REPLY_CHARS


async def _note_for_staff(model: ChatModel, conversation: list[Message], reply: str) -> OfferHandover:
    try:
        return await handover_for(model, conversation, reply)
    except ModelUnavailable:
        return FALLBACK_NOTE


def _sources(passages: list[Passage]) -> list[Source]:
    """Each page once, in the order search ranked them."""
    seen: dict[str, Source] = {}
    for passage in passages:
        seen.setdefault(passage.source_url, Source(passage.source_title, passage.source_url, passage.licence))
    return list(seen.values())
