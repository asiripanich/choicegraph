"""Numbers, lines and tables as the answers of choicegraph print them."""

from __future__ import annotations

import io
import re
import sys
import warnings
from collections.abc import Iterator
from contextlib import contextmanager

from .colour import bare, mark, show, wanted

_TICKED = re.compile(r"`[^`\n]+`|(?<=did you mean )(?!for )[^?\n]+(?=\?)")
_PLACE = re.compile(r"\S+\.(?:ya?ml|csv|py)(?::\d+)?(?=: )")


def and_(names: list[str]) -> str:
    """a, b and c"""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def few(names: list[str], most: int = 3) -> str:
    """The first few names, and how many more there are."""
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def count(n: float) -> str:
    return f"{n:,.0f}" if abs(n - round(n)) < 1e-6 or n >= 100 else f"{n:,.1f}"


def percent(p: float) -> str:
    """16%, 1.6% below 10, two digits below 1."""
    shown = 100 * p
    if shown >= 99.95:
        return "100%"
    if shown >= 99:
        return f"{shown:.1f}%"
    return (
        f"{shown:.0f}%"
        if shown >= 9.95
        else f"{shown:.1f}%"
        if shown >= 1
        else f"{shown:.2g}%"
        if shown >= 0.001
        else "almost 0%"
    )


def rows_of(pairs: list[tuple[str, str]]) -> str:
    """Lines under each other: a heading, then what it says."""
    wide = max((len(bare(head)) for head, _ in pairs), default=0)
    return "\n".join(f"  {left(head, wide)}   {said}" for head, said in pairs)


def left(cell: str, wide: int) -> str:
    return cell + " " * (wide - len(bare(cell)))


def right(cell: str, wide: int) -> str:
    return " " * (wide - len(bare(cell))) + cell


def ticked(text: str) -> str:
    """A sentence whose `commands`, and the name after `did you mean`, stand out."""
    return _TICKED.sub(lambda found: mark("next", found[0]), text)


def note(text: str, head: str = "note") -> str:
    return f"{mark('care', f'{head}:')} {ticked(text)}"


class _Coloured(io.StringIO):
    """Takes a text as a terminal would, with its colours."""

    def isatty(self) -> bool:
        return True


@contextmanager
def warnings_as_notes() -> Iterator[None]:
    """A warning for the user of a command is printed as its other notes are, without the line of code that gave it. Any
    other kind, such as numpy's RuntimeWarning, still names its line, which is where to look for the cause."""
    before = warnings.formatwarning

    def as_note(message, category, filename, lineno, line=None) -> str:
        if category is not UserWarning:
            return before(message, category, filename, lineno, line)
        out = _Coloured() if wanted(sys.stderr) else io.StringIO()
        show(note(str(message)), out)
        return out.getvalue()

    warnings.formatwarning = as_note
    try:
        yield
    finally:
        warnings.formatwarning = before


def said(line: str) -> str:
    """A line of what a command says before and while it works: a `note:` or `warning:` at its front stands out."""
    head, colon, rest = line.partition(": ")
    if colon and head.strip() in ("note", "warning"):
        return f"{head[: len(head) - len(head.lstrip())]}{note(rest, head.strip())}"
    return ticked(line)


def problem(text: str) -> str:
    """What is wrong in a project's files: the first file and line it names stand out, where editors find them, and the
    `commands` in it."""
    found = _PLACE.search(text)
    if found is None:
        return ticked(text)
    return ticked(text[: found.start()]) + mark("strong", found[0]) + ticked(text[found.end() :])


def signed(shown: str, by: float) -> str:
    """A number as what is more or less than nothing: green above, red below."""
    return mark("more" if by > 0 else "less", shown) if by else mark("quiet", shown)


def table(heads: list[list[str]], rows: list[list[str]], rules: tuple[int, ...] = ()) -> str:
    """Columns under their headings, the first to the left and the others to the right; a blank line before each of
    `rules`."""
    wide = [max(len(bare(row[i])) for row in [*heads, *rows]) for i in range(len(rows[0]))]

    def line(row: list[str]) -> str:
        return "  ".join([left(row[0], wide[0]), *(right(c, w + 1) for c, w in zip(row[1:], wide[1:]))]).rstrip()

    lines = [*map(line, heads), ""]
    for i, row in enumerate(rows):
        lines += ["", line(row)] if i in rules else [line(row)]
    return "\n".join(lines)
