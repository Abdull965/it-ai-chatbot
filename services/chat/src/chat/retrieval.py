"""The search step: from what the student wrote to the help-page passages worth showing the model.

Search by meaning always returns its nearest matches, however far away they are. Ask about parking and
it will still hand back five passages about printing. So every result carries a distance, and anything
beyond the limit is dropped. "Nothing relevant" is then a plain fact the rest of the service can act on,
instead of a judgement left to the language model.
"""

from dataclasses import dataclass
from typing import Protocol

from chat.conversation import Message, Passage
from chat.embedding import Embedder
from chat.knowledge.store import Hit, PassageStore

# How many passages to give the model at most.
MAX_RESULTS = 5

# The furthest a passage may be from the question and still count as relevant.
#
# Measured on the pilot content (evals/retrieval, 2026-11-23): questions the pages cover had a best
# match between 0.21 and 0.41; IT problems the pages do NOT cover started at 0.425. At the first value
# tried, 0.45, four of fifteen such near misses were let through. 0.42 lets none through on that set.
# The margin is thin and fitted to that one set of questions, so treat this as provisional. Erring low
# is the safer mistake: a relevant page that is dropped leads to a second search or a reply labelled
# as general knowledge, while an irrelevant page that is kept leads to a confident answer from the
# wrong page.
# It must be measured again when the content changes.
#
# Measured again on 2026-11-29 on the library that replaced the pilot pages (evals/retrieval/
# measure_library.py, 17 questions the library covers and 10 it does not): at 0.42 the right page was
# kept for 16 of 17, and nothing was kept for 9 of 10 uncovered questions. Any limit from 0.41 to 0.46
# scored the same. The furthest right page was at 0.409; one uncovered question (a MacBook's Wi-Fi)
# matched a Windows page at 0.397, so no limit separates the two. Left at 0.42. 27 questions is too
# few to fit anything sharper.
DEFAULT_MAX_DISTANCE = 0.42


@dataclass(frozen=True)
class SearchResult:
    passages: list[Passage]     # only the relevant ones, nearest first
    nearest_distance: float | None     # how close the best match was, relevant or not; None if nothing is stored

    @property
    def found_something(self) -> bool:
        return bool(self.passages)


class HelpSearch(Protocol):
    """Anything that can be asked for the help-page passages relevant to some words."""

    async def search(self, query: str) -> SearchResult: ...


class Retriever:
    def __init__(self, embedder: Embedder, store: PassageStore, *, max_distance: float = DEFAULT_MAX_DISTANCE) -> None:
        self._embedder = embedder
        self._store = store
        self._max_distance = max_distance

    async def search(self, query: str) -> SearchResult:
        """Raises EmbeddingUnavailable or StoreUnavailable if either part cannot be reached."""
        [embedding] = await self._embedder.embed([query])
        hits = await self._store.nearest(embedding, MAX_RESULTS)
        relevant = [hit for hit in hits if hit.distance <= self._max_distance]
        return SearchResult(passages=[_as_passage(hit) for hit in relevant], nearest_distance=hits[0].distance if hits else None)


def search_text_for(conversation: list[Message]) -> str:
    """What to search for: the student's latest message, with their previous one for context.

    A reply like "Android, a Pixel" means nothing alone; with the question before it, it does.
    """
    said = [message.text for message in conversation if message.role == "student"]
    return "\n".join(said[-2:])


def _as_passage(hit: Hit) -> Passage:
    return Passage(source_title=hit.title, source_url=hit.url, text=hit.text, licence=hit.licence)
