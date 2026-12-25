"""Marks for colour in the answers of choicegraph (core.reporting.colour)."""

import io
import sys

import pytest

from choicegraph.core.reporting.colour import STYLES, bare, mark, pieces, show
from choicegraph.core.reporting.words import rows_of, signed, table


def test_marks_leave_the_words_and_the_columns_as_they_were():
    text = f"took {mark('taken', 'WALK')}, not {mark('other', 'BUS')}"
    assert bare(text) == "took WALK, not BUS"
    assert pieces(text) == [(None, "took "), ("taken", "WALK"), (None, ", not "), ("other", "BUS")]
    assert mark("taken", "") == ""
    plain = [["a", "+1.00", "-20"], ["long", "-", "3"]]
    marked = [["a", signed("+1.00", 1), signed("-20", -20)], [mark("strong", "long"), mark("quiet", "-"), "3"]]
    assert bare(table([["", "x", "y"]], marked, rules=(1,))) == table([["", "x", "y"]], plain, rules=(1,))
    assert bare(rows_of([(mark("more", "For it"), "x"), ("Chance", "y")])) == rows_of(
        [("For it", "x"), ("Chance", "y")]
    )


class _Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.mark.parametrize(
    "out, env, coloured",
    [
        (_Terminal, {}, True),
        (_Terminal, {"NO_COLOR": "1"}, False),
        (io.StringIO, {}, False),
        (io.StringIO, {"FORCE_COLOR": "1"}, True),
    ],
)
def test_colours_are_for_a_terminal(out, env, coloured, monkeypatch):
    for name in ("NO_COLOR", "FORCE_COLOR"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {"TERM": "xterm-256color", **env}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "stdout", out())
    long = " and more" * 40
    show("".join(mark(style, style) for style in STYLES) + long)
    printed = sys.stdout.getvalue()
    assert ("\x1b[1;36mtaken\x1b[0m" in printed) == coloured
    assert bare(printed) == printed and printed.endswith(f"{long}\n")  # on one line, however long
    assert coloured or "takenothermorelesschancestrongquiet" in printed.replace("\x1b[1m", "").replace(
        "\x1b[2m", ""
    ).replace("\x1b[0m", "").replace("\x1b[22m", "")
