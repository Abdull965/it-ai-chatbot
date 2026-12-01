"""More awkward pages and redirects for the help-page reader and the crawler.

Added in testing on 2026-11-24, after test_html_reader_edges.py and test_crawler_edges.py.
Tests marked xfail(strict=True) record defects found and not yet fixed.
"""

import re

import httpx
import pytest

from chat.knowledge.html_text import read_page
from chat.loader.crawl import fetch_pages
from chat.loader.sources import Source

ALLOWED = re.compile(r"^https://help\.test/docs/[a-z/]+\.html$")
START = "https://help.test/docs/a.html"


def _text(html: str) -> str:
    return " ".join(paragraph for section in read_page(html).sections for paragraph in section.paragraphs)


@pytest.mark.xfail(strict=True, reason="DEFECT (minor): the lines of a <pre> block are joined into one, so three commands read as one")
def test_the_lines_of_a_command_block_stay_separate():
    page = read_page("<article><h1>SSH</h1><pre>ssh user@host\nls -la\ncd /tmp</pre></article>")
    [block] = page.sections[0].paragraphs
    assert "ls -la" in block.splitlines()


@pytest.mark.xfail(strict=True, reason="DEFECT (minor): content the page itself hides (the hidden attribute, <template>) is stored and searchable")
def test_content_the_page_hides_is_not_read():
    text = _text("<article><h1>T</h1><p hidden>HIDDEN</p><template><p>TEMPLATE</p></template><p>shown</p></article>")
    assert text == "shown"


@pytest.mark.xfail(strict=True, reason="DEFECT (minor): text not wrapped in a paragraph, list or table element is dropped; pages that put text straight in <div> lose it")
def test_text_written_directly_in_a_div_is_kept():
    assert "Plain text" in _text("<article><h1>T</h1><div>Plain text in a div</div><p>p text</p></article>")


async def _crawl(site: dict) -> list[tuple[str, str]]:
    def handler(request: httpx.Request) -> httpx.Response:
        answer = site.get(str(request.url))
        if answer is None:
            return httpx.Response(404)
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, html=answer)

    source = Source("tester", "test licence", (START,), ALLOWED, 20)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return [(url, html) async for url, html in fetch_pages(source, client)]


@pytest.mark.xfail(strict=True, reason="DEFECT (minor): a page reached through a redirect is stored under the old address as well as its own, so it is found twice")
async def test_a_redirected_page_is_stored_once():
    pages = await _crawl({
        START: '<a href="old.html">old</a><a href="new.html">new</a>',
        "https://help.test/docs/old.html": httpx.Response(301, headers={"location": "https://help.test/docs/new.html"}),
        "https://help.test/docs/new.html": "<p>NEW PAGE</p>",
    })
    assert sum("NEW PAGE" in html for _, html in pages) == 1


@pytest.mark.xfail(strict=True, reason="DEFECT (minor): links on a redirected page are resolved against the old address, so pages next to the new one are missed")
async def test_links_on_a_redirected_page_are_followed_from_where_it_landed():
    pages = await _crawl({
        START: '<a href="old.html">old</a>',
        "https://help.test/docs/old.html": httpx.Response(301, headers={"location": "https://help.test/docs/sub/new.html"}),
        "https://help.test/docs/sub/new.html": '<p>moved</p><a href="child.html">child</a>',
        "https://help.test/docs/sub/child.html": "<p>CHILD</p>",
    })
    assert any("CHILD" in html for _, html in pages)


async def test_a_redirect_down_to_plain_http_is_not_followed(capsys):
    pages = await _crawl({
        START: httpx.Response(302, headers={"location": "http://help.test/docs/a.html"}),
        "http://help.test/docs/a.html": "<p>UNENCRYPTED</p>",
    })
    assert pages == [] and "outside this source" in capsys.readouterr().out


async def test_a_redirect_loop_is_skipped_and_the_crawl_goes_on():
    pages = await _crawl({
        START: '<a href="loop.html">loop</a><a href="b.html">b</a>',
        "https://help.test/docs/loop.html": httpx.Response(302, headers={"location": "https://help.test/docs/loop.html"}),
        "https://help.test/docs/b.html": "<p>b</p>",
    })
    assert [url for url, _ in pages] == [START, "https://help.test/docs/b.html"]


async def test_an_unknown_character_set_does_not_stop_the_crawl():
    pages = await _crawl({START: httpx.Response(200, content=b"<p>caf\xe9</p>", headers={"content-type": "text/html; charset=no-such-set"})})
    assert len(pages) == 1 and pages[0][1].startswith("<p>caf")


async def test_a_server_error_is_skipped_and_the_crawl_goes_on():
    pages = await _crawl({
        START: '<a href="broken.html">x</a><a href="b.html">b</a>',
        "https://help.test/docs/broken.html": httpx.Response(500),
        "https://help.test/docs/b.html": "<p>b</p>",
    })
    assert [url for url, _ in pages] == [START, "https://help.test/docs/b.html"]
