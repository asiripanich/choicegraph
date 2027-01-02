"""The numbers that a group of people reads in place of everybody's: what `groups:` of a scenario does to an expression.

    groups: {over_65: {skims: {times: {"*_FAR": 0}}, constants: {costPerMile: 9}}}

    p.b_cost * od.WLK_LOC_WLK_FAR        ->   p.b_cost * (od.WLK_LOC_WLK_FAR * chooser.own_FAR)
    p.b_cost * c.costPerMile * od.DIST   ->   p.b_cost * chooser.own_costPerMile * od.DIST

Each person has a column with the number that is theirs (core.settings.groups declares it, and hands it on to tours and
trips), and a spec or a formula over such rows reads that column. The number is data of the chooser: with another number, or
another group, the compiled kernels stay the same.

A spec is changed as it is parsed (`spec_expressions.parse_expr`), and so are the specs that it names, whoever loads them: the step
says what to read (`reading`) around the load, and each spec keeps it for those that it names later.
"""

from __future__ import annotations

import ast
import contextlib
import functools
import re
from collections.abc import Collection, Iterable, Iterator
from contextvars import ContextVar
from dataclasses import dataclass

CHOOSER = "chooser"
Key = tuple[str, ...]  # the pattern that gives a skim its number, "" for none: one for each group, and everybody's last


@functools.cache
def pattern(text: str) -> re.Pattern[str]:
    """A pattern of skim names: * is any text, a|b either."""
    return re.compile("|".join(".*".join(map(re.escape, part.split("*"))) for part in text.split("|")))


@dataclass(frozen=True)
class OwnColumn:
    """A column with a number of each row's own."""

    name: str
    tables: frozenset[str]  # those whose rows have a number of their own in it; in another table it is everybody's


@dataclass(frozen=True)
class OwnNumbers:
    """What the groups of a scenario change, as specs and formulas read it. Two that are equal change a spec alike."""

    constants: tuple[tuple[str, OwnColumn], ...] = ()
    skims: tuple[tuple[Key, OwnColumn], ...] = ()
    patterns: tuple[tuple[str, ...], ...] = ()  # of each group, the nearest file's first, and everybody's last
    rows: frozenset[str] = frozenset()  # names of related rows (members) whose table has the columns

    def key(self, skim: str) -> Key:
        """The patterns that give a skim its numbers."""
        return tuple(next((p for p in each if pattern(p).fullmatch(skim)), "") for each in self.patterns)

    def constants_in(self, names: Collection[str]) -> set[str]:
        """The constants that some of these names, of columns, stand for."""
        return {constant for constant, column in self.constants if column.name in names}

    def of(self, table: str) -> Reader | None:
        """What a formula over the rows of a table reads; None where none of its reads change."""
        mine = Reader(self, table)
        return mine if any(table in column.tables for _, column in (*self.constants, *self.skims)) else None


@dataclass(frozen=True)
class Reader:
    """`OwnNumbers` as the rows of one table read them."""

    own: OwnNumbers
    table: str

    def constant(self, name: str) -> str | None:
        """The column that c.name is read from, None where it is everybody's."""
        return self._column(dict(self.own.constants).get(name))

    def skim(self, name: str) -> str | None:
        """The column with the number that a skim is read times, None where it is everybody's."""
        key = self.own.key(name)
        return self._column(dict(self.own.skims).get(key)) if any(key[:-1]) else None

    def _column(self, column: OwnColumn | None) -> str | None:
        return None if column is None or self.table not in column.tables else column.name

    def formula(self, text: str) -> str:
        """A formula over the table (`derived:`, `prepare:`, a filter) that reads each row's own numbers."""
        from .core.tables.table_formulas import (  # here to avoid an import cycle
            AGGREGATES,
            constants_read,
            parse,
            skims_used,
        )

        tree = parse(text)
        if not any(map(self.constant, constants_read(tree))) and not any(self.skim(s) for s, _ in skims_used(tree)):
            return text
        change = _InFormula(self, AGGREGATES)
        return ast.unparse(change.visit(ast.parse(ast.unparse(tree), mode="eval").body))  # a tree of its own


class _InFormula(ast.NodeTransformer):
    def __init__(self, reader: Reader, aggregates: Iterable[str]):
        self.reader, self.aggregates = reader, aggregates

    def visit_Attribute(self, node: ast.Attribute) -> ast.AST:
        constant = isinstance(node.value, ast.Name) and node.value.id == "c"
        column = self.reader.constant(node.attr) if constant else None
        return node if column is None else ast.Name(column, ast.Load())

    def visit_Subscript(self, node: ast.Subscript) -> ast.AST:
        return node  # a table of constants, which is everybody's

    def visit_Call(self, node: ast.Call) -> ast.AST:
        assert isinstance(node.func, ast.Name)
        if node.func.id in self.aggregates:
            rows = node.args[0]
            if isinstance(rows, ast.Name) and rows.id in self.reader.own.rows:  # they have the columns too
                node.args[1:] = [self.visit(a) for a in node.args[1:]]
            return node
        node.args = [self.visit(a) for a in node.args]
        column = None
        if node.func.id == "skim" and isinstance(node.args[0], ast.Constant):
            column = self.reader.skim(str(node.args[0].value))
        return node if column is None else ast.BinOp(node, ast.Mult(), ast.Name(column, ast.Load()))


# --------------------------------------------------------------------------- what the specs that are loaded now read
_now: ContextVar[OwnNumbers | None] = ContextVar("own_numbers", default=None)


@contextlib.contextmanager
def reading(own: OwnNumbers | None) -> Iterator[None]:
    """The specs loaded inside read these numbers."""
    token = _now.set(own)
    try:
        yield
    finally:
        _now.reset(token)


def now() -> OwnNumbers | None:
    return _now.get()
