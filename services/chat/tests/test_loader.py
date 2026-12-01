"""Fetching a source's pages: which links are followed, and what happens when a page is bad."""

import re

import httpx

from chat.loader.crawl import fetch_pages
from chat.loader.sources import GNOME_HELP, Source

SITE = {
    "https://help.test/docs/start.html": '<a href="wifi.html#steps">Wi-Fi</a> <a href="../docs/print.html">Print</a> <a href="https://elsewhere.test/x.html">Away</a> <a href="admin.html">Admin</a>',
    "https://help.test/docs/wifi.html": '<article><p>Join the network.</p></article> <a href="start.html">Back</a> <a href="broken.html">Broken</a>',
    "https://help.test/docs/print.html": "<article><p>Send to the queue.</p></article>",
}
SOURCE = Source("test", "test licence", ("https://help.test/docs/start.html",), re.compile(r"^https://help\.test/docs/(wifi|print|broken)\.html$"), max_pages=10)


def _site(request: httpx.Request) -> httpx.Response:
    body = SITE.get(str(request.url))
    return httpx.Response(200, html=body) if body is not None else httpx.Response(404)


async def _fetch(source: Source = SOURCE, handler=_site) -> list[str]:
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return [url async for url, _ in fetch_pages(source, client)]


async def test_allowed_links_are_followed_once_and_everything_else_is_ignored(capsys):
    fetched = await _fetch()
    # The start page, then the two allowed pages it links to. Not the other site, not the admin page,
    # and the start page is not fetched again when wifi.html links back to it.
    assert fetched == ["https://help.test/docs/start.html", "https://help.test/docs/wifi.html", "https://help.test/docs/print.html"]
    assert "skipped https://help.test/docs/broken.html" in capsys.readouterr().out


async def test_the_page_limit_is_respected():
    limited = Source(SOURCE.key, SOURCE.licence, SOURCE.start_urls, SOURCE.allowed, max_pages=2)
    assert len(await _fetch(limited)) == 2


async def test_something_that_is_not_a_web_page_is_skipped():
    def handler(request):
        if request.url.path.endswith("wifi.html"):
            return httpx.Response(200, content=b"%PDF-1.7", headers={"content-type": "application/pdf"})
        return _site(request)

    assert "https://help.test/docs/wifi.html" not in await _fetch(handler=handler)


def test_the_pilot_source_only_admits_its_own_help_pages():
    allowed = GNOME_HELP.allowed
    assert allowed.match("https://help.gnome.org/gnome-help/net-wireless-troubleshooting.html")
    assert allowed.match("https://help.gnome.org/gnome-help/printing-setup.html")
    for refused in (
        "https://help.gnome.org/gnome-help/net-wireless.html.de",      # a translation
        "https://help.gnome.org/gnome-help/shell-exit.html",           # outside the chosen topics
        "https://evil.example/gnome-help/net-wireless.html",
        "https://help.gnome.org/gnome-help/net.html?redirect=https://evil.example",
    ):
        assert not allowed.match(refused), refused


# ---- Sources added on 2026-11-29: pages named one by one, Markdown files, shown addresses ------------

from chat.loader.__main__ import readable, with_includes
from chat.loader.sources import LIBRARY, MICROSOFT, NCSC, NIST, SOURCES, WIKIPEDIA


async def test_a_source_of_named_pages_follows_no_links():
    named = Source("named", "test licence", ("https://help.test/docs/start.html",))
    # start.html links to wifi.html and print.html; neither is fetched.
    assert await _fetch(named) == ["https://help.test/docs/start.html"]


async def test_a_markdown_source_takes_plain_text_and_refuses_a_web_page(capsys):
    files = {"https://files.test/a.md": httpx.Response(200, text="# A", headers={"content-type": "text/plain; charset=utf-8"}),
             "https://files.test/b.md": httpx.Response(200, html="<p>not a file</p>")}
    source = Source("md", "test licence", tuple(files), format="markdown")
    assert await _fetch(source, lambda request: files[str(request.url)]) == ["https://files.test/a.md"]
    assert "skipped https://files.test/b.md: not a text file" in capsys.readouterr().out


async def test_a_web_source_still_refuses_plain_text():
    plain = lambda request: httpx.Response(200, text="words", headers={"content-type": "text/plain"})
    assert await _fetch(Source("web", "test licence", ("https://help.test/a",)), plain) == []


def test_a_markdown_article_is_read_as_markdown_and_a_web_page_as_a_web_page():
    assert readable("# Title" + chr(10) * 2 + "Words.", MICROSOFT).sections[0].paragraphs == ["Words."]
    assert readable("<article><h1>Title</h1><p>Words.</p></article>", NCSC).sections[0].paragraphs == ["Words."]


def test_sections_a_source_says_to_leave_out_are_left_out_and_the_page_ends_where_it_says():
    html = ("<title>Phishing | Spot it | National Cyber Security Centre</title><main><h1>Phishing</h1><p>Do not click.</p>"
            "<h2>Pages</h2><p>Page 2 of 7</p><h2>Report it</h2><p>Forward it.</p>"
            "<h4>Written for</h4><p>You & your family</p><h2>Was this article helpful?</h2><p>Yes</p><h3>Another article</h3><p>A teaser.</p></main>")
    page = readable(html, NCSC)
    assert [section.heading for section in page.sections] == ["Phishing", "Report it"]
    # Other sources keep such sections: the rule belongs to the source, not to the reader.
    assert "Written for" in [section.heading for section in readable(html, GNOME_HELP).sections]


def test_a_page_in_a_group_is_named_by_its_tab_title_so_that_no_two_share_a_name():
    html = "<title>Top tips | Three random words | National Cyber Security Centre</title><main><h1>Top tips</h1><p>Words.</p></main>"
    assert readable(html, NCSC).title == "Top tips: Three random words"
    # A tab title without the site's ending is not trusted to be in that shape; the heading is used.
    assert readable("<title>Something else</title><main><h1>Top tips</h1><p>Words.</p></main>", NCSC).title == "Top tips"


def test_a_source_that_is_one_document_has_the_title_it_is_given():
    html = "<title>NIST SP</title><body><h1>ABSTRACT</h1><p>Words.</p></body>"
    assert readable(html, NIST).title.startswith("NIST Special Publication 800-63B")


# ---- Files an article includes -----------------------------------------------------------------------

ARTICLE_ADDRESS = "https://raw.githubusercontent.com/MicrosoftDocs/SupportArticles-docs/main/support/windows-client/networking/fix.md"
WARNING_ADDRESS = "https://raw.githubusercontent.com/MicrosoftDocs/SupportArticles-docs/main/includes/registry-important-alert.md"
ARTICLE = "# Fix" + chr(10) * 2 + "[!INCLUDE [Registry important alert](../../../includes/registry-important-alert.md)]" + chr(10) * 2 + "1. Open Registry Editor." + chr(10)


async def _included(article: str, files: dict[str, httpx.Response]) -> tuple[str, list[str]]:
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return files.get(str(request.url), httpx.Response(404))

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        return await with_includes(article, ARTICLE_ADDRESS, client), asked


async def test_a_shared_warning_an_article_includes_is_put_in_its_place():
    warning = "---" + chr(10) + "author: someone" + chr(10) + "---" + chr(10) + "> [!IMPORTANT]" + chr(10) + "> Back up the registry before you change it."
    whole, asked = await _included(ARTICLE, {WARNING_ADDRESS: httpx.Response(200, text=warning)})
    assert asked == [WARNING_ADDRESS]
    assert "Back up the registry before you change it." in whole and "INCLUDE" not in whole and "author: someone" not in whole
    assert whole.index("Back up the registry") < whole.index("Open Registry Editor")
    page = readable(whole, MICROSOFT)
    assert page.sections[0].paragraphs == ["Important: Back up the registry before you change it.", "Open Registry Editor."]


async def test_an_included_file_that_cannot_be_fetched_leaves_a_visible_gap_not_a_silent_one():
    whole, _ = await _included(ARTICLE, {})
    assert "(A note that belongs here could not be loaded.)" in whole and "INCLUDE" not in whole


async def test_an_article_cannot_send_the_loader_to_fetch_from_anywhere_else():
    for elsewhere in ("https://elsewhere.test/x.md", "../../../../../other-project/main/secret.md", "//elsewhere.test/x.md"):
        article = "[!INCLUDE [x](" + elsewhere + ")]"
        whole, asked = await _included(article, {})
        assert asked == [] and whole == "(A note that belongs here could not be loaded.)", elsewhere


async def test_an_article_with_nothing_included_is_unchanged_and_nothing_is_fetched():
    plain = "# Fix" + chr(10) + "Mention of [!INCLUDE] in a sentence is not one." + chr(10)
    assert await _included(plain, {}) == (plain, [])


def test_a_student_is_given_the_public_address_of_a_microsoft_article_not_the_file_it_was_read_from():
    fetched = "https://raw.githubusercontent.com/MicrosoftDocs/SupportArticles-docs/main/support/windows-client/networking/802-1x-authentication-issues-troubleshooting.md"
    assert fetched in MICROSOFT.start_urls
    assert MICROSOFT.shown_as(fetched) == "https://learn.microsoft.com/en-us/troubleshoot/windows-client/networking/802-1x-authentication-issues-troubleshooting"


def test_a_wikipedia_title_with_a_slash_is_fetched_escaped_and_shown_plain():
    fetched = next(url for url in WIKIPEDIA.start_urls if "27001" in url)
    assert fetched.endswith("/ISO%2FIEC_27001") and WIKIPEDIA.shown_as(fetched) == "https://en.wikipedia.org/wiki/ISO/IEC_27001"


def test_every_source_states_its_licence_and_only_named_https_pages():
    for source in SOURCES.values():
        assert "http" in source.licence and len(source.licence) > 20, source.key
        assert source.start_urls and all(url.startswith("https://") for url in source.start_urls), source.key
        assert len(set(source.start_urls)) == len(source.start_urls), source.key


def test_the_library_is_the_sources_whose_terms_and_access_were_settled():
    # Wikipedia refused the loader on 2026-11-29 and GNOME's pages are for a system few students use.
    assert [source.key for source in LIBRARY] == ["ncsc", "microsoft-windows", "nist"]
    assert {"wikipedia", "gnome-help"} <= set(SOURCES)
