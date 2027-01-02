"""What the choosers of a model could choose, beside what they chose: how many had each option, by group.

                        everyone            no car              one car
                      had it  chose it    had it  chose it    had it  chose it
    drive alone         72%      46%         0%       0%        91%      58%
    walk                38%      11%        41%      32%        37%       7%

A run keeps the option that each chooser took, not those it had. They are worked out again from the run's tables, as `choicegraph
explain` does (core.saved.explain_question): of every household, or of HOMES of them where a run has more, as the tables of a whole
region would not fit in memory. What was worked out of a model (`Sets`) holds for any filter and any group.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ...data import key_text
from ...errors import SpecError
from ...spec import ChoiceModel
from ..choices.available_options import MOST
from ..choices.entity_choice import EntityChoice
from ..packages.declarations import HOUSEHOLDS
from ..saved.explain_question import SAME, Asked, even
from ..steps.call_model import alone
from ..steps.steps import ModelStep, find_kind
from .run_columns import rows_of

if TYPE_CHECKING:
    from ..packages.declarations import Declarations
    from ..project import Project
    from ..steps.call_model import ModelCall
    from .run_columns import Source
    from .tables_shown import Panel

HOMES = 100_000  # households that are read: a model of them takes seconds, and one or two GB for a while
LEASTS = (1, 5, 10, 20)  # percent: the lowest probabilities from which a reader may count an option
GROUPS = 8  # the groups of a table; of a column with more values, the most common are named and the others put together
FEWEST = 0.005  # the share of the choosers that the first and the last band of a number hold more than
BANDS = 5  # the groups of a number that has many values
SHARED = "this is a fractional run, where everybody takes a share of every option they have"
NONE = -1  # the group of a row whose value is empty


@dataclass(frozen=True)
class Sets:
    """What the choosers of one model had to choose from. A line is an option, or the options that a reader takes for one: of a
    schedule, those that start at the same hour."""

    lines: list[object]  # what each line is: the value that the choosers' column holds, or the option's name
    nests: dict[str, list[int]]  # of a nested logit: each nest at the top of its tree -> its lines
    rows: pl.DataFrame  # row (of the choosers' table), available and likely{N} of each N of LEASTS (a bit for each line, then each nest), chosen
    homes: tuple[int, int]  # the households that were read, and those that the run has
    model: str = ""  # its name in the choice log
    options: list[int | None] = field(default_factory=list)  # each line as the log has it (None: it is several options)
    notes: list[str] = field(default_factory=list)  # what is not as the run had it

    def had(self, likely: int = 0, nests: bool = False) -> np.ndarray:
        """(choosers, lines or nests): which were available, or had a chance of at least `likely` percent (one of LEASTS)."""
        places = np.arange(len(self.nests)) + len(self.lines) if nests else np.arange(len(self.lines))
        sets = self.rows[f"likely{likely}" if likely else "available"].to_numpy()
        return (sets[:, None] >> places.astype(np.uint64)) & np.uint64(1) > 0

    def took(self, nests: bool = False) -> np.ndarray:
        """The line that each chooser took, or its nest (NONE: it is in none)."""
        chosen = self.rows["chosen"].to_numpy()
        if not nests:
            return chosen
        at = np.full(len(self.lines), NONE)
        for k, its in enumerate(self.nests.values()):
            at[its] = k
        return at[chosen]


@dataclass(frozen=True)
class Group:
    """The choosers with one value of a column, or with one from `low` up to `high`, which it does not hold (None: no end)."""

    value: object = None
    low: float | None = None
    high: float | None = None
    whole: bool = False  # whether these are whole numbers, so that the last one it holds is high - 1
    others: int = 0  # how many other values are put together here
    empty: bool = False  # the choosers whose value is empty


def why_not(run: Project, panel: Panel, source: Source) -> str:
    """Why this panel has no choice sets to show, as far as it can be said without working them out; "" for one that may have.
    run, source: as `worked_out` has them."""
    if panel.step is None:
        return "it is a summary, and no model"
    if run._mode != "micro":
        return SHARED
    step = step_of(run.declarations, panel)
    spec = step.load()
    kind = find_kind(named) if (named := step.options.get("kind")) is not None else None
    if kind is not None and kind.logged is not None:
        return "it chooses several times for each of its choosers"
    if panel.summary.kind == "bins" or getattr(spec, "sample", None) is not None:
        return "it chooses among the zones, and only models with a list of alternatives are shown here"
    if isinstance(spec, EntityChoice):
        return "it chooses among the rows of a table, and only models with a list of alternatives are shown here"
    if not alone(spec, kind):
        return "what it chose can't be worked out again on its own"
    if (n := _count(run, panel, spec, source)) > MOST:
        return _too_many(n)
    return ""


def _too_many(n: int) -> str:
    return f"it has {n:,} options, and at most {MOST} are shown here"


def _count(run: Project, panel: Panel, spec: object, source: Source) -> int:
    """How many lines the options of a model would be, of all that it has: `worked_out` counts those that its choosers had."""
    table: pl.DataFrame | None = getattr(spec, "alternatives_table", None)
    logged, name = run.log.models.get(getattr(spec, "name", "")), getattr(spec, "alternatives_from", None)
    if table is None and name in run.declarations.entities:
        columns = [source.stored(name, c) for c in (run.declarations.entities[name].key, str(panel.summary.share_of))]
        if columns[0] is not None:
            table = pl.DataFrame([c for c in columns if c is not None])
    if logged is not None and logged.labels is not None:
        return len(_lines(panel, logged.labels, list(range(len(logged.labels))), table))
    if table is not None:
        return len(_lines(panel, None, table[table.columns[0]].to_list(), table))
    return len(getattr(spec, "alternatives", ()))


def step_of(decl: Declarations, panel: Panel) -> ModelStep:
    steps = decl.packages[panel.package].steps
    return next(s for s in steps if isinstance(s, ModelStep) and s.label == panel.step)


def first(decl: Declarations, panels: Sequence[Panel]) -> str | None:
    """The one to look at first of these panels, which all have choice sets."""
    return telling({panel.name: step_of(decl, panel).load() for panel in panels})


def telling(models: Mapping[str, object]) -> str | None:
    """The name of the one to look at first: a model with many rules on who has an option. models: name -> its spec."""

    def rules(spec: object) -> int:  # one that holds for many options counts once
        if not isinstance(spec, ChoiceModel) or spec.kind == "probabilities":
            return 0
        return len({a.available.source for a in spec.alternatives if a.available is not None})

    some = {name: rules(spec) for name, spec in models.items()}
    # the first that has about as many as any: tours come before their trips
    many = 0.75 * max(some.values(), default=0)
    return next((name for name, n in some.items() if n >= many), None)


# --------------------------------------------------------------------------- working it out
def worked_out(run: Project, panel: Panel, source: Source, lend: Callable[[Project], None]) -> Sets:
    """What the choosers of this panel's model had. run: the saved run, loaded without its tables; source: its tables, a column at
    a time; lend: gives a part of the run the skims it read."""
    decl = run.declarations
    if why := why_not(run, panel, source):
        raise SpecError(f"{panel.name}: {why}")
    homes = source.stored(HOUSEHOLDS, decl.entities[HOUSEHOLDS].key)
    assert homes is not None and panel.entity is not None
    read = even(homes.sort().to_frame(), HOMES).to_series()
    part = run._of_household(*read.to_list())
    lend(part)
    call = part.model(f"{panel.package}.{panel.step}")
    name, log = call.spec.name, part.log
    if len(read) < len(homes) and (counted := call.counted_over_all()):
        raise SpecError(
            f"{panel.name}: it reads {', '.join(counted)}, which counts rows of every household, and only {HOMES:,} "
            "households are read here"
        )
    if name not in log.models or not (choices := log.choices(name, run=part.run_id)).height:
        raise SpecError(f"{panel.name}: nobody made this choice in the run")
    choices = choices.unique("key", keep="last", maintain_order=True)  # of a loop, its last iteration's
    asked = Asked(part, name, log._names(name), choices, None)
    lines: dict[object, list[int]] = {}  # what a line is -> its options
    nests: dict[str, list[int]] = {}

    def sets(call: ModelCall, some: pl.DataFrame) -> pl.DataFrame:
        if not lines:
            lines.update(_lines(panel, log.models[name].labels, *call.options(some["key"])))
            nests.update(_nests(list(lines), panel.groups))
            if len(lines) + len(nests) > MOST:
                nests.clear()  # the options come first
            if len(lines) > MOST:
                raise SpecError(f"{panel.name}: {_too_many(len(lines))}")
        each = list(lines.values())
        return call.sets(some, [*each, *([o for k in its for o in each[k]] for its in nests.values())], LEASTS)

    found, _, priced = asked.compute(choices, sets)
    line_of = {option: k for k, options in enumerate(lines.values()) for option in options}
    both = found.join(choices.select("key", "option", "prob"), on="key", how="inner", maintain_order="left")
    ids = source.stored(panel.entity, decl.entities[panel.entity].key)
    assert ids is not None
    chosen = both["option"].replace_strict(line_of, default=None, return_dtype=pl.UInt8)
    rows = both.select(
        pl.Series("row", rows_of(both["key"], ids)),
        "available",
        *(f"likely{n}" for n in LEASTS),
        chosen.alias("chosen"),
    ).filter(pl.col("row") >= 0, pl.col("chosen").is_not_null())
    single = [options[0] if len(options) == 1 else None for options in lines.values()]
    return Sets(list(lines), nests, rows, (len(read), len(homes)), name, single, _notes(both, choices.height, priced))


def _lines(
    panel: Panel, labels: list[str] | None, options: list[int], table: pl.DataFrame | None
) -> dict[object, list[int]]:
    """What each option is to a reader -> the options that are the same to them: its name, or what its row of a file of
    alternatives says in the column that the choosers get from it (`start` of a schedule, which has an option for each start
    and end). Numbers go by size, and names as the model has them."""
    names: list = [labels[o] if labels is not None else o for o in options]
    column = panel.summary.share_of
    if table is not None and column in table.columns[1:]:
        said = {key_text(key): value for key, value in zip(table[table.columns[0]], table[column])}
        names = [said.get(key_text(name), name) for name in names]
    each = list(dict.fromkeys(names))
    each = sorted(each) if all(isinstance(value, int | float) for value in each) else each
    return {value: [o for o, name in zip(options, names) if name == value] for value in each}


def _nests(lines: list[object], of: Mapping[object, str]) -> dict[str, list[int]]:
    """nest -> its lines, where the nests tell the lines apart."""
    out: dict[str, list[int]] = {}
    for k, value in enumerate(lines):
        if value in of:
            out.setdefault(of[value], []).append(k)
    return out if 1 < len(out) < len(lines) else {}


def _notes(both: pl.DataFrame, chosen: int, priced: bool) -> list[str]:
    gone = chosen - int(both["chance"].is_not_null().sum())
    other = int(((both["chance"] - both["prob"]).abs() > SAME).sum())
    if not priced:
        why = "the run keeps only its last shadow prices, so these are the chances without them"
    else:
        why = "steps after this model changed what it reads"
    out = []
    if gone:
        out.append(
            f"{gone:,} of the {chosen:,} options that were chosen are not available when they are worked out again: {why}"
        )
    if other:
        out.append(f"{other:,} of the {chosen:,} chances are not what the run had: {why}")
    return out


# --------------------------------------------------------------------------- the groups
def grouped(values: pl.Series, names: Collection[object] = ()) -> tuple[list[Group], np.ndarray]:
    """The groups that the values of the choosers fall in, and the place of each chooser's (NONE where it has no value). Few values
    are a group each; many numbers fall in bands with about as many choosers each, whose ends are round; of many names the
    most common are a group each. names: the values that the project has a name for, so that numbers can be names too."""
    if values.dtype.is_float():
        values = values.fill_nan(None)
    counts = values.drop_nulls().value_counts(sort=True)
    each, numbers = counts[values.name], values.dtype.is_numeric()
    if len(each) > GROUPS and numbers and not set(each) <= set(names):
        groups, ends = _bands(each.cast(pl.Float64), values.cast(pl.Float64).drop_nulls().to_numpy())
        at = np.searchsorted(ends, values.cast(pl.Float64).fill_null(0.0).to_numpy(), side="right")
    else:
        named = each if len(each) <= GROUPS else each[: GROUPS - 1]
        named = named.sort() if numbers or values.dtype == pl.Boolean else named
        groups = [Group(value) for value in named.to_list()]
        if len(each) > len(named):
            groups.append(Group(others=len(each) - len(named)))
        found = values.to_frame("v").join(
            named.to_frame("v").with_row_index("at"), on="v", how="left", maintain_order="left"
        )
        at = found["at"].cast(pl.Int64).fill_null(len(named)).to_numpy()
    if values.null_count():
        at = np.where(values.is_null().to_numpy(), len(groups), at)
        groups.append(Group(empty=True))
    return groups, at


def _bands(each: pl.Series, values: np.ndarray) -> tuple[list[Group], list[float]]:
    """The groups of a number, and where one ends and the next starts. each: its values, the most common first. Where nearly all
    have the same, as 0 miles by car, that is a group between those with less and those with more."""
    whole = bool((each % 1 == 0).all())
    if ends := _ends(values[np.isfinite(values)]):
        least = float(each.min())  # type: ignore[arg-type]
        alone = whole and least == ends[0] - 1  # the first group has one number: 0, and not "under 1"
        lows, highs = [least if alone else None, *ends], [*ends, None]
        return [Group(low=low, high=high, whole=whole) for low, high in zip(lows, highs)], ends
    most, less, more = each[0], each.filter(each < each[0]), each.filter(each > each[0])
    groups, starts = [Group(int(most) if whole else most)], []
    if len(less):
        groups, starts = [Group(high=most, whole=whole), *groups], [most]
    if len(more):
        least = float(more.min())  # type: ignore[arg-type]
        groups, starts = [*groups, Group(low=least, whole=whole)], [*starts, least]
    return groups, starts


def _ends(values: np.ndarray) -> list[float]:
    """The round ends of bands with about as many of these values each; none where nearly all are the same."""
    if not len(values):
        return []
    ends = np.quantile(values, np.arange(1, BANDS) / BANDS)
    if not (wide := (ends[-1] - ends[0]) / 10):
        return []
    ten = 10.0 ** math.floor(math.log10(wide))
    step = next(k * ten for k in (1, 2, 5, 10) if k * ten >= wide)
    if np.array_equal(values, np.round(values)):
        step = max(step, 1.0)
    round_ = sorted({float(round(round(end / step) * step, 9)) for end in ends})
    least = FEWEST * len(values)  # one household below 0 is no group of its own
    return [end for end in round_ if min((values < end).sum(), (values >= end).sum()) > least]


# --------------------------------------------------------------------------- counting
@dataclass(frozen=True)
class Counted:
    """What was counted of one group: `available`, `chosen` and `both` (chosen by those who had it) have a place for each line."""

    rows: int
    weight: float
    available: np.ndarray
    chosen: np.ndarray
    both: np.ndarray


def counted(
    had: np.ndarray,
    took: np.ndarray,
    groups: np.ndarray,
    n: int,
    keep: np.ndarray | None = None,
    weight: np.ndarray | None = None,
) -> list[Counted]:
    """Of the choosers that `keep` says (None: all): everyone, then each of the n groups. had, took: what `Sets` has of each
    chooser. weight: of each (None: 1)."""
    size, w = had.shape[1], np.ones(len(took)) if weight is None else weight
    here = np.ones(len(took), bool) if keep is None else keep
    out = []
    for k in range(-1, n):
        mine = here if k < 0 else here & (groups == k)
        its, there = w[mine], mine & (took != NONE)
        whose, theirs = took[there], w[there]
        out.append(
            Counted(
                int(np.count_nonzero(mine)),
                float(its.sum()),
                its @ had[mine],
                np.bincount(whose, theirs, size),
                np.bincount(whose, theirs * had[there, whose], size),
            )
        )
    return out


def apart(had: np.ndarray, groups: np.ndarray, n: int) -> float:
    """How far apart the groups are in what they had: the variance between them of the share that had each line, added up. Of two
    ways to group the choosers, the one with more of it says more."""
    size, everyone, out = np.bincount(groups, minlength=n), had.mean(axis=0), 0.0
    for k in np.flatnonzero(size):
        out += float(size[k] / len(groups) * ((had[groups == k].mean(axis=0) - everyone) ** 2).sum())
    return out
