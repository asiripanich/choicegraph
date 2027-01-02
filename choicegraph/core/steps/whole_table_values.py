"""Where a step's Python works out one number from all the rows of a table: a mean, a total, a rank.

A run in blocks gives the step one block's rows, so it would get that block's number and nothing would say so. The code is
read with ast, not run, and only what is sure to be over the rows of a table is found: what it follows are the arguments
that hold a table, step.table(...), the names they are given and the functions of the file they go through.
"""

from __future__ import annotations

import ast
from collections.abc import Collection, Iterator, Mapping
from pathlib import Path

from ..packages.reads_and_writes import LOG
from .step_checks import _PUT_IN, _set, _values, _with_named

_ONE_NUMBER = ("mean", "sum", "median", "quantile", "rank", "std", "var", "max", "min", "n_unique", "qcut", "cum_sum")
_READS = ("table", "view", "raw")  # step.table("persons"), step.world.snapshot().raw("persons")
_FRAME = ("select", "with_columns", "filter", "remove", "sort", "group_by")  # what works an expression out on its rows
_GROUPED = ("group_by", "partition_by", "group_by_dynamic", "rolling")
_APART = ("agg", "over", "eval", "map_groups")  # an expression inside is worked out group by group
# what takes a number for how long or where something is, which is right in a block too: range(x.min(), x.max() + 1)
_SIZES = ("range", "arange", "int_range", "zeros", "ones", "empty", "full", "bincount", "repeat")
_WITHIN = ("list", "arr", "str", "dt", "struct")  # x.list.sum() is of each row
_NOT_ROWS = ("capacity", "alt_ids", "shadow", "labels")  # of a then: hook's result: about the alternatives
_EXPRESSION = "pl"  # among the tables of a value: a Polars expression, whose rows are those of where it is used
_LOOPS = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp, ast.Lambda)


class _Reader:
    """The code of one function and of what it names in its file."""

    def __init__(self, tree: ast.Module, func: ast.FunctionDef, tables: Mapping[str, str]) -> None:
        self.code, self.tables = _with_named(tree, func), tables
        # a loop's name holds one group or one row, not the table
        self.values = _values([n for n in self.code if not isinstance(n, (ast.For, ast.comprehension))], tree)
        self.up = {id(below): n for n in self.code for below in ast.iter_child_nodes(n)}
        returns = [(f.name, n) for f in self.code if isinstance(f, ast.FunctionDef) for n in ast.walk(f)]
        self.returns = [(name, n) for name, n in returns if isinstance(n, ast.Return)]
        self.modules = {a.asname or a.name for n in tree.body if isinstance(n, ast.Import) for a in n.names}

    def rows(self, node: ast.AST | None, seen: set | None = None, grouped: bool = False) -> set[str]:
        """The tables whose rows a value has, none where the code does not say. grouped: take a group_by for its rows."""
        seen = set() if seen is None else seen
        if node is None or (id(node), grouped) in seen or isinstance(node, _LOOPS):
            return set()
        seen.add((id(node), grouped))
        inside: list[ast.AST] = list(ast.iter_child_nodes(node))  # pl.concat([a, b]), np.log(x), a / b
        if isinstance(node, ast.Name):
            inside = self.values.get(node.id, [])
            if node.id in self.tables:
                return {self.tables[node.id]}
        elif isinstance(node, ast.Subscript):
            inside = [node.value]
        elif (
            isinstance(node, ast.Attribute) and node.attr == "log" and getattr(node.value, "id", "") not in self.modules
        ):
            return {LOG}
        elif isinstance(node, ast.Attribute) and node.attr in _NOT_ROWS:
            return set()
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            on, attr = node.func.value, node.func.attr
            if getattr(on, "id", "") == "pl" and attr[0].islower() and attr != "concat":
                return {_EXPRESSION}
            if attr in _READS and node.args and isinstance(node.args[0], ast.Constant):
                return {str(node.args[0].value)}
            if attr in _GROUPED and not grouped:
                return set()
            if getattr(on, "id", "") not in self.modules:
                inside, grouped = [on], attr == "agg"
        elif isinstance(node, ast.Call):  # a function of the file
            inside = [n for name, n in self.returns if name == getattr(node.func, "id", "")]
        return set().union(*(self.rows(n, seen, grouped) for n in inside))

    def places(self, node: ast.AST, seen: set[int]) -> Iterator[ast.AST | None]:
        """Where a value ends up: the table that works it out when it is an expression, else None. Nothing for one that goes
        group by group, that is a size, or that only a test or a message reads."""
        while id(node) in self.up and id(node) not in seen:
            seen.add(id(node))
            below, node = node, self.up[id(node)]
            called = node.func if isinstance(node, ast.Call) and below is not node.func else None
            attr, named = getattr(called, "attr", getattr(called, "id", "")), list[str]()
            apart = attr in (*_APART, *_SIZES) or (isinstance(node, ast.Attribute) and node.attr in _APART)
            if apart or below in (getattr(node, "test", None), getattr(node, "slice", None)):
                return
            if isinstance(node, (ast.JoinedStr, ast.Raise)):
                return
            if isinstance(called, ast.Attribute) and attr in _FRAME:
                yield called.value
                return
            if isinstance(called, ast.Attribute) and attr in _PUT_IN:
                named = _set(called.value)
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
                named = [name for to in getattr(node, "targets", [getattr(node, "target", None)]) for name in _set(to)]
            elif isinstance(node, ast.Return):
                named = [name for name, n in self.returns if n is node]
            uses = [n for n in self.code if isinstance(n, ast.Name) and n.id in named and isinstance(n.ctx, ast.Load)]
            for use in uses:
                yield from self.places(use, seen)
            if uses or (named and not isinstance(node, ast.Return)):
                return
        if id(node) not in self.up:
            yield None


def one_number(path: Path, function: str, divided: Collection[str], second: str = "") -> list[tuple[int, str]]:
    """The lines of a function, and what it works out there from all the rows of a table that blocks divide (`divided`):
    (12, "mean() over households"). An argument with the name of a table holds it; second: the table whose rows the second
    argument holds, as that of a then: hook does."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
    except SyntaxError:  # said where the module is loaded
        return []
    func = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == function), None)
    if func is None:
        return []
    names = [a.arg for a in func.args.args]
    tables = {name: name for name in names if name in divided} | ({names[1]: second} if second and names[1:] else {})
    code, found = _Reader(tree, func, tables), set[tuple[int, str]]()
    for n in code.code:
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)):
            continue
        on, attr = n.func.value, n.func.attr
        name = getattr(on, "id", "")
        if not (attr in _ONE_NUMBER or (name, attr) == ("pl", "len")) or getattr(on, "attr", "") in _WITHIN:
            continue
        axis = [k.value for k in n.keywords if k.arg == "axis"] or n.args[name in code.modules :][:1]
        if (
            attr in ("sum", "mean", "max", "min")
            and name != "pl"
            and axis
            and getattr(axis[0], "value", 1) not in (0, None)
        ):
            continue  # x.sum(axis=1) is of each row
        over, places = code.rows(n if name in code.modules else on), list(code.places(n, set()))
        if _EXPRESSION in over and not over & set(divided):
            over = set().union(*(code.rows(place) for place in places))
        if places:
            said = ("the choice log" if table == LOG else table for table in over & set(divided))
            found |= {(n.lineno, f"{attr}() over {table}") for table in said}
    return sorted(found)
