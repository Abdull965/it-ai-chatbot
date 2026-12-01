"""The help-page reader on awkward and hostile pages.

Tests marked xfail(strict=True) describe the right behaviour for a defect found in testing. They fail
today by design; when the defect is fixed they will pass, and strict mode then fails the run so the
mark is removed.
"""

import time

import pytest

from chat.knowledge.html_text import read_page


def _text(page) -> str:
    return " ".join(paragraph for section in page.sections for paragraph in section.paragraphs)


def test_unclosed_list_items_in_a_menu_do_not_hide_the_article():
    page = read_page("<nav><ul><li>Home<li>Menu</ul></nav><article><h1>Wi-Fi</h1><p>Real text</p></article>")
    assert "Real text" in _text(page)


def test_unclosed_paragraph_in_a_see_also_block_does_not_hide_what_follows():
    page = read_page('<article><h1>T</h1><div class="links"><p>See also<br></div><p>After links</p></article>')
    assert "After links" in _text(page)


@pytest.mark.parametrize("decoy", ['<script>var s = "<article>";</script>', "<!-- <article> -->"])
def test_the_word_article_in_a_script_or_comment_does_not_empty_the_page(decoy):
    page = read_page(f"<html><body>{decoy}<h1>Printing</h1><p>Body text</p></body></html>")
    assert "Body text" in _text(page)


def test_a_script_inside_a_paragraph_is_left_out_even_if_it_contains_closing_tags():
    page = read_page('<article><h1>T</h1><p>Before <script>x="</p><p>evil"</script> after</p></article>')
    assert _text(page) == "Before after"


def test_entities_are_decoded_and_broken_ones_kept_as_text():
    page = read_page("<article><h1>T &amp; U</h1><p>&lt;b&gt; &nbsp;&copy; &#x41;&#66; &bogus;</p></article>")
    assert page.title == "T & U"
    assert _text(page) == "<b> © AB &bogus;"


def test_right_to_left_text_is_kept_unchanged():
    arabic = "اتصل بشبكة Wi-Fi ثم أعد التشغيل"
    page = read_page(f'<article><h1>مرحبا</h1><p dir="rtl">{arabic}</p></article>')
    assert page.title == "مرحبا" and _text(page) == arabic


def test_nested_articles_keep_all_their_text_and_nothing_outside():
    page = read_page("<article><h1>Outer</h1><p>a</p><article><h1>Inner</h1><p>b</p></article><p>c</p></article><p>outside</p>")
    assert _text(page) == "a b c"


@pytest.mark.xfail(strict=True, reason="DEFECT (minor): text after a nested block inside a list item is dropped")
def test_list_item_text_after_a_nested_paragraph_is_kept():
    page = read_page("<article><h1>T</h1><ul><li>Intro <p>detail</p> ending</li></ul></article>")
    assert "ending" in _text(page).split()


def test_a_huge_page_is_read_in_reasonable_time():
    huge = "<article><h1>Big</h1>" + "<p>para</p>" * 100_000 + "</article>"
    started = time.perf_counter()
    page = read_page(huge)
    assert time.perf_counter() - started < 10
    assert len(page.sections[0].paragraphs) == 100_000


def test_very_deep_nesting_does_not_crash():
    deep = "<article><h1>Deep</h1>" + "<div>" * 50_000 + "<p>deep text</p>" + "</div>" * 50_000 + "</article>"
    assert _text(read_page(deep)) == "deep text"


def test_an_empty_or_garbage_document_reads_as_empty():
    for nonsense in ("", "   ", "<<<>>>", "not html at all", "</p></article></html>"):
        assert read_page(nonsense).is_empty


# ---- Added 2026-11-29 for the pages of the new library ----------------------------------------------

def test_a_long_document_is_named_after_its_first_main_heading_not_its_last():
    page = read_page("<html><title>Tab</title><body><h1>The Guideline</h1><p>Words.</p><h1>Change Log</h1><p>More.</p></body></html>")
    assert page.title == "The Guideline"
    assert [section.heading for section in page.sections] == ["The Guideline", "Change Log"]


def test_an_encyclopaedia_articles_fact_box_footnote_marks_and_reference_list_are_left_out():
    html = ("<body><table class='infobox'><tr><td>Founded 2002</td></tr></table>"
            "<p>eduroam is a roaming service<sup class='mw-ref reference'>[14]</sup> for research.</p>"
            "<div class='reflist'><ol class='references'><li>A citation.</li></ol></div>"
            "<div class='navbox'><p>Related links</p></div></body>")
    paragraphs = [paragraph for section in read_page(html).sections for paragraph in section.paragraphs]
    assert paragraphs == ["eduroam is a roaming service for research."]


def test_an_email_address_hidden_from_robots_is_read_as_the_address_not_the_placeholder():
    # Stored as "[email protected]" in six passages, and given to a student as where to forward a scam email.
    html = ('<article><p>Forward it to <a href="/cdn-cgi/l/email-protection#x"><strong><span class="__cf_email__" '
            'data-cfemail="a8dacdd8c7dadce8d8c0c1dbc0c1c6cf86cfc7de86ddc3">[email&#160;protected]</span></strong></a> today.</p></article>')
    assert read_page(html).sections[0].paragraphs == ["Forward it to report@phishing.gov.uk today."]


def test_a_hidden_address_that_cannot_be_unscrambled_leaves_nothing_rather_than_the_placeholder():
    for scrambled in ("zz", "a8", "a8dacd"):
        html = f'<article><p>Forward it to <span data-cfemail="{scrambled}">[email&#160;protected]</span> today.</p></article>'
        assert read_page(html).sections[0].paragraphs == ["Forward it to today."]


def test_an_element_with_no_end_tag_does_not_hide_the_rest_of_the_page():
    # An <img> or <input> is never closed, so skipping that began on one would never end.
    for element in ('<img class="metadata" src="x.png">', '<input class="links">', '<hr class="metadata">', '<param class="metadata">'):
        page = read_page(f"<article><h1>T</h1><p>one</p>{element}<p>two</p></article>")
        assert page.sections[0].paragraphs == ["one", "two"]
