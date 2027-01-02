"""Two saved runs beside each other: whether they are of the same people, what they were told differently, and any table of
theirs side by side.

`choicegraph compare` (core.compare_many) and the scenario dashboard (core.compare_results.results_screen) put runs beside each other with this,
and a study checks with it that no run of its own was made by another version of the project.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import polars as pl

from ..._yaml import read_yaml
from ...data import key_text
from ...errors import SpecError
from ..packages.declarations import HOUSEHOLDS, PERSONS
from ..packages.step_changes import label_of
from ..reporting.text_format import and_
from ..settings import scenarios
from ..settings.extends import Layer
from ..settings.options import KEEP_PRICES_OPTION
from ..tables import constants as constants_file
from ..world.run_folder_layout import Layout
from . import runs, seeds
from .results import VALUES, ZERO_WHEN_MISSING, Results, groups_of, value_shown, zero_where_missing
from .resume import TIMES, digest_of, sha256_of

if TYPE_CHECKING:
    from ..settings.scenarios import Scenario

SHOWN = 6  # edits that one line names


def _sample(meta: dict) -> dict[str, float]:
    """table -> the share of its rows the run kept, for the tables it sampled."""
    return {t: float(rate) for t, rate in (meta.get("sample_rates") or {}).items() if rate != 1}


def _share(sample: dict[str, float], table: str) -> str:
    return f"{100 * sample[table]:.3g}% of {table}" if table in sample else f"all {table}"


class OtherPeople(SpecError):
    """The two runs are of different households or random draws; `why` is the sentence that says so."""

    def __init__(self, why: str) -> None:
        super().__init__(f"{why}: run both on the same households and seed, or compare them with --anyway")
        self.why = why


def other_people(a: Results, b: Results) -> str:
    """Why the runs' choices differ whatever the scenario does ('' when nothing but the scenario makes them differ): another
    share of the households in the sample, or another seed."""
    was, now = _sample(a.meta), _sample(b.meta)
    tables = sorted(t for t in {*was, *now} if was.get(t) != now.get(t))
    if tables:
        same = " (a sample in percent, such as 10%, is the same share of both)" if other_households(a, b) else ""
        return (
            f"{a.name} ran {', '.join(_share(was, t) for t in tables)} and {b.name} "
            f"{', '.join(_share(now, t) for t in tables)}, so the change between them is mostly the sample's{same}"
        )
    if a.meta.get("seed") != b.meta.get("seed"):
        return (
            f"{a.name} ran with seed {a.meta.get('seed')} and {b.name} with seed {b.meta.get('seed')}, so part of the "
            f"change between them is the random draws'"
        )
    return ""


def other_households(a: Results, b: Results) -> bool:
    """Whether the runs are of other households, as those of today and of a future year are: the scenario of one of them reads
    them, or their people, from files of its own, or one has more of them. The same number names another household then."""
    was, now = ((s.meta.get("state") or {}).get("project") or {} for s in (a, b))
    entries = {f"inputs: {table}" for table in (HOUSEHOLDS, PERSONS)}
    if any(was[k] != now[k] for k in entries & was.keys() & now.keys()):
        if any(f"inputs: {table}" in entries for s in _apart(a, b)[0] for table in s.inputs):
            return True
    if _sample(a.meta) != _sample(b.meta):  # another share of the same ones, as far as their number says
        return False
    one, other = homes(a), homes(b)
    return one is not None and other is not None and one != other


def same_households(run: Results) -> str | None:
    """The nearest scenario that the run's own starts from and that is of the same households; None where it starts from none, or reads
    households of its own."""
    from_ = run.meta.get("scenario_extends") or ()
    last = next(reversed(_layers(run).values()), None)
    return None if not from_ or last is None or {HOUSEHOLDS, PERSONS} & last.inputs.keys() else from_[0]


def homes(run: Results) -> int | None:
    """How many households the run had, with those that it skipped; None where its record does not say."""
    return run.meta.get("households")


def said_of_households(pairs: Sequence[tuple[Results, Results]]) -> str:
    """What to know of these pairs, a base and a run beside it, which are of other households: "2050 has other households than
    base, 65,000 instead of 50,000. Totals hold that difference; ..."; "" of none."""
    of: dict[str, tuple[int | None, list[Results]]] = {}
    for a, b in pairs:
        of.setdefault(a.name, (homes(a), []))[1].append(b)
    out, differ = [], False
    for base, (own, runs_) in of.items():
        each, one = list(dict.fromkeys(homes(b) for b in runs_)), len(runs_) == 1
        said = f"{and_([b.name for b in runs_])} {'has' if one else 'have'} other households than {base}"
        if own is not None and None not in each:
            many = and_([f"{n:,}" for n in each])
            said += f", {many} " + (("in both" if one else "in all") if each == [own] else f"instead of {own:,}")
        differ = differ or each != [own]
        out.append(said)
    if differ:
        out.append("Totals hold that difference; shares and numbers per household or person do not")
    return ". ".join(out)


EDITED = "the project was edited between the two runs: "


def _kept_those_of(run: Results, base: Results) -> bool:
    """Whether the run took the shadow prices of the other one as they are (keep_shadow_prices)."""
    prices = run.meta.get("warm_prices")
    if prices is None or not run.meta.get("kept_prices"):
        return False
    return Path(prices).resolve() == Layout.of(base.folder).shadow.resolve()


def other_methods(a: Results, b: Results) -> dict[str, tuple[str | None, str | None]]:
    """The models whose shadow prices the two runs found by different methods -> the method of each, None for no prices."""
    was, now = ((s.meta.get("state") or {}).get("methods") or {} for s in (a, b))
    return {label_of(step): (was[step], now[step]) for step in was if step in now and was[step] != now[step]}


def told_differently(a: Results, b: Results, *, prices: bool = True) -> list[str]:
    """The flow, packages, mode and options that the runs do not share, but for the options the scenario itself sets, and the
    models whose shadow prices they found by other methods, also where the scenario says so: that changes what the prices of
    the two mean. prices: False leaves these out."""
    out = []
    for model, (one, other) in other_methods(a, b).items() if prices else ():
        how = [f"{s.name} by {method}" if method else f"{s.name} has none" for s, method in ((a, one), (b, other))]
        out.append(f"shadow prices of {model}: {', '.join(how)}")
    for what in ("flow", "packages"):
        if a.meta.get(what) != b.meta.get(what):
            out.append(f"{what}: {a.name} {a.meta.get(what)}, {b.name} {b.meta.get(what)}")
    modes = [(s.meta.get("state") or {}).get("mode", "micro") for s in (a, b)]
    if modes[0] != modes[1]:
        out.append(f"mode: {a.name} {modes[0]}, {b.name} {modes[1]}")
    was, now = (s.meta.get("options") or {} for s in (a, b))
    sources = [s.meta.get("option_sources") or {} for s in (a, b)]
    # keeping the prices of the very run that stands beside it is no other difference
    own = {KEEP_PRICES_OPTION} if any(_kept_those_of(x, y) for x, y in ((a, b), (b, a))) else set()
    for k in sorted({*was, *now} - own):
        by_scenario = any(str(source.get(k, "")).startswith("scenarios/") for source in sources)
        if was.get(k) != now.get(k) and not by_scenario:
            a_has, b_has = ("has none" if o.get(k) is None else o[k] for o in (was, now))
            out.append(f"option {k}: {a.name} {a_has}, {b.name} {b_has}")
    edits = edited_between(a, b)
    if edits:
        more = f" and {len(edits) - SHOWN} more" if len(edits) > SHOWN else ""
        out.append(f"{EDITED}{', '.join(edits[:SHOWN])}{more}")
    kept = [(s, s.meta.get("state") or {}) for s in (a, b)]
    without = [(s.name, state) for s, state in kept if "project" in state and _early(state)]
    for name, state in without if len(without) == 1 or any("tables" in state for _, state in without) else ():
        saved = "carried on from a run that was saved" if "tables" in state else "saved"
        reads = [(side.get("reads") or {}).get(step, {}) for _, side in kept for step in _early(state)]
        others = sorted(
            {f for files in reads for f in _by_name(files)}
            - {f for step in _early(state) for f in _by_name(state["reads"][step])}
        )
        out.append(
            f"{name} was {saved} before runs kept a record of what the tables declare (entities.yaml), so an edit to that"
            f"{f', or to {and_(others)},' if others else ''} between the two runs is not known"
        )
    if _other_skims(a, b):
        out.append("the skims changed between the two runs, so part of the change is theirs")
    made = [str(s.meta.get("choicegraph")) for s in (a, b)]
    if made[0] != made[1]:
        out.append(f"choicegraph: {a.name} {made[0]}, {b.name} {made[1]}")
    return out


def _other_skims(a: Results, b: Results) -> bool:
    """Whether the runs read other files of skims, though neither's scenario names its own that the other lacks. A scenario may
    read them times a number, which the digest of each file ends with."""
    kept = (str((s.meta.get("state") or {}).get("skims") or "") for s in (a, b))
    was, now = (re.sub(r" times \{[^}]*\}", "", digests) for digests in kept)
    if not was or not now or was == now:
        return False
    return all(s.skims is None for s in _apart(a, b)[0])


def _by_name(files: dict[str, str]) -> dict[str, str]:
    """{file: hash} by the file's name alone: the scenario's project may read its own copy of one."""
    return {Path(f).name: digest for f, digest in files.items()}


def _early(state: dict) -> set[str]:
    """The steps that choicegraph 0.2.0 ran, which kept of a step that runs the models of others its own files and settings
    alone (resume.as_kept), and nothing of what the tables declare: all steps of its runs, or those before a checkpoint."""
    return state["reads"].keys() - (state.get("tables") or {}).keys()


def edited_between(a: Results, b: Results) -> list[str]:
    """What the two runs read that is not the same and that no scenario changes: files, constants, the settings of a
    step and those of the whole run, from the record each run keeps (core.saved.resume), and the file of a scenario that both
    start from, which was edited. The data itself is not in it."""
    was, now = (s.meta.get("state") or {} for s in (a, b))
    if "project" not in was or "project" not in now:
        return []  # a run from before these were kept
    own, out = _apart(a, b)
    read, settings = {}, {}
    for step in [s for s in was["reads"] if s in now["reads"]]:
        sides = [_by_name(side["reads"][step]) for side in (was, now)]
        told = [(side.get("own_settings") or {}).get(step, side["settings"].get(step, "")) for side in (was, now)]
        early = [step in _early(side) for side in (was, now)]
        read[step] = unlike(*sides)
        if early[0] != early[1]:
            read[step] = [f for f in read[step] if f in sides[early.index(True)]]
            told = [t.partition("\n")[0] for t in told]
        settings[step] = told[0] != told[1]
    # the coefficients files that a scenario changes rows of and its own specs, which every model that reads one reads changed
    changed = list(dict.fromkeys(f for side in (was, now) for f in side.get("changed", ())))
    out += [Path(f).name for f in changed if _differ(_copy(a, f), _copy(b, f))]
    for step, files in read.items():
        out += [f for f in files if f not in {Path(c).name for c in changed}]
        if settings[step]:
            out.append(f"the settings of {step}")
    tables = [side["declared"] for side in (was, now)]
    out += [f"the declaration of {t}" for t in unlike(*tables) if all(t in declared for declared in tables)]
    mine = {name for s in own for name in s.constants}
    x, y = (_constants(side) for side in (was, now))
    out += [f"c.{n}" for n in unlike(x, y) if n in x and n in y and n not in mine]
    every = [*_layers(a).values(), *_layers(b).values()]
    out += [f"c.{n}" for n in sorted(mine & x.keys() & y.keys()) if _differ(*(_own_keys(s, n, every) for s in (a, b)))]
    # an option, the sample and the seed have a line of their own
    said = {"seed", *(k for s in (a, b) for k in s.meta.get("options") or {})}
    said |= {f"inputs: {table}" for s in own for table in s.inputs} | {"skims:" for s in own if s.skims is not None}
    said |= {TIMES for s in own if s.skims is not None or s.scaling is not None}
    out += [k for k in unlike(was["project"], now["project"]) if k not in said]
    return list(dict.fromkeys(out))


def _apart(a: Results, b: Results) -> tuple[list[Scenario], list[str]]:
    """The files of scenarios that make the two runs differ: those that one run's scenario starts from, or is, and the
    other's does not, and one of both that was edited between the runs. And the names of the edited ones, as that change is
    nobody's scenario."""
    mine, theirs = _layers(a), _layers(b)
    edited = [name for name in mine if name in theirs and _says(mine[name]) != _says(theirs[name])]
    both = mine.keys() & theirs.keys() - set(edited)
    return [layer for of in (mine, theirs) for name, layer in of.items() if name not in both], edited


def _layers(side: Results) -> dict[str, Scenario]:
    """The files of the scenario a run ran, by the names messages give them, the farthest first."""
    ran = scenario_ran(side)
    return {} if ran is None else {layer.label: layer for layer in ran.layers}


def _says(layer: Scenario) -> tuple:
    """What the file of a scenario says, with the CSVs that it names, whatever folder it is in."""
    body = {k: v for k, v in read_yaml(layer.file, kind="scenario").items() if k != "description"}
    return body, [(name, sha256_of(file)) for file, name in layer.files() if file != layer.file]


def _copy(side: Results, file: str) -> str | None:
    """The hash of a package's spec, or of the numbers of its coefficients file, as the run's own config/ has it, which is without
    what a scenario changes; None for a package that comes with choicegraph, and for a run that keeps no config/."""
    path = side.folder / runs.CONFIG / "packages" / file
    return digest_of(path, numbers=path.suffix == ".csv") if path.is_file() else None


def _own_keys(side: Results, name: str, by: list[Scenario]) -> dict | None:
    """What a run had for the keys that no scenario gives, of a constant that one changes: a table. None for a number,
    and for a run that keeps no config/."""
    value = constants_file.read(side.folder / runs.CONFIG).get(name) if (side.folder / runs.CONFIG).is_dir() else None
    given = [s.constants[name] for s in by if name in s.constants]
    if not isinstance(value, dict) or not all(isinstance(g, dict) for g in given):
        return None
    return {k: v for k, v in value.items() if k not in {str(key) for g in given for key in g}}


def _differ(x: object, y: object) -> bool:
    """Whether two runs had something else, as far as both keep it."""
    return x is not None and y is not None and x != y


def unlike(x: dict, y: dict) -> list:
    return [k for k in {**x, **y} if x.get(k) != y.get(k)]


def _constants(state: dict) -> dict[str, str]:
    """name -> a hash of its value, of every constant the run read."""
    kept = state["constants"]
    return {**kept["declared"], **{n: digest for read in kept["steps"].values() for n, digest in read.items()}}


def scenario_ran(side: Results) -> Scenario | None:
    """The scenario a run ran, as its own config/ has it, or as its file says for a run of a study, which keeps no
    config/; None for a base run."""
    name, config = side.meta.get("scenario"), side.folder / runs.CONFIG
    if name and not config.is_dir():
        root = runs.project_of(side.folder, side.meta)
        return scenarios.read([Layer(root)], runs.scenario_of(side.folder, side.meta, root) or name)
    return scenarios.read([Layer(config)], name) if name else None


# --------------------------------------------------------------------------- tables side by side
def types_in_all(tables: Iterable[pl.DataFrame]) -> dict[str, pl.DataType]:
    """The columns that are not of one type in these tables, which are one table of several runs -> the type each takes in
    all of them. A CSV does not say its types: the labels 0, 1 and 2+ are read as text, and as whole numbers in a run that
    has nobody at 2+; a table without rows is all text. Whole numbers beside fractions are fractions, and what else
    differs is text."""
    tables, out = list(tables), dict[str, pl.DataType]()
    for c in dict.fromkeys(c for df in tables for c in df.columns):
        every = [df[c] for df in tables if c in df.columns]
        if len({column.dtype for column in every}) == 1:
            continue
        # an empty column says nothing
        own = {column.dtype for column in every if column.null_count() < len(column)} or {every[0].dtype}
        if len(own) == 1:
            out[c] = own.pop()
        elif all(dtype.is_numeric() for dtype in own):
            out[c] = pl.Float64() if any(dtype.is_float() for dtype in own) else pl.Int64()
        elif c not in VALUES:
            out[c] = pl.String()
    return out


def retyped(table: pl.DataFrame, types: Mapping[str, pl.DataType]) -> pl.DataFrame:
    """The table with these types (types_in_all). A label that becomes text is written as `code` has it: 05 is read as 5
    where all the labels are numbers."""
    return table.with_columns(
        _labels(table[c]) if dtype == pl.String else table[c].cast(dtype)
        for c, dtype in types.items()
        if c in table.columns
    )


def _labels(column: pl.Series) -> pl.Series:
    text = column.cast(pl.String)
    return text.replace({label: key_text(code(label)) for label in text.drop_nulls().unique()})


_NUMBER = re.compile(r"-?\d+(\.\d+)?")


def code(value: object) -> object:
    """A group's value whatever else its column has in this run: a CSV column of 1 and 2 is read as whole numbers, as
    text beside "unknown" and as fractions beside 0.5, and 1 is one group in all of them."""
    if isinstance(value, str):
        if value in ("true", "false"):
            return value == "true"
        if not _NUMBER.fullmatch(value):
            return value
        value = float(value) if "." in value else int(value)
    return int(value) if isinstance(value, float) and value.is_integer() else value


def side_by_side(
    base: pl.DataFrame, scenario: pl.DataFrame, keys: list[str], *, zero: bool = True, within: Sequence[str] = ()
) -> pl.DataFrame:
    """One table: the key columns, then <value>_base, <value>_scenario and <value>_change for each other column.
    With no keys the rows are matched in order. zero: a row only one table has counts 0 in the other, but for a share of
    nobody, which is empty (results.zero_where_missing). within: the keys whose rows each share out one whole."""
    positional = not keys
    if positional:
        base, scenario = (df.with_row_index("__row") for df in (base, scenario))
        keys = ["__row"]
    types = types_in_all([base, scenario])
    base, scenario = retyped(base, types), retyped(scenario, types)
    values = [c for c in base.columns if c not in keys and base[c].dtype.is_numeric()]
    values += [c for c in scenario.columns if c not in keys and c not in values and scenario[c].dtype.is_numeric()]
    a = base.select(*keys, *(pl.col(v).cast(pl.Float64).alias(f"{v}_base") for v in values if v in base.columns))
    b = scenario.select(
        *keys, *(pl.col(v).cast(pl.Float64).alias(f"{v}_scenario") for v in values if v in scenario.columns)
    )
    out = a.join(b, on=keys, how="full", coalesce=True, nulls_equal=True)
    columns: list[str] = []
    for v in values:
        for end in ("base", "scenario"):
            name = f"{v}_{end}"
            if name not in out.columns:
                out = out.with_columns(pl.lit(None, pl.Float64).alias(name))
            if zero and v in ZERO_WHEN_MISSING:
                out = _zero(out, name, v, within)
        out = out.with_columns((pl.col(f"{v}_scenario") - pl.col(f"{v}_base")).alias(f"{v}_change"))
        columns += [f"{v}_base", f"{v}_scenario", f"{v}_change"]
    out = out.sort(keys, nulls_last=True).select(*keys, *columns)
    return out.drop("__row") if positional else out


def _zero(table: pl.DataFrame, column: str, value: str, whole: Sequence[str]) -> pl.DataFrame:
    """The column with 0 where it is empty, and empty where it is a share of nobody. whole: the columns whose rows each share
    out one whole."""
    numbers = table[column].cast(pl.Float64).fill_null(np.nan).to_numpy()[:, None]
    groups = groups_of(table.select(whole).rows()) if whole else np.zeros(table.height, int)
    share, lacks = value == "share", table[column].is_null().to_numpy()[:, None]
    filled = pl.Series(column, zero_where_missing(numbers, np.full(table.height, share), groups, lacks)[:, 0])
    return table.with_columns(filled.fill_nan(None) if share else filled)


_ENDS = ("base", "scenario", "change", "low", "high")


def values_of(df: pl.DataFrame) -> list[str]:
    """What stands before base, scenario and change in the columns of a side by side table: ["count_", "share_"],
    or [""] for a table of one value."""
    return [c[: -len("change")] for c in df.columns if c == "change" or c.endswith("_change")]


def keys_of(df: pl.DataFrame) -> list[str]:
    values = {f"{v}{e}" for v in values_of(df) for e in _ENDS}
    return [c for c in df.columns if c not in values]


def value_of(df: pl.DataFrame, value: str | None) -> str:
    """The value of a summary that the printed table shows: the one given, else share, sum, mean or count."""
    return value_shown([v.removesuffix("_") for v in values_of(df)], value)


def mean_of(frames: list[pl.DataFrame], *, zero: bool = False, within: Sequence[str] = ()) -> pl.DataFrame:
    """One side by side table from the same table of each seed: the mean of every value, and after each change the
    range it lies in (core.saved.seeds.interval). zero: a row that a seed lacks counts 0 in that seed, as in
    `side_by_side`."""
    keys = keys_of(frames[0])
    positional = not keys
    if positional:
        frames, keys = [df.with_row_index("__row") for df in frames], ["__row"]
    values = list(dict.fromkeys(v for df in frames for v in values_of(df)))
    rows = pl.concat([df.with_columns(__seed=pl.lit(k)) for k, df in enumerate(frames)], how="diagonal_relaxed")
    groups = rows.select(keys).unique(maintain_order=True).with_row_index("__order")
    grid = groups.join(pl.DataFrame({"__seed": range(len(frames))}, schema={"__seed": pl.Int32}), how="cross")
    full = grid.join(rows, on=[*keys, "__seed"], how="left", nulls_equal=True, maintain_order="left")
    aggs: list[pl.Expr] = []
    columns: list[str] = []
    for v in values:
        named = {e: f"{v}{e}" for e in ("base", "scenario", "change", "low", "high")}
        three = [named[e] for e in ("base", "scenario", "change")]
        if zero and (value := v.removesuffix("_")) in ZERO_WHEN_MISSING:
            for end in ("base", "scenario"):
                full = _zero(full, named[end], value, ["__seed", *within])
            full = full.with_columns((pl.col(named["scenario"]) - pl.col(named["base"])).alias(named["change"]))
        low, high = seeds.interval(named["change"])
        aggs += [pl.col(three).mean(), low.alias(named["low"]), high.alias(named["high"])]
        columns += named.values()
    out = full.group_by("__order", *keys, maintain_order=True).agg(aggs)
    return out.select(*([] if positional else keys), *columns)
