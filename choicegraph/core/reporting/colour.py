"""Colour in an answer that `choicegraph` prints: a piece of text is marked with what it is, and each colour means one thing.

    taken     the option that was chosen              cyan
    other     an option that was not                  yellow
    more      what speaks for it, or more of it       green
    less      what speaks against it, or less of it   red
    chance    the random draw                         magenta
    strong    a result, or what to look at first      bold
    quiet     what can be skipped at first            dim

A mark is a private character before the piece and one after it, so an answer is an ordinary string that joins, wraps into
rows and is compared like any other; `bare` takes the marks out. `show` prints: in colour on a terminal, else bare. The words
and the signs say the same without the colours, for a file, a terminal without them, or a reader who does not see them.
"""

from __future__ import annotations

import os
import re
import sys

STYLES = {
    "taken": "bold cyan",
    "other": "yellow",
    "more": "green",
    "less": "red",
    "chance": "magenta",
    "strong": "bold",
    "quiet": "dim",
}
_OPEN = {style: chr(0xE000 + i) for i, style in enumerate(STYLES)}
_CLOSE = chr(0xE000 + len(STYLES))
_MARKED = re.compile(f"([{''.join(_OPEN.values())}])([^{_CLOSE}]*){_CLOSE}")
_STYLE_OF = {char: style for style, char in _OPEN.items()}


def mark(style: str, text: str) -> str:
    """The text as one of STYLES. A marked piece holds no other."""
    return f"{_OPEN[style]}{text}{_CLOSE}" if text else text


def bare(text: str) -> str:
    return _MARKED.sub(r"\2", text)


def pieces(text: str) -> list[tuple[str | None, str]]:
    """The text in pieces, each with its style or None."""
    out: list[tuple[str | None, str]] = []
    at = 0
    for found in _MARKED.finditer(text):
        out += [(None, text[at : found.start()])] if found.start() > at else []
        out.append((_STYLE_OF[found[1]], found[2]))
        at = found.end()
    return out + ([(None, text[at:])] if at < len(text) else [])


def show(text: str) -> None:
    """Print an answer. NO_COLOR and TERM=dumb turn the colours off, FORCE_COLOR turns them on in a pipe."""
    if not (sys.stdout.isatty() or os.environ.get("FORCE_COLOR")):
        print(bare(text))
        return
    from rich.console import Console  # only for a terminal: it takes a moment to import
    from rich.text import Text

    Console(highlight=False).print(
        Text.assemble(*((piece, STYLES[style]) if style else piece for style, piece in pieces(text))), soft_wrap=True
    )
