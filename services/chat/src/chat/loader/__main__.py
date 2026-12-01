"""Loads sources of help pages into the database, or removes one.

    python -m chat.loader library            every source the chatbot's library is made of
    python -m chat.loader ncsc               one source
    python -m chat.loader --remove gnome-help

Needs two settings in the environment:
    DATABASE_URL   how to reach PostgreSQL, as the login that owns the tables
    OLLAMA_URL     where the embedding model is served (default http://127.0.0.1:11434)

Each page is fetched, stripped to its readable text, split into passages, turned into embeddings and
stored with its address and licence. Running it again refreshes the pages: each replaces its earlier copy.
"""

import argparse
import os
import re
import sys
from urllib.parse import urljoin

import httpx

from chat.embedding import OllamaEmbedder
from chat.runtime import run
from chat.knowledge.chunking import split_into_passages
from chat.knowledge.html_text import Page, read_page
from chat.knowledge.markdown_text import read_markdown
from chat.knowledge.store import Document, PostgresStore
from chat.loader.crawl import fetch_pages
from chat.loader.sources import LIBRARY, SOURCES, Source

# Embeddings are requested a few passages at a time: fewer round trips without sending one huge request.
_BATCH = 16


async def load(sources: list[Source], database_url: str, ollama_url: str) -> None:
    embedder = OllamaEmbedder(ollama_url, timeout_seconds=120)
    # One connection is enough for a loader working through pages in order.
    async with PostgresStore(database_url, timeout_seconds=30, max_connections=1) as store:
        await store.create_tables()
        # Identify ourselves plainly and generically; no personal details go to the site.
        async with httpx.AsyncClient(timeout=30, headers={"User-Agent": "help-page-loader/0.1 (student project)"}) as client:
            for source in sources:
                kept: list[str] = []
                seen: set[str] = set()
                passages = skipped = 0
                async for url, fetched in fetch_pages(source, client):
                    if source.format == "markdown":
                        fetched = await with_includes(fetched, url, client)
                    page = readable(fetched, source)
                    # A group of pages often opens each one with the same introduction. Stored once.
                    texts = [text for text in split_into_passages(page) if text not in seen]
                    seen.update(texts)
                    if not texts:
                        skipped += 1     # an index page: links only, nothing to answer from
                        continue
                    embeddings: list[list[float]] = []
                    for start in range(0, len(texts), _BATCH):
                        embeddings += await embedder.embed(texts[start:start + _BATCH])
                    await store.replace_document(Document(source.key, source.shown_as(url), page.title, source.licence, texts, embeddings))
                    kept.append(source.shown_as(url))
                    passages += len(texts)
                    print(f"  {len(kept):>3}  {len(texts):>3} passages  {page.title}")
                # A page taken off the source's list, or no longer there, does not linger from an earlier run.
                dropped = await store.keep_only(source.key, kept) if kept else 0
                print(f"Loaded {len(kept)} pages ({passages} passages) from {source.key}; {skipped} had no content; {dropped} old pages removed.")
        stored_pages, stored_passages = await store.count()
    await embedder.close()
    print(f"The database now holds {stored_pages} pages and {stored_passages} passages.")


def readable(fetched: str, source: Source) -> Page:
    """The page's title and text as this source says to take them."""
    page = read_markdown(fetched) if source.format == "markdown" else read_page(fetched)
    sections = []
    for section in page.sections:
        if section.heading in source.ends_at:
            break
        if section.heading not in source.left_out:
            sections.append(section)
    return Page(_title(page, source), sections)


def _title(page: Page, source: Source) -> str:
    if source.title:
        return source.title
    if source.tab_title_ending and page.tab_title.endswith(source.tab_title_ending):
        return page.tab_title.removesuffix(source.tab_title_ending).replace(" | ", ": ")
    return page.title


# "[!INCLUDE [Registry important alert](../../includes/registry-important-alert.md)]": a line that
# stands for the contents of another file, often a warning shared by many articles.
_INCLUDE = re.compile(r"^[> ]*\[!INCLUDE\s*\[[^\]]*\]\(([^)]+)\)\]\s*$", re.MULTILINE)


_MISSING = "(A note that belongs here could not be loaded.)"


async def with_includes(article: str, address: str, client: httpx.AsyncClient) -> str:
    """The article with each line that stands for another file replaced by that file's text.

    Without this, steps for editing the registry were stored without Microsoft's warning to back it
    up first (found in review, 2026-11-29). An include that cannot be fetched is left as a plain note
    that something is missing, so its absence can be seen.
    """
    async def text_of(match: re.Match[str]) -> str:
        target = urljoin(address, match.group(1))
        # Only from the collection the article itself came from. An article cannot send the loader
        # to fetch some other site, or some other project on the same site.
        if address.count("/") < 6 or not target.startswith(address.rsplit("/", address.count("/") - 5)[0] + "/"):
            return _MISSING
        try:
            response = await client.get(target, follow_redirects=False)
            response.raise_for_status()
        except httpx.HTTPError:
            return _MISSING
        body = response.text.lstrip(chr(0xFEFF))
        # The included file may open with its own block of settings between two lines of ---.
        if body.startswith("---") and body.count("---") >= 2:
            body = body.split("---", 2)[2]
        return body.strip()

    pieces, last = [], 0
    for match in _INCLUDE.finditer(article):
        pieces += [article[last:match.start()], await text_of(match)]
        last = match.end()
    return "".join(pieces) + article[last:]


async def remove(source_key: str, database_url: str) -> None:
    async with PostgresStore(database_url, timeout_seconds=30, max_connections=1) as store:
        removed = await store.remove_source(source_key)
        stored_pages, stored_passages = await store.count()
    print(f"Removed {removed} pages of {source_key}. The database now holds {stored_pages} pages and {stored_passages} passages.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Load sources of help pages into the database, or remove one.")
    parser.add_argument("source", nargs="?", choices=["library", *sorted(SOURCES)], help="'library' for every source the chatbot is served from")
    parser.add_argument("--remove", choices=sorted(SOURCES), help="remove every page of this source instead of loading")
    arguments = parser.parse_args()
    if bool(arguments.source) == bool(arguments.remove):
        parser.error("name one source to load, or --remove one, not both")
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        sys.exit("DATABASE_URL is not set. See services/chat/README.md.")
    if arguments.remove:
        run(remove(arguments.remove, database_url))
    else:
        chosen = list(LIBRARY) if arguments.source == "library" else [SOURCES[arguments.source]]
        run(load(chosen, database_url, os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")))


if __name__ == "__main__":
    main()
