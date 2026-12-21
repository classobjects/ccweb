# (c) Copyright 2026 Nathaniel Mills
# Open Source licensed under Apache 2.0: https://www.apache.org/licenses/LICENSE-2.0
# SPDX-License-Identifier: Apache-2.0
"""Plain text from a description's HTML, for marketplaces that show no markup.

Paragraphs, headings, list items and other blocks become their own lines,
separated by a blank line; `<br>` becomes a line break; other tags are
dropped and entities decoded. Whitespace inside text is collapsed as a
browser would, so a newline in the HTML source is not a break.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

__all__ = ["plain_text"]

#: Blocks that stand apart from their neighbours by a blank line.
_PARAGRAPHS = frozenset(
    {
        "address",
        "article",
        "blockquote",
        "div",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "ul",
    }
)
#: Blocks that start a new line without a blank one between.
_LINES = frozenset({"dd", "dt", "li", "tr"})
#: Elements whose content is not text.
_HIDDEN = frozenset({"head", "script", "style", "template", "title"})

_SPACES = re.compile(r"[ \t\r\n\f\u00a0]+")
_PARAGRAPH = "\x00"
_LINE = "\x01"


class _Collector(HTMLParser):
    """Collects text runs and break markers from HTML."""

    def __init__(self) -> None:
        """Start with no text."""
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Mark a break before a block, a line for `<br>`; enter hidden content."""
        if tag in _HIDDEN:
            self._hidden += 1
        elif tag == "br":
            self.parts.append(_LINE)
        elif tag in _PARAGRAPHS:
            self.parts.append(_PARAGRAPH)
        elif tag in _LINES:
            self.parts.append(_LINE)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """`<br/>` and other self-closed tags as their open form."""
        if tag not in _HIDDEN:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        """Mark a break after a block; leave hidden content."""
        if tag in _HIDDEN:
            self._hidden = max(0, self._hidden - 1)
        elif tag in _PARAGRAPHS:
            self.parts.append(_PARAGRAPH)
        elif tag in _LINES:
            self.parts.append(_LINE)

    def handle_data(self, data: str) -> None:
        """Keep visible text."""
        if not self._hidden:
            self.parts.append(data)


def plain_text(html: str) -> str:
    """The text of `html` with paragraphs and line breaks kept, tags dropped."""
    collector = _Collector()
    collector.feed(html)
    collector.close()
    text = _SPACES.sub(" ", "".join(collector.parts))
    lines: list[str] = []
    gap = False  # a paragraph break came since the last text
    # Text runs only ever follow a marker, so each run starts a line.
    for chunk in re.split(f"([{_PARAGRAPH}{_LINE}])", text):
        if chunk == _PARAGRAPH:
            gap = True
        elif chunk != _LINE and chunk.strip():
            if lines and gap:
                lines.append("")
            lines.append(chunk.strip())
            gap = False
    return "\n".join(lines)
