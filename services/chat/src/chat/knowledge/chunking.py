"""Splits a help page into passages small enough to search and to hand to the language model.

A passage is a run of paragraphs from one section, up to a size limit. Each passage begins with the page
title and section heading, so that it still makes sense when read by itself: "Step 3: restart" means
nothing without knowing which problem the steps are for.
"""

from chat.knowledge.html_text import Page

# About 150 words. Small enough that five passages fit comfortably in the model's window, large enough
# to hold a whole set of steps in most cases.
MAX_PASSAGE_CHARS = 900


def split_into_passages(page: Page, max_chars: int = MAX_PASSAGE_CHARS) -> list[str]:
    passages: list[str] = []
    for section in page.sections:
        label = page.title if section.heading in ("", page.title) else f"{page.title} - {section.heading}"
        current: list[str] = []
        size = 0
        for paragraph in section.paragraphs:
            for piece in _fit(paragraph, max_chars):
                if current and size + len(piece) > max_chars:
                    passages.append(_join(label, current))
                    current, size = [], 0
                current.append(piece)
                size += len(piece) + 1
        if current:
            passages.append(_join(label, current))
    return passages


def _join(label: str, paragraphs: list[str]) -> str:
    return f"{label}\n" + "\n".join(paragraphs) if label else "\n".join(paragraphs)


def _fit(paragraph: str, max_chars: int) -> list[str]:
    """A paragraph longer than a whole passage is cut at word boundaries. Rare, but pages do contain them."""
    if len(paragraph) <= max_chars:
        return [paragraph]
    pieces, current = [], ""
    for word in paragraph.split(" "):
        if current and len(current) + len(word) + 1 > max_chars:
            pieces.append(current)
            current = ""
        # A single "word" longer than the limit (a pasted key, say) is cut hard so nothing can exceed it.
        while len(word) > max_chars:
            pieces.append(word[:max_chars])
            word = word[max_chars:]
        current = f"{current} {word}".strip()
    return pieces + ([current] if current else [])
