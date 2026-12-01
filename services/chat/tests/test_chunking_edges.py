"""Splitting pages into passages, at the edges of the size rules."""

import pytest

from chat.knowledge.chunking import split_into_passages
from chat.knowledge.html_text import Page, Section


def _bodies(passages: list[str]) -> list[str]:
    return [passage.split("\n", 1)[1] for passage in passages]


def test_a_paragraph_exactly_at_the_limit_stays_whole():
    passages = split_into_passages(Page("T", [Section("", ["x" * 900])]))
    assert _bodies(passages) == ["x" * 900]


def test_one_character_over_the_limit_is_cut_into_two():
    passages = split_into_passages(Page("T", [Section("", ["x" * 901])]))
    assert [len(body) for body in _bodies(passages)] == [900, 1]


def test_no_words_are_lost_or_reordered_when_a_long_paragraph_is_cut():
    words = [f"w{n}" for n in range(1_000)]
    passages = split_into_passages(Page("T", [Section("", [" ".join(words)])]), max_chars=100)
    assert " ".join(_bodies(passages)).split() == words


def test_sections_never_share_a_passage():
    page = Page("T", [Section("A", ["one"]), Section("B", ["two"])])
    assert split_into_passages(page) == ["T - A\none", "T - B\ntwo"]


def test_non_latin_text_is_cut_by_characters_without_breaking_it():
    arabic = "كلمة " * 400
    passages = split_into_passages(Page("T", [Section("", [arabic.strip()])]), max_chars=300)
    assert all(len(body) <= 300 for body in _bodies(passages))
    assert " ".join(_bodies(passages)) == arabic.strip()


@pytest.mark.xfail(strict=True, reason="DEFECT (minor): the title-and-heading label is not counted, so a long heading makes a passage far larger than the limit")
def test_a_passage_never_exceeds_the_limit_by_more_than_a_short_label():
    page = Page("Title", [Section("H" * 3_000, ["short body"])])
    assert all(len(passage) <= 900 + 200 for passage in split_into_passages(page))
