"""The page of `choicegraph tables -o page.html`: every table of the project, with what each column holds. One file that
needs no network, so it can be sent to someone; the app saves the same one (Save as a page)."""

from __future__ import annotations

import html
import re
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from ..tables.table_formulas import one_line
from .draw_graph import GRAPH_PAGE

if TYPE_CHECKING:
    from ..packages.columns import ColumnDecl
    from ..packages.declarations import Declarations, EntityDecl, LinkDecl

PAGE = Path(__file__).parent / "tables_page" / "page.html"
KINDS = {"int": "whole number", "float": "number", "bool": "yes or no", "str": "text"}


def to_html(name: str, decl: Declarations, needs: Iterable = ()) -> str:
    """needs: SystemGraph.needs, the columns and links that the inputs must fill, each with the step that reads it first."""
    first = {(n.entity, n.column): n.first for n in needs}
    links = list(decl.links.values())
    tables = list(decl.entities.values())
    columns = sum(len(e.attrs) + len(e.derived) for e in tables)
    sizes = re.search(r":root \{.*?\n\}", (GRAPH_PAGE / "graph.css").read_text(encoding="utf-8"), re.DOTALL)
    slots = {
        "name": html.escape(name),
        "sizes": sizes[0] if sizes else "",
        "counts": f"{_many(len(tables), 'table')}, {_many(columns, 'column')}.",
        "marked": ' <span class="fill">input</span> marks what the input files must have.' if first else "",
        "list": "".join(
            f'<a href="#{_text(e.name)}">{_text(e.name)} <small>{len(e.attrs) + len(e.derived)}</small></a>'
            for e in tables
        ),
        "tables": "".join(_table(e, links, first) for e in tables),
    }
    return re.sub(r"\{\{(\w+)\}\}", lambda m: slots[m[1]], PAGE.read_text(encoding="utf-8"))


def _many(n: int, what: str) -> str:
    return f"{n:,} {what}{'' if n == 1 else 's'}"


def _text(value: object) -> str:
    return html.escape(str(value))


def _code(value: object) -> str:
    return f"<code>{_text(value)}</code>"


def _to(table: str) -> str:
    return f'<a href="#{_text(table)}">{_text(table)}</a>'


def _filled(first: str | None) -> str:
    return (
        ""
        if first is None
        else f'<span class="fill">input</span> <span class="from">first read by {_text(first)}</span>'
    )


def _rows(title: str, heads: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    """A part of a table's section, unless it has no rows. The cells are HTML."""
    if not rows:
        return ""
    keep = [i for i, _ in enumerate(heads) if any(row[i] for row in rows)]  # a column that says nothing is left out
    top = "".join(f"<th>{heads[i]}</th>" for i in keep)
    body = "".join("<tr>" + "".join(f"<td>{row[i]}</td>" for i in keep) + "</tr>" for row in rows)
    return (
        f'<div class="part"><h3>{title}</h3><div class="wide"><table><thead><tr>{top}</tr></thead>'
        f"<tbody>{body}</tbody></table></div></div>"
    )


def _holds(c: ColumnDecl) -> str:
    """What a column may have in it, in words."""
    if c.codes:
        said = ", ".join(f"{code} {says}".strip() for code, says in c.codes.items())
    else:
        said = ", ".join(filter(None, [KINDS.get(c.type or "", ""), c.range]))
    return ", ".join(filter(None, [_text(said), _text(c.unit), "may be missing" if c.type and c.missing else ""]))


def _table(e: EntityDecl, links: Sequence[LinkDecl], first: dict[tuple[str, str], str]) -> str:
    own = [k for k in links if k.source == e.name]
    here = list(dict.fromkeys(k.source for k in links if k.target == e.name and k.source != e.name))
    of = f" The rows of {', '.join(map(_to, here))} point to them." if here else ""
    parts = [
        _rows(
            "Columns",
            ["Column", "Holds", "Meaning", "Comes from"],
            [[_code(n), _holds(c), _text(c.description), _filled(first.get((e.name, n)))] for n, c in e.attrs.items()],
        ),
        _rows(
            "Worked out by a formula",
            ["Column", "Formula"],
            [[_code(n), _code(one_line(f))] for n, f in e.derived.items()],
        ),
        _rows(
            "Links",
            ["Column", "Points to", "", "Comes from"],
            [
                [
                    _code(k.name),
                    f"{'many rows of ' if k.many else 'a row of '}{_to(k.target)}",
                    "may be empty" if k.missing else "",
                    _filled(first.get((e.name, k.name))),
                ]
                for k in own
            ],
        ),
        _rows(
            "Checks",
            ["Every row", "In words", "When a row does not"],
            [
                [_code(c.that), _text(c.says), "the run stops" if c.level == "error" else "the run says so"]
                for c in e.checks
            ],
        ),
    ]
    return (
        f'<section id="{_text(e.name)}"><h2>{_text(e.name)}</h2><p class="quiet">Each row has its own {_code(e.key)}.{of}</p>'
        f"{''.join(parts)}</section>"
    )
