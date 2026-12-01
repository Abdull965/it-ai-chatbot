"""Pulls the readable content out of a help article written in Markdown: its title, and its text
grouped under headings. The same result as html_text.read_page gives for a web page, so the rest of
the loader does not care which kind it was.

Written for Microsoft's support articles, which are published as Markdown files with a block of
settings at the top. It reads the common parts of Markdown and no more: headings, paragraphs, list
items, table rows, quoted notes and code blocks. Images, raw HTML and comments are dropped.
"""

import re

from chat.knowledge.html_text import Page, Section

_HEADING = re.compile(r"^(#{1,4})\s+(.*?)\s*#*$")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{3,}")
_NOTE_MARKER = re.compile(r"^\[!(\w+)[^\]]*\]\s*$")
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)|:::image[^:]*:::")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_TAG = re.compile(r"<[^>]+>")
_ENTITY = {"&nbsp;": " ", "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"'}
# Stars mark emphasis anywhere. Underscores do so only at the edges of a word: inside one they are part
# of a name, and removing them once turned HKEY_LOCAL_MACHINE into HKEYLOCALMACHINE.
_STARS = re.compile(r"(\*\*|\*)(?=\S)(.+?)(?<=\S)\1")
_UNDERSCORES = re.compile(r"(?<!\w)(__|_)(?=\S)(.+?)(?<=\S)\1(?!\w)")
_LINE_BREAK = re.compile(r"<br\s*/?>", re.IGNORECASE)
_ESCAPED = re.compile(r"\\([\\`*_{}\[\]()#+.!|<>-])")
# Stands in for a "|" the author escaped inside a table cell, while the row is split into cells.
_ESCAPED_BAR = chr(0)
# The start of a range of characters reserved for private use, which no article contains.
_SET_ASIDE = 0xE000


def read_markdown(text: str) -> Page:
    # Some editors put an invisible mark at the very start of a file. It is not part of the article.
    settings, body = _split_settings(text.lstrip(chr(0xFEFF)))
    title = settings.get("title", "")
    sections = [Section(heading="")]
    paragraph: list[str] = []
    in_code = False

    def finish_paragraph() -> None:
        joined = _plain(" ".join(paragraph))
        paragraph.clear()
        if joined:
            sections[-1].paragraphs.append(joined)

    for line in body.splitlines():
        if line.lstrip().startswith("```"):
            finish_paragraph()
            in_code = not in_code
            continue
        if in_code:
            # A command or a sample of output, kept exactly: one line of it per paragraph.
            if line.strip():
                sections[-1].paragraphs.append(line.strip())
            continue
        line = line.lstrip("> ").rstrip() if line.lstrip().startswith(">") else line.rstrip()
        heading = _HEADING.match(line)
        item = _LIST_ITEM.match(line)
        # Nothing to read: a blank line, the rule under a table's heading, a comment for the authors,
        # or a ":::" marker that switches content by product on Microsoft's site.
        if not line.strip() or _TABLE_RULE.match(line) or line.strip().startswith(("<!--", ":::")):
            finish_paragraph()
        elif _NOTE_MARKER.match(line.strip()):
            # "[!NOTE]", "[!IMPORTANT]": the kind of note becomes the first word of what follows.
            finish_paragraph()
            kind = _NOTE_MARKER.match(line.strip()).group(1).capitalize()
            if kind in ("Note", "Important", "Warning", "Caution", "Tip"):
                paragraph.append(f"{kind}:")
        elif heading:
            finish_paragraph()
            words = _plain(heading.group(2))
            if len(heading.group(1)) == 1 and not title:
                title = words
            sections.append(Section(heading=words))
        elif item:
            finish_paragraph()
            paragraph.append(item.group(1))
        elif line.lstrip().startswith("|"):
            finish_paragraph()
            cells = [cell.strip() for cell in line.replace("\\|", _ESCAPED_BAR).strip().strip("|").split("|")]
            paragraph.append(" | ".join(cell for cell in cells if cell))
            finish_paragraph()
        else:
            paragraph.append(line.strip())
    finish_paragraph()

    kept = [section for section in sections if section.paragraphs]
    return Page(title=title or (kept[0].heading if kept else ""), sections=kept)


def _split_settings(text: str) -> tuple[dict[str, str], str]:
    """The block between two lines of --- at the very top holds settings such as the title."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    for end, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            settings = {}
            for entry in lines[1:end]:
                name, colon, value = entry.partition(":")
                if colon and not name.startswith((" ", "-")):
                    settings[name.strip()] = value.strip().strip("'\"")
            return settings, "\n".join(lines[end + 1:])
    return {}, text


def _plain(text: str) -> str:
    """The words as a reader would see them: no images, tags or link addresses, emphasis marks removed."""
    text = _IMAGE.sub("", text)
    text = _LINK.sub(r"\1", text)
    text = _TAG.sub("", _LINE_BREAK.sub(" ", text))
    for entity, character in _ENTITY.items():
        text = text.replace(entity, character)
    # A character the author escaped (a literal * or _) is set aside while emphasis marks are removed,
    # then put back, so it is neither read as a mark nor left with its backslash.
    text = _ESCAPED.sub(lambda escaped: chr(_SET_ASIDE + ord(escaped.group(1))), text)
    text = _UNDERSCORES.sub(r"\2", _STARS.sub(r"\2", text))
    text = "".join(chr(ord(character) - _SET_ASIDE) if _SET_ASIDE <= ord(character) < _SET_ASIDE + 128 else character for character in text)
    text = text.replace(_ESCAPED_BAR, "|")
    return " ".join(text.replace("`", "").split())
