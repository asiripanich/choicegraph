"""An estimation bundle: what one model computes its utilities from on a survey, beside what the survey's people chose.

    runs/<estimation>/estimation/<model>/
        bundle.json          the model (its nests, its coefficients as the spec writes them), what was observed, and counts
        choosers.parquet     a row per chooser: its key, `observed` (the alternative it chose), `weight`, `household` and
                             the columns the model reads
        utilities/*.parquet  a row per chooser and alternative it can choose: `chosen`, `fixed` (the utility that no
                             coefficient multiplies) and a column per coefficient, what it multiplies
        alternatives.parquet a row per alternative of a model with size terms (below): what each weight multiplies
        parameters.parquet   a row per chooser: which row of coefficients.csv gives it each value
        coefficients.csv     every value the model has, its rows numbered (`row`)
        left_out.parquet     the choosers that are not in the bundle, and why
        spec.yaml            the model's spec, as it was

A coefficient here is what multiplies a term: `p.b_cost`, `p.asc[income_group, 'bus']`, or an expression of several
values, `p.b_cost * p.wtp_wait`. The utilities are linear in them, so

    utility = fixed + the sum over the coefficients of column x coefficient

is what the engine computed, to rounding, and any other values can be tried without the model or the skims
(`Bundle.utilities`). The size of a zone,

    [a coefficient *] log(base + the sum over the weights of weight x what the zone has)

(or log1p of the same, with 1 more in the base) is in neither `fixed` nor a column: `sizes` in bundle.json says of what it is made, and it is added to the utility
(`size_terms`, for a model whose alternatives are the rows of a table, when all the term reads is theirs). Any other
value inside a term (a Box-Cox lambda) and the coefficients of a model whose logsum this one reads are held at what they
were: `held` and `logsums_of` in bundle.json name them.

A destination model can be written with a sample of zones for each chooser, for a table of too many zones to have a row
for each (`sample` in bundle.json). `sample_correction` is then a column too: log(times the zone is in the sample /
its probability in the sample model), which `fixed` includes. With it a plain logit fitted to the samples finds the
coefficients of the choice among all the zones (McFadden 1978). The chosen zone is in the sample once more than it was
drawn (`destination_sampling._with_observed`).

An alternative the chooser cannot take has no row. Nor has one whose utility is 900 or more below the chooser's best:
that is how a term of -999 switches an alternative off, and its probability is 0 in any case.
"""

from __future__ import annotations

import ast
import copy
import json
import shutil
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from ...engine import BoundModel, CompiledModel
from ...expression_values import Evaluator
from ...expressions import apply_numpy
from ...spec import ChoiceModel
from ...spec_expressions import (
    ParamRead,
    _coef_key,
    _linearise,
    _refs,
    is_constant_name,
    is_param_leaf,
    of_alternative,
    param_read,
    param_reads_in,
)
from ..choices.joint_choosers import NOT_OBSERVED
from ..reporting.colour import mark
from ..steps.call_model import CHOICE
from ..world.links import households_of

if TYPE_CHECKING:
    from ..steps.call_model import ModelCall

FILE = "bundle.json"
OFF = 900.0  # an alternative this far below the chooser's best is switched off (a -999 term)
# why a chooser is left out, in the order they are looked for
NO_WEIGHT = "no weight, or one that is not above 0"
NOT_AN_ALTERNATIVE = "the observed choice is not an alternative of the model"
BLANK = "a utility is blank: a value the model reads is missing"
NONE_AVAILABLE = "no alternative is available to them"
NEVER_DRAWN = "the sample model gives the observed alternative no chance"
NOT_AVAILABLE = "the observed alternative is not available to them"
SWITCHED_OFF = (
    "the observed alternative is switched off (its utility is -infinity, or 900 below their best, at the project's "
    "present coefficients: one in the wrong unit does this too)"
)
REASONS = (
    NOT_OBSERVED, NO_WEIGHT, NOT_AN_ALTERNATIVE, BLANK, NONE_AVAILABLE, NEVER_DRAWN, NOT_AVAILABLE, SWITCHED_OFF
)  # fmt: skip
CORRECTION = "sample_correction"  # a column of utilities/ of a model written with a sample
BASE = "base"  # and of alternatives.parquet, beside the weights of a size
ROW_COLUMNS = ("alternative", "chosen", "fixed", CORRECTION)  # those of utilities/ beside the key and the coefficients


@dataclass
class Written:
    """What a bundle holds, for the report."""

    model: str
    rows: int  # of the chooser table
    choosers: int  # that the model chooses for: after its filter
    written: int
    left_out: dict[str, int] = field(default_factory=dict)  # reason -> choosers
    examples: dict[str, str] = field(default_factory=dict)  # reason -> what they chose, most first
    never: list[str] = field(default_factory=list)  # alternatives nobody in the bundle chose
    blank: list[str] = field(default_factory=list)  # what is missing where a utility is blank
    sample: tuple[int, float] | None = None  # the draws a chooser made, and how many alternatives they have in the mean

    def lines(self) -> list[str]:
        out = [f"{mark('strong', self.model)}: {self.written:,} of {self.choosers:,} choosers written"]
        if self.sample is not None:
            draws, have = self.sample
            out.append(
                f"  a sample of {draws:,} draws each: {have:,.0f} different zones on average, with the chosen one"
            )
        for reason, n in self.left_out.items():
            what = f": {self.examples[reason]}" if self.examples.get(reason) else ""
            out.append(f"  {mark('care', f'left out {n:,}:')} {reason}{what}")
            if reason == BLANK:
                out += [f"    {what}" for what in self.blank]
        if self.never:
            out.append(f"  chosen by nobody in the bundle: {', '.join(self.never)}")
        if self.rows > self.choosers:
            out.append(
                f"  {self.rows - self.choosers:,} more rows of the table are not choosers of the model (filter:)"
            )
        return out


@dataclass(frozen=True)
class Size:
    """A size term of a spec: [coefficient *] log(base + the sum of weight x data), or log1p(...), whose base has 1 more."""

    source: str  # as the spec writes it
    coefficient: str | None  # what multiplies the log
    base: tuple[ast.AST, ...]  # what no weight multiplies, to add up
    weights: dict[str, ParamRead]  # the weight, by the name the spec has for a coefficient
    data: dict[str, ast.AST]  # and what it multiplies

    def of_alternatives(self, bound: Evaluator) -> dict[str, np.ndarray]:
        """`base` and what each weight multiplies, for every alternative of the table."""
        if bound.drawn is not None:  # it holds each chooser's sample alone
            bound = Evaluator(bound.compiled, bound.ctx, bound.choosers[:1], bound.unit)

        def value(node: ast.AST) -> np.ndarray:
            return np.broadcast_to(np.asarray(bound.eval(node, True), np.float64), (1, bound.J))[0]

        return {BASE: sum(map(value, self.base), np.zeros(bound.J)), **{k: value(n) for k, n in self.data.items()}}


def clashes(spec: ChoiceModel, key: str) -> list[str]:
    """The coefficients that have the name of another column of the bundle, which they would overwrite. key: the
    chooser table's."""
    terms = {t.coef for a in spec.alternatives for t in a.terms if t.coef is not None}
    weights = {name for s in size_terms(spec) for name in s.weights}
    return sorted(terms & {key, *ROW_COLUMNS} | weights & {"alternative", BASE})


def size_terms(spec: ChoiceModel) -> list[Size]:
    """The size terms whose weights can be fitted: those of a model without nests over a table of alternatives, which
    read nothing but that table, and whose weights are used nowhere else."""
    if not spec.alternatives_from or spec.nests:
        return []
    out: list[Size] = []
    for term in (t for a in spec.alternatives for t in a.terms):
        tree = term.expr.tree
        if not (isinstance(tree, ast.Call) and isinstance(tree.func, ast.Name) and tree.func.id in ("log", "log1p")):
            continue
        base: list[ast.AST] = [ast.Constant(1.0)] if tree.func.id == "log1p" else []
        weights: dict[str, ast.AST] = {}
        data: dict[str, Any] = {}
        for weight, what in _linearise(tree.args[0]):
            if weight is None:
                base.append(what)
            else:
                key = _coef_key(weight)
                weights[key] = weight
                data[key] = ast.BinOp(data[key], ast.Add(), what) if key in data else what
        simple = all(map(is_param_leaf, weights.values())) and not any(map(param_reads_in, (*base, *data.values())))
        if weights and simple and all(of_alternative(r, spec.od) for n in (*base, *data.values()) for r in _refs(n)):
            reads = {key: param_read(node) for key, node in weights.items()}
            out.append(Size(term.source, term.coef, tuple(base), reads, data))
    named = [{name for n in s.weights if not is_constant_name(name := n.partition("[")[0])} for s in out]
    others = _names_outside(spec, {s.source for s in out})
    twice = {n for i, a in enumerate(named) for b in named[:i] for n in a & b}
    return [s for s, names in zip(out, named) if not names & (others | twice)]


def _names_outside(spec: ChoiceModel, sizes: set[str]) -> set[str]:
    """The names of the parameters the spec reads outside these terms."""
    trees = [e.tree for e in spec.effective.values()]
    trees += [t.expr.tree for a in spec.alternatives for t in a.terms if t.source not in sizes]
    trees += [a.available.tree for a in spec.alternatives if a.available]
    return {read.name for tree in trees for read in param_reads_in(tree)}


def write(folder: Path, call: ModelCall, observed: pl.DataFrame, flag: str | None, about: dict[str, Any]) -> Written:
    """Write the bundle of one model into `folder`. observed: `key`, `observed` and `weight` of every row of the
    chooser table (of every choice, for a kind that makes several for a row), and `at`, the alternative's place, where
    `observed` does not name it. flag: the alternative that True stands for when what was observed is a yes or no.
    about: what bundle.json also says."""
    (folder / "utilities").mkdir(parents=True)
    spec, compiled, project = call.spec, call.compiled, call.project
    chooser = project.declarations.entities[spec.choosers].key
    key = chooser if call.seen is None else CHOICE  # what tells the choices apart
    names = call.alternatives
    prepared = call.choosers
    seen = prepared.select(pl.col(key).alias("key")).join(observed, on="key", how="left", maintain_order="left")
    at = positions(seen["observed"], names, flag) if "at" not in seen.columns else seen["at"].fill_null(-1).to_numpy()
    why = np.full(seen.height, -1, np.int8)  # the index in REASONS, -1: in the bundle

    def leave_out(reason: str, rows: np.ndarray) -> None:
        why[rows[why[rows] < 0]] = REASONS.index(reason)

    weight = seen["weight"].cast(pl.Float64).fill_null(np.nan).to_numpy()
    leave_out(NOT_OBSERVED, np.flatnonzero(seen["observed"].is_null().to_numpy()))
    leave_out(NO_WEIGHT, np.flatnonzero(~(weight > 0)))
    leave_out(NOT_AN_ALTERNATIVE, np.flatnonzero(at < 0))
    todo = np.flatnonzero(why < 0)
    blank = []
    for column, rows in call.blank_keys(prepared[todo]).items():
        blank.append(f"{column} is empty for {int(rows.sum()):,}")
        leave_out(BLANK, todo[rows])
    todo = np.flatnonzero(why < 0)
    multiply = {t.coef for a in spec.alternatives for t in a.terms}  # a nest's scale multiplies no term
    sizes = size_terms(spec)
    weights = {name: read for s in sizes for name, read in s.weights.items()}
    zones: list[dict[str, np.ndarray]] = []  # of each size term
    values: list[dict[str, np.ndarray]] = []
    offered = np.zeros(len(names), np.int64)  # to how many choosers each alternative is there
    order: list[np.ndarray] = []  # the places of the choosers written, as utilities/ has them
    own: list[pl.DataFrame] = []  # their columns, as the model read them
    keys = prepared[key].to_numpy()
    held_rows, said = 0, False
    for k, (rows, bound) in enumerate(call.design(at, todo) if len(todo) else ()):
        r, c, found = _alternatives(bound, at[rows])
        held_rows += len(r)
        for reason, hit in found.items():
            leave_out(reason, rows[hit])
        if found[BLANK].any() and not said:
            said = True
            blank.append(str(bound.stranded_error).splitlines()[0])
        fixed, X = bound.fixed[r, c], {n: bound.X[r, c, m] for m, n in enumerate(compiled.coef_names) if n in multiply}
        correction = {} if bound.drawn is None else {CORRECTION: bound.sample_correction()[r, c]}
        c = bound._table_rows(r, c)
        at_values = bound.value_rows(weights.values())
        zones = zones or [s.of_alternatives(bound) for s in sizes]
        for s, has in zip(sizes, zones):  # the size is the fit's to work out
            total = has[BASE][c]
            for name, read in s.weights.items():
                total += compiled.values["value"].to_numpy()[at_values[read.text]][r] * has[name][c]
            if s.coefficient is None:
                fixed -= np.log(total)
            else:
                X[s.coefficient] -= np.log(total)
        pl.DataFrame(
            {
                key: keys[rows][r],
                "alternative": pl.Series(names, dtype=_dtype(names)).gather(c),
                "chosen": c == at[rows][r],
                "fixed": fixed,
                **correction,
                **X,
            }
        ).write_parquet(folder / "utilities" / f"{k:05d}.parquet")
        offered += np.bincount(c, minlength=len(names))
        good = why[rows] < 0
        values.append({text: v[good] for text, v in at_values.items()})
        order.append(rows[good])
        own.append(bound.choosers.drop([key, "observed", "weight", "household"], strict=False).filter(pl.Series(good)))
    kept = np.concatenate(order) if order else todo
    whose = prepared[chooser]
    households = households_of(project.world, spec.choosers, whose.unique().to_numpy()) or {}
    prepared[kept].select(
        pl.col(key),
        pl.Series("observed", [names[j] for j in at[kept]], dtype=_dtype(names)),
        pl.Series("weight", weight[kept]),
        pl.Series("household", [households.get(i) for i in whose.gather(kept)], dtype=pl.Int64),
        *(pl.concat(own, how="vertical_relaxed") if own else ()),
    ).write_parquet(folder / "choosers.parquet")
    texts = list(values[0]) if values else []
    pl.DataFrame(
        {
            key: prepared[key].gather(kept),
            **{t: np.concatenate([v[t] for v in values]).astype(np.int32) for t in texts},
        }
    ).write_parquet(folder / "parameters.parquet")
    write_values(folder, compiled)
    if zones:
        pl.DataFrame(
            {"alternative": pl.Series(names, dtype=_dtype(names))}
            | {_column(i, name): v for i, has in enumerate(zones) for name, v in has.items()}
        ).write_parquet(folder / "alternatives.parquet")
    out = np.flatnonzero(why >= 0)
    left = pl.DataFrame(
        {
            key: prepared[key].gather(out),
            chooser: whose.gather(out),
            "reason": pl.Series([REASONS[i] for i in why[out]], dtype=pl.String),
            "observed": seen["observed"].gather(out).cast(pl.String),
        }
    )
    left.write_parquet(folder / "left_out.parquet")
    shutil.copyfile(call.step.target, folder / "spec.yaml")

    chosen = np.bincount(at[kept], minlength=len(names))
    draws = None if spec.sample is None else min(spec.sample.size, len(names))
    listed = not spec.alternatives_from
    result = Written(
        spec.name,
        observed.height,
        seen.height,
        len(kept),
        {r: n for r in REASONS if (n := int((why == REASONS.index(r)).sum()))},
        {r: _most(left.filter(pl.col("reason") == r)["observed"]) for r in REASONS},
        [str(names[j]) for j in np.flatnonzero((chosen == 0) & (offered > 0))] if listed and len(kept) else [],
        blank,
        None if draws is None or not len(kept) else (draws, held_rows / len(kept)),
    )
    held = held_in(spec) - {read.text for read in weights.values()}
    drawn = None if spec.sample is None else {"draws": draws, "model": spec.sample.drawn_by}
    says = {
        **about,
        "model": spec.name,
        "choosers": spec.choosers,
        "key": key,
        "alternatives": list(names) if listed else {"table": spec.alternatives_from, "count": len(names)},
        "chosen": dict(zip(map(str, names), chosen.tolist())) if listed else None,
        "coefficients": {c: ast.unparse(spec.effective[c].tree) for c in compiled.coef_names}
        | {name: read.text for name, read in weights.items()},
        "sizes": [
            {
                "term": s.source,
                "coefficient": s.coefficient,
                "base": _column(i, BASE),  # a column of alternatives.parquet, as those of the weights are
                "weights": {name: _column(i, name) for name in s.weights},
            }
            for i, s in enumerate(sizes if zones else [])
        ],
        "sample": drawn,
        "nests": [{"name": n.name, "scale": n.scale, "members": list(n.members)} for n in spec.nests],
        "held": sorted(held),
        "logsums_of": sorted(compiled.submodels),
        "rows": result.rows,
        "choosers_of_the_model": result.choosers,
        "written": result.written,
        "left_out": result.left_out,
    }
    (folder / FILE).write_text(json.dumps(says, indent=2) + "\n", encoding="utf-8")
    return result


def write_values(folder: Path, compiled: CompiledModel) -> None:
    """coefficients.csv: every value a model has."""
    table = compiled.values
    table.with_columns(
        constant=pl.Series([i >= compiled.coefficients.height for i in range(table.height)], dtype=pl.Boolean)
    ).with_row_index("row").write_csv(folder / "coefficients.csv")


def held_in(spec: ChoiceModel) -> set[str]:
    """The parameters inside a model's terms and availability, which stay as they are."""
    held = {read.text for a in spec.alternatives for t in a.terms for read in t.expr.param_reads}
    return held | {read.text for a in spec.alternatives if a.available for read in a.available.param_reads}


def _alternatives(bound: BoundModel, at: np.ndarray) -> tuple[np.ndarray, np.ndarray, dict[str, np.ndarray]]:
    """(chooser, column of `bound`) of every row of utilities/ for one chunk of choosers, and reason -> which of the
    choosers are left out for it. at: the place in the table of the alternative each chose."""
    never = np.zeros(bound.n, bool)
    if bound.drawn is not None:
        assert bound.picks is not None
        here = (bound.drawn == at[:, None]) & (bound.picks > 0)
        at, never = here.argmax(axis=1), ~here.any(axis=1)
    U = bound.utilities()
    finite = np.isfinite(U)
    best = np.where(finite, U, -np.inf).max(axis=1, initial=-np.inf)
    can = finite & (U > best[:, None] - OFF)
    me = np.arange(bound.n)
    found = {
        BLANK: (np.isnan(U) | (U == np.inf)).any(axis=1) | bound.blank,
        NONE_AVAILABLE: ~finite.any(axis=1),
        NEVER_DRAWN: never,
        NOT_AVAILABLE: ~bound.avail[me, at],
        SWITCHED_OFF: ~can[me, at],
    }
    rows, cols = np.nonzero(can & ~np.any(list(found.values()), axis=0)[:, None])
    return rows, cols, found


def _column(i: int, name: str) -> str:
    """What alternatives.parquet calls a column of the i-th size term."""
    return name if not i else f"{name} ({i + 1})"


def _dtype(names: list) -> Any:
    return pl.String if names and isinstance(names[0], str) else pl.Int64


def positions(observed: pl.Series, names: list, flag: str | None = None) -> np.ndarray:
    """The place in `names` of each observed choice, -1 for one that is none of them. A number is matched as a whole
    number (2.0 is alternative 2). flag: the alternative that True stands for; False is then the other one of two."""
    if observed.dtype == pl.Boolean:
        rest = [str(n) for n in names if str(n) != flag]
        says = {True: flag, False: rest[0] if len(rest) == 1 else None}
        observed = observed.replace_strict(says, return_dtype=pl.String)
    elif observed.dtype.is_float():
        whole = observed == observed.floor()
        observed = pl.select(pl.when(whole).then(observed)).to_series().cast(pl.Int64, strict=False)
    places = {str(name): j for j, name in enumerate(names)}
    return observed.cast(pl.String).replace_strict(places, default=-1, return_dtype=pl.Int64).fill_null(-1).to_numpy()


def _most(observed: pl.Series, show: int = 5) -> str:
    """`WALK 80, BIKE 22, 3 more`."""
    counts = observed.drop_nulls().value_counts(sort=True)
    said = [f"{v} {n:,}" for v, n in counts.head(show).iter_rows()]
    return ", ".join(said + ([f"{counts.height - show} more"] if counts.height > show else []))


# ---------------------------------------------------------------- reading one
class Bundle:
    """A bundle read back. Everything is worked out from its files: neither the project nor the skims are needed."""

    def __init__(self, folder: str | Path):
        self.folder = Path(folder)
        self.about: dict[str, Any] = json.loads((self.folder / FILE).read_text(encoding="utf-8"))
        self.key: str = self.about["key"]
        self.choosers = pl.read_parquet(self.folder / "choosers.parquet")
        self.coefficients = pl.read_csv(
            self.folder / "coefficients.csv", schema_overrides={"index": pl.String, "alt": pl.String}
        )
        self.parameters = pl.read_parquet(self.folder / "parameters.parquet")
        self.sizes: list[dict[str, Any]] = self.about.get("sizes", [])
        self.alternatives = pl.read_parquet(self.folder / "alternatives.parquet") if self.sizes else None
        combined = self.folder / "patterns.parquet"  # members, alternative, and how many of them take each of theirs
        self.patterns = pl.read_parquet(combined) if combined.is_file() else None
        self.members: int | None = None  # the size of its groups, of one that `split` gives

    def files(self) -> list[Path]:
        """The files of utilities/, each a chunk of choosers, in the order of `choosers`."""
        size = "" if self.members is None else f"{self.members:02d}_"
        return sorted((self.folder / "utilities").glob(f"{size}*.parquet"))

    def split(self) -> list[Bundle]:
        """This bundle, or, of a model whose members choose as one, one for the groups of each size, whose alternatives
        are the combinations of that many (core.estimation.joint_choice_data)."""
        if self.patterns is None:
            return [self]
        out = []
        for size in self.choosers["members"].unique().sort().to_list():
            one, here = copy.copy(self), self.choosers["members"] == size
            one.members, one.patterns = size, self.patterns.filter(pl.col("members") == size)
            one.choosers, one.parameters = self.choosers.filter(here), self.parameters.filter(here)
            one.about = {**self.about, "alternatives": one.patterns["alternative"].to_list()}
            out.append(one)
        return out

    def parts(self) -> Iterator[pl.DataFrame]:
        """The rows of utilities/, a file at a time."""
        for file in self.files():
            yield pl.read_parquet(file)

    def effective(self, values: np.ndarray | None = None) -> dict[str, np.ndarray]:
        """Each coefficient per chooser. values: one per row of `coefficients`, in place of those there."""
        value = self.coefficients["value"].to_numpy() if values is None else np.asarray(values, float)
        read = {t: value[self.parameters[t].to_numpy()] for t in self.parameters.columns if t != self.key}

        def work_out(node: ast.AST) -> Any:
            if isinstance(node, ast.Constant):
                return node.value
            text = ast.unparse(node)
            return read[text] if text in read else apply_numpy(node, work_out)

        n = self.choosers.height
        return {
            name: np.broadcast_to(np.asarray(work_out(ast.parse(text, mode="eval").body), float), (n,))
            for name, text in self.about["coefficients"].items()
        }

    def utilities(self, values: np.ndarray | None = None) -> pl.DataFrame:
        """key, alternative, chosen, utility: the utility of every row of utilities/, with these values."""
        effective = self.effective(values)
        place = pl.DataFrame({self.key: self.choosers[self.key], "_at": np.arange(self.choosers.height)})
        out = []
        for part in self.parts():
            at = part.join(place, on=self.key, how="left", maintain_order="left")["_at"].to_numpy()
            total = part["fixed"].to_numpy().copy()
            for name in (c for c in part.columns[4:] if c != CORRECTION):
                total += part[name].to_numpy() * effective[name][at]
            if self.alternatives is not None:
                has = part.select("alternative").join(
                    self.alternatives, on="alternative", how="left", maintain_order="left"
                )
                for s in self.sizes:
                    size = has[s["base"]].to_numpy().copy()
                    for name, column in s["weights"].items():
                        size += has[column].to_numpy() * effective[name][at]
                    times = 1.0 if s["coefficient"] is None else effective[s["coefficient"]][at]
                    total += times * np.log(size)
            out.append(part.select(self.key, "alternative", "chosen").with_columns(utility=pl.Series(total)))
        return pl.concat(out)
