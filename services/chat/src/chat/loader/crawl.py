"""Fetches the pages of one source, following links between them, one request at a time."""

import asyncio
import re
from collections.abc import AsyncIterator
from urllib.parse import urldefrag, urljoin

import httpx

from chat.loader.sources import Source

# href="..." or href='...', in any letter case.
_LINK = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
# A page far larger than any help article is not a help article. Reading stops at this size.
_MAX_PAGE_BYTES = 2_000_000
# A pause between requests. We are a guest on someone else's server. It was a fifth of a second until
# 2026-11-29, when 36 pages asked for at that pace got the loader refused by Wikipedia.
_PAUSE_SECONDS = 1.0


async def fetch_pages(source: Source, client: httpx.AsyncClient) -> AsyncIterator[tuple[str, str]]:
    """Yield (address, html) for each allowed page reachable from the source's starting pages.

    A page that fails to load, or is not what it should be, is reported and skipped; one bad page does
    not stop the rest.
    """
    waiting = list(source.start_urls)
    seen = set(waiting)
    fetched = 0
    while waiting and fetched < source.max_pages:
        url = waiting.pop(0)
        try:
            html = await _fetch(url, source, client)
        except _Skipped as reason:
            print(f"  skipped {url}: {reason}")
            continue

        fetched += 1
        yield url, html
        for link in _links_in(html, url):
            if link not in seen and source.allowed.match(link):
                seen.add(link)
                waiting.append(link)
        await asyncio.sleep(_PAUSE_SECONDS)


class _Skipped(Exception):
    """This page is not being used. The message says why."""


async def _fetch(url: str, source: Source, client: httpx.AsyncClient) -> str:
    try:
        async with client.stream("GET", url, follow_redirects=True) as response:
            response.raise_for_status()
            # A redirect can end somewhere we never agreed to read. What matters is where we ended up:
            # content from another site must not be stored under this page's address and licence.
            landed = str(response.url)
            if landed != url and not source.allowed.match(landed) and landed not in source.start_urls:
                raise _Skipped(f"redirected to {landed}, which is outside this source")
            # A Markdown file is served as plain text. Anything else (a PDF, an image) is not a page.
            wanted = "text/plain" if source.format == "markdown" else "html"
            if wanted not in response.headers.get("content-type", ""):
                raise _Skipped("not a web page" if wanted == "html" else "not a text file")
            body = b""
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > _MAX_PAGE_BYTES:
                    raise _Skipped("too large to be a help page")
            return body.decode(response.encoding or "utf-8", errors="replace")
    except httpx.HTTPError as error:
        raise _Skipped(str(error)) from error


def _links_in(html: str, page_url: str) -> list[str]:
    """Every link on the page as a full address, without the part after '#'."""
    links = []
    for href in _LINK.findall(html):
        try:
            links.append(urldefrag(urljoin(page_url, href)).url)
        except ValueError:
            continue    # a malformed address on the page; ignore it and keep the rest
    return links
