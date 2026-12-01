"""Reading a help page and splitting it into passages."""

from chat.knowledge.chunking import split_into_passages
from chat.knowledge.html_text import Page, Section, read_page

PAGE = """
<html><head><title>Help - Wi-Fi</title><style>p { color: red }</style></head><body>
<nav><ul><li>Home</li><li>Site menu</li></ul></nav>
<main><aside><ul><li>Sidebar link</li></ul></aside>
<article>
  <h1>Connect to Wi-Fi</h1>
  <p>Use the <b>system</b> menu &amp; choose a network.</p>
  <ol><li>Open the menu.</li><li>Select   Wi-Fi<br>then your network.</li></ol>
  <h2>If it fails</h2>
  <p>Forget the network and try again.</p>
  <div class="links"><ul><li>See also: Printing</li></ul></div>
  <script>var tracking = "do not index";</script>
</article></main>
<footer><p>Copyright notice</p></footer></body></html>
"""


def test_only_the_article_is_read_and_its_heading_becomes_the_title():
    page = read_page(PAGE)
    assert page.title == "Connect to Wi-Fi"
    assert [section.heading for section in page.sections] == ["Connect to Wi-Fi", "If it fails"]
    assert page.sections[0].paragraphs == ["Use the system menu & choose a network.", "Open the menu.", "Select Wi-Fi then your network."]


def test_menus_sidebars_footers_scripts_and_see_also_lists_are_left_out():
    text = " ".join(paragraph for section in read_page(PAGE).sections for paragraph in section.paragraphs)
    for unwanted in ("Site menu", "Sidebar link", "Copyright", "tracking", "See also", "color: red"):
        assert unwanted not in text


def test_a_page_without_an_article_is_read_from_its_body():
    page = read_page("<html><head><title>Plain</title></head><body><h2>Steps</h2><p>Restart it.</p></body></html>")
    assert page.title == "Plain" and page.sections == [Section("Steps", ["Restart it."])]


def test_an_index_page_with_only_links_counts_as_empty():
    assert read_page('<article><h1>Topics</h1><div class="links"><ul><li>One</li></ul></div></article>').is_empty


def test_broken_html_does_not_stop_the_reader():
    page = read_page("<article><h1>Title<p>Unclosed paragraph<li>and item</article>")
    assert not page.is_empty


def test_each_passage_starts_with_where_it_came_from():
    passages = split_into_passages(read_page(PAGE))
    assert passages[0].startswith("Connect to Wi-Fi\nUse the system menu")
    assert passages[1] == "Connect to Wi-Fi - If it fails\nForget the network and try again."


def test_a_long_section_is_split_and_no_passage_body_exceeds_the_limit():
    page = Page("Guide", [Section("Steps", [f"Step {n}: " + "word " * 30 for n in range(20)])])
    passages = split_into_passages(page, max_chars=400)
    assert len(passages) > 5
    assert all(len(passage) <= 400 + len("Guide - Steps\n") for passage in passages)
    # Nothing is lost or reordered by the split.
    body = " ".join(passage.split("\n", 1)[1].replace("\n", " ") for passage in passages)
    assert [f"Step {n}:" in body for n in range(20)] == [True] * 20 and body.index("Step 3:") < body.index("Step 4:")


def test_one_enormous_paragraph_or_word_is_still_cut_to_size():
    page = Page("Guide", [Section("", ["x" * 2_500 + " " + "word " * 300])])
    assert all(len(passage) <= 400 + len("Guide\n") for passage in split_into_passages(page, max_chars=400))


def test_an_empty_page_gives_no_passages():
    assert split_into_passages(Page("Nothing", [])) == []
