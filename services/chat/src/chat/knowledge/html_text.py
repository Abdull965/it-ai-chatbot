"""Pulls the readable content out of a help page: its title, and its text grouped under headings.

Menus, navigation trails, sidebars, footers and "see also" link lists are left out. They repeat on every
page and would otherwise match almost any search.
"""

from dataclasses import dataclass, field
from html.parser import HTMLParser

_SKIPPED_ELEMENTS = {"script", "style", "nav", "aside", "header", "footer", "form", "button", "svg"}
# Parts of a page marked by class that are not its content. "links" is the "see also" list on the GNOME
# pages. The rest are Wikipedia's: the fact box beside an article, footnote marks such as [14] and the
# list they point to, notes above the text, and the boxes of related links at the foot.
_SKIPPED_CLASSES = {"links", "infobox", "reference", "references", "mw-references", "reflist", "hatnote", "navbox", "sidebar", "metadata"}
_HEADINGS = {"h1", "h2", "h3", "h4"}
_TEXT_BLOCKS = {"p", "li", "pre", "dt", "dd", "td", "th"}


@dataclass
class Section:
    heading: str
    paragraphs: list[str] = field(default_factory=list)


@dataclass
class Page:
    title: str
    sections: list[Section]
    # What the browser tab would show. On some sites it names the page better than its main heading does.
    tab_title: str = ""

    @property
    def is_empty(self) -> bool:
        return not any(section.paragraphs for section in self.sections)


def read_page(html: str) -> Page:
    """Parse one page.

    The main content is taken from the page's <article> element. If that yields nothing (the page has
    no article, or only mentions the word inside a script), the whole body is read instead.
    """
    page = _parse(html, inside_article_only=True)
    return page if not page.is_empty else _parse(html, inside_article_only=False)


def _parse(html: str, *, inside_article_only: bool) -> Page:
    parser = _ContentParser(inside_article_only=inside_article_only)
    parser.feed(html)
    parser.close()
    sections = [section for section in parser.sections if section.paragraphs]
    return Page(title=parser.title or (sections[0].heading if sections else ""), sections=sections, tab_title=parser.tab_title)


def _unscrambled(scrambled: str) -> str:
    """The address behind Cloudflare's email protection: pairs of hex digits, the first pair being the
    number every later one was combined with. Empty if it is not in that form."""
    try:
        key, *rest = bytes.fromhex(scrambled)
    except ValueError:
        return ""
    address = "".join(chr(value ^ key) for value in rest)
    return address if address.isprintable() and address.count("@") == 1 else ""


# Elements that have no end tag. One of these can never be "closed", so it must not start a skip:
# the skipping would run to the end of the page.
_VOID_ELEMENTS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"})


class _ContentParser(HTMLParser):
    def __init__(self, *, inside_article_only: bool) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.sections: list[Section] = [Section(heading="")]
        self._article_only = inside_article_only
        self._article_depth = 0
        # While skipping, the element that started it and how many of the same element are open inside.
        # Counting only that one element is what makes this safe on real pages, where items such as
        # <li> and <p> are routinely left unclosed: they no longer affect when the skipping ends.
        self._skipping: str | None = None
        self._skip_depth = 0
        self._collecting: str | None = None
        self._text: list[str] = []
        self._titled_by_heading = False
        self.tab_title = ""

    def handle_starttag(self, tag: str, attributes: list[tuple[str, str | None]]) -> None:
        if self._skipping:
            if tag == self._skipping:
                self._skip_depth += 1
            return
        if tag == "br":
            self._text.append(" ")      # a line break separates words; without this they run together
            return
        hidden_address = dict(attributes).get("data-cfemail")
        if hidden_address:
            # The site hides email addresses from address-harvesting robots: the page holds a scrambled
            # copy and the words "[email protected]", which a browser swaps for the real address. Read
            # as it stands, "forward the suspicious email to [email protected]" was stored, and said to
            # a student (found 2026-11-29). The scrambled copy is unscrambled and the placeholder skipped.
            self._text.append(_unscrambled(hidden_address))
            if tag not in _VOID_ELEMENTS:
                self._skipping, self._skip_depth = tag, 1
            return
        if tag in _SKIPPED_ELEMENTS or _SKIPPED_CLASSES.intersection((dict(attributes).get("class") or "").split()):
            # The paragraph being read is left open: a script in the middle of a sentence should not
            # cut the sentence in two.
            if tag not in _VOID_ELEMENTS:
                self._skipping, self._skip_depth = tag, 1
            return
        if tag == "article":
            self._article_depth += 1
        if tag == "title" or tag in _HEADINGS or tag in _TEXT_BLOCKS:
            self._finish_block()
            self._collecting = tag

    def handle_endtag(self, tag: str) -> None:
        if self._skipping:
            if tag == self._skipping:
                self._skip_depth -= 1
                if self._skip_depth == 0:
                    self._skipping = None
            return
        if tag == self._collecting:
            self._finish_block()
        if tag == "article":
            self._finish_block()
            self._article_depth = max(0, self._article_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._collecting and not self._skipping:
            self._text.append(data)

    def close(self) -> None:
        super().close()
        self._finish_block()        # a page that ends mid-paragraph still keeps that paragraph

    def _finish_block(self) -> None:
        tag, text = self._collecting, " ".join("".join(self._text).split())
        self._collecting, self._text = None, []
        if not tag or not text:
            return
        if tag == "title":
            self.title = self.title or text
            self.tab_title = self.tab_title or text
        elif self._article_only and not self._article_depth:
            return
        elif tag in _HEADINGS:
            if tag == "h1" and not self._titled_by_heading:
                # The page's own heading is a better title than the browser-tab one. Only the first:
                # a long document with a main heading per chapter is not named after its last chapter.
                self.title, self._titled_by_heading = text, True
            self.sections.append(Section(heading=text))
        else:
            self.sections[-1].paragraphs.append(text)
