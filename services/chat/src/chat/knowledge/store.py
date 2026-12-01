"""Keeps help-page passages in PostgreSQL and finds the ones nearest in meaning to a question."""

from dataclasses import dataclass
from importlib import resources
from typing import Protocol

from chat.database import Database, StoreUnavailable
from chat.embedding import DIMENSIONS

__all__ = ["Document", "Hit", "PassageStore", "PostgresStore", "StoreUnavailable"]


@dataclass(frozen=True)
class Document:
    """One help page, split into passages, each with its embedding."""

    source: str
    url: str
    title: str
    licence: str
    passages: list[str]
    embeddings: list[list[float]]


@dataclass(frozen=True)
class Hit:
    text: str
    title: str
    url: str
    distance: float     # cosine distance: 0 is identical in meaning, larger is less alike
    licence: str = ""


class PassageStore(Protocol):
    async def nearest(self, embedding: list[float], limit: int) -> list[Hit]:
        """The stored passages closest in meaning, nearest first. Raises StoreUnavailable on failure."""
        ...


class PostgresStore(Database):
    """The help pages, in the service's database. Opened and closed like the Database it is:

        async with PostgresStore(url) as store:
            ...
    """

    async def create_tables(self) -> None:
        schema = resources.files("chat.knowledge").joinpath("schema.sql").read_text(encoding="utf-8")
        async with self.connection() as connection:
            await connection.execute(schema)

    async def replace_document(self, document: Document) -> None:
        """Store a page, replacing any earlier copy of the same address, as one all-or-nothing change."""
        if len(document.passages) != len(document.embeddings):
            raise ValueError("Each passage needs exactly one embedding.")
        async with self.connection() as connection, connection.transaction():
            await connection.execute("delete from documents where url = %s", (document.url,))
            row = await (await connection.execute(
                "insert into documents (source, url, title, licence) values (%s, %s, %s, %s) returning id",
                (document.source, document.url, document.title, document.licence),
            )).fetchone()
            async with connection.cursor() as cursor:
                await cursor.executemany(
                    "insert into passages (document_id, position, text, embedding) values (%s, %s, %s, %s::vector)",
                    [(row[0], position, text, _as_vector(embedding))
                     for position, (text, embedding) in enumerate(zip(document.passages, document.embeddings))],
                )

    async def remove_source(self, source: str) -> int:
        """Remove every page of one source, with its passages. Returns how many pages went."""
        async with self.connection() as connection:
            removed = await connection.execute("delete from documents where source = %s", (source,))
        return removed.rowcount

    async def keep_only(self, source: str, addresses: list[str]) -> int:
        """Remove the pages of one source that are not among these addresses. Returns how many went."""
        async with self.connection() as connection:
            removed = await connection.execute("delete from documents where source = %s and not (url = any(%s))", (source, addresses))
        return removed.rowcount

    async def nearest(self, embedding: list[float], limit: int) -> list[Hit]:
        return await self.in_time(self._nearest(embedding, limit))

    async def _nearest(self, embedding: list[float], limit: int) -> list[Hit]:
        async with self.connection() as connection, connection.transaction():
            # Look a little wider than the default before settling on the nearest few. Costs about a
            # millisecond and avoids the index occasionally missing a close passage. "local" keeps the
            # setting to this one request, because the connection goes back to the pool afterwards.
            await connection.execute("set local hnsw.ef_search = 100")
            rows = await (await connection.execute(
                """
                select p.text, d.title, d.url, p.embedding <=> %(question)s::vector as distance, d.licence
                from passages p join documents d on d.id = p.document_id
                order by p.embedding <=> %(question)s::vector
                limit %(limit)s
                """,
                {"question": _as_vector(embedding), "limit": limit},
            )).fetchall()
        return [Hit(text=row[0], title=row[1], url=row[2], distance=float(row[3]), licence=row[4]) for row in rows]

    async def count(self) -> tuple[int, int]:
        """How many pages and passages are stored. Also serves as the "is the database there?" check."""
        return await self.in_time(self._count())

    async def _count(self) -> tuple[int, int]:
        async with self.connection() as connection:
            row = await (await connection.execute("select (select count(*) from documents), (select count(*) from passages)")).fetchone()
        return int(row[0]), int(row[1])


def _as_vector(embedding: list[float]) -> str:
    """The text form pgvector reads. Values are passed as a parameter, never pasted into the SQL."""
    if len(embedding) != DIMENSIONS:
        raise ValueError(f"An embedding must have {DIMENSIONS} numbers, not {len(embedding)}.")
    return "[" + ",".join(repr(float(value)) for value in embedding) + "]"
