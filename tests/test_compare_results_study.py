"""The dashboard's tables of runs that keep no rows (core.result_tables.results_only_runs), and what a study shows of its runs
(core.compare_results.studies). Everything is checked against the same runs with their rows."""

import os
import shutil
import time
from pathlib import Path
from types import SimpleNamespace

import polars as pl
import pytest
import yaml
from polars.testing import assert_frame_equal

from blockdata import city_project
from choicegraph.cli import main
from choicegraph.core import several_runs
from choicegraph.core.compare_results import studies
from choicegraph.core.compare_results.run_to_count import opened
from choicegraph.core.parallel import combine_phase
from choicegraph.core.project import load
from choicegraph.core.result_tables import results_only_runs
from choicegraph.core.saved import study_runs
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.errors import SpecError
from citydata import Ended, copy_loop

LOW = {"households": "income < 60000 and home_zone.is_cbd == 0"}
SEGMENTS = f"""low_income:
  description: poorer households outside the centre
  households: {LOW["households"]}
mornings:
  persons: worker and age < 50
  tours: period == 'AM' and person.household.home_zone.is_cbd == 0
slow_roads:
  tours: skim('car_time', 'AM', home_zone, dest_zone) > 9
"""

# summaries that a block cannot add up (skims), and one in Python of two others
SUMMARIES = """  drive_time: {from: tours, value: "skim('car_time', 'AM', home_zone, dest_zone)", bins: [0, 5, 10, 20, .inf]}
  mean_drive: {from: tours, value: "skim('car_time', 'AM', home_zone, dest_zone)", stat: mean, by: [purpose]}
  tours_a_household: {python: ratios.tours_a_household, summaries: [tour_count, households]}
  households: {from: households, stat: count}
  zones: {from: zones, stat: count, by: [is_cbd]}
  group_drive: {from: outings, value: "skim('car_time', 'AM', home_zone, home_zone)", stat: mean}
"""
RATIOS = """import polars as pl


def tours_a_household(tour_count, households):
    if households["count"][0] < 5:
        raise ValueError("too few households")
    return pl.DataFrame({"ratio": tour_count["count"] / households["count"]})
"""

# a table whose rows are there when any of several persons is, as a joint tour
OUTINGS = """
  outings:
    key: outing_id
    links: {person: {to: persons}, members: {to: persons, many: true}}
    derived: {home_zone: person.household.home_zone}
"""
MAKE_OUTINGS = '''

def make_outings(step):
    """An outing of the first and the last person of each household of two persons or more."""
    homes = step.table("persons").sort("person_id").group_by("household", maintain_order=True)
    p = homes.agg(pl.col("person_id").first(), last=pl.col("person_id").last()).filter(pl.col("person_id") < pl.col("last"))
    first, last = p["person_id"], p["last"]
    keys = step.new_keys("outings", first)
    step.world.add("outings", pl.DataFrame({"outing_id": keys}))
    step.world.link("outings.person", keys, first.to_numpy())
    step.world.link("outings.members", [*keys, *keys], [*first, *last])
'''


def prepared(project: Path) -> Path:
    """The project with these segments and summaries, and with outings."""
    travel = project / "packages" / "travel"
    (project / "segments.yaml").write_text(SEGMENTS)
    with (travel / "models" / "summaries.yaml").open("a") as f:
        f.write(SUMMARIES)
    (travel / "ratios.py").write_text(RATIOS)
    with (travel / "entities.yaml").open("a") as f:
        f.write(OUTINGS)
    with (travel / "steps.py").open("a") as f:
        f.write(MAKE_OUTINGS)
    package = travel / "package.yaml"
    step = "  - python: steps.make_outings\n    description: outings\n    reads: [persons]\n    writes: [outings]\n"
    package.write_text(package.read_text().replace("steps:\n", f"steps:\n{step}", 1))
    return project


def run(project: Path, name: str, *more: str) -> Path:
    argv = ["run", str(project), "--quiet", "--no-compile", "--option", "households=200", "--name", name, *more]
    assert main(argv) == 0
    return project / "runs" / name


def assert_same_tables(run: Path, whole: Path) -> None:
    """The tables that a run left are those of the rows of the same run."""
    index, tables = opened(whole), results_only_runs.read(run)
    for filters, mine in [({}, tables.everyone), *tables.segments.values()]:
        want = index.tables(index.masks(filters))
        assert list(mine) == list(want)
        for name, table in want.items():
            assert_frame_equal(mine[name].frame, table.frame)
            assert (mine[name].rows, mine[name].narrowed) == (table.rows, table.narrowed), (filters, name)


def test_a_run_without_its_rows_leaves_the_tables_that_they_would_give(tmp_path):
    project = prepared(city_project(tmp_path))
    whole, short = (run(project, n, "--option", f"save.state={s}") for n, s in (("whole", "true"), ("short", "false")))
    assert not (short / "state" / "world").exists() and not results_only_runs.left(whole)
    assert_same_tables(short, whole)
    assert results_only_runs.filters_of(short) == {n: s[0] for n, s in results_only_runs.read(short).segments.items()}
    assert list(results_only_runs.filters_of(short)) == ["low_income", "mornings", "slow_roads"]
    everyone, low = (
        results_only_runs.read(short).everyone,
        results_only_runs.found(short, {"households": " income<60000 and home_zone.is_cbd==0"}).tables(),
    )
    assert low["household_income"].rows < everyone["household_income"].rows == 200
    assert not low["zones"].narrowed and low["zones"].frame.equals(everyone["zones"].frame)
    assert results_only_runs.found(short, {"households": "income < 60001"}) is None


@pytest.mark.slow
@pytest.mark.parametrize("make", [city_project, lambda path: copy_loop(path / "city")], ids=["no loop", "a loop"])
def test_a_run_in_blocks_leaves_the_tables_of_a_run_in_one_piece(tmp_path, make):
    """With a loop, the last block ends before the last road times are there."""
    project = prepared(make(tmp_path))
    whole = run(project, "whole", "--option", "save.state=true")
    many = run(project, "many", "--option", "save.state=false", "--blocks", "3")
    assert_same_tables(many, whole)
    assert "dashboard:" not in (many / "run.log").read_text()


@pytest.mark.slow
def test_each_seed_leaves_its_own_tables(tmp_path):
    project = prepared(city_project(tmp_path))
    whole, short = (
        run(project, n, "--option", f"save.state={s}", "--seeds", "2")
        for n, s in (("whole", "true"), ("short", "false"))
    )
    folders = sorted(p for p in short.iterdir() if p.is_dir())
    assert len(folders) == 2
    for folder in folders:
        assert_same_tables(folder, whole / folder.name)


def test_the_combine_phase_loads_what_its_tables_and_filters_read(tmp_path):
    project = prepared(city_project(tmp_path))
    decl = ProjectDecl.load(project)
    declarations, asked = (
        decl.declarations(None),
        results_only_runs.to_keep(decl, decl.declarations(None), {"save.state": False}),
    )
    parts = {name: dict.fromkeys(("tour_mode", "tour_periods"), []) for name in ("", "low_income", "mornings")}
    want = combine_phase.needed(
        declarations, ["travel"], more=results_only_runs.reads(declarations, ["travel"], asked, parts)
    )
    assert "income" in want["households"]  # low_income
    assert {"worker", "age"} <= want["persons"] and "period" in want["tours"]  # mornings
    assert "is_cbd" in want["zones"]  # at the end of a link
    assert "members" in want["outings"]  # a link to many rows
    assert results_only_runs.to_keep(decl, declarations, {"save.state": True}) is None


# ------------------------------------------------------------------ what goes wrong
def test_a_mistake_in_segments_yaml_stops_a_run_before_its_first_step(tmp_path, capsys):
    project = prepared(city_project(tmp_path))
    (project / "segments.yaml").write_text("rich:\n  households: incme > 100000\n")
    argv = ["run", str(project), "--sample", "30", "--option", "save.state=false"]
    for more in ([], ["--blocks", "2"]):
        assert main([*argv, *more]) == 2
        err = capsys.readouterr().err
        assert "nothing was run" in err and "rich: households" in err and "'incme'" in err
    assert not (project / "runs").exists()


def test_a_table_that_cannot_be_worked_out_is_left_out_and_the_log_says_so(tmp_path):
    project = prepared(city_project(tmp_path))
    with (project / "segments.yaml").open("a") as f:
        f.write("words:\n  tours: period == 1\nnobody:\n  households: income < 0\n")
    short = run(project, "short", "--option", "save.state=false")
    tables, log = results_only_runs.read(short), (short / "run.log").read_text()
    assert list(tables.segments) == ["low_income", "mornings", "slow_roads", "nobody"]
    assert "dashboard: no tables of the segment words: " in log
    assert "dashboard: no table tours_a_household of the segment nobody: too few households" in log
    of = tables.segments["nobody"][1]
    assert [name for name, table in of.items() if not table.narrowed] == ["zones"]  # that of everyone
    assert of["tour_mode"].frame.height == of["tour_mode"].rows == 0
    # the table of everyone would pass for that of nobody
    assert of["tours_a_household"].frame.is_empty() and "too few households" in of["tours_a_household"].why
    assert tables.everyone["tours_a_household"].frame.height == 1


# ------------------------------------------------------------------ a study
STUDY = {
    "runs": 4,
    "scenarios": ["short"],
    "vary": {"constants": {"walk_limit": {"from": "-60%", "to": "+60%"}}},
}


shares_the_studies = pytest.mark.xdist_group("dashboard study")  # so that `city` is made once


@pytest.fixture(scope="module")
def city(tmp_path_factory):
    """The city with a study of a constant and a scenario: `limits`, whose drawn runs keep no rows, and `whole`, the
    same runs with their rows. Each run is made in this process."""
    project = prepared(city_project(tmp_path_factory.mktemp("study")))
    models = project / "packages" / "travel" / "models"
    spec = (models / "tour_mode.yaml").read_text()
    (models / "tour_mode.yaml").write_text(spec.replace("od.dist <= 3", "od.dist <= c.walk_limit"))
    (project / "constants.yaml").write_text("walk_limit: 3\n")
    (project / "scenarios").mkdir()
    (project / "scenarios" / "short.yaml").write_text("constants: {walk_limit: 1.5}\n")
    (project / "studies").mkdir()
    (project / "studies" / "limits.yaml").write_text(yaml.safe_dump(STUDY))
    (project / "studies" / "whole.yaml").write_text(yaml.safe_dump({**STUDY, "keep": "runs"}))
    with pytest.MonkeyPatch.context() as patch:
        here(patch)
        for name in ("limits", "whole"):
            assert study(project, name) == 0
    return project


def here(monkeypatch) -> None:
    """The runs of a study in this process, one after another. The process keeps its cores, so that no test after this one is
    cut to a run's share of them."""

    def start(argv, console):
        cut = argv.index("--cores") if "--cores" in argv else len(argv)
        return Ended(main(argv[:cut]))

    monkeypatch.setattr(several_runs, "start", start)
    # not time's own: a thread of choicegraph's waits with it on Windows
    monkeypatch.setattr(several_runs, "time", SimpleNamespace(perf_counter=time.perf_counter, sleep=lambda s: None))


def study(project: Path, name: str, *more: str) -> int:
    return main(["study", name, str(project), "--option", "households=200", *more])


@pytest.fixture()
def copy(city, tmp_path, monkeypatch) -> Path:
    """A copy of the project to change, whose studies make their runs in this process."""
    here(monkeypatch)
    return Path(shutil.copytree(city, tmp_path / "city"))


def of_run(folder: Path, name: str) -> pl.DataFrame:
    """tour_mode and the share it has among the tours of poorer households outside the centre, by hand."""
    run = load(folder / "runs" / name)
    homes = run.view("households").join(run.view("zones"), left_on="home_zone", right_on="zone_id")
    homes = homes.filter(pl.col("income") < 60000, pl.col("is_cbd") == 0)
    persons = run.view("persons").filter(pl.col("household").is_in(homes["hh_id"].implode()))
    tours = run.view("tours").filter(pl.col("person").is_in(persons["person_id"].implode()))
    return tours.group_by("tour_mode").agg(share=pl.len() / tours.height)


def share(of: pl.DataFrame, mode: str) -> float:
    return sum(of.filter(tour_mode=mode)["share"])


@pytest.mark.slow
@shares_the_studies
def test_a_studys_side_has_the_range_of_its_draws_and_a_scenarios_that_of_its_change(city):
    own, short = studies.sides(city / "runs" / "limits", LOW)
    assert (own.name, own.scenario, own.draws, own.note) == ("limits", None, 4, "")
    assert (short.name, short.scenario, short.draws) == ("limits: short", "short", 4)
    whole = city / "runs" / "whole"  # the same draws, with their rows
    base, changed = ([of_run(whole, f"{s}_{k:03d}") for k in range(5)] for s in ("base", "short"))
    modes = {m for of in base for m in of["tour_mode"]}
    assert "walk" in modes and set(own.ranges["tour_mode"]["tour_mode"]) == modes
    for mode, low, high in short.of_value["tour_mode"].iter_rows():  # and a scenario's value has one too
        draws = [share(r, mode) for r in changed[1:]]
        assert (low, high) == pytest.approx((min(draws), max(draws)), abs=1e-12)
    for side, runs in ((own, base), (short, changed)):
        table = side.tables["tour_mode"]
        for mode, value in table.frame.select("tour_mode", "share").iter_rows():
            assert value == pytest.approx(share(runs[0], mode))
        for mode, low, high, _ in side.ranges["tour_mode"].iter_rows():
            draws = [share(r, mode) - (0 if side is own else share(b, mode)) for r, b in zip(runs[1:], base[1:])]
            assert (low, high) == pytest.approx((min(draws), max(draws)), abs=1e-12)


@pytest.mark.slow
@shares_the_studies
def test_the_nests_of_a_model_have_ranges_of_their_own(city):
    own, short = studies.sides(city / "runs" / "limits", {})
    groups, table = own.tables["tour_mode/groups"], own.tables["tour_mode"]
    assert groups.frame.columns == ["group", "count", "share"] and groups.frame["group"].to_list() == ["auto", "pt"]
    pt = ["train", "bus", "ferry"]
    assert groups.frame.filter(group="pt")["share"][0] == pytest.approx(
        table.frame.filter(pl.col("tour_mode").is_in(pt))["share"].sum()
    )

    def transit(name: str) -> float:
        tours = load(city / "runs" / "whole" / "runs" / name).view("tours")
        return tours["tour_mode"].is_in(pt).mean()

    draws = [(transit(f"base_{k:03d}"), transit(f"short_{k:03d}")) for k in range(1, 5)]
    low, high = own.ranges["tour_mode/groups"].filter(group="pt").select("low", "high").row(0)
    assert (low, high) == pytest.approx((min(b for b, _ in draws), max(b for b, _ in draws)))
    low, high = short.ranges["tour_mode/groups"].filter(group="pt").select("low", "high").row(0)
    assert (low, high) == pytest.approx((min(s - b for b, s in draws), max(s - b for b, s in draws)))


@pytest.mark.slow
@shares_the_studies
def test_for_everyone_the_ranges_are_those_of_the_studys_own_files(city):
    own, short = studies.sides(city / "runs" / "limits", {})
    written = pl.read_csv(city / "runs" / "limits" / "ranges" / "tour_periods.csv").filter(value="share")
    for side, name in ((own, "base"), (short, "short beside base")):
        want = written.filter(scenario=name).select("purpose", "period", "low", "high", "moved_by")
        assert_frame_equal(side.ranges["tour_periods"], want, check_row_order=False, abs_tol=1e-3)
    assert own.ranges["tours_a_household"].columns == ["low", "high", "moved_by"]  # one row, without a name


def assert_same_sides(some: list[studies.Side], others: list[studies.Side]) -> None:
    for a, b in zip(some, others, strict=True):
        assert (a.scenario, a.draws, a.note) == (b.scenario, b.draws, b.note)
        assert list(a.tables) == list(b.tables) and list(a.ranges) == list(b.ranges)
        for name, table in a.tables.items():
            assert_frame_equal(table.frame, b.tables[name].frame)
            assert (table.rows, table.narrowed) == (b.tables[name].rows, b.tables[name].narrowed)
        for name, df in a.ranges.items():
            assert_frame_equal(df, b.ranges[name], check_row_order=False)


@pytest.mark.slow
@shares_the_studies
def test_a_study_that_keeps_its_runs_answers_any_filter_and_the_same(city):
    limits, whole = city / "runs" / "limits", city / "runs" / "whole"
    assert not results_only_runs.left(whole / "runs" / "base_001") and results_only_runs.left(
        limits / "runs" / "base_001"
    )
    for filters in ({}, *results_only_runs.filters_of(limits / "runs" / "base_001").values()):
        assert_same_sides(studies.sides(limits, filters), studies.sides(whole, filters))
    old = {"persons": "age > 40"}
    assert studies.sides(whole, old)[0].tables["tour_mode"].rows > 0
    with pytest.raises(
        studies.NeedsSaving, match="save these filters as a segment, then `choicegraph study limits --ag"
    ):
        studies.sides(limits, old)


@pytest.mark.slow
@shares_the_studies
def test_a_studys_sides_are_kept_until_its_runs_change(copy, monkeypatch, capsys):
    folder = copy / "runs" / "limits"
    first = studies.sides(folder, LOW)
    with monkeypatch.context() as patch:
        patch.setattr(studies, "_worked_out", None)
        assert_same_sides(studies.sides(folder, LOW), first)
    assert study(copy, "limits", "--runs", "5") == 0
    assert [side.draws for side in studies.sides(folder, LOW)] == [5, 5]
    with pytest.raises(SpecError, match="is not a study"):
        studies.sides(folder / "runs" / "base_001", LOW)


@pytest.mark.slow
@shares_the_studies
def test_a_segment_that_changed_since_is_told_from_the_one_the_runs_have(copy, capsys):
    folder, file = copy / "runs" / "limits", copy / "segments.yaml"
    assert [(s["name"], s["runs"]) for s in study_runs.read(folder)["segments"]] == [
        ("low_income", 9), ("mornings", 9), ("slow_roads", 9)
    ]  # fmt: skip
    file.write_text(file.read_text().replace("60000", "50000") + "young: {persons: age < 30}\n")
    now = {"households": LOW["households"].replace("60000", "50000")}
    for filters, name in ((now, "low_income"), ({"persons": "age < 30"}, "young")):
        with pytest.raises(studies.NeedsSaving) as why:
            studies.sides(folder, filters)
        assert str(why.value) == (
            f"limits has no tables for the segment {name}, which was saved or changed after its runs were made: "
            "`choicegraph study limits --again` makes them again with it"
        )
    assert studies.sides(folder, LOW)[0].draws == 4  # what the runs have is still what it says
    # the study carries on, says it, and never puts the two meanings together
    capsys.readouterr()
    assert study(copy, "limits", "--runs", "6") == 0
    out = capsys.readouterr().out
    for name in ("low_income", "young"):
        assert f"note: 9 of the 9 drawn runs that are there have no tables for the segment {name}, which" in out
    assert "segment mornings" not in out
    own, *others = studies.sides(folder, now)
    assert own.draws == 2 and own.note.startswith("2 of its 6 draws were made with this segment") and not others
    assert studies.sides(folder, LOW)[0].draws == 4
    assert studies.sides(folder, results_only_runs.filters_of(folder / "runs" / "base_001")["mornings"])[0].draws == 6
    names = [(s["name"], s["runs"]) for s in study_runs.read(folder)["segments"]]
    assert sorted(names) == [("low_income", 4), ("low_income", 9), ("mornings", 13), ("slow_roads", 13), ("young", 4)]


@pytest.mark.slow
@shares_the_studies
def test_a_study_stops_at_a_segment_that_does_not_work_on_its_first_run(copy, capsys):
    file = copy / "segments.yaml"
    file.write_text(file.read_text() + "words:\n  tours: period == 1\n")
    assert study(copy, "limits", "--runs", "1", "--again") == 1
    out = capsys.readouterr().out
    assert "segments.yaml:9: words: " in out and "put it right and give the same command" in out
    assert study_runs.finished(study_runs.read(copy / "runs" / "limits")) == ["base_000"]
    file.write_text("words:\n  tours: perod == 'AM'\n")
    assert study(copy, "limits", "--plan") == 2 and "'perod'" in capsys.readouterr().err


@pytest.mark.slow
@shares_the_studies
def test_a_study_made_before_its_runs_left_tables_shows_its_summaries(copy):
    folder = copy / "runs" / "limits"
    now = studies.sides(folder, {})
    for path in folder.glob("runs/*/outputs/panels.parquet"):
        path.unlink()
    shutil.rmtree(folder / "panels")
    own, short = studies.sides(folder, {})
    assert set(now[0].tables) - set(own.tables) == {"tour_mode", "tour_mode/groups"}
    assert own.note == (
        "tables of models are missing, as its runs did not keep them; `choicegraph study limits --again` makes runs that do"
    )
    for before, after in zip((own, short), now, strict=True):
        for name, df in before.ranges.items():
            assert_frame_equal(df, after.ranges[name], check_row_order=False, check_dtypes=False)
        for name, table in before.tables.items():
            assert_frame_equal(table.frame, after.tables[name].frame, check_dtypes=False, check_row_order=False)
    with pytest.raises(studies.NeedsSaving, match="has no tables for the segment low_income"):
        studies.sides(folder, LOW)


def test_a_table_a_run_could_not_work_out_leaves_the_draw_out_of_its_range_only(tmp_path, monkeypatch):
    """The ranges of a panel are over the draws that have it."""
    from choicegraph.core.result_tables.index import Table
    from choicegraph.core.result_tables.tables_shown import Panel
    from choicegraph.core.tables.summaries import Summary

    def frame(a: float) -> pl.DataFrame:
        return pl.DataFrame({"mode": ["a", "b"], "count": [a, 10 - a], "share": [a / 10, 1 - a / 10]})

    names, counts = ("always", "often"), [5, 1, 2, 9]
    summaries = {n: Summary(n, "share_of", table="tours", share_of="mode") for n in names}
    panels = {n: Panel(n, "travel", s) for n, s in summaries.items()}
    pieces = {
        n: [
            studies._Piece([k], frame(a).with_columns(pl.lit(k).alias(studies.RUN)))
            for k, a in enumerate(counts)
            if k < last
        ]
        for n, last in zip(names, (4, 3))
    }
    first = {"base": {n: Table(frame(5), 10) for n in names}}
    found = studies._ranges(first, {}, pieces, [("base", k) for k in range(4)], panels, None)[0]["base"]
    assert found["always"].filter(mode="a").select("low", "high").row(0) == (0.1, 0.9)
    assert found["often"].filter(mode="a").select("low", "high").row(0) == (0.1, 0.2)
    assert found["often"]["moved_by"].to_list() == [None, None]
    # nor does a draw in which the filters keep nobody pull a share down to 0
    pieces["always"][1:3] = [studies._Piece([k], frame(0).clear().with_columns(__run=pl.lit(k))) for k in (1, 2)]
    pieces["always"].append(studies._Piece([4], frame(8).with_columns(__run=pl.lit(4))))
    found = studies._ranges(first, {}, pieces, [("base", k) for k in range(5)], panels, None)[0]["base"]
    assert found["always"].filter(mode="a").select("low", "high").row(0) == (0.8, 0.9)


def test_the_range_of_a_share_within_a_group_is_of_the_draws_that_have_somebody_in_it():
    from choicegraph.core.result_tables.index import Table
    from choicegraph.core.result_tables.tables_shown import Panel
    from choicegraph.core.tables.summaries import Summary

    def frame(*rows: tuple) -> pl.DataFrame:
        return pl.DataFrame(rows, schema=["cars", "mode", "count", "share"], orient="row")

    one = (1, "bus", 4, 1.0)
    each = [
        frame(one, (0, "bus", 1, 0.5), (0, "walk", 1, 0.5)),
        frame(one, (0, "bus", 3, 0.75), (0, "walk", 1, 0.25)),
        frame(one, (0, "bus", 2, 1.0)),
        frame(one),
        frame(one),
    ]
    panels = {
        "modes": Panel("modes", "travel", Summary("modes", "share_of", table="tours", share_of="mode", by=("cars",)))
    }
    pieces = {"modes": [studies._Piece([k], df.with_columns(__run=pl.lit(k))) for k, df in enumerate(each)]}
    order = [("base", 0), ("base", 1), ("base", 2), ("base", 3), ("free", 0)]
    first, base = {"base": {"modes": Table(each[0], 6)}, "free": {"modes": Table(each[4], 4)}}, {"free": "base"}
    found, _ = studies._ranges(first, base, pieces, order, panels, None)
    of = {(cars, mode): (low, high) for cars, mode, low, high, _ in found["base"]["modes"].rows()}
    assert of == {(1, "bus"): (1, 1), (0, "bus"): (0.75, 1), (0, "walk"): (0, 0.25)}
    pieces["modes"].append(studies._Piece([5], each[4].with_columns(__run=pl.lit(5))))
    found, _ = studies._ranges(first, base, pieces, [*order, ("free", 1)], panels, None)
    assert found["free"]["modes"].select("cars").to_series().to_list() == [
        1
    ]  # nobody without a car in any of its draws


def test_the_tables_of_a_study_that_are_kept_are_those_of_now_and_few(tmp_path, monkeypatch):
    monkeypatch.setattr(studies, "HELD", 3)
    (tmp_path / "everyone-old.parquet").touch()
    for k in range(5):
        file = tmp_path / f"{k}-now.parquet"
        studies._write(file, [studies.Side("limits", None, 4, {}, {})], "")
        os.utime(file, (k, k if k else 9))  # the first was used again since
    studies._tidy(tmp_path, "now")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["0-now.parquet", "3-now.parquet", "4-now.parquet"]
    assert studies._read(file) == ([studies.Side("limits", None, 4, {}, {})], "")
