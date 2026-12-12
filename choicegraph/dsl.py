"""Python front-end for model specifications.

Builds exactly the same ChoiceModel IR as the YAML loader. Expressions are
objects that record a syntax tree; nothing is computed and no data is
touched while a spec is built. The finished tree is handed to the same
parser the YAML path uses, so the grammar, linearity and structure checks
are shared, not duplicated.

    from choicegraph.dsl import alternative, chooser, coef, hh, model, nest, od

    spec = model(
        "tour_mode", choosers="tours",
        od=dict(orig=chooser.home_zone, dest=chooser.dest_zone, period=chooser.period),
        alternatives=dict(
            car=alternative(coef.asc_car + coef.b_ivt * od.car_time,
                            available=hh.cars > 0),
            ...
        ),
    )

Python cannot overload `and`, `or`, `not` or chained comparisons, so
availability conditions use `&`, `|`, `~` with brackets. Using the keywords
raises a TypeError that says so, instead of silently giving a wrong answer.
"""
from __future__ import annotations

import ast
from pathlib import Path

from .spec import NAMESPACES, ChoiceModel, SpecError, parse_spec

__all__ = [
    "E", "coef", "chooser", "person", "hh", "orig", "dest", "od", "do", "logsum",
    "log", "exp", "minimum", "maximum", "where", "clip", "absolute", "sqrt",
    "alternative", "nest", "model", "load_python_spec",
]


# ---------------------------------------------------------------- expressions
def _node(value) -> ast.AST:
    if isinstance(value, E):
        return value.node
    if isinstance(value, (int, float, str, bool)):
        return ast.Constant(value)
    raise TypeError(f"cannot use {type(value).__name__} in a spec expression")


class E:
    """A spec expression. Operators build a syntax tree; nothing is evaluated."""

    __slots__ = ("node",)
    __hash__ = None

    def __init__(self, node: ast.AST):
        self.node = node

    def _bin(self, op, other, reverse=False):
        left, right = (_node(other), self.node) if reverse else (self.node, _node(other))
        return E(ast.BinOp(left, op, right))

    def _cmp(self, op, other):
        if isinstance(self.node, ast.BoolOp) or (isinstance(self.node, ast.UnaryOp)
                                                 and isinstance(self.node.op, ast.Not)):
            # `a & hh.cars > 0` parses as `(a & hh.cars) > 0` because & binds tighter
            raise TypeError(f"comparison applied to the result of & | ~ in {self.source!r}: "
                            f"wrap each comparison in brackets, e.g. a & (hh.cars > 0)")
        return E(ast.Compare(self.node, [op], [_node(other)]))

    def _bool(self, op, other, reverse=False):
        values = [_node(other), self.node] if reverse else [self.node, _node(other)]
        return E(ast.BoolOp(op, values))

    __add__ = lambda s, o: s._bin(ast.Add(), o)
    __radd__ = lambda s, o: s._bin(ast.Add(), o, True)
    __sub__ = lambda s, o: s._bin(ast.Sub(), o)
    __rsub__ = lambda s, o: s._bin(ast.Sub(), o, True)
    __mul__ = lambda s, o: s._bin(ast.Mult(), o)
    __rmul__ = lambda s, o: s._bin(ast.Mult(), o, True)
    __truediv__ = lambda s, o: s._bin(ast.Div(), o)
    __rtruediv__ = lambda s, o: s._bin(ast.Div(), o, True)
    __pow__ = lambda s, o: s._bin(ast.Pow(), o)
    __rpow__ = lambda s, o: s._bin(ast.Pow(), o, True)
    __neg__ = lambda s: E(ast.UnaryOp(ast.USub(), s.node))
    __pos__ = lambda s: s
    __lt__ = lambda s, o: s._cmp(ast.Lt(), o)
    __le__ = lambda s, o: s._cmp(ast.LtE(), o)
    __gt__ = lambda s, o: s._cmp(ast.Gt(), o)
    __ge__ = lambda s, o: s._cmp(ast.GtE(), o)
    __eq__ = lambda s, o: s._cmp(ast.Eq(), o)
    __ne__ = lambda s, o: s._cmp(ast.NotEq(), o)
    __and__ = lambda s, o: s._bool(ast.And(), o)
    __rand__ = lambda s, o: s._bool(ast.And(), o, True)
    __or__ = lambda s, o: s._bool(ast.Or(), o)
    __ror__ = lambda s, o: s._bool(ast.Or(), o, True)
    __invert__ = lambda s: E(ast.UnaryOp(ast.Not(), s.node))

    def __bool__(self):
        raise TypeError(
            "spec expressions have no truth value: use & | ~ instead of and/or/not, "
            "wrap each comparison in brackets, and split chained comparisons "
            "(write (x > 0) & (x < 3), not 0 < x < 3)"
        )

    @property
    def source(self) -> str:
        return ast.unparse(ast.fix_missing_locations(self.node))

    def __repr__(self) -> str:
        return f"E({self.source})"


class _Namespace:
    """Data references: od.car_time or od["car_time"]."""

    def __init__(self, ns: str):
        object.__setattr__(self, "_ns", ns)

    def __getattr__(self, name: str) -> E:
        if name.startswith("_"):
            raise AttributeError(name)
        return E(ast.Attribute(ast.Name(self._ns, ast.Load()), name, ast.Load()))

    __getitem__ = __getattr__

    def __setattr__(self, *_):
        raise AttributeError("spec namespaces are read-only")


class _Coefficients:
    """Coefficient references: coef.b_ivt or coef["asc_" + mode]."""

    def __getattr__(self, name: str) -> E:
        if name.startswith("_"):
            raise AttributeError(name)
        if not name.isidentifier() or name in NAMESPACES:
            raise SpecError(f"{name!r} is not a valid coefficient name")
        return E(ast.Name(name, ast.Load()))

    __getitem__ = __getattr__


coef = _Coefficients()
chooser, person, hh, orig, dest, od, do, logsum = (
    _Namespace(n) for n in ("chooser", "person", "hh", "orig", "dest", "od", "do", "logsum")
)


def _func(name: str):
    def call(*args) -> E:
        return E(ast.Call(ast.Name(name, ast.Load()), [_node(a) for a in args], []))
    call.__name__ = name
    return call


# numpy-style names so the builtins min, max and abs are not shadowed
log, exp, sqrt, where, clip = (_func(n) for n in ("log", "exp", "sqrt", "where", "clip"))
minimum, maximum, absolute = _func("min"), _func("max"), _func("abs")


# ---------------------------------------------------------------- model builders
def alternative(utility: E | float, available: E | None = None) -> dict:
    body = {"utility": E(_node(utility)).source}
    if available is not None:
        body["available"] = E(_node(available)).source
    return body


def nest(scale: E, members: list[str]) -> dict:
    if not (isinstance(scale, E) and isinstance(scale.node, ast.Name)):
        raise SpecError("a nest scale must be a single coefficient, e.g. coef.mu_car")
    return {"scale": scale.node.id, "members": list(members)}


def model(name: str, *, choosers: str, alternatives: dict[str, dict], nests: dict | None = None,
          od: dict | None = None, segment_by: E | None = None, filter: E | None = None,
          alternatives_from: str | None = None, coefficients: str | None = None,
          shadow_price: dict | None = None) -> ChoiceModel:
    """Assemble a ChoiceModel through the same parser the YAML loader uses."""
    raw = {
        "model": name,
        "choosers": choosers,
        "alternatives": alternatives,
        "nests": nests,
        "od": {k: (v.source if isinstance(v, E) else v) for k, v in (od or {}).items()},
        "segment_by": segment_by.source if isinstance(segment_by, E) else segment_by,
        "filter": filter.source if isinstance(filter, E) else filter,
        "alternatives_from": alternatives_from,
        "coefficients": coefficients,
        "shadow_price": None if shadow_price is None else
        {k: (v.source if isinstance(v, E) else v) for k, v in shadow_price.items()},
    }
    return parse_spec(raw)


# ---------------------------------------------------------------- loading
_ALLOWED_IMPORTS = {"choicegraph.dsl", "__future__"}
_BANNED_NAMES = {"open", "exec", "eval", "compile", "__import__", "getattr", "setattr",
                 "globals", "locals", "vars", "input", "breakpoint"}


def lint_python_spec(source: str, filename: str = "<spec>") -> list[str]:
    """Static checks that keep a spec module declarative. A lint, not a sandbox."""
    problems = []
    tree = ast.parse(source, filename)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                problems.append(f"{filename}:{node.lineno}: 'import {alias.name}' is not allowed; "
                                f"spec modules may only import from choicegraph.dsl")
        elif isinstance(node, ast.ImportFrom) and node.module not in _ALLOWED_IMPORTS:
            problems.append(f"{filename}:{node.lineno}: 'from {node.module} import ...' is not allowed; "
                            f"spec modules may only import from choicegraph.dsl")
        elif isinstance(node, ast.Name) and node.id in _BANNED_NAMES:
            problems.append(f"{filename}:{node.lineno}: {node.id!r} is not allowed in a spec module")
        elif isinstance(node, (ast.ClassDef, ast.AsyncFunctionDef, ast.While, ast.Try, ast.With,
                               ast.Global, ast.Nonlocal, ast.Lambda)):
            problems.append(f"{filename}:{node.lineno}: {type(node).__name__} is not allowed in a spec module")
    return problems


def load_python_spec(path: str | Path, name: str = "spec") -> ChoiceModel:
    """Lint, run and return the ChoiceModel bound to `name` in a spec module."""
    path = Path(path)
    source = path.read_text()
    problems = lint_python_spec(source, str(path))
    if problems:
        raise SpecError("spec module failed lint:\n  " + "\n  ".join(problems))
    namespace: dict = {"__name__": f"choicegraph_spec_{path.stem}"}
    exec(compile(source, str(path), "exec"), namespace)
    model_ = namespace.get(name)
    if not isinstance(model_, ChoiceModel):
        raise SpecError(f"{path}: expected a ChoiceModel named {name!r}")
    if model_.coefficients:
        object.__setattr__(model_, "coefficients", str((path.parent / model_.coefficients).resolve()))
    return model_
