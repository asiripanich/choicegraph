"""How the code of these docs is read into parts to colour: a typed command and a CSV here, YAML and Python by Pygments. The
colours are in _static/style.css, so that they are those of the pages and the figures, in light and in dark."""

from __future__ import annotations

import re
from collections.abc import Iterator
from html import unescape
from typing import Any

from _coloured import pieces
from docutils import nodes
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexer import Lexer, RegexLexer, bygroups
from pygments.style import Style
from pygments.token import Comment, Generic, Keyword, Name, Number, String, Text, Token, _TokenType

Part = tuple[int, _TokenType, str]
# a program whose next word says what to do; the one that `uv run` starts is a program of its own
VERBS = {"choicegraph", "pip", "uv", "git", "brew"}
WORD = re.compile(
    r"""(?P<space>\s+)|(?P<note>\#.*)|(?P<next>&&|\|\||[|;(])|(?P<text>"[^"]*"|'[^']*')|(?P<word>[^\s"';|]+)"""
)


class Plain(Style):
    """No colours of Pygments' own: _static/style.css gives them."""


def typed(line: str) -> Iterator[Part]:
    """The parts of a command: the program and its verb, the options, quoted text and a note after a #."""
    want = "program"
    for m in WORD.finditer(line):
        said, kind = m[0], m.lastgroup
        if kind == "note":
            yield m.start(), Comment, said
        elif kind == "next":
            want = "program"
            yield m.start(), Text, said
        elif kind == "text":
            yield m.start(), String, said
        elif kind == "space" or re.match(r"[A-Za-z_]+=", said):  # FOO=1 before a program
            yield m.start(), Text, said
        elif said.startswith("-"):
            yield m.start(), Name.Attribute, said
        elif want == "program" or (want == "verb" and re.fullmatch(r"[a-z]+", said)):
            if want == "verb":
                want = "program" if line[: m.end()].endswith("uv run") else ""
            else:
                want = "verb" if said in VERBS else ""
            yield m.start(), Keyword, said
        else:
            want = ""
            yield m.start(), Number if re.fullmatch(r"[\d.]*\d", said) else Text, said


class Command(Lexer):
    """A terminal: what follows a `$ ` was typed, and its next line too after a backslash. What was printed has the colours that
    choicegraph gave it, from docs/_coloured.py: the class of the word is then -Cg-STYLE."""

    name = "Command"
    aliases = ("console",)

    def get_tokens_unprocessed(self, text: str) -> Iterator[Part]:
        at, more = 0, False
        for line in text.splitlines(keepends=True):
            prompt = re.match(r"\s*\$ ", line)
            if prompt:
                yield at, Generic.Prompt, prompt[0]
            if prompt or more:
                start = prompt.end() if prompt else 0
                for place, token, said in typed(line[start:]):
                    yield at + start + place, token, said
                more = line.rstrip().endswith("\\")
            else:
                place = at
                for style, said in pieces(line.rstrip("\n")):
                    yield place, getattr(Token.Cg, style.capitalize()) if style else Generic.Output, said
                    place += len(said)
                yield place, Text, "\n"
            at += len(line)


class Csv(RegexLexer):
    """A table of a project: the notes above it, its header, and its numbers."""

    name = "CSV"
    aliases = ("csv",)
    tokens = {
        "root": [(r"#.*\n", Comment), (r".+\n?", Name.Tag, "rows"), (r"\n", Text)],
        "rows": [
            (r"#.*\n", Comment),
            (r"(,)(-?[\d.]+)(?=[,\n])", bygroups(Text, Number)),
            (r"[^,\n]+|,|\n", Text),
        ],
    }


def commands(app: Any, doctree: nodes.document, docname: str) -> None:
    """The commands above the coloured output of docs/_coloured.py, in the colours of any other command."""
    look = HtmlFormatter(nowrap=True)
    for raw in doctree.findall(nodes.raw):
        if "cg-t-command" in (html := raw.astext()):
            shown = lambda m: highlight(unescape(m[1]), Command(), look).rstrip("\n")
            raw.children = [nodes.Text(re.sub(r'<span class="cg-t-command">(.*?)</span>', shown, html))]


def setup(app: Any) -> None:
    app.add_lexer("console", Command)
    app.add_lexer("csv", Csv)
    app.connect("doctree-resolved", commands)
