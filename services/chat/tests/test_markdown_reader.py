"""Reading a Markdown help article (knowledge/markdown_text.py), in the shape Microsoft publishes them."""

from chat.knowledge.chunking import split_into_passages
from chat.knowledge.markdown_text import read_markdown

ARTICLE = """---
title: Wireless network connectivity issues troubleshooting
description: Learn how to troubleshoot Wi-Fi.
ms.custom:
- sap:network connectivity
audience: itpro
---
# Advanced troubleshooting wireless network connectivity

> [!NOTE]
> Home users: see [Fix Wi-Fi connection issues](https://support.example/fix-wifi).

_Applies to:_ &nbsp; Windows 11

## Overview

Use this guide to diagnose **Wi-Fi** problems
that span more than one line.

- The adapter is missing.
- Windows doesn't display networks.

1. Open `Settings`.
2. Select *Network & internet*.

![A screenshot](media/shot.png)

| Symptom | Start with |
| --- | --- |
| Adapter missing | Device Manager |

```console
netsh wlan show interfaces
```

<!-- a comment for the authors -->

## Empty section

## Next steps
<a href="https://example.test">Contact support</a> if it continues.
"""


def test_the_title_comes_from_the_settings_block_and_the_text_is_grouped_under_headings():
    page = read_markdown(ARTICLE)
    assert page.title == "Wireless network connectivity issues troubleshooting"
    assert [section.heading for section in page.sections] == ["Advanced troubleshooting wireless network connectivity", "Overview", "Next steps"]


def test_marks_links_images_tags_and_comments_are_removed_and_the_words_kept():
    overview = read_markdown(ARTICLE).sections[1].paragraphs
    assert overview[0] == "Use this guide to diagnose Wi-Fi problems that span more than one line."
    assert overview[1:5] == ["The adapter is missing.", "Windows doesn't display networks.", "Open Settings.", "Select Network & internet."]
    whole = " ".join(paragraph for section in read_markdown(ARTICLE).sections for paragraph in section.paragraphs)
    assert all(mark not in whole for mark in ("**", "](", "![", "<a", "<!--", "&nbsp;", "media/shot.png", "support.example"))
    assert "Contact support if it continues." in whole


def test_a_note_keeps_its_kind_and_a_table_and_a_command_keep_their_content():
    page = read_markdown(ARTICLE)
    assert page.sections[0].paragraphs[0] == "Note: Home users: see Fix Wi-Fi connection issues."
    assert "Symptom | Start with" in page.sections[1].paragraphs and "Adapter missing | Device Manager" in page.sections[1].paragraphs
    assert "netsh wlan show interfaces" in page.sections[1].paragraphs
    assert not any("---" in paragraph for paragraph in page.sections[1].paragraphs)


def test_a_section_with_nothing_in_it_is_left_out_and_the_settings_never_become_text():
    page = read_markdown(ARTICLE)
    whole = " ".join(paragraph for section in page.sections for paragraph in section.paragraphs)
    assert "Empty section" not in [section.heading for section in page.sections]
    assert "itpro" not in whole and "sap:network" not in whole


def test_without_a_settings_block_the_first_main_heading_is_the_title():
    page = read_markdown("# Connect to Wi-Fi\n\nChoose the network.\n")
    assert page.title == "Connect to Wi-Fi" and page.sections[0].paragraphs == ["Choose the network."]


def test_an_unfinished_settings_block_is_read_as_text_not_swallowed():
    page = read_markdown("---\ntitle: never closed\n\nChoose the network.\n")
    assert any("Choose the network." in paragraph for section in page.sections for paragraph in section.paragraphs)


def test_empty_and_odd_input_gives_an_empty_page_not_an_error():
    for text in ("", "\n\n", "---\n---\n", "```\n", "| --- |\n", "﻿"):
        assert read_markdown(text).is_empty


def test_a_code_block_left_open_does_not_lose_the_lines_after_it():
    page = read_markdown("# T\n\n```\nipconfig /all\nping 8.8.8.8\n")
    assert page.sections[0].paragraphs == ["ipconfig /all", "ping 8.8.8.8"]


def test_the_page_splits_into_passages_that_carry_title_and_heading():
    passages = split_into_passages(read_markdown(ARTICLE))
    assert passages[1].startswith("Wireless network connectivity issues troubleshooting - Overview\n")


# ---- Regressions found in review on 2026-11-29, each seen in the stored library ----------------------

def _one(text: str) -> str:
    return read_markdown("# T" + chr(10) * 2 + text + chr(10)).sections[0].paragraphs[0]


def test_an_underscore_inside_a_name_is_part_of_the_name():
    # Stored as HKEYLOCALMACHINE and PAGEFAULTINNONPAGEDAREA: a student quoting the real code matched nothing.
    backslash = chr(92)
    text = "Open HKEY_LOCAL_MACHINE" + backslash + "SYSTEM and note the code PAGE_FAULT_IN_NONPAGED_AREA or 0x0000007B (INACCESSIBLE_BOOT_DEVICE)."
    assert _one(text) == text


def test_underscores_and_stars_around_a_word_are_still_emphasis():
    assert _one("This is _really_ important, **now**, and __here__ and *there*.") == "This is really important, now, and here and there."


def test_a_character_the_author_escaped_is_kept_without_its_backslash():
    backslash = chr(92)
    assert _one("Type 2 " + backslash + "* 3 and name it my" + backslash + "_file.") == "Type 2 * 3 and name it my_file."


def test_a_bar_escaped_inside_a_table_cell_does_not_split_the_cell():
    backslash = chr(92)
    row = "| Run dir " + backslash + "| more | Lists a page at a time |"
    assert read_markdown("# T" + chr(10) * 2 + row + chr(10)).sections[0].paragraphs == ["Run dir | more | Lists a page at a time"]


def test_a_line_break_inside_a_cell_separates_words():
    assert _one("| First line<br>second line<br/>third |") == "First line second line third"


def test_markers_that_switch_content_by_product_are_not_text():
    page = read_markdown("# T" + chr(10) * 2 + ":::zone pivot=windows-11" + chr(10) + "Open Settings." + chr(10) + ":::zone-end" + chr(10))
    assert page.sections[0].paragraphs == ["Open Settings."]
