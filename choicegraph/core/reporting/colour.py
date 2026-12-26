"""Colour in what `choicegraph` prints: a piece of text is marked with what it is, and each colour means one thing.

    taken     the option that was chosen              cyan
    other     an option that was not                  yellow
    more      what speaks for it, or more of it       green
    less      what speaks against it, or less of it   red
    chance    the random draw                         magenta
    good      it worked: finished, no problems        bold green
    bad       it did not: failed, a problem           bold red
    care      to look at: a note, something stale     bold yellow
    next      what to type or open next               cyan
    strong    a result, or what to look at first      bold
    quiet     what can be skipped at first            dim

A mark is a private character before the piece and one after it, so an answer is an ordinary string that joins, wraps into
rows and is compared like any other; `bare` takes the marks out. `show` prints: in colour on a terminal, else bare, and it is
the one way that a command prints text with marks in it. The words and the signs say the same without the colours, for a
file, a terminal without them, or a reader who does not see them.
"""

from __future__ import annotations

import os
import re
import sys
from typing import TextIO

STYLES = {
    "taken": "bold cyan",
    "other": "yellow",
    "more": "green",
    "less": "red",
    "chance": "magenta",
    "good": "bold green",
    "bad": "bold red",
    "care": "bold yellow",
    "next": "cyan",
    "strong": "bold",
    "quiet": "dim",
}
_OPEN = {style: chr(0xE000 + i) for i, style in enumerate(STYLES)}
_CLOSE = chr(0xE000 + len(STYLES))
_MARKED = re.compile(f"([{''.join(_OPEN.values())}])([^{_CLOSE}]*){_CLOSE}")
_STYLE_OF = {char: style for style, char in _OPEN.items()}
_ESCAPES = re.compile(r"\x1b\[[0-9;:?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")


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


def plain(text: str) -> str:
    """The text as a file keeps it: without the escape codes of a terminal."""
    return _ESCAPES.sub("", text) if "\x1b" in text else text


def wanted(out: TextIO) -> bool:
    """Whether to print there in colour: on a terminal. NO_COLOR and TERM=dumb turn the colours off, FORCE_COLOR turns them
    on in a pipe or a file."""
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    return bool(os.environ.get("FORCE_COLOR")) or out.isatty()


def show(text: str, out: TextIO | None = None) -> None:
    """Print a text with marks, at once: to the standard output unless `out` says where."""
    out = sys.stdout if out is None else out
    if not wanted(out):
        print(bare(text), file=out, flush=True)
        return
    from rich.console import Console  # only for a terminal: it takes a moment to import
    from rich.text import Text

    Console(file=out, highlight=False).print(
        Text.assemble(*((piece, STYLES[style]) if style else piece for style, piece in pieces(text))), soft_wrap=True
    )
