"""The coloured output of a command on a page. The colours of a terminal become classes whose colours
docs/_static/showcase.css sets, so they follow the light and the dark theme: `coloured` makes the HTML of the answers of
`explain`, and `Printed` is the lexer of every other captured output, for `:language: choicegraph` (docs/conf.py adds it).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from functools import cache
from html import escape

from pygments.lexer import Lexer
from pygments.token import Token

from choicegraph.core.reporting.colour import STYLES

# In an example written by hand, without the colours of a terminal, the words that choicegraph itself colours.
WRITTEN = re.compile(
    r"""^(?P<care>note:) | ^(?P<bad>FAILED[^:]*) | (?P<good>\bno\ problems | ^done\ in\ [\d.]+\ s)
      | (?P<problems>\b[1-9]\d*\ problems?) | (?<=did\ you\ mean\ ')(?P<next>[^']+)""",
    re.X,
)


@cache
def _names() -> dict[str, str]:
    """The style of each colour of a terminal, as Rich reads it back."""
    from rich.style import Style

    return {_read(Style.parse(style).render("x")): name for name, style in STYLES.items()}


def _read(ansi: str) -> str:
    from rich.text import Text

    return str(Text.from_ansi(ansi).spans[0].style)


def _pieces(line: str) -> Iterator[tuple[str | None, str]]:
    """A printed line in pieces, each with its style or None; a line typed after `$ ` is a `command`."""
    from rich.text import Text

    if line.startswith("$ "):
        yield "command", line
        return
    if "\x1b" not in line:
        yield from written(line)
        return
    text, at = Text.from_ansi(line), 0
    for span in text.spans:
        yield None, text.plain[at : span.start]
        yield _names()[str(span.style)], text.plain[span.start : span.end]
        at = span.end
    yield None, text.plain[at:]


def written(line: str) -> Iterator[tuple[str | None, str]]:
    """The pieces of a line of an example that was written by hand."""
    at = 0
    for m in WRITTEN.finditer(line):
        yield None, line[at : m.start()]
        yield "bad" if m.lastgroup == "problems" else str(m.lastgroup), m[0]
        at = m.end()
    yield None, line[at:]


class Printed(Lexer):
    """What a command printed with FORCE_COLOR set, or an example of it written by hand."""

    name, aliases = "choicegraph", ["choicegraph"]

    def get_tokens_unprocessed(self, text: str) -> Iterator[tuple[int, object, str]]:
        at = 0
        for line in text.splitlines():
            for style, piece in _pieces(line):
                if piece:  # the class of the token is -Cg-STYLE
                    yield at, Token.Text if style is None else getattr(Token.Cg, style.capitalize()), piece
                at += len(piece)
            yield at, Token.Text, "\n"
            at += 1


def coloured(printed: str) -> str:
    """What a command printed with FORCE_COLOR set, as a console block of a page."""
    body = "\n".join(
        "".join(
            escape(piece) if style is None else f'<span class="cg-t-{style}">{escape(piece)}</span>'
            for style, piece in _pieces(line)
        )
        for line in printed.rstrip().splitlines()
    )
    return f'<div class="highlight-console notranslate cg-terminal"><div class="highlight"><pre>{body}\n</pre></div></div>\n'
