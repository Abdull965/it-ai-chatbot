"""The search step, with a stand-in embedding model and a stand-in database."""

import httpx
import pytest

from chat.conversation import Message
from chat.embedding import DIMENSIONS, EmbeddingUnavailable, OllamaEmbedder
from chat.knowledge.store import Hit, _as_vector
from chat.retrieval import MAX_RESULTS, Retriever, search_text_for


class FakeEmbedder:
    def __init__(self) -> None:
        self.asked: list[str] = []

    async def embed(self, texts):
        self.asked += texts
        return [[0.0] * DIMENSIONS for _ in texts]


class FakeStore:
    def __init__(self, hits: list[Hit]) -> None:
        self._hits = hits
        self.limit = None

    async def nearest(self, embedding, limit):
        self.limit = limit
        return self._hits[:limit]


def hit(distance: float, title: str = "Wi-Fi") -> Hit:
    return Hit(text=f"text at {distance}", title=title, url="https://example.test/wifi", distance=distance)


async def test_only_passages_within_the_distance_limit_are_returned():
    retriever = Retriever(FakeEmbedder(), FakeStore([hit(0.20), hit(0.44), hit(0.46), hit(0.90)]), max_distance=0.45)
    result = await retriever.search("eduroam on android")
    assert [passage.text for passage in result.passages] == ["text at 0.2", "text at 0.44"]
    assert result.found_something and result.nearest_distance == 0.20


async def test_nothing_close_enough_is_reported_as_nothing_found():
    result = await Retriever(FakeEmbedder(), FakeStore([hit(0.80), hit(0.95)]), max_distance=0.45).search("where can I park")
    assert result.passages == [] and not result.found_something
    # The nearest distance is still reported, so the limit can be tuned from real questions.
    assert result.nearest_distance == 0.80


async def test_an_empty_store_gives_nothing_and_no_distance():
    result = await Retriever(FakeEmbedder(), FakeStore([])).search("anything")
    assert result.passages == [] and result.nearest_distance is None


async def test_the_query_is_embedded_and_the_store_asked_for_the_agreed_number():
    embedder, store = FakeEmbedder(), FakeStore([hit(0.1)])
    result = await Retriever(embedder, store).search("printing")
    assert embedder.asked == ["printing"] and store.limit == MAX_RESULTS
    assert result.passages[0].source_title == "Wi-Fi" and result.passages[0].source_url == "https://example.test/wifi"


def test_the_search_text_is_the_latest_student_message_with_the_one_before():
    conversation = [Message("student", "wifi not working"), Message("assistant", "Which device?"), Message("student", "Android, a Pixel")]
    assert search_text_for(conversation) == "wifi not working\nAndroid, a Pixel"
    assert search_text_for([Message("student", "How do I print?")]) == "How do I print?"


def test_a_vector_of_the_wrong_size_is_refused_before_it_reaches_the_database():
    with pytest.raises(ValueError):
        _as_vector([0.1, 0.2])
    assert _as_vector([0.5] * DIMENSIONS).startswith("[0.5,0.5")


def _embedder(handler) -> OllamaEmbedder:
    embedder = OllamaEmbedder("http://ollama.test")
    embedder._client = httpx.AsyncClient(base_url="http://ollama.test", transport=httpx.MockTransport(handler))
    return embedder


async def test_embeddings_are_returned_one_per_text():
    embedder = _embedder(lambda request: httpx.Response(200, json={"embeddings": [[0.1] * DIMENSIONS, [0.2] * DIMENSIONS]}))
    vectors = await embedder.embed(["a", "b"])
    assert len(vectors) == 2 and vectors[1][0] == 0.2


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, text="model crashed"),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"embeddings": [[0.1] * DIMENSIONS]}),      # one result for two texts
        httpx.Response(200, json={"embeddings": [[0.1] * 8, [0.2] * 8]}),    # wrong size: a different model
        httpx.Response(200, json={"something": "else"}),
        httpx.Response(200, json=["a", "list"]),
    ],
)
async def test_a_bad_answer_from_the_embedding_model_is_reported_not_passed_on(response):
    with pytest.raises(EmbeddingUnavailable):
        await _embedder(lambda request: response).embed(["a", "b"])


async def test_no_texts_means_no_request():
    def fail(request):
        raise AssertionError("the model should not be called for nothing")

    assert await _embedder(fail).embed([]) == []
