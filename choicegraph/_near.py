"""The name a misspelt one was probably meant to be, for error messages."""

from __future__ import annotations

import difflib
from collections.abc import Iterable


def near(name: str, have: Iterable[str], otherwise: str = "") -> str:
    """`; did you mean 'x'?` for the closest of the names there are, or `otherwise` when none is close."""
    close = difflib.get_close_matches(str(name), sorted(map(str, have)), n=1)
    return f"; did you mean {close[0]!r}?" if close else otherwise


def closest(name: str, have: Iterable[str], otherwise: str = "") -> str:
    """`; closest: a, b, c` for the up to three closest of the names there are, or `otherwise` when none is close."""
    close = difflib.get_close_matches(name, list(have), n=3)
    return f"; closest: {', '.join(close)}" if close else otherwise
