# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""What the store shows for an item: its heading and its sales description.

**The heading** is the name a buyer reads an item by. The owner's
`store_title` when they wrote one; otherwise the item's `description`, which
is what a person recognizes the item by; the seller's `source_title` only
for an item that has neither. A listing's own title comes before all of
them, and is the caller's to ask about (`routers.catalog`).

**The sales description** is formatted text the owner writes in the item
editor, shown under the heading on the store's page for the item. It is
HTML, and a public page renders it, so it is cleaned by `clean_sales_html`
when it is saved *and* again when the catalog serves it: a workbook restore
writes the column without passing through the editor's schema.

Cleaning rebuilds the text rather than filtering it. `html.parser` reads it
as tags and text, and the output is written from that reading alone: only
the tags in `_ALLOWED` are written, every piece of text is escaped, a link
keeps only an `http`, `https` or `mailto` address and nothing else of its
attributes, and the content of `script`, `style` and the like is dropped
along with the tag. Nothing the owner typed reaches the page verbatim, so
there is no markup trick for the cleaner to have missed.
"""

from __future__ import annotations

from html import escape
from html.parser import HTMLParser
from typing import Protocol

#: The tags kept, each written back bare (a link keeps its address).
#: `b` and `i` are what a browser's own editing writes in some modes; they
#: are kept as themselves rather than renamed, so the owner's source view
#: reads back as it was typed.
_ALLOWED = frozenset(
    {
        "p",
        "br",
        "strong",
        "b",
        "em",
        "i",
        "u",
        "ul",
        "ol",
        "li",
        "h3",
        "h4",
        "blockquote",
        "a",
    }
)

#: Blocks that are not kept but whose text is a block of its own: each is
#: written as a paragraph, so its text does not run into the next. A
#: browser's own editing writes `<div>` for every Enter, and a paste brings
#: `h1`, `pre`, table rows and the like.
_AS_PARAGRAPH = frozenset(
    {
        "div",
        "h1",
        "h2",
        "h5",
        "h6",
        "pre",
        "section",
        "article",
        "header",
        "footer",
        "aside",
        "main",
        "nav",
        "address",
        "figure",
        "figcaption",
        "dl",
        "dt",
        "dd",
        "table",
        "tr",
    }
)

#: Tags with no closing tag.
_VOID = frozenset({"br"})

#: Tags whose content is not text for a reader: dropped with the tag.
_DROPPED_WITH_CONTENT = frozenset(
    {"script", "style", "iframe", "object", "embed", "template", "textarea", "svg"}
)

#: The address schemes a link may use.
_SCHEMES = ("http://", "https://", "mailto:")

#: The longest sales description kept, in characters of cleaned HTML.
MAX_SALES_HTML = 20_000

#: The most HTML accepted before cleaning. Far above `MAX_SALES_HTML`: a
#: few paragraphs pasted from a word processor carry styles and spans many
#: times the size of what is kept, and are measured once those are gone.
MAX_SALES_HTML_SENT = 400_000


def _safe_href(href: str | None) -> str | None:
    """The link's address if it is one a buyer may follow, else None.

    `html.parser` has already decoded character references, so
    `&#106;avascript:` arrives here as `javascript:`. Control characters and
    spaces are removed before the scheme is read, because a browser ignores
    them there: `javascript:` with a line break inside it still runs.
    """
    if not href:
        return None
    squeezed = "".join(ch for ch in href if ch > " " and ch != "\x7f")
    lowered = squeezed.lower()
    if not lowered.startswith(_SCHEMES):
        return None
    return squeezed


class _Rebuilder(HTMLParser):
    """Writes the allowed part of what it reads, and nothing else."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.open: list[str] = []
        self.dropping = 0
        self.text_seen = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Write an allowed opening tag; start dropping inside a dropped one."""
        if tag in _DROPPED_WITH_CONTENT:
            self.dropping += 1
            return
        if tag in _AS_PARAGRAPH:
            tag = "p"
        if self.dropping or tag not in _ALLOWED:
            return
        if tag in _VOID:
            self.out.append(f"<{tag}>")
            return
        if tag == "a":
            href = _safe_href(dict(attrs).get("href"))
            if href is None:
                # A link with no usable address is its text alone.
                self.open.append("a!")
                return
            self.out.append(
                f'<a href="{escape(href, quote=True)}" rel="nofollow noopener"'
                ' target="_blank">'
            )
        else:
            self.out.append(f"<{tag}>")
        self.open.append(tag)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """`<br/>` and the like: a void tag is written, any other ignored."""
        if not self.dropping and tag in _VOID:
            self.out.append(f"<{tag}>")

    def handle_endtag(self, tag: str) -> None:
        """Close an open tag, and any left open inside it."""
        if tag in _DROPPED_WITH_CONTENT:
            self.dropping = max(0, self.dropping - 1)
            return
        if tag in _AS_PARAGRAPH:
            tag = "p"
        if self.dropping or tag not in _ALLOWED or tag in _VOID:
            return
        names = [name.rstrip("!") for name in self.open]
        if tag not in names:
            return
        while self.open:
            name = self.open.pop()
            if not name.endswith("!"):
                self.out.append(f"</{name}>")
            if name.rstrip("!") == tag:
                return

    def handle_data(self, data: str) -> None:
        """Write text, escaped."""
        if self.dropping:
            return
        if data.strip():
            self.text_seen = True
        self.out.append(escape(data, quote=False))

    def finish(self) -> str:
        """The rebuilt HTML, every tag closed."""
        self.close()
        while self.open:
            name = self.open.pop()
            if not name.endswith("!"):
                self.out.append(f"</{name}>")
        return "".join(self.out).strip() if self.text_seen else ""


def clean_sales_html(raw: str) -> str:
    """The sales description as safe HTML; '' when it holds no text.

    An editor emptied to `<p><br></p>` is no description at all, so it is
    saved as '' rather than as markup that shows a blank paragraph.
    """
    if not raw or not raw.strip():
        return ""
    parser = _Rebuilder()
    parser.feed(raw)
    return parser.finish()


class _Named(Protocol):
    """The item fields a heading is read from."""

    store_title: str
    description: str
    source_title: str


def item_heading(item: _Named) -> str:
    """The name the store shows an item by, before any listing's own title."""
    for text in (item.store_title, item.description, item.source_title):
        if text and text.strip():
            return text.strip()
    return ""
