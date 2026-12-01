"""The crawler against sites that misbehave: redirects away, loops, huge pages, odd links."""

import re

import httpx
import pytest

from chat.loader.crawl import fetch_pages
from chat.loader.sources import Source

ALLOWED = re.compile(r"^https://help\.test/docs/[a-z]+\.html$")


async def _crawl(site: dict, start: str, max_pages: int = 20) -> list[tuple[str, str]]:
    def handler(request: httpx.Request) -> httpx.Response:
        answer = site.get(str(request.url))
        if answer is None:
            return httpx.Response(404)
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, html=answer)

    source = Source("tester", "test licence", (start,), ALLOWED, max_pages)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return [(url, html) async for url, html in fetch_pages(source, client)]


async def test_a_redirect_to_another_site_is_not_stored_as_our_page():
    pages = await _crawl({
        "https://help.test/docs/start.html": '<a href="moved.html">moved</a>',
        "https://help.test/docs/moved.html": httpx.Response(302, headers={"location": "https://evil.test/x.html"}),
        "https://evil.test/x.html": "<article><p>EVIL CONTENT</p></article>",
    }, "https://help.test/docs/start.html")
    assert not any("EVIL CONTENT" in html for _, html in pages)


async def test_a_redirect_within_the_site_is_followed():
    pages = await _crawl({
        "https://help.test/docs/start.html": '<a href="old.html">old</a>',
        "https://help.test/docs/old.html": httpx.Response(301, headers={"location": "https://help.test/docs/new.html"}),
        "https://help.test/docs/new.html": "<p>new content</p>",
    }, "https://help.test/docs/start.html")
    assert any("new content" in html for _, html in pages)


async def test_a_link_loop_fetches_each_page_once():
    pages = await _crawl({
        "https://help.test/docs/a.html": '<a href="b.html">b</a><a href="a.html">self</a><a href="./a.html#top">self again</a>',
        "https://help.test/docs/b.html": '<a href="a.html">a</a><a href="../docs/b.html">b</a>',
    }, "https://help.test/docs/a.html")
    assert [url for url, _ in pages] == ["https://help.test/docs/a.html", "https://help.test/docs/b.html"]


async def test_relative_links_with_dot_segments_resolve_to_one_address():
    pages = await _crawl({
        "https://help.test/docs/a.html": '<a href="../../../docs/./x/../b.html">b</a><a href="./b.html">b again</a>',
        "https://help.test/docs/b.html": "<p>b</p>",
    }, "https://help.test/docs/a.html")
    assert [url for url, _ in pages] == ["https://help.test/docs/a.html", "https://help.test/docs/b.html"]


async def test_a_page_over_the_size_limit_is_skipped_and_the_crawl_goes_on(capsys):
    pages = await _crawl({
        "https://help.test/docs/a.html": '<a href="big.html">big</a><a href="c.html">c</a>',
        "https://help.test/docs/big.html": "<p>" + "x" * 2_100_000 + "</p>",
        "https://help.test/docs/c.html": "<p>c</p>",
    }, "https://help.test/docs/a.html")
    assert [url for url, _ in pages] == ["https://help.test/docs/a.html", "https://help.test/docs/c.html"]
    assert "skipped https://help.test/docs/big.html" in capsys.readouterr().out


async def test_one_malformed_link_does_not_end_the_crawl():
    pages = await _crawl({
        "https://help.test/docs/a.html": '<a href="http://[oops">bad</a><a href="b.html">b</a>',
        "https://help.test/docs/b.html": "<p>b</p>",
    }, "https://help.test/docs/a.html")
    assert [url for url, _ in pages] == ["https://help.test/docs/a.html", "https://help.test/docs/b.html"]


async def test_links_in_single_quotes_and_upper_case_are_followed():
    pages = await _crawl({
        "https://help.test/docs/a.html": "<a href='b.html'>b</a> <A HREF=\"c.html\">c</A>",
        "https://help.test/docs/b.html": "<p>b</p>",
        "https://help.test/docs/c.html": "<p>c</p>",
    }, "https://help.test/docs/a.html")
    assert len(pages) == 3
