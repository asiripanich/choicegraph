"""Marks for colour in the answers of choicegraph (core.reporting.colour)."""

import io
import sys
import warnings

import pytest

from choicegraph.core.reporting.colour import STYLES, bare, mark, pieces, plain, show
from choicegraph.core.reporting.text_format import note, problem, rows_of, signed, table, warnings_as_notes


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
        (_Terminal, {"NO_COLOR": "1", "FORCE_COLOR": "1"}, False),
        (_Terminal, {"TERM": "dumb"}, False),
        (io.StringIO, {}, False),
        (io.StringIO, {"FORCE_COLOR": "1"}, True),
    ],
)
def test_colours_are_for_a_terminal(out, env, coloured, monkeypatch):
    for name in ("NO_COLOR", "FORCE_COLOR"):
        monkeypatch.delenv(name, raising=False)
    for name, value in {"TERM": "xterm-256color", **env}.items():
        monkeypatch.setenv(name, value)
    to, long = out(), " and more" * 40
    show("".join(mark(style, style) for style in STYLES) + long, to)
    printed = to.getvalue()
    assert ("\x1b[1;36mtaken\x1b[0m" in printed) == ("\x1b" in printed) == coloured
    assert plain(printed) == "".join(STYLES) + long + "\n"  # on one line, however long


def test_a_note_and_a_problem_say_what_to_look_at_and_what_to_type():
    assert pieces(note("run `choicegraph check`")) == [
        ("care", "note:"),
        (None, " run "),
        ("next", "`choicegraph check`"),
    ]
    said = problem("- a/b.yaml:12: no such name: DISTT; did you mean 'DIST'? (3 steps)")
    assert [piece for piece in pieces(said) if piece[0]] == [("strong", "a/b.yaml:12"), ("next", "'DIST'")]


@pytest.mark.parametrize("out", [_Terminal, io.StringIO])
def test_a_warning_is_printed_as_a_note_with_no_line_of_code(out, monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.setattr(sys, "stderr", out())
    before = warnings.formatwarning
    with warnings_as_notes():
        text = warnings.formatwarning(UserWarning("the column is empty"), UserWarning, "steps.py", 876, "call()")
        other = warnings.formatwarning(RuntimeWarning("overflow"), RuntimeWarning, "steps.py", 876, "call()")
    assert plain(text) == "note: the column is empty\n"
    assert ("\x1b[" in text) == (out is _Terminal)
    assert other == "steps.py:876: RuntimeWarning: overflow\n  call()\n"
    assert warnings.formatwarning is before
