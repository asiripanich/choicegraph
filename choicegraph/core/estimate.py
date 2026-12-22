"""`choicegraph estimate NAME`: the coefficients that make what a survey's people chose most likely.

Which numbers are fitted is `parameters:` (core.parameters) of the estimation's file, or, for a model that has no entry
there, `<spec>.parameters.yaml` beside its spec, as `choicegraph import activitysim` writes it:

    parameters:
      - rows: {tour_mode_choice: "asc[*/bus]"}    # the cells of the coefficients file that are fitted
        group: index                              # one number for each value of the index
        name: asc_bus
      - rows: {tour_mode_choice: b_cost}
        keep_sign: true
    fixed: {tour_mode_choice: ["asc[*/walk]"]}    # cells that stay as they are, whatever parameters: says

The cells of a group get one value (a tie). A cell belongs to a coefficients file and not to a model, so models that read
one file, or that one entry names together, are fitted together, their likelihoods added up (`Plan.together`).

A number the survey cannot tell is held at its value and the report names it and why (`HELD`). Which are held is settled
once, at the values the fit starts from. The bundles are fitted by core.fit; `run` writes

    runs/<name>/estimation/report.md, estimates.csv, cells.csv, fit.json
    scenarios/<name>_estimated.yaml and a CSV of the changed rows for each model

so the project is run with the new values as any scenario is, and `accept` makes them the project's own `coefficients:`.
"""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl
import yaml

from .._yaml import load_yaml, read_yaml
from ..data import DataError
from ..engine import ALT_COLUMN, CompiledModel
from ..spec import SpecError
from ..yaml_lines import key_lines
from . import coefficient_rows, parameters, scenarios
from .bundle import Bundle
from .choice import EntityChoice
from .fit import Data, Fitted, Support, dependent, evaluate, fit

if TYPE_CHECKING:
    from .decl import PackageDecl
    from .estimation import Listed, Survey
    from .project import Project
    from .project_decl import ProjectDecl
    from .steps import ModelStep

SIDECAR = ".parameters.yaml"  # beside a spec: the parameters: and fixed: of its coefficients file
NO_LIMIT = (-math.inf, math.inf)  # move: of an entry that gives none: a limit nobody wrote stops no estimate
MIN_CHOOSERS = 10
MARK = "# written by choicegraph estimate"  # the first line of a scenario that holds an estimation's result
FIT = "fit.json"
# why a number is held
UNREAD = "no chooser of the survey reads it"
INSIDE = "inside a term, not multiplying one"
SCALE = "a nest's scale: not fitted yet"
NOTHING = "it changes no one's choice"
TOO_FEW = "too few choices tell"
TOGETHER = "only moves together with others"


# ---------------------------------------------------------------- what is fitted
@dataclass
class Plan:
    """The numbers an estimation fits, and in which models."""

    groups: list[parameters.Group]
    home: dict[str, str]  # a listed model -> the first listed one that reads the same coefficients file
    source: dict[str, str]  # the first of a file's models -> the file its parameters come from
    missing: list[str] = field(default_factory=list)  # models with no parameters
    notes: list[str] = field(default_factory=list)

    def together(self) -> list[tuple[list[str], list[parameters.Group]]]:
        """(models, their groups), each lot fitted by itself: models of one file, or that share a group."""
        lot = {h: h for h in dict.fromkeys(self.home.values())}
        for g in self.groups:
            names = [lot[c.model] for c in g.cells]
            for h in lot:
                if lot[h] in names:
                    lot[h] = names[0]
        out = []
        for first in dict.fromkeys(lot.values()):
            groups = [g for g in self.groups if lot[g.cells[0].model] == first]
            if groups:
                out.append(([m for m, h in self.home.items() if lot[h] == first], groups))
        return out


def plan(found: Survey, project: Project) -> Plan:
    """Pick what the estimation fits from the coefficients of its models, without data."""
    est = found.estimation
    homes: dict[Any, str] = {}
    home: dict[str, str] = {}
    tables: dict[str, pl.DataFrame] = {}
    first: dict[str, Listed] = {}
    for one in found.models:
        file = _file_of(project.declarations.packages[one.package], one.step)
        if file is None:
            continue  # the model has no coefficients file
        home[one.model] = homes.setdefault((one.package, file), one.model)
        compiled = project.compiled(one.step)[1]
        assert isinstance(compiled, CompiledModel)  # Project.model called it
        if home[one.model] == one.model:
            tables[one.model], first[one.model] = compiled.coefficients, one
    ours = tuple(_at_home(e, home) for e in est.parameters)
    fixed: dict[str, tuple[parameters.Pattern, ...]] = {m: () for m in tables}
    for m, patterns in est.fixed.items():
        if m in home:
            fixed[home[m]] = (*fixed[home[m]], *patterns)
    named = {m for e in ours for m in e.rows}
    out = Plan([], home, {m: est.label for m in tables if m in named})
    groups, out.notes = parameters.groups(ours, tables)
    for m in tables:
        if m in named:
            continue
        beside = _beside(project, first[m])
        if beside is None:
            out.missing += [k for k, h in home.items() if h == m]
            continue
        path, entries, kept = beside
        out.source[m] = str(path)
        found_there, notes = parameters.groups(tuple(entries), tables)  # by itself: two files may use one name
        groups += found_there
        out.notes += notes
        fixed[m] = (*fixed[m], *kept)
    stay: set[parameters.Cell] = set()
    for m, patterns in fixed.items():
        every = parameters.Cells(m, tables[m]) if patterns else None
        for pattern in patterns:
            assert every is not None
            stay.update(every.pick(pattern, f"{Path(out.source.get(m, est.label)).name}: fixed.{m}"))
    for g in groups:
        cells = tuple(c for c in g.cells if c not in stay)
        if cells:
            out.groups.append(parameters.Group(g.name, g.lo, g.hi, cells, g.entry))
    others = _other_readers(found)
    out.notes += [
        f"{', '.join(others[f])} (not in this estimation) shares the coefficients file of {m}: new values change it too"
        for f, m in homes.items()
        if f in others and m in out.source
    ]
    return out


def _file_of(package: PackageDecl, step: ModelStep) -> Path | None:
    """A step's coefficients file, by its path in the package."""
    model = step.load()
    spec = model.spec if isinstance(model, EntityChoice) else model
    name = getattr(spec, "coefficients", None)
    if not name:
        return None
    return package.relative(step.target).parent / Path(name).name


def _other_readers(found: Survey) -> dict[Any, list[str]]:
    """(package, coefficients file) -> the steps of our project that read it and are not in the estimation."""
    mine = {(m.package, m.model) for m in found.models}
    out: dict[Any, list[str]] = {}
    for name in {m.package for m in found.models}:
        package = found.project.load_package(name)
        for step in package.models:
            if (name, step.label) not in mine and (file := _file_of(package, step)) is not None:
                out.setdefault((name, file), []).append(step.label)
    return out


def _at_home(entry: parameters.Parameter, home: dict[str, str]) -> parameters.Parameter:
    """The entry with its cells under the first listed model of their file."""
    rows: dict[str, tuple[parameters.Pattern, ...]] = {}
    for model, patterns in entry.rows.items():
        if model not in home:
            raise SpecError(f"{entry.where}: rows.{model}: the model has no coefficients file")
        rows[home[model]] = (*rows.get(home[model], ()), *patterns)
    return parameters.Parameter(
        rows, entry.group, entry.lo, entry.hi, entry.bounds, entry.keep_sign, entry.name, entry.where, entry.extra
    )


def _beside(project: Project, m: Listed):
    """(file, entries, fixed patterns) of the parameters file beside a model's spec, None without one."""
    package = project.declarations.packages[m.package]
    spec = package.relative(m.step.target)
    path = package.find(spec.with_name(spec.stem + SIDECAR))
    if path is None:
        return None
    raw = read_yaml(path)
    where = path.name
    if not isinstance(raw, dict) or not set(raw) <= {"parameters", "fixed"}:
        raise SpecError(f"{path}: holds parameters: and fixed:, as an estimation does")
    entries = (
        parameters.parse(raw["parameters"], f"{where}: parameters", move=NO_LIMIT) if raw.get("parameters") else ()
    )
    fixed = fixed_patterns(raw.get("fixed"), where)
    for name in {n for e in entries for n in e.rows} | set(fixed):
        if name not in (spec.stem, m.model):
            raise SpecError(f"{path}: it is {spec.stem}'s, and names {name}; say that in estimation.yaml")
    home = {spec.stem: m.model, m.model: m.model}
    return path, [_at_home(e, home) for e in entries], tuple(p for ps in fixed.values() for p in ps)


def fixed_patterns(raw: Any, where: str) -> dict[str, tuple[parameters.Pattern, ...]]:
    """`fixed:` of a file: a model -> the row patterns of the cells that stay."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SpecError(
            f'{where}: fixed: gives a model its row patterns, such as {{tour_mode_choice: ["asc[*/walk]"]}}'
        )
    return parameters.row_patterns(raw, f"{where}: fixed")


def need_parameters(found: Survey) -> None:
    """Raises when a model of the estimation has nothing to fit."""
    at = found.plan
    if at is None or not (at.missing or not at.groups):
        return
    name = (at.missing or [found.models[0].model])[0]
    raise SpecError(
        f"{found.estimation.label}: nothing says which coefficients of {', '.join(at.missing) or 'its models'} to fit; "
        f"add parameters:, such as - {{rows: {{{name}: b_cost}}}}, or a <spec>{SIDECAR} beside the spec "
        f"(`choicegraph import activitysim` writes one); --bundle-only writes the bundles without it"
    )


# ---------------------------------------------------------------- the fit of models together
@dataclass
class Row:
    """One number, after the fit."""

    group: parameters.Group
    before: float  # the value the fit starts from: the mean of the cells'
    estimate: float | None  # None: held
    se: float | None = None
    support: tuple[int, int] = (0, 0)  # choosers that ask for a higher value, and for a lower one
    why: str | None = None  # why it is held, or what to know of the estimate

    @property
    def name(self) -> str:
        entry = self.group.entry
        if len(self.group.cells) == 1 and (entry is None or entry.name is None or entry.group):
            return self.group.cells[0].written
        return self.group.name

    @property
    def t(self) -> float | None:
        return self.estimate / self.se if self.estimate is not None and self.se else None


@dataclass
class Lot:
    """Models fitted together, and what came of it."""

    models: list[str]
    choosers: int
    rows: list[Row]
    weighted: bool
    equal: float  # the log-likelihood of equal shares
    now: float  # with the project's values
    fitted: Fitted | None
    warnings: list[str]
    seconds: float = 0.0

    @property
    def converged(self) -> bool:
        return self.fitted is None or self.fitted.converged

    @property
    def told(self) -> list[Row]:
        return [r for r in self.rows if r.estimate is not None]

    @property
    def final(self) -> float:
        return self.now if self.fitted is None else self.fitted.value

    def lines(self) -> list[str]:
        """For the console."""
        n = len(self.told)
        out = [
            f"{' and '.join(self.models)}: {n} of {len(self.rows)} coefficient{'s' if len(self.rows) > 1 else ''} fitted to {self.choosers:,} choosers"
            + ("" if self.converged else "; IT DID NOT SETTLE, so nothing is kept")
        ]
        if self.fitted is not None:
            out.append(
                f"  log-likelihood {self.now:,.1f} now, {self.final:,.1f} fitted; {self.fitted.steps} steps, "
                f"{self.seconds:.1f} s"
            )
        why: dict[str, int] = {}
        for r in self.rows:
            if r.estimate is None:
                reason = str(r.why).partition(":")[0]
                why[reason] = why.get(reason, 0) + 1
        out += [f"  held {k}: {reason}" for reason, k in why.items()]
        return out + [f"  note: {w}" for w in self.warnings]


def fit_lot(
    bundles: dict[str, Bundle],
    home: dict[str, str],
    groups: list[parameters.Group],
    least: int,
    say: Callable[[str], None] = lambda text: None,
) -> Lot:
    """Fit the groups to the bundles (by model). least: the choosers a number needs either way."""
    t0 = time.perf_counter()
    models, N = list(bundles), len(groups)
    if empty := [m for m, b in bundles.items() if b.choosers.is_empty()]:
        raise DataError(f"no chooser of {', '.join(empty)} is in its bundle; its left_out.parquet says why")
    of = {(c.model, c.name, c.index, c.alt): g for g, group in enumerate(groups) for c in group.cells}
    takes = {m: _takes(b, home[m], of) for m, b in bundles.items()}
    x, lo, hi = _limits(groups)
    why = _never(bundles, takes, N)
    data = [Data(b, np.full(b.coefficients.height, -1), N) for b in bundles.values()]
    equal = sum(d.equal_shares() for d in data)
    now = evaluate(data, x).value

    def free() -> np.ndarray:
        """Which are fitted; the others are taken out of the data, so that their cells keep their own values."""
        held = np.array([w is not None for w in why], bool)
        for d, t in zip(data, takes.values()):
            d.take(np.where((t >= 0) & ~held[t], t, -1))
        return ~held

    free()
    support = data[0].support(x)
    for d in data[1:]:
        support += d.support(x)
    for g in range(N):
        why[g] = why[g] or _too_few(support, g, least)
    left = free()
    if left.any():
        flat = dependent(evaluate(data, x).information, left)
        for g, those in flat.items():
            why[g] = f"{TOGETHER}: {_names(groups, those)}" if those else f"{NOTHING}, where the fit starts"
        left = free()
    rows = [
        Row(g, float(b), None, None, (int(u), int(d)), w)
        for g, b, u, d, w in zip(groups, x, support.up, support.down, why)
    ]
    weighted = any(b.about["weight"] for b in bundles.values())
    lot = Lot(models, sum(d.n for d in data), rows, weighted, equal, now, None, [])
    if left.any():
        lot.fitted = done = fit(data, x, lo, hi, left, say=say)
        for g in np.flatnonzero(left).tolist():
            rows[g].estimate = float(done.x[g])
            rows[g].se = float(done.se[g]) if np.isfinite(done.se[g]) else None
            if done.at_limit[g]:
                rows[g].why = "at its limit"
        lot.warnings = _warnings(rows, done)
    lot.seconds = time.perf_counter() - t0
    return lot


def _takes(b: Bundle, home: str, of: dict[tuple, int]) -> np.ndarray:
    """The group of each row of a bundle's coefficients.csv, -1 for a row of none."""
    table = b.coefficients
    return np.array(
        [
            -1 if constant else of.get((home, name, index or "", alt or ""), -1)
            for name, index, alt, constant in table.select("name", "index", ALT_COLUMN, "constant").iter_rows()
        ],
        np.int64,
    )


def _limits(groups: list[parameters.Group]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(where each number starts, the lowest and the highest it may be)."""
    x, lo, hi = np.empty(len(groups)), np.empty(len(groups)), np.empty(len(groups))
    for g, group in enumerate(groups):
        values, e = [c.value for c in group.cells], group.entry
        x[g] = values[0] if min(values) == max(values) else float(np.mean(values))
        assert e is not None
        low, high = e.bounds or (None, None)
        lo[g] = max(x[g] + e.lo, -math.inf if low is None else low)
        hi[g] = min(x[g] + e.hi, math.inf if high is None else high)
        if e.keep_sign and x[g] > 0:
            lo[g] = max(lo[g], 0.0)
        if e.keep_sign and x[g] < 0:
            hi[g] = min(hi[g], 0.0)
    return x, lo, hi


def _never(bundles: dict[str, Bundle], takes: dict[str, np.ndarray], n: int) -> list[str | None]:
    """Why each of the n groups cannot be fitted whatever the survey's people chose; None for one that can."""
    out: list[str | None] = [UNREAD] * n
    for m, b in bundles.items():
        for text in b.parameters.columns:
            for row in b.parameters[text].unique().to_list() if text != b.key else ():
                if (g := takes[m][row]) >= 0 and out[g] == UNREAD:
                    out[g] = None
    for m, b in bundles.items():
        inside = {_name_of(t) for t in b.about["held"]}
        scales = {_name_of(t) for n in b.about["nests"] for t in _parameters_in(b.about["coefficients"][n["scale"]])}
        for name, g in zip(b.coefficients["name"], takes[m]):
            if g >= 0 and (name in inside or name in scales):
                out[g] = INSIDE if name in inside else SCALE
    return out


def _parameters_in(formula: str) -> list[str]:
    """`p.mu['auto']` and `p.k` of p.mu['auto'] * p.k."""
    return re.findall(r"\bp\.\w+(?:\[[^\]]*\])?", formula)


def _name_of(text: str) -> str:
    """`asc` of p.asc[income_group, 'bus']."""
    return text.removeprefix("p.").partition("[")[0]


def _too_few(s: Support, g: int, least: int) -> str | None:
    up, down = int(s.up[g]), int(s.down[g])
    if min(up, down) >= least:
        return None
    if not up and not down:
        return NOTHING
    return TOO_FEW


def _names(groups: list[parameters.Group], which: Iterable[int], show: int = 4) -> str:
    names = [Row(groups[g], 0.0, None).name for g in which]
    return ", ".join(names[:show]) + (f" and {len(names) - show} more" if len(names) > show else "")


def _warnings(rows: list[Row], done: Fitted) -> list[str]:
    out = []
    groups = [r.group for r in rows]
    for g, those in done.flat.items():
        rows[g].why = f"{TOGETHER} where the fit ended" + (f": {_names(groups, those)}" if those else "")
        out.append(f"{rows[g].name} has no standard error: {rows[g].why}")
    if done.weak:
        out.append(f"{_names(groups, done.weak)} nearly only move together: their errors are large")
    for g in done.loose:
        rows[g].why = "it went on growing: the choices say it is far off, not how far"
        out.append(f"{rows[g].name}: {rows[g].why}")
    return out


# ---------------------------------------------------------------- the whole estimation
def run(
    found: Survey, root: str | Path, folder: Path, say: Callable[[str], None] = print
) -> tuple[list[Lot], Path | None]:
    """Fit the bundles in `folder`: what came of each lot of models, and the scenario that holds the new values (None
    when a fit did not settle or nothing was fitted)."""
    at, est = found.plan, found.estimation
    assert at is not None
    clear_scenario(root, est.name)
    lots = []
    for models, groups in at.together():
        bundles = {m: Bundle(folder / m) for m in models}
        lots.append(fit_lot(bundles, at.home, groups, est.min_choosers))
        for line in lots[-1].lines():
            say(line)
    scenario = None
    if all(lot.converged for lot in lots):
        scenario = _write_scenario(root, est.name, est.description, [r for lot in lots for r in lot.told])
    _write_tables(folder, est.name, lots, scenario)
    first = _report(found, lots, at, scenario, folder)
    report = folder / "report.md"
    report.write_text(first + "\n" + report.read_text(encoding="utf-8"), encoding="utf-8")
    return lots, scenario


def _write_tables(folder: Path, name: str, lots: list[Lot], scenario: Path | None) -> None:
    rows = [(lot, r) for lot in lots for r in lot.rows]
    pl.DataFrame(
        [
            (
                r.name, r.group.cells[0].model, len(r.group.cells), "held" if r.estimate is None else "fitted",
                r.before, r.before if r.estimate is None else r.estimate, r.se, r.t, *r.support, r.why,
            )
            for _, r in rows
        ],
        schema={
            "coefficient": pl.String, "model": pl.String, "cells": pl.Int64, "status": pl.String,
            "before": pl.Float64, "value": pl.Float64, "standard_error": pl.Float64, "t": pl.Float64,
            "choices_for_higher": pl.Int64, "choices_for_lower": pl.Int64, "why": pl.String,
        },
        orient="row",
    ).write_csv(folder / "estimates.csv")  # fmt: skip
    pl.DataFrame(
        [(r.name, c.model, c.name, c.index, c.alt, c.value, r.estimate) for _, r in rows if r.estimate is not None for c in r.group.cells],
        schema={
            "coefficient": pl.String, "model": pl.String, "name": pl.String, "index": pl.String, "alt": pl.String,
            "before": pl.Float64, "after": pl.Float64,
        },
        orient="row",
    ).write_csv(folder / "cells.csv")  # fmt: skip
    says = {
        "estimation": name,
        "settled": all(lot.converged for lot in lots),
        "scenario": None if scenario is None else scenario.stem,
        "fits": [
            {
                "models": lot.models,
                "choosers": lot.choosers,
                "households": 0 if lot.fitted is None else lot.fitted.households,
                "weighted": lot.weighted,
                "fitted": len(lot.told),
                "held": len(lot.rows) - len(lot.told),
                "log_likelihood": {"equal_shares": lot.equal, "now": lot.now, "fitted": lot.final},
                "steps": 0 if lot.fitted is None else lot.fitted.steps,
                "settled": lot.converged,
                "seconds": round(lot.seconds, 1),
            }
            for lot in lots
        ],
    }
    (folder / FIT).write_text(json.dumps(says, indent=2) + "\n")


def _near(file: str, found: Survey) -> str:
    """A file as our project's folder sees it."""
    path, root = Path(file).resolve(), found.project.root.resolve()
    return f"`{path.relative_to(root) if path.is_relative_to(root) else file}`"


def _number(v: float | None) -> str:
    return "" if v is None else f"{v:.4g}"


def _cell(text: str | None) -> str:
    return (text or "").replace("|", "\\|")


def _report(found: Survey, lots: list[Lot], at: Plan, scenario: Path | None, folder: Path) -> str:
    est = found.estimation
    lines = [f"# {est.name}: fitted coefficients", ""]
    if est.description:
        lines += [est.description, ""]
    if scenario is not None:
        lines += [
            f"The new values are the scenario `{scenario.stem}`: run it with `choicegraph run . --scenario "
            f"{scenario.stem}`. `choicegraph estimate {est.name} --accept` makes them the project's own.",
            "",
        ]
    elif not all(lot.converged for lot in lots):
        lines += ["**A fit did not settle, so no value is kept.** The numbers below are where it stopped.", ""]
    lines += ["| Models | Choosers | Fitted | Held | Log-likelihood now | fitted | equal shares | Rho-squared |"]
    lines += ["| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for lot in lots:
        rho = 1 - lot.final / lot.equal if lot.equal else 0.0
        lines.append(
            f"| {', '.join(lot.models)} | {lot.choosers:,} | {len(lot.told)} | {len(lot.rows) - len(lot.told)} | "
            f"{lot.now:,.1f} | {lot.final:,.1f} | {lot.equal:,.1f} | {rho:.3f} |"
        )
    lines += [
        "",
        "Rho-squared is against equal shares: everyone taking each alternative they have with the same chance.",
        "",
    ]
    lines += ["What was not fitted:", ""]
    nested = any(
        b.get("nests") for m in found.models for b in [json.loads((folder / m.model / "bundle.json").read_text())]
    )
    lines += ["- Nest scales are held at their values; the standard errors take them as known."] if nested else []
    lines += [
        "- So are values inside a term (a power, the size of a zone).",
        "- A logsum of another model is the one its values gave before this fit.",
        "",
    ]
    for lot in lots:
        lines += [f"## {', '.join(lot.models)}", ""]
        lines += [
            f"Which coefficients are fitted is in {_near(at.source[m], found)}." for m in lot.models if m in at.source
        ]
        errors = "robust, with the choices of a household taken together"
        if lot.fitted is not None:
            errors += f" ({lot.fitted.households:,} households)"
        lines += ["" if not lot.weighted else "Choosers are weighted.", f"Standard errors are {errors}.", ""]
        lines += [f"- {w}" for w in lot.warnings] + ([""] if lot.warnings else [])
        if lot.told:
            lines += [
                "| Coefficient | Before | Fitted | Standard error | t | |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
            lines += [
                f"| `{_cell(r.name)}` | {_number(r.before)} | {_number(r.estimate)} | {_number(r.se)} | "
                f"{'' if r.t is None else f'{r.t:.1f}'} | {_cell(r.why)} |"
                for r in lot.told
            ]
            lines.append("")
        held = [r for r in lot.rows if r.estimate is None]
        if held:
            lines += [
                f"### Held at their values: {len(held)}",
                "",
                f"Higher and lower count the choices that ask for a higher value and for a lower one: for a mode's "
                f"constant, who took the mode and who could have and did not. Each must be {est.min_choosers} or more "
                f"(`min_choosers:`). Where coefficients only move together the last one is held; `fixed:` picks another.",
                "",
                "| Coefficient | Value | Higher | Lower | Why |",
                "| --- | --- | --- | --- | --- |",
            ]
            lines += [
                f"| `{_cell(r.name)}` | {_number(r.before)} | {r.support[0]:,} | {r.support[1]:,} | {_cell(r.why)} |"
                for r in held
            ]
            lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- the scenario, and accepting it
def scenario_file(root: str | Path, name: str) -> Path:
    """Its own name and not the estimation's: a run of it is saved in runs/ beside the estimation's folder."""
    return Path(root) / scenarios.FOLDER / f"{name}_estimated.yaml"


def check_scenario(root: str | Path, name: str) -> None:
    """Raises when the scenario an estimation would write is one it did not write."""
    path = scenario_file(root, name)
    if path.exists() and not path.read_text(encoding="utf-8").startswith(MARK):
        raise SpecError(f"{path} was not written by an estimation, which would replace it: rename one of them")


def clear_scenario(root: str | Path, name: str) -> None:
    """Take away the scenario an estimation of this name wrote before, with its files of rows."""
    check_scenario(root, name)
    path = scenario_file(root, name)
    if path.exists():
        for file in ((read_yaml(path) or {}).get("coefficients") or {}).values():
            if Path(file).name == file and file.startswith(f"{path.stem}_"):
                (path.parent / file).unlink(missing_ok=True)
        path.unlink()


def _write_scenario(root: str | Path, name: str, description: str | None, told: list[Row]) -> Path | None:
    if not told:
        return None
    changed = parameters.rows([r.group for r in told], [r.estimate for r in told], add=False)
    path = scenario_file(root, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    files = {}
    for model, table in changed.items():
        files[model] = f"{path.stem}_{model}.csv"
        table.with_columns(pl.col("index").replace("", None)).write_csv(path.parent / files[model])
    body = {
        "description": f"coefficients estimated by {name}" + (f": {description}" if description else ""),
        "coefficients": files,
    }
    path.write_text(
        f"{MARK} {name}; it is replaced by the next fit, and `choicegraph estimate {name} --accept` moves its rows into "
        f"the project\n" + yaml.safe_dump(body, sort_keys=False, width=120, allow_unicode=True),
        encoding="utf-8",
    )
    return path


def accept(decl: ProjectDecl, name: str, folder: Path) -> list[str]:
    """Make the values of the last fit the project's own: its rows go to the CSVs that project.yaml's `coefficients:`
    names, and its scenario goes away. Refused, with nothing written, when the fit did not settle or a value is no longer
    the one it started from. Returns what was done, a line each."""
    from .project import Project

    said = f"estimate {name} --accept"
    if not (folder / FIT).is_file():
        raise SpecError(f"{said}: {folder} holds no fit; run `choicegraph estimate {name}` first")
    if not json.loads((folder / FIT).read_text())["settled"]:
        raise SpecError(f"{said}: the last fit did not settle, so there are no values to accept")
    path = scenario_file(decl.root, name)
    check_scenario(decl.root, name)
    if not path.exists():
        raise SpecError(f"{said}: there is no {path}: the values were accepted already, or nothing was fitted")
    text = {"index": pl.String, "alt": pl.String, "name": pl.String, "model": pl.String}
    cells = pl.read_csv(folder / "cells.csv", schema_overrides=text).with_columns(pl.col("index", "alt").fill_null(""))
    _check_unmoved(Project(decl, build=False), cells, said)

    top = decl.config.resolve() / "project.yaml"
    texts: dict[Path, str] = {}  # every file's new text, made before any is written
    lines = []
    for model, file in (read_yaml(path)["coefficients"]).items():
        new = scenarios.read_coefficients(path.parent / file, f"{path.name}: {file}")
        own = [f for f, at in decl.changed_rows.get(model, []) if Path(at.rpartition(":")[0]).resolve() == top]
        if own:
            target, head = own[-1], [x for x in own[-1].read_text(encoding="utf-8").splitlines() if x.startswith("#")]
            new = pl.concat(
                [scenarios.read_coefficients(target, target.name).join(new, on=["name", "index"], how="anti"), new]
            )
        else:
            target, head = _unused(top.parent / coefficient_rows.KEY, model), []
            texts[top] = named(
                texts.get(top) or top.read_text(encoding="utf-8"), model, target.relative_to(top.parent).as_posix()
            )
            lines.append(f"project.yaml: {coefficient_rows.KEY}: names {target.relative_to(top.parent)} for {model}")
        csv = new.with_columns(pl.col("index").replace("", None)).write_csv()
        texts[target] = "".join(f"{h}\n" for h in head) + csv
        lines.append(f"{target}: {new.height} rows")
    was = {p: p.read_bytes() if p.exists() else None for p in texts}
    try:
        for p, body in texts.items():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")
        from .project_decl import ProjectDecl

        _check_there(Project(ProjectDecl.load(decl.root), build=False), cells, said)
    except BaseException:
        for p, data in was.items():
            p.unlink(missing_ok=True) if data is None else p.write_bytes(data)
        raise
    clear_scenario(decl.root, name)
    return [*lines, f"{path} taken away: the project itself has the values now"]


def _values(project: Project, cells: pl.DataFrame) -> list[tuple[dict, float | None]]:
    """The cells, each with its value in the project."""
    tables: dict[str, dict] = {}
    out = []
    for r in cells.iter_rows(named=True):
        if r["model"] not in tables:
            step = project.step(r["model"])[1]
            compiled = project.compiled(step)[1]  # type: ignore[arg-type]
            tables[r["model"]] = {
                (n, i or "", a or ""): v
                for n, i, a, v in compiled.coefficients.select("name", "index", ALT_COLUMN, "value").iter_rows()
            }
        out.append((r, tables[r["model"]].get((r["name"], r["index"], r["alt"]))))
    return out


def _shown(r: dict) -> str:
    return parameters.Cell(r["model"], r["name"], r["index"], r["alt"], 0.0).shown


def _check_unmoved(project: Project, cells: pl.DataFrame, said: str) -> None:
    for r, value in _values(project, cells):
        if value is None or abs(value - r["before"]) > 1e-9 * max(1.0, abs(r["before"])):
            raise SpecError(
                f"{said}: {_shown(r)} is {'gone' if value is None else format(value, 'g')} now, not the "
                f"{r['before']:g} the fit started from; fit again"
            )


def _check_there(project: Project, cells: pl.DataFrame, said: str) -> None:
    """The project gives each cell the value it was fitted to. A row for several keys was written as one for each."""
    for r, value in _values(project, cells):
        several = "|" in r["index"]
        if not several and (value is None or abs(value - r["after"]) > 1e-8 * max(1.0, abs(r["after"]))):
            raise SpecError(f"{said}: {_shown(r)} did not take its new value; nothing was changed")


def _unused(folder: Path, model: str) -> Path:
    """A CSV for the changed rows of a model, that is not there yet."""
    out, k = folder / f"{model}.csv", 2
    while out.exists():
        out, k = folder / f"{model}_{k}.csv", k + 1
    return out


def named(text: str, model: str, file: str) -> str:
    """project.yaml's text with `coefficients:` naming a CSV of changed rows for a model it names none for, and every
    other line as it is."""
    key = coefficient_rows.KEY
    have = load_yaml(text) or {}
    want = {**(have.get(key) or {}), model: file}
    lines, at = text.splitlines(), key_lines(text)
    if not have.get(key):
        if key in have:  # coefficients: with nothing under it
            lines[at[(key,)] - 1] = f"{key}:"
            lines.insert(at[(key,)], f"  {model}: {file}")
        else:
            lines += ["", f"{key}:", f"  {model}: {file}"]
    else:
        first = at[(key, str(next(iter(have[key]))))] - 1
        if first == at[(key,)] - 1:  # {model: file} on one line
            lines[first] = lines[first].replace("{", f"{{{model}: {file}, ", 1)
        else:
            margin = lines[first][: len(lines[first]) - len(lines[first].lstrip())]
            lines.insert(first, f"{margin}{model}: {file}")
    out = "\n".join(lines) + "\n"
    try:
        read = load_yaml(out)
    except yaml.YAMLError:
        read = None
    if read != {**have, key: want}:
        raise SpecError(f"project.yaml: name the changed rows yourself, under {key}:, as `{model}: {file}`")
    return out
