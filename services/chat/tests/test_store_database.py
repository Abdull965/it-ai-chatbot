"""The passage store against the real PostgreSQL database.

Skipped unless DATABASE_URL is set (see scripts/Connect-DevDatabase.ps1). Everything written here uses
the source name "tester" and addresses under https://tester.invalid/, and is deleted before and after
each test. The pilot documents are never touched.
"""

import pytest

from chat.embedding import DIMENSIONS
from chat.knowledge.store import Document, PostgresStore
from chat.runtime import run
from dev_database import DATABASE_URL
from dev_database import connect as _connect

pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="needs DATABASE_URL (a tunnel to the real database)")

SOURCE = "tester"
URL = "https://tester.invalid/store-test.html"


def _unit_vector(axis: int) -> list[float]:
    # Far from every real passage (a real embedding is spread over all 1024 numbers), so these rows
    # cannot turn up in anyone else's search while the test runs.
    vector = [0.0] * DIMENSIONS
    vector[axis] = 1.0
    return vector


def _document(title: str, passages: list[str], embeddings: list[list[float]] | None = None) -> Document:
    return Document(SOURCE, URL, title, "test licence", passages, embeddings or [_unit_vector(n) for n in range(len(passages))])


def _stored() -> tuple[list[str], list[str]]:
    """Titles of tester documents at URL, and their passage texts in order."""
    with _connect() as connection:
        titles = [row[0] for row in connection.execute("select title from documents where url = %s", (URL,))]
        texts = [row[0] for row in connection.execute(
            "select p.text from passages p join documents d on d.id = p.document_id where d.url = %s order by p.position", (URL,))]
    return titles, texts


def _delete_tester_rows() -> None:
    with _connect() as connection:
        connection.execute("delete from documents where source = %s", (SOURCE,))


@pytest.fixture(autouse=True)
def clean():
    _delete_tester_rows()
    with _connect() as connection:
        pilot_before = connection.execute("select count(*) from documents where source <> %s", (SOURCE,)).fetchone()[0]
    yield
    _delete_tester_rows()
    with _connect() as connection:
        pilot_after = connection.execute("select count(*) from documents where source <> %s", (SOURCE,)).fetchone()[0]
    assert pilot_after == pilot_before, "the test changed documents that are not its own"


async def _with_store(action):
    async with PostgresStore(DATABASE_URL, timeout_seconds=15, max_connections=1) as store:
        return await action(store)


def test_a_document_replaced_twice_leaves_one_copy_holding_the_latest_passages():
    async def replace_three_times(store):
        await store.replace_document(_document("v1", ["one", "two", "three"]))
        await store.replace_document(_document("v2", ["four", "five"]))
        await store.replace_document(_document("v3", ["six"]))

    run(_with_store(replace_three_times))
    assert _stored() == (["v3"], ["six"])


def test_a_failed_insert_leaves_the_old_copy_intact():
    async def replace_then_fail(store):
        await store.replace_document(_document("good", ["kept passage"]))
        # PostgreSQL text cannot hold a NUL character, so this insert fails part-way, after the delete.
        with pytest.raises(Exception):
            await store.replace_document(_document("bad", ["fine", "broken \x00 passage"]))

    run(_with_store(replace_then_fail))
    assert _stored() == (["good"], ["kept passage"])


def test_a_wrong_size_embedding_is_refused_and_the_old_copy_kept():
    async def replace_then_wrong_size(store):
        await store.replace_document(_document("good", ["kept passage"]))
        with pytest.raises(ValueError, match="1024"):
            await store.replace_document(_document("bad", ["a", "b"], [_unit_vector(0), [0.1] * (DIMENSIONS - 1)]))

    run(_with_store(replace_then_wrong_size))
    assert _stored() == (["good"], ["kept passage"])


def test_a_passage_without_an_embedding_is_refused_before_anything_is_written():
    async def mismatched(store):
        with pytest.raises(ValueError):
            await store.replace_document(_document("bad", ["a", "b"], [_unit_vector(0)]))

    run(_with_store(mismatched))
    assert _stored() == ([], [])


def test_a_stored_passage_is_found_as_the_nearest_to_its_own_embedding():
    async def store_and_search(store):
        await store.replace_document(_document("findable", ["needle passage"], [_unit_vector(7)]))
        return await store.nearest(_unit_vector(7), 3)

    hits = run(_with_store(store_and_search))
    assert hits[0].url == URL and hits[0].text == "needle passage" and hits[0].distance < 1e-6
