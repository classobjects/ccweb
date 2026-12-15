# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""The store's heading for an item, and the cleaning of its sales description."""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from app.store_text import clean_sales_html, item_heading


@dataclass
class _Item:
    """The three fields a heading reads."""

    store_title: str = ""
    description: str = ""
    source_title: str = ""


def test_the_store_title_heads_the_item_when_there_is_one() -> None:
    item = _Item("Bright Morgan", "1921 Morgan Dollar", "1")
    assert item_heading(item) == "Bright Morgan"


def test_the_description_heads_an_item_with_no_store_title() -> None:
    assert item_heading(_Item(" ", "1921 Morgan Dollar", "1")) == "1921 Morgan Dollar"


def test_the_sellers_wording_heads_an_item_with_nothing_else() -> None:
    assert item_heading(_Item("", "", "Rolls .25")) == "Rolls .25"
    assert item_heading(_Item()) == ""


def test_the_formatting_an_owner_uses_is_kept() -> None:
    html = (
        "<h3>Notes</h3><p>A <strong>bright</strong>, <em>well-struck</em> "
        "<u>coin</u>.<br>Second line.</p><ul><li>one</li><li>two</li></ul>"
        "<ol><li>first</li></ol><blockquote>quoted</blockquote><h4>More</h4>"
    )
    assert clean_sales_html(html) == html


def test_b_and_i_stay_as_typed() -> None:
    assert clean_sales_html("<b>bold</b> <i>it</i>") == "<b>bold</b> <i>it</i>"


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        ("<script>alert(1)</script><p>ok</p>", "<p>ok</p>"),
        ("<style>p{}</style>ok", "ok"),
        ('<img src=x onerror="alert(1)">ok', "ok"),
        ('<p onclick="alert(1)" style="color:red" class="x">ok</p>', "<p>ok</p>"),
        ("<iframe src='https://evil.example'>inside</iframe>ok", "ok"),
        ("<div><span>kept text</span></div>", "<p>kept text</p>"),
        ('<span class="c">inline</span>', "inline"),
        ("<svg><script>alert(1)</script></svg>ok", "ok"),
        ("1 < 2 & 3 > 2", "1 &lt; 2 &amp; 3 &gt; 2"),
        (
            "&lt;script&gt;alert(1)&lt;/script&gt;",
            "&lt;script&gt;alert(1)&lt;/script&gt;",
        ),
    ],
)
def test_anything_else_is_dropped_and_text_is_escaped(raw: str, cleaned: str) -> None:
    assert clean_sales_html(raw) == cleaned


def test_a_link_keeps_only_a_web_or_mail_address() -> None:
    assert clean_sales_html(
        '<a href="https://example.com/x?a=1&b=2" title="t">x</a>'
    ) == (
        '<a href="https://example.com/x?a=1&amp;b=2" rel="nofollow noopener"'
        ' target="_blank">x</a>'
    )
    assert clean_sales_html('<a href="mailto:a@example.com">mail</a>').startswith(
        '<a href="mailto:a@example.com"'
    )


@pytest.mark.parametrize(
    "href",
    [
        "javascript:alert(1)",
        "JavaScript:alert(1)",
        "&#106;avascript:alert(1)",
        "java\nscript:alert(1)",
        " javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:x",
        "/relative/path",
        "",
    ],
)
def test_a_link_to_anything_else_is_its_text_alone(href: str) -> None:
    assert clean_sales_html(f'<p><a href="{href}">click</a> here</p>') == (
        "<p>click here</p>"
    )


def test_a_quote_in_an_address_cannot_open_an_attribute() -> None:
    cleaned = clean_sales_html(
        "<a href='https://x.example/\"onmouseover=\"alert(1)'>x</a>"
    )
    assert 'href="https://x.example/&quot;onmouseover=&quot;alert(1)"' in cleaned
    assert 'onmouseover="' not in cleaned


def test_tags_left_open_are_closed_and_stray_ends_ignored() -> None:
    assert clean_sales_html("<p><strong>bold") == "<p><strong>bold</strong></p>"
    assert clean_sales_html("text</p></strong>") == "text"
    assert clean_sales_html("<ul><li>one<li>two</ul>") == (
        "<ul><li>one<li>two</li></li></ul>"
    )


def test_an_emptied_editor_is_no_description() -> None:
    assert clean_sales_html("<p><br></p>") == ""
    assert clean_sales_html("   ") == ""
    assert clean_sales_html("") == ""
    assert clean_sales_html("<script>x</script>") == ""


def test_each_line_typed_stays_a_line_of_its_own() -> None:
    """A browser writes a div for each Enter; the lines must not run together."""
    assert clean_sales_html("First line<div>Second line</div>") == (
        "First line<p>Second line</p>"
    )
    assert clean_sales_html("<h1>Big</h1><pre>code</pre>") == "<p>Big</p><p>code</p>"
