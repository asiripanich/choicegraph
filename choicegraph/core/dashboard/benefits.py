"""What a scenario is worth to each person of a run, in money and in minutes.

    household  person  trips  money   minutes  as_before  as_now
    1204       2       4      -3.12   -28.4    -3.30      -2.95

The people of the base are asked what they would lose or gain if the scenario came over the trips they make, and those of the
scenario the same of theirs, and a person's benefit is the mean of the two (the rule of a half). The question is the logsum of one
model, the one whose spec has a `benefits:` block (choicegraph/worth.py), once under the settings of each run
(`Project.model(under=)`), and `money` and `minutes` of the block turn it into amounts of a day. Only one model is asked:
the logsums of the models above it hold its own already, so adding them would count a benefit twice.

`as_before` and `as_now` say where the money goes: what the way that each trip was really made became worth under the scenario, of
the base's trips and of the scenario's. A toll of a dollar on a road that a person drove twice and now drives once is 2 and 1, and
the benefit is between them, as the other trip has gone elsewhere, for less.

Taking both runs through the model again takes a minute for 50,000 households. So of a larger run MOST are asked, and the answer is worked out in a process of its
own and kept in the scenario's folder, state/benefits/<hash>.parquet. Deleting it loses nothing.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
import warnings
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from ...errors import ChoicegraphError, SpecError
from ...machine.files import insist
from ...machine.spawn import python
from ...spec import ChoiceModel
from ..packages.decl import HOUSEHOLDS, Declarations
from ..packages.depends import to_load
from ..packages.extensions import package_roots
from ..panels.levels import above, levels
from ..panels.source import SkimsOfRun
from ..project import Project
from ..saved.asked import even
from ..saved.beside import other_households, other_people, same_households
from ..saved.results import Results
from ..saved.runs import CONFIG
from ..saved.warm import closed_zones
from ..settings.extends import package_files
from ..steps.steps import ModelStep
from ..world.layout import Layout
from ..world.links import link_path

if TYPE_CHECKING:
    from ...engine import BoundModel
    from ..steps.call import ModelCall

FOLDER = "benefits"  # in the run's state/
MOST = 100_000  # households that are asked: evenly many of a larger run's, as their answers take minutes
CHUNK = 10_000  # households whose trips go through the model at once
WHY = "error: "
STARTERS = "projects"  # the folder of an installed extension that holds whole projects, not files of its own package
BLOCK = re.compile(rb"^benefits[ \t]*:", re.MULTILINE)
NONE = "none of its models says what a dollar or a minute is worth (benefits: in the spec of its trip mode choice)"
AMOUNTS = ("money", "minutes", "as_before", "as_now")
SAME = 1e-6  # how far two numbers may be apart that are the same but for rounding


@dataclass(frozen=True)
class Found:
    """What the model is, and what it gave: a row for each person who travels in either run."""

    package: str
    step: str
    table: str  # what each of its choosers is: trips
    whose: str  # the table of who gains: persons
    each: pl.DataFrame
    notes: list[str]
    homes: tuple[int, int]  # the households that were asked, and those that the run has
    left_out: tuple[int, int]  # choosers of the two runs with nothing left to choose from, and all of them


def model_of(decl: Declarations) -> tuple[str, ModelStep, ChoiceModel] | None:
    """The model that says what money and time are worth: its package, its step and its spec."""
    for name, package in decl.packages.items():
        for step in package.steps:
            if isinstance(step, ModelStep):
                model = step.load()
                if isinstance(model, ChoiceModel) and model.benefits is not None:
                    return name, step, model
    return None


def told_by(run: Results) -> bool:
    """Whether a spec of the run's packages has a `benefits:` block. The files are searched, not loaded, as this is asked of every
    run of a project at once; `model_of` reads the block, and `why_not` says what else is missing."""
    try:
        roots = [r for name in run.meta.get("packages") or () for r in package_roots(run.folder / CONFIG, name)]
        files = [(root, rel) for root in roots for rel in package_files(root) if rel.suffix in (".yaml", ".yml")]
        return any(BLOCK.search((root / rel).read_bytes()) for root, rel in files if rel.parts[0] != STARTERS)
    except (SpecError, OSError):
        return False


def why_not(base: Results, run: Results) -> str:
    """Why the runs say nothing of benefits, as far as their files tell; "" where they may."""
    if base.folder == run.folder:
        return "a benefit is of a change: put a scenario beside the base"
    for one in (base, run):
        if not one.meta.get("saved_run", True):
            return (
                f"{one.name} kept its results only (save: {{state: false}}): run it again with --option save.state=true"
            )
        if (one.meta.get("state") or {}).get("mode", "micro") != "micro":
            return f"{one.name} is a fractional run, where nobody makes a trip of their own"
        if one.declarations is None:
            return f"{one.name} does not keep what its project was"
    if why := other_people(base, run):
        return why
    if other_households(base, run):
        why = (
            f"this follows each person from one run to the other, and {run.name} has other households than {base.name}"
        )
        parent = same_households(run)
        return why + (f": put it beside {parent}, the scenario that it starts from" if parent else "")
    both = [model_of(d) for one in (base, run) if (d := one.declarations) is not None]
    for one, found in zip((base, run), both):
        if found is None:
            return f"{one.name}: {NONE}"
    return ""


def people(base: Results, run: Results, given_up: Callable[[], bool] = lambda: False) -> Found | None:
    """What the scenario of `run` is worth to each person, against `base`. None once `given_up` says that nobody waits for it
    any more."""
    if why := why_not(base, run):
        raise SpecError(why)
    told = [[str(one.folder), one.meta.get("key"), one.meta.get("ended")] for one in (base, run)]
    code = Path(__file__).read_text(encoding="utf-8")  # another choicegraph may say it in another way
    key = hashlib.sha256(json.dumps([told, code]).encode()).hexdigest()[:24]
    kept = Layout(run.folder).state / FOLDER / f"{key}.parquet"
    if not kept.exists():
        kept.parent.mkdir(parents=True, exist_ok=True)
        new = kept.with_name(f"{key}-{secrets.token_hex(4)}.part")  # two pages may ask for it at once
        try:
            if not _in_its_own_process([str(base.folder), str(run.folder), str(new)], given_up):
                return None
            insist(lambda: os.replace(new, kept), kept.parent)
        finally:
            new.unlink(missing_ok=True)
    about: dict[str, Any] = json.loads(pl.read_parquet_metadata(kept)["about"])
    about |= {k: tuple(about[k]) for k in ("homes", "left_out")}
    return Found(**about, each=pl.read_parquet(kept))


def _in_its_own_process(args: list[str], given_up: Callable[[], bool]) -> bool:
    """Work it out in a process whose memory goes back when it is done; False when it was given up."""
    with tempfile.TemporaryFile("w+", encoding="utf-8") as out:
        child = subprocess.Popen(
            python("-m", "choicegraph.core.dashboard.benefits", *args),
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
        try:
            while child.poll() is None:
                if given_up():
                    return False
                time.sleep(0.05)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
        if child.returncode:
            out.seek(0)
            said = out.read().strip().splitlines() or [f"it ended with code {child.returncode}"]
            raise SpecError(said[-1].removeprefix(WHY))
    return True


# --------------------------------------------------------------------------- working it out
def worked_out(base: Path, run: Path) -> Found:
    """`people` of two runs' folders, here and now."""
    sides = [Project._load(folder, only={}) for folder in (base, run)]
    found = [model_of(p.declarations) for p in sides]
    if found[0] is None or found[1] is None:
        raise SpecError(NONE)
    (package, step, model), (_, _, theirs) = found[0], found[1]
    for p in sides:
        if p.decl.method != "eet":
            raise SpecError(
                f"{_name(p)} drew its choices with method: {p.decl.method}. A person's benefit needs the same random numbers for "
                "the same option in both runs: put method: eet in project.yaml and run both again"
            )
        skims = SkimsOfRun(p.world.skim_catalog, (p._read_back or {}).get("state") or {})
        if (p.world.skim_catalog or p.world.skim_catalog.versions()) and (why := skims.why_not()):
            raise SpecError(f"{_name(p)}: {why}")
    name = f"{package}.{step.label}"
    _same_tastes(sides, step, model, theirs)
    homes = [_homes(p) for p in sides]
    if not homes[0].equals(homes[1]):
        raise SpecError(f"{_name(sides[0])} and {_name(sides[1])} are not of the same households")
    tree = levels(sides[0].declarations)
    way = above(tree, model.choosers) if model.choosers in tree else []
    if not way:
        raise SpecError(f"{name}: nothing says to which household its {model.choosers} belong")
    whose = way[-2] if len(way) > 1 else way[0]  # persons, of trips, tours, persons, households

    whole = [_whole(p, name) for p in sides]
    notes: list[str] = []
    parts, gone, rows = [], 0, 0
    asked = asked_of(homes[0])
    for some in _chunks(asked):
        both = [p._of_household(*some) for p in sides]
        for part, held in zip(both, whole):
            for table, df in held.items():
                part.world._hold(table, df)
        for k, mine in enumerate(both):
            each, notes_of = _of_side(mine, both[1 - k], name, changed_by=1 - k)
            notes += notes_of
            rows += each.height
            gone += each.height
            each = each.filter(pl.col("there"))
            gone -= each.height
            parts.append(_by_person(mine, model.choosers, whose, each, "as_now" if k else "as_before"))
    if not rows:
        raise SpecError(f"nobody made the choice of {name} in these runs")
    added = pl.concat(parts).group_by("household", "person").agg(pl.all().sum()).sort("household", "person")
    notes += _of_prices(sides[1])
    of = (len(asked), len(homes[0]))
    return Found(package, step.label, model.choosers, whose, added, list(dict.fromkeys(notes)), of, (gone, rows))


def asked_of(homes: pl.Series) -> pl.Series:
    """The households that are asked, of all that a run has: the same ones whenever it is asked."""
    return even(homes.sort().to_frame(), MOST).to_series()


def _of_prices(run: Project) -> list[str]:
    """What to know where the scenario found shadow prices of its own."""
    meta = run._read_back or {}
    prices = Layout.of(run._saved_run or "").shadow
    if meta.get("kept_prices") or not (prices.is_dir() and any(prices.glob("*.parquet"))):
        return []
    how = "run it with --option keep_shadow_prices=true to keep those of the base"
    if closed := closed_zones(prices):
        how = f"give {' and '.join(closed)} shadow_pricing: method: expected in both runs, and keep the prices of the base"
    return [
        f"{_name(run)} found its shadow prices again, so where people work or study changes for another reason too: {how}"
    ]


def _name(p: Project) -> str:
    return str((p._read_back or {}).get("name") or p.run_id)


def _homes(p: Project) -> pl.Series:
    folder = Layout.of(p._saved_run or "").world
    key = p.declarations.entities[HOUSEHOLDS].key
    return pl.read_parquet(folder / "entity" / f"{HOUSEHOLDS}.parquet", columns=[key])[key].sort()


def _chunks(homes: pl.Series) -> Iterator[list[int]]:
    for first in range(0, len(homes), CHUNK):
        yield homes[first : first + CHUNK].to_list()


def _whole(p: Project, name: str) -> dict[str, pl.DataFrame]:
    """The columns that the model reads and that are counted over all households, as the whole run has them."""
    counted: dict[str, set[str]] = {}
    for label in p.model(name).counted_over_all():
        table, column = label.split(".")
        counted.setdefault(table, set()).add(column)
    if not counted:
        return {}
    run = Project._load(p._saved_run or "", only=to_load(p.declarations, counted))
    key = {t: p.declarations.entities[t].key for t in counted}
    return {
        t: run.view(t, derived=names, columns=frozenset(names), wide=False).select(key[t], *sorted(names))
        for t, names in counted.items()
    }


def _same_tastes(sides: list[Project], step: ModelStep, base: ChoiceModel, run: ChoiceModel) -> None:
    """The scenario leaves alone what people make of a dollar and a minute, and every coefficient of the model."""
    if base.benefits is None or run.benefits is None or _texts(base) != _texts(run):
        raise SpecError(f"{step.label}: the scenario changes benefits: itself, so nothing says what a dollar is worth")
    tables = [
        p._compiled(
            next(
                s
                for s in p.declarations.packages[step.package].steps
                if isinstance(s, ModelStep) and s.label == step.label
            )
        )[1].coefficients
        for p in sides
    ]
    both = tables[0].join(tables[1], on=[c for c in tables[0].columns if c != "value"], how="inner", nulls_equal=True)
    if (moved := both.filter((pl.col("value") - pl.col("value_right")).abs() > 1e-12)).height:
        names = moved["name"].unique(maintain_order=True).to_list()
        raise SpecError(
            f"{step.label}: the scenario changes its coefficients {', '.join(names[:5])}. Then people value the same trip "
            "differently, and that is no benefit: change what they meet, such as a cost or a time, and not their tastes"
        )


def _texts(model: ChoiceModel) -> list[str]:
    return [] if model.benefits is None else [ast.unparse(e.tree) for e in model.benefits.exprs]


def _of_side(mine: Project, other: Project, name: str, changed_by: int) -> tuple[pl.DataFrame, list[str]]:
    """What the scenario is worth to each chooser of one run: its key; the change of the logsum and of the option it took, in
    money and minutes; and whether it has anything left to choose from under both. changed_by: 1 when the other run is the
    scenario, 0 when it is this one."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        own, crossed = mine.model(name), mine.model(name, under=other)
        if own._logged is None:
            raise SpecError(f"nobody made the choice of {name} in {_name(mine)}")
        about = own.spec.benefits
        assert about is not None
        chosen = mine.log.choices(own.spec.name, run=mine.run_id, columns=["key", "option"])
        chosen = chosen.unique("key", keep="last", maintain_order=True)
        here, there = (  # a chunk of the choosers at a time
            pl.concat(call._each(lambda b, c=call: _worth(b, c, chosen), chunks=True)) for call in (own, crossed)
        )
    both = here.join(there, on="key", how="inner", suffix="_there", maintain_order="left")
    if both.height != here.height:
        raise SpecError(
            f"{name}: its filter: keeps other {own.spec.choosers} under the scenario, so they can't be compared"
        )
    out = {"key": both["key"]}
    sign = 1.0 if changed_by else -1.0  # always the scenario less the base
    number = {c: both[c].to_numpy() for c in both.columns if c != "key"}
    left = np.isfinite(number["logsum"]) & np.isfinite(number["logsum_there"])
    logsum, took = (sign * np.where(left, number[f"{c}_there"] - number[c], 0.0) for c in ("logsum", "taken"))
    took = np.where(np.isfinite(took), took, logsum)  # its own way is gone, so all that it lost is by going another
    for unit in ("money", "minutes"):
        if unit not in number:
            continue
        one, then = number[unit], number[f"{unit}_there"]
        if (apart := left & ~(np.abs(one - then) <= SAME * np.abs(one))).any():
            raise SpecError(
                f"{name}: the scenario changes what {'a dollar' if unit == 'money' else 'a minute'} is worth to "
                f"{int(apart.sum()):,} of its {own.spec.choosers} (benefits.{unit}), so no amount says what they gain"
            )
        if not (one[left] > 0).all():
            raise SpecError(f"{name}: benefits.{unit} is not above 0 for every one of the {own.spec.choosers}")
        with np.errstate(divide="ignore", invalid="ignore"):
            out[unit], out[f"{unit}_taken"] = np.where(left, logsum / one, 0.0), np.where(left, took / one, 0.0)
    if about.money is None:
        hour = np.nan if about.value_of_time is None else about.value_of_time / 60
        out["money"], out["money_taken"] = out["minutes"] * hour, out["minutes_taken"] * hour
    elif about.minutes is None:
        out["minutes"] = np.full(both.height, np.nan)
    kept = pl.DataFrame(
        {
            "key": out["key"],
            "money": out["money"],
            "minutes": out["minutes"],
            "taken": out["money_taken"] if about.in_money else out["minutes_taken"],
            "there": left,
        }
    )
    return kept, list(own.warnings)


def _worth(b: BoundModel, call: ModelCall, chosen: pl.DataFrame) -> pl.DataFrame:
    """Of each chooser: its logsum, the utility of the option it took, and how much utility a dollar and a minute are."""
    about, U = call.spec.benefits, b.utilities(False)
    assert about is not None
    option = pl.DataFrame({"key": b.ids.astype(np.int64)}).join(chosen, on="key", how="left", maintain_order="left")[
        "option"
    ]
    rows, at = np.arange(b.n), option.fill_null(-1).to_numpy()
    out = {"key": b.ids.astype(np.int64), "logsum": b.logsums(False), "taken": np.where(at < 0, np.nan, U[rows, at])}
    for unit in ("money", "minutes"):
        if (expr := getattr(about, unit)) is not None:
            out[unit] = np.broadcast_to(np.asarray(b.eval(expr.tree, False), float), (b.n,))
    return pl.DataFrame(out)


def _by_person(p: Project, table: str, whose: str, each: pl.DataFrame, taken: str) -> pl.DataFrame:
    """Half of what each chooser gains, added up for the person whose it is."""
    decl = p.declarations
    keys = p.view(table, columns=frozenset(), wide=False)
    keys = keys.with_columns(
        pl.col(decl.entities[table].key).cast(pl.Int64).alias("key"), at=pl.col(decl.entities[table].key)
    )
    for target, name in ((whose, "person"), (HOUSEHOLDS, "household")):
        found, of = keys.select("key", pl.col("at")), table
        for link in link_path(decl, table, target) or []:
            view = p.view(of, columns=frozenset(), wide=False)
            pairs = view.select(pl.col(decl.entities[of].key).alias("at"), pl.col(link.name).alias("next"))
            found = found.join(pairs, on="at", how="left").select("key", at=pl.col("next"))
            of = link.target
        each = each.join(found.select("key", pl.col("at").cast(pl.Int64).alias(name)), on="key", how="left")
    amounts = {c: pl.lit(0.0) for c in ("as_before", "as_now")} | {taken: pl.col("taken")}
    return (
        each.with_columns(**amounts)
        .group_by("household", "person")
        .agg(
            pl.len().cast(pl.Float64).alias("trips") / 2,
            pl.col("money", "minutes").sum() / 2,
            pl.col("as_before", "as_now").sum(),
        )
    )


def _main() -> None:
    base, run, to = map(Path, sys.argv[1:4])
    found = worked_out(base, run)
    about = {
        "package": found.package,
        "step": found.step,
        "table": found.table,
        "whose": found.whose,
        "notes": found.notes,
        "homes": list(found.homes),
        "left_out": list(found.left_out),
    }
    found.each.write_parquet(to, metadata={"about": json.dumps(about)})


if __name__ == "__main__":
    try:
        _main()
    except (ChoicegraphError, OSError) as exc:
        print(f"{WHY}{str(exc).splitlines()[0]}")
        sys.exit(1)
