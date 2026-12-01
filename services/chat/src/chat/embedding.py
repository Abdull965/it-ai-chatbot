"""Turns text into a list of numbers that captures its meaning, so texts can be compared by meaning.

Two texts about the same thing get similar numbers even when they share no words. Search works by
turning the student's question into numbers and finding the stored passages whose numbers are closest.
"""

from typing import Protocol

import httpx

# The size of the lists produced by the model we use (bge-m3). The database column is created to match,
# so changing the embedding model means re-loading the help pages.
DIMENSIONS = 1024

# How long to wait for the model server to accept a connection, as opposed to answering.
CONNECT_SECONDS = 5.0


class EmbeddingUnavailable(Exception):
    """The embedding model could not be reached, or gave back something unusable."""


class Embedder(Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]:
        """One list of numbers per text, in the same order. Raises EmbeddingUnavailable on failure."""
        ...


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str = "bge-m3", *, timeout_seconds: float = 60.0) -> None:
        self._model = model
        # Unreachable is known in five seconds; a slow answer gets the full time (see llm/ollama.py).
        self._client = httpx.AsyncClient(base_url=base_url, timeout=httpx.Timeout(timeout_seconds, connect=CONNECT_SECONDS))

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            response = await self._client.post("/api/embed", json={"model": self._model, "input": texts})
            response.raise_for_status()
            vectors = response.json().get("embeddings")
        except (httpx.HTTPError, ValueError, AttributeError) as error:
            raise EmbeddingUnavailable(f"The embedding model did not answer: {error}") from error
        if not isinstance(vectors, list) or len(vectors) != len(texts) or any(not isinstance(vector, list) or len(vector) != DIMENSIONS for vector in vectors):
            raise EmbeddingUnavailable("The embedding model returned an unexpected number or size of results.")
        return vectors

    async def close(self) -> None:
        await self._client.aclose()
