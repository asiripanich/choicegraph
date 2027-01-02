"""What a dollar and a minute are worth in a model: the `benefits:` block of a spec, and the check that it is right.

    benefits:
      money: -p.coef_ivt[purpose] * 60 / chooser.value_of_time   # how much utility one dollar is
      minutes: -p.coef_ivt[purpose]                              # and one minute
      check:                                                     # skims that show it
        money: {SOV_BTOLL: 0.01}                                 # one of it is a cent
        minutes: {SOV_TIME: 1}

A logsum is in utility, which has no unit. Divided by `money` it is dollars, and by `minutes` minutes: that is how
core.compare_results.benefits says who gains from a scenario, and by how much. Both are of each chooser, as people differ in what a
dollar is worth to them.

Nobody sees a wrong number there: the benefits are only too large or too small. So `problems` checks it, with values that are
made up: a skim of `check` is raised a little, and the utility of the options that read it has to fall by as much as `money`, or
`minutes`, says. It has to do so whatever the skim is, for a cost of which each next dollar hurts less is not one number for a
chooser.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from .errors import SpecError
from .expressions import apply_numpy
from .spec_expressions import (
    SKIM_NS,
    Expr,
    Key,
    Names,
    Ref,
    attribute_key,
    is_list_read,
    is_param_leaf,
    listed_name,
    param_read,
    parse_expr,
)

if TYPE_CHECKING:
    from .engine import CompiledModel

UNITS = ("money", "minutes")
KEYS = (*UNITS, "check", "value_of_time", "source", "income", "currency", "prices")
CURRENCY = "$"
CLOSE = 0.01  # how far a skim's worth may be from what the block says, as a share of it
ROWS = 400  # made-up choosers
STEP = 1e-3  # how much a skim is raised, as a share of it


@dataclass(frozen=True)
class Benefits:
    """The `benefits:` block of a spec."""

    minutes: Expr | None = None
    money: Expr | None = None
    check: dict[str, dict[str, float]] = field(
        default_factory=dict
    )  # of money and minutes: {skim: how much one of it is}
    value_of_time: float | None = None  # money an hour, the same for everybody, where the model has no money
    source: str = ""  # where that is published
    income: str = ""  # table.column: a household's income in a year
    currency: str = CURRENCY
    prices: str = ""  # of when the money is: year-2000 dollars

    @property
    def exprs(self) -> list[Expr]:
        return [e for e in (self.money, self.minutes) if e is not None]

    @property
    def in_money(self) -> bool:
        return self.money is not None or self.value_of_time is not None


def parse_benefits(raw: Any, where: str, names: Names, keys: dict[str, Key]) -> Benefits | None:
    if raw is None:
        return None
    where = f"{where}.benefits"
    if not isinstance(raw, dict) or set(raw) - set(KEYS) or not set(raw) & set(UNITS):
        raise SpecError(
            f"{where}: give money: or minutes:, how much utility one of it is, and check:; it takes {', '.join(KEYS)}"
        )
    found = {}
    for unit in UNITS:
        if raw.get(unit) is None:
            continue
        found[unit] = Expr.of(parse_expr(raw[unit], f"{where}.{unit}", names, keys=keys))
        if any(r.ns in SKIM_NS or r.ns in ("logsum", "alt") for r in found[unit].refs):
            raise SpecError(f"{where}.{unit}: it is of the chooser, so it reads no skim, no logsum and no alternative")
    check = _parse_check(raw.get("check"), found, f"{where}.check")
    vot = raw.get("value_of_time")
    if vot is not None:
        if isinstance(vot, bool) or not isinstance(vot, int | float) or not vot > 0:
            raise SpecError(f"{where}.value_of_time: a number above 0, what an hour is worth to everybody")
        if "money" in found or "minutes" not in found:
            raise SpecError(
                f"{where}.value_of_time: it turns minutes: into money where the model has none, so it goes with minutes: and "
                "without money:"
            )
        if not raw.get("source"):
            raise SpecError(
                f"{where}.source: say where the value of time is published; whoever reads the result is told"
            )
    elif raw.get("source"):
        raise SpecError(f"{where}.source: it says where value_of_time: is published, and there is none")
    income = str(raw.get("income") or "")
    if income and not all(part.isidentifier() for part in income.split(".")) or income.count(".") > 1:
        raise SpecError(
            f"{where}.income: a column with a household's income in a year, such as households.income, not {income!r}"
        )
    return Benefits(
        money=found.get("money"),
        minutes=found.get("minutes"),
        check=check,
        value_of_time=vot,
        source=str(raw.get("source") or ""),
        income=income,
        currency=str(raw.get("currency") or CURRENCY),
        prices=str(raw.get("prices") or ""),
    )


def _parse_check(raw: Any, units: Iterable[str], where: str) -> dict[str, dict[str, float]]:
    raw = raw or {}
    if not isinstance(raw, dict) or not all(isinstance(v, dict) for v in raw.values()):
        raise SpecError(f"{where}: name a skim for each, such as {{money: {{TOLL: 0.01}}, minutes: {{TIME: 1}}}}")
    for unit in units:
        if not raw.get(unit):
            what = "money that a chooser pays, and how much one of it is: {TOLL: 0.01} for a toll in cents"
            if unit == "minutes":
                what = "minutes on board, and how many one of it is: {TIME: 1}"
            raise SpecError(f"{where}.{unit}: name a skim of {what}. Check sees by it that {unit}: is right")
    if other := sorted(set(raw) - set(units)):
        raise SpecError(f"{where}: {', '.join(other)}: there is nothing of this name in the block to check")
    for unit, skims in raw.items():
        for skim, one in skims.items():
            if isinstance(one, bool) or not isinstance(one, int | float) or not one > 0:
                raise SpecError(f"{where}.{unit}.{skim}: how much one of the skim is, a number above 0, not {one!r}")
    return {unit: {str(k): float(v) for k, v in raw[unit].items()} for unit in units}


# ---------------------------------------------------------------- the check
def problems(compiled: CompiledModel) -> list[str]:
    """What is wrong with the block of a compiled model. Its choosers are made up, so no data is read."""
    spec, about = compiled.spec, compiled.spec.benefits
    if about is None:
        return []
    out = []
    values = _MadeUp(compiled)
    for unit in UNITS:
        worth = getattr(about, unit)
        if worth is None:
            continue
        where = f"{spec.name}.benefits.{unit}"
        one = np.broadcast_to(np.asarray(values.of(worth.tree), float), (ROWS,))
        known = np.isfinite(one)
        if known.any() and not one[known].any():
            continue  # its coefficient is 0 until an estimation finds it
        if not (one[known] > 0).all() or not known.any():
            out.append(
                f"{where}: how much utility one of it is has to be above 0 for everybody; a coefficient of a cost or a time is "
                "below 0, so write a minus before it"
            )
            continue
        for skim, each in about.check[unit].items():
            if said := _of_skim(compiled, values, skim, each * one):
                out.append(f"{where}: {said}")
    return out


def _of_skim(compiled: CompiledModel, values: _MadeUp, skim: str, worth: np.ndarray) -> str:
    """What is wrong when one more of the skim is worth this much utility to each chooser; "" for nothing."""
    legs = sorted((r for r in values.refs if r.ns in SKIM_NS and r.skim == skim), key=str)
    if not legs:
        return f"check: no option reads the skim {skim}"
    seen = False
    for leg in legs:
        for alt in compiled.spec.alternatives:
            terms = [t for t in alt.terms if leg in t.expr.refs]
            if not terms:
                continue
            low, high = (
                sum(values.of_term(t, {leg: values.of_ref(leg) * by}) for t in terms) for by in (1 - STEP, 1 + STEP)
            )
            times = -(np.asarray(high) - np.asarray(low)) / (2 * STEP * values.of_ref(leg)) / worth
            there = times[np.isfinite(times) & (np.abs(times) > 1e-9)]  # an option may read it for some choosers only
            if not len(there):
                continue
            seen = True
            if np.ptp(there) > CLOSE * np.abs(there).max():
                return (
                    f"it is not one number for each chooser: what one more of {skim} takes from {alt.name} is from "
                    f"{there.min():.3g} to {there.max():.3g} times what this says, depending on the skim or on who chooses. Money "
                    "that hurts less the more it is, or that depends on something this formula leaves out, gives no benefit in money"
                )
            if abs(there.mean() - 1) > CLOSE:
                return (
                    f"one more of {skim} takes {there.mean():.4g} times as much utility from {alt.name} as this says. Either the "
                    "formula is not that of the model, or one of the skim is another amount than check: gives"
                )
    return "" if seen else f"check: {skim} changes the utility of no option"


class _MadeUp:
    """Values for all that a model reads, for ROWS choosers. What is compared with text or indexes a coefficient takes the
    values that the spec and its coefficients know, and what is no amount of money or time is 0 or 1, as most of it says yes or no."""

    def __init__(self, compiled: CompiledModel) -> None:
        self.compiled, self.rng = compiled, np.random.default_rng(1)
        spec = compiled.spec
        about = spec.benefits
        assert about is not None
        self.refs = spec.requires()
        self._worth = {r for e in about.exprs for r in e.refs}
        trees = [t.expr.tree for a in spec.alternatives for t in a.terms] + [e.tree for e in about.exprs]
        self._named: dict[Ref, set] = {}  # what each reference is compared with, or picks a coefficient by
        self._sizes: dict[Ref, set[float]] = {}  # the numbers that it is compared with
        for node in _nodes(trees):
            if isinstance(node, ast.Compare):
                self._compared(node)
        for read in spec.param_reads:
            for k, ref in enumerate(read.index):
                if isinstance(ref, Ref):
                    self._named.setdefault(ref, set()).update(self._labels(read.name, k, len(read.index), ref))
        self._values: dict[Ref, np.ndarray] = {}

    def _compared(self, node: ast.Compare) -> None:
        refs = [r for s in (node.left, *node.comparators) if (r := _ref(s)) is not None]
        among = all(isinstance(op, ast.Eq | ast.NotEq | ast.In | ast.NotIn) for op in node.ops)
        for side in (node.left, *node.comparators):
            for value in side.elts if isinstance(side, ast.List) else [side]:
                if isinstance(value, ast.Constant) and not isinstance(value.value, bool | None):
                    into: Any = self._named if among or isinstance(value.value, str) else self._sizes
                    for ref in refs:
                        into.setdefault(ref, set()).add(value.value)

    def _labels(self, name: str, k: int, length: int, ref: Ref) -> set[str]:
        """The values of a key that rows of the coefficient name."""
        declared = next((key.values for key in self.compiled.spec.keys.values() if key.ref == ref and key.values), None)
        if declared:
            return set(declared)
        rows = [p for p, _ in self.compiled._patterns.get(name, ()) if len(p) == length]
        return {p[k] for p in rows if p[k] != "*"}

    def of_ref(self, ref: Ref) -> np.ndarray:
        if ref not in self._values:
            self._values[ref] = self._draw(ref)
        return self._values[ref]

    def _draw(self, ref: Ref) -> np.ndarray:
        if names := sorted(self._named.get(ref, ()), key=str):
            if not any(isinstance(n, str) for n in names):
                names.append(max(names) + 1)  # and one that is none of them
            return np.array(names, dtype=object)[self.rng.integers(len(names), size=ROWS)]
        if ref in self._worth or ref.ns in SKIM_NS:
            spread = np.exp(self.rng.uniform(np.log(0.5), np.log(60), ROWS))
            if ends := sorted(self._sizes.get(ref, ())):  # on both sides of each number that it is compared with
                near = np.array(ends)[self.rng.integers(len(ends), size=ROWS)] * self.rng.uniform(0.5, 1.5, ROWS)
                spread = np.where(self.rng.random(ROWS) < 0.5, near, spread)
            return spread
        return self.rng.integers(2, size=ROWS).astype(float)

    def of_term(self, term: Any, given: dict[Ref, np.ndarray]) -> np.ndarray:
        one = 1.0 if term.coef is None else self.of(self.compiled.spec.effective[term.coef].tree, given)
        return np.asarray(one * self.of(term.expr.tree, given), float)

    def of(self, tree: ast.AST, given: dict[Ref, np.ndarray] | None = None) -> Any:
        """The value of an expression; given: of these references, in place of what was drawn."""
        kept: dict[tuple, Any] = {}

        def value(node: ast.AST) -> Any:
            if (key := attribute_key(node)) is None:
                return worked_out(node)
            if key not in kept:
                kept[key] = worked_out(node)
            return kept[key]

        def worked_out(node: ast.AST) -> Any:
            if isinstance(node, ast.Constant):
                return node.value
            if isinstance(node, ast.List):
                return ast.literal_eval(node)
            if is_list_read(node):
                constants = self.compiled.spec.constants
                assert constants is not None
                return constants.values[listed_name(node)]
            if is_param_leaf(node):
                return self._param(node)
            if (ref := _ref(node)) is not None:
                return given[ref] if given and ref in given else self.of_ref(ref)
            return apply_numpy(node, value)

        with np.errstate(all="ignore"):
            return value(tree)

    def _param(self, node: ast.AST) -> Any:
        read = param_read(node)
        keys = [self.of_ref(k) if isinstance(k, Ref) else np.full(ROWS, k, dtype=object) for k in read.index]
        if not keys:
            return self.compiled.parameter(read.name, ())
        found: dict[tuple, float] = {}
        for key in dict.fromkeys(zip(*keys)):
            try:
                found[key] = self.compiled.parameter(read.name, key)
            except SpecError:  # no chooser has this combination of keys
                found[key] = np.nan
        return np.array([found[key] for key in zip(*keys)])


def _ref(node: ast.AST) -> Ref | None:
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and not is_param_leaf(node):
        return Ref(node.value.id, node.attr)
    return None


def _nodes(trees: Iterable[ast.AST]) -> Iterator[ast.AST]:
    """Every node of the trees, each once: attributes are shared by the options that read them."""
    seen, todo = set[int](), list(trees)
    while todo:
        node = todo.pop()
        if id(node) not in seen:
            seen.add(id(node))
            yield node
            todo += ast.iter_child_nodes(node)
