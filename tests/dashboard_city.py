"""The test city with runs to look at side by side: as it is, and with walking made rare. The numbers that a test expects
are counted here with plain polars, from the tables that a run saved."""

import json
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from choicegraph.cli import main
from choicegraph.core.compare_results.run_to_count import opened
from choicegraph.core.result_tables.index import Table
from choicegraph.core.saved import seeds
from citydata import copy_city
from projects import rewrite

OPT = ["--option", "households=80", "-q", "--no-compile"]
SEGMENTS = """\
# who we look at first
low_income:
  description: households under $60,000
  households: income < 60000
morning:
  tours: period == 'AM'
  persons: age > 30
"""
SUMMARIES = """
  people: {from: persons, stat: count}
  cars: {from: households, share_of: cars}
  tours_each: {python: steps.tours_each, summaries: [tour_count, people]}
  oldest: {python: steps.oldest, reads: [persons.age]}
"""
CODE = """

def tours_each(tour_count, people):
    n = people["count"][0]
    return pl.DataFrame({"each": [tour_count["count"][0] / n if n else float("nan")]})


def oldest(persons):
    return pl.DataFrame({"oldest": [persons["age"].max()]})
"""


def make(dest: Path) -> Path:
    """The project, and its runs base and short_walks."""
    city = copy_city(dest)
    travel = city / "packages" / "travel"
    edits = {
        travel / "package.yaml": ("models/tour_mode.yaml\n", "models/tour_mode.yaml\n    as: mode\n"),
        travel / "models" / "tour_mode.yaml": ("od.dist <= 3", "od.dist <= c.walk_limit"),
        travel / "entities.yaml": (
            "attrs: [income, cars]",
            "attrs: {income: {}, cars: {codes: {0: no car, 1: one car, 2: two cars, 3: three cars}}}",
        ),
    }
    for path, (was, now) in edits.items():
        assert was in path.read_text()
        path.write_text(path.read_text().replace(was, now))
    for path, more in ((travel / "models" / "summaries.yaml", SUMMARIES.lstrip("\n")), (travel / "steps.py", CODE)):
        path.write_text(path.read_text() + more)
    (city / "constants.yaml").write_text("walk_limit: 9\n")
    (city / "segments.yaml").write_text(SEGMENTS)
    (city / "scenarios").mkdir()
    (city / "scenarios" / "short_walks.yaml").write_text("constants: {walk_limit: 0.5}\n")
    assert main(["run", str(city), *OPT]) == 0
    assert main(["run", str(city), "--scenario", "short_walks", *OPT]) == 0
    return city


YEARS = {
    "2050": "constants: {walk_limit: 2}\noptions: {households: 120}\n",
    "2050_walks": "extends: 2050\nconstants: {walk_limit: 0.5}\n",
}


def years(city: Path, run: bool = True) -> Path:
    """The project with a future year, 2050, which has more households, and with short walks in it. run: with a run of each."""
    for name, text in YEARS.items():
        (city / "scenarios" / f"{name}.yaml").write_text(text, encoding="utf-8")
        assert not run or main(["run", str(city), "--scenario", name, "-q", "--no-compile"]) == 0
    return city


def edit_meta(run: Path, **changes: object) -> None:
    """Change what run.json says of a run."""
    path = run / "run.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), **changes}))


def seeds_of(city: Path, name: str, each: dict[int, Path]) -> Path:
    """A folder of seeds, each a copy of the run given for it."""
    folder = city / "runs" / name
    record = seeds.Record(folder, city, name, None, list(each))
    for k, run in each.items():
        shutil.copytree(run, folder / f"seed_{k}", ignore=shutil.ignore_patterns("compare"))
        edit_meta(folder / f"seed_{k}", seed=k)
        record.add(k, "finished")
    record.end("finished")
    return folder


def tours(run: Path) -> pl.DataFrame:
    """The run's tours, each with its mode and with the columns of its person and household."""
    world = run / "state" / "world" / "entity"
    mode = pl.read_parquet(run / "state" / "extra" / "tours.parquet").with_columns(pl.col("mode").cast(pl.String))
    out = pl.read_parquet(world / "tours.parquet").join(mode, on="tour_id")
    out = out.join(pl.read_parquet(world / "persons.parquet"), left_on="person", right_on="person_id")
    return out.join(pl.read_parquet(world / "households.parquet"), left_on="household", right_on="hh_id")


def shares(rows: pl.DataFrame, column: str) -> dict[object, float]:
    counts: dict[object, float] = {}
    for x in rows[column].to_list():
        counts[x] = counts.get(x, 0) + 1
    return {x: n / rows.height for x, n in counts.items()}


def set_modes(run: Path, change: dict[int, str]) -> None:
    """Have tours go by another mode in the saved run, which is another run from then on: tour id -> mode."""
    path = run / "state" / "extra" / "tours.parquet"
    to = lambda df: [change.get(t, m) for t, m in df.iter_rows()]
    rewrite(path, lambda df: df.with_columns(pl.Series("mode", to(df), dtype=df["mode"].dtype)))
    edit_meta(run, key=f"{run.name} {sorted(change.items())}")


def tables_of(run: Path, filters: dict) -> dict[str, Table]:
    """The run's tables under these filters."""
    index = opened(run)
    return index.tables(index.masks(filters))


def study_of(city: Path) -> Path:
    """A study of the project and of a scenario, how_sure, whose runs without draws are copies of runs/base."""
    folder = city / "runs" / "how_sure"
    for name in ("base_000", "short_000"):
        shutil.copytree(city / "runs" / "base", folder / "runs" / name)
    each = {name: {"status": "finished"} for name in ("base_000", "base_001", "base_002", "short_000")}
    (folder / "study.json").write_text(json.dumps({"status": "finished", "runs": each}))
    return folder


LIMITS = (9, 4, 6, 12, 7, 10, 5, 11, 8)  # the constant that each draw of `drawn` has, the project's own first


def drawn(
    city: Path,
    name: str = "limits",
    draws: int = 8,
    scenarios: Sequence[str] = ("short_walks",),
    moved: Sequence[str] = ("base",),
) -> Path:
    """A study of so many draws of the project and of scenarios that have a run, whose runs keep their rows. In a draw with a
    limit k below 12, the first 12 - k tours on foot of those `moved` go by bike; in the others nothing depends on it. The
    first look at a study compares each of its runs, so a test of the app makes a small one."""
    limits = LIMITS[: draws + 1]
    folder, wanted, extends = city / "runs" / name, [], {}
    for scenario in ("base", *scenarios):
        run = city / "runs" / scenario
        on_foot = tours(run).filter(pl.col("mode") == "walk")["tour_id"].sort().to_list()
        assert len(on_foot) > 12 or scenario != "base"
        if scenario != "base":
            extends[scenario] = json.loads((run / "run.json").read_text()).get("scenario_extends") or []
        for k, limit in enumerate(limits):
            wanted.append(f"{scenario}_{k:03d}")
            copy = shutil.copytree(run, folder / "runs" / wanted[-1], ignore=shutil.ignore_patterns("compare"))
            if k and scenario in moved:
                set_modes(copy, dict.fromkeys(on_foot[: 12 - limit], "bike"))
    runs = {run: {"status": "finished"} for run in wanted}
    about = {
        "description": "how far do people walk?",
        "vary": {"walk_limit": "9, from 4 to 12", "luck": "0, from 0 to 1"},
    }
    meta = {"project": str(city), "status": "finished", "scenarios": [*scenarios], "starts_from": extends}
    (folder / "study.json").write_text(json.dumps({**meta, "wanted": wanted, "runs": runs, **about}))
    luck = [0, 0.4, 0.9, 0.3, 0.6, 0.1, 0.5, 0.8, 0.2][: len(limits)]
    inputs = pl.DataFrame({"draw": range(len(limits)), "walk_limit": limits, "luck": luck}, strict=False)
    inputs.write_csv(folder / "inputs.csv")
    return folder


@dataclass
class Side:
    """A study's side, as core.compare_results.studies gives it."""

    name: str
    scenario: str | None
    draws: int
    tables: dict
    ranges: dict = field(default_factory=dict)
    of_value: dict = field(default_factory=dict)
    note: str = ""
    beside: str | None = None
