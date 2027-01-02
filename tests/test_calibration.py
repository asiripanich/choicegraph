"""Calibration: targets beside summaries, calibrations/<name>/calibration.yaml and `choicegraph calibrate`
(docs/calibration.md)."""

import json
import shutil
import signal
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest
import yaml

import calibration_city
import choicegraph
from calibration_city import CALIBRATION
from choicegraph import SpecError
from choicegraph.cli import main
from choicegraph.core.calibration import calibrate
from choicegraph.core.calibration.solve import (
    Solved,
    SpsaState,
    leeway,
    log_ratio,
    loss,
    measure,
    solve,
    spsa,
)
from choicegraph.core.check.graph import describe
from choicegraph.core.project import Project
from choicegraph.core.saved import runs
from choicegraph.core.settings import calibration, coefficient_rows, fitted_values, parameters
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.core.tables import summaries
from choicegraph.core.tables.summaries import _parse, merge_files, parse_summaries
from choicegraph.core.tables.targets import Target, against, lacking, lines_of, parse_targets, sample_scale
from choicegraph.core.world.skim_catalog import INPUTS_OPTION
from choicegraph.engine import load_coefficients
from choicegraph.ui.calibration_results import view

OPT = ["--option", "households=600"]


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """The test city with targets and the calibration `modes` (calibration_city.py)."""
    return calibration_city.make(tmp_path_factory.mktemp("made") / "city")


@pytest.fixture(scope="module")
def calibrated(made, tmp_path_factory):
    city = shutil.copytree(made, tmp_path_factory.mktemp("calibrated") / "city")
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    return city


@pytest.fixture()
def city(made, tmp_path):
    """A copy of the city for one test."""
    return shutil.copytree(made, tmp_path / "city")


@pytest.fixture()
def done(calibrated, tmp_path):
    """A copy of the city whose calibration has run: its scenario is written and not accepted yet."""
    return shutil.copytree(calibrated, tmp_path / "city")


# ------------------------------------------------------------------ targets
def _summary(body):
    return parse_summaries({"summaries": {"s": body}}, "summaries.yaml")["s"]


def test_a_summary_is_set_beside_its_target_row_by_row(tmp_path):
    s = _summary({"from": "trips", "share_of": "mode"})
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "t.csv").write_text("mode,target,tolerance,note\ncar,0.7,,\nwalk,0.2,10%,few\nbus,0.1,,\n")
    find = lambda rel: tmp_path / rel
    target = parse_targets({"s": {"file": "t.csv", "tolerance": 0.02}}, {"s": s}, find, "summaries.yaml")["s"]
    table = pl.DataFrame({"mode": ["car", "walk"], "count": [75.0, 25.0], "share": [0.75, 0.25]})
    out = against(s, target, table).to_dicts()
    assert [(r["mode"], r["model"], r["target"], r["inside"]) for r in out] == [
        ("car", 0.75, 0.7, False),
        ("walk", 0.25, 0.2, False),
        ("bus", 0.0, 0.1, False),  # a group the run has no rows of is at 0
    ]
    assert [round(r["tolerance"], 6) for r in out] == [0.02, 0.02, 0.02]  # 10% of 0.2 is the row's own
    assert out[0]["gap"] == pytest.approx(0.05) and out[0]["noise"] == pytest.approx((0.75 * 0.25 / 100) ** 0.5)
    assert out[1]["note"] == "few"


@pytest.mark.parametrize(
    "codes, written",
    [
        (["01", "02", "10"], ["01", "02", "10"]),  # a county's number: text that reads as a number
        (["2", "2.5", "1.50"], ["2", "2.5", "1.50"]),
        (["True", "False"], ["True", "False"]),
        ([True, False], ["True", "false"]),
        ([1, 2, 10], ["01", "2.0", "10"]),  # numbers in the run, however the file writes them
        ([1.5, 2.0, 10.0], ["1.50", "2", "10"]),
    ],
)
def test_a_code_that_looks_like_a_number_finds_its_row_as_the_file_has_it(tmp_path, codes, written):
    s = _summary({"from": "trips", "share_of": "mode", "within": ["county"]})
    target = Target("s", tmp_path / "t.csv", tolerance=0.01, relative=False)
    target.file.write_text("county,mode,target\n" + "".join(f"{c},car,0.5\n" for c in written))
    shares = [0.1 * (k + 1) for k in range(len(codes))]
    table = pl.DataFrame({"county": codes, "mode": "car", "count": 1.0, "share": shares})
    out = against(s, target, table)
    assert out["model"].to_list() == shares
    assert not lacking(s, target, table, target.rows(s)).any()
    folder = tmp_path / "outputs" / "travel" / "targets"
    folder.mkdir(parents=True)
    out.write_csv(folder / "s.csv")
    assert f"furthest: {out['county'][0]!s}, car is".lower() in lines_of(tmp_path)[0].lower()


@pytest.mark.parametrize("start", [0, -0.3])
def test_a_target_finds_the_equal_bins_that_its_edges_name(tmp_path, start):
    """Three times 0.1 is 0.30000000000000004 on a computer; a person writes 0.3, or copies what the summary's file has."""
    s = _summary({"from": "trips", "value": "miles", "bins": {"start": start, "width": 0.1}})
    trips = pl.DataFrame({"miles": [start + 0.1 * k + 0.05 for k in range(8)]})
    table = summaries.compute(s, SimpleNamespace(name="p"), lambda summary, name: trips)
    target = Target("s", tmp_path / "t.csv", tolerance=0.01, relative=False)
    edges = [round(start + k / 10, 1) for k in range(10)]
    for lo, hi in ((edges[:-1], edges[1:]), (table["lo"], table["hi"])):
        rows = pl.DataFrame({"lo": lo, "hi": hi}).with_columns(target=0.1)
        rows.write_csv(target.file)
        out = against(s, target, table)
        assert out["model"].to_list() == [0.125] * 8 + [0.0] * (len(rows) - 8)  # nobody is in the bin after the last
        assert out.select("lo", "hi").equals(rows.select("lo", "hi"))  # as the file has them
        assert lacking(s, target, table, rows).tolist() == [False] * 8 + [True] * (len(rows) - 8)


def _rows(tmp_path, csv, summary, **body):
    (tmp_path / "models").mkdir(exist_ok=True)
    (tmp_path / "models" / "t.csv").write_text(csv)
    s = _summary(summary)
    return parse_targets({"s": {"file": "t.csv", "tolerance": 0.01, **body}}, {"s": s}, lambda r: tmp_path / r, "x")[
        "s"
    ].rows(s)


def test_n_gives_a_row_its_sampling_error_and_a_tolerance_no_tighter(tmp_path):
    csv = "mode,target,n,use\ncar,0.9,100,\nbike,0.1,100,no\nboat,0,100,yes\n"
    shares = {"from": "trips", "share_of": "mode"}
    rows = _rows(tmp_path, csv, shares)
    assert rows["error"].to_list() == [pytest.approx(0.03 / 0.9), pytest.approx(0.3), None]  # no share of a 0
    assert rows["tolerance"].to_list()[:2] == [pytest.approx(0.06), pytest.approx(0.06)]  # two errors
    assert rows["tolerance"][2] == pytest.approx(0.0199, abs=1e-4)  # none of 100 seen is not 0 for certain
    assert rows["asked"].to_list() == [0.01] * 3 and rows["use"].to_list() == [True, False, True]
    assert _rows(tmp_path, csv, shares, widen=False)["tolerance"].to_list() == [0.01] * 3
    # a row's own tolerance is kept, and a row with no n has no error
    own = _rows(tmp_path, "mode,target,tolerance,n\ncar,0.5,0.002,100\nbike,0.1,,\n", shares)
    assert own["tolerance"].to_list() == [0.002, 0.01] and own["error"].to_list() == [pytest.approx(0.1), None]
    # a count's error is one over the root of what was counted; a mean's is not known from n
    counts = _rows(tmp_path, "mode,target,n\ncar,5000,100\n", {"from": "trips", "stat": "count", "by": ["mode"]})
    assert counts["error"].to_list() == [pytest.approx(0.1)] and counts["tolerance"].to_list() == [pytest.approx(1000)]
    means = _rows(tmp_path, "target,n\n3.5,4\n", {"from": "trips", "value": "x", "stat": "mean"})
    assert means["error"].to_list() == [None] and means["tolerance"].to_list() == [0.01]


def test_a_target_that_cannot_be_read_says_why(tmp_path):
    good, shares = "mode,target\ncar,0.5\n", {"from": "trips", "share_of": "mode"}
    for csv, body, problem in [
        (good, {"tolerance": None}, "needs tolerance:"),
        (good, {"file": "none.csv"}, "no file models/none.csv"),
        (good, {"tolerance": 0}, "tolerance: is above 0"),
        (good, {"weight": 2}, "unknown keys"),
        ("mode,target,n\ncar,0.5,many\n", {}, "n: is the number of observations"),
        ("mode,target,n\ncar,0.5,0\n", {}, "n: is above 0"),
        ("mode,target,n\ncar,0.5,40\nbike,0.1,8\n", {}, "one number for all the shares"),
        ("mode,target,use\ncar,0.5,maybe\n", {}, "use: is yes or no"),
        (good, {"warn": "25%"}, "is two errors"),
        (good, {"warn": ["50%", "25%"]}, "is two errors"),
        (good, {"widen": "no"}, "widen: is true"),
    ]:
        with pytest.raises(SpecError, match=problem):
            _rows(tmp_path, csv, shares, **body)
    with pytest.raises(SpecError, match="there is no summary other"):
        parse_targets({"other": {"file": "t.csv", "tolerance": 1}}, {}, lambda rel: tmp_path / rel, "x")


def test_a_row_with_few_observations_is_warned_of_and_one_not_used_is_only_shown(city, capsys):
    """The target of bike is far off and has few observations behind it; the modeler takes it out in the CSV."""
    file = city / "packages" / "travel" / "models" / "targets" / "mode_shares.csv"
    good = pl.read_csv(file)
    wrong = pl.when(pl.col("tour_mode") == "bike").then(0.001).otherwise("target")
    good.with_columns(target=wrong, n=pl.lit(9000)).write_csv(file)
    check = ["check", str(city), "--calibration", "modes"]
    assert main(check) == 0
    out = capsys.readouterr().out
    assert "warning: mode_shares: 1 of" in out and "bike (9 observations, error 33%)" in out
    assert "write no under a use column of mode_shares.csv" in out and "rows (n 9,000" in out
    pl.read_csv(file).with_columns(
        use=pl.when(pl.col("tour_mode") == "bike").then(pl.lit("no")).otherwise(pl.lit("yes"))
    ).write_csv(file)
    assert main(check) == 0
    assert "warning:" not in capsys.readouterr().out
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "; 1 not used)" in out and "every calibrated target row is inside" in out
    kept = city / "runs" / "modes"
    off = dict(pl.read_csv(kept / "calibration" / "shifts.csv").select("shift", "could_be_off").iter_rows())
    assert off["asc {bike}"] > 0.12  # 0.08 if its own row, which is not used, held it too
    rows = {r["row"]: r for r in pl.read_csv(kept / "calibration" / "targets.csv").iter_rows(named=True)}
    assert rows["bike"]["use"] == "no" and rows["bike"]["objective"] is False and not rows["bike"]["inside"]
    assert all(r["inside"] and r["objective"] for name, r in rows.items() if name != "bike")
    beside = pl.read_csv(kept / "outputs" / "travel" / "targets" / "mode_shares.csv")
    assert {"asked", "n", "error", "use"} <= set(beside.columns)
    assert "(1 more not used)" in "".join(lines_of(kept))
    page = (kept / "calibration" / "report.html").read_text(encoding="utf-8")
    assert ">9,000<" in page and "Few observations" not in page


def test_a_shift_that_only_few_observations_hold_is_named(city, capsys):
    """A constant of its own for each income group: the poor group's rows have few observations behind them."""
    folder = city / "calibrations" / "groups"
    folder.mkdir()
    assert main(["run", str(city), *OPT, "-q", "--no-compile"]) == 0
    shares = pl.read_csv(city / "runs" / "base" / "outputs" / "travel" / "summaries" / "modes_by_income.csv")
    shares = shares.select("income_group", "tour_mode", target="share")
    rare = pl.when(pl.col("tour_mode").is_in(["bus", "bike"]))
    moved = shares.with_columns(target=rare.then(0.6 * pl.col("target")).otherwise("target"))
    moved.with_columns(n=pl.when(pl.col("income_group") == "low").then(30).otherwise(9000)).write_csv(
        folder / "modes.csv"
    )
    (folder / "calibration.yaml").write_text(
        "targets:\n  by_income: {summary: {from: tours, share_of: tour_mode, within: [income_group]}, "
        "file: modes.csv, tolerance: 0.005}\n"
        'parameters:\n  - {rows: {tour_mode: "asc[low/bus]"}, name: low bus}\n'
        '  - {rows: {tour_mode: "asc[high/bike]"}, name: high bike}\n'
    )
    assert main(["calibrate", "groups", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "warning: the shift low bus rests on few observations: by_income low, bus" in out
    assert "the shift high bike rests" not in out
    assert "Few observations" in (city / "runs" / "groups" / "calibration" / "report.html").read_text(encoding="utf-8")


def test_check_checks_a_targets_file_against_its_summary(city, capsys):
    assert describe(city).problems == []
    file = city / "packages" / "travel" / "models" / "targets" / "mode_shares.csv"
    file.write_text("mode,target\ntrain,0.4\n")
    assert any("has the columns tour_mode, target" in p for p in describe(city).problems)
    file.write_text("tour_mode,target\ntrain,0.8\nbus,0.4\n")
    assert any("add up to at most 1" in p for p in describe(city).problems)
    file.write_text("tour_mode,target,use\ntrain,0.4,no\n")
    assert main(["check", str(city), "--calibration", "modes"]) == 1
    assert "every row of its targets says use: no" in "".join(capsys.readouterr())


def test_summaries_and_targets_of_a_project_and_its_parent_merge_by_name():
    parent = {"summaries": {"a": {"from": "t", "stat": "count"}, "b": {"from": "t", "stat": "count"}}}
    parent["targets"] = {"a": {"file": "a.csv", "tolerance": 1}, "b": {"file": "b.csv", "tolerance": 1}}
    child = {
        "summaries": {"c": {"from": "t", "stat": "count"}, "b": None},
        "targets": {"a": {"file": "mine.csv", "tolerance": 2}},
    }
    merged = merge_files([("child", child), ("parent", parent)])
    assert list(merged["summaries"]) == ["a", "c"]  # b: null takes the parent's away, and its target with it
    assert merged["targets"] == {"a": {"file": "mine.csv", "tolerance": 2}}
    origins: dict = {}
    none = merge_files([("child", {"summaries": {}}), ("parent", parent)], origins)
    assert none == {"summaries": {}, "targets": {}} and origins == {}  # written empty: none of the parent's
    mine = {"summaries": {}, "targets": {}}
    assert (
        merge_files([("child", {"summaries": {"c": {"from": "t", "stat": "count"}}, "targets": {}}), ("p", parent)])[
            "targets"
        ]
        == mine["targets"]
    )
    assert merge_files([("child", {"summaries": None}), ("parent", parent)])["summaries"].keys() == {"a", "b"}


def _child_without_tour_mode(city: Path, tmp_path: Path, summaries: str | None = None) -> Path:
    """A project that extends the city and keeps its mode choice from writing tours.tour_mode, which three of the
    city's summaries read."""
    child = tmp_path / "child"
    child.mkdir()
    steps = {"travel.tour_mode": {"as": None}}  # the mode choice runs, and writes no column
    (child / "project.yaml").write_text(yaml.safe_dump({"extends": str(city), "steps": steps}))
    if summaries is not None:
        (child / "packages" / "travel" / "models").mkdir(parents=True)
        (child / "packages" / "travel" / "models" / "summaries.yaml").write_text(summaries)
    return child


def test_a_parents_summary_a_shorter_child_cannot_work_out_is_left_out_with_a_note(city, tmp_path, capsys):
    child = _child_without_tour_mode(city, tmp_path)
    g = describe(child)
    assert g.problems == []
    assert set(g.dropped["travel"]) == {"mode_shares", "modes_by_income", "cost_by_mode"}
    assert any(
        "summaries.mode_shares, from the project this one extends, is left out of this run" in n for n in g.notes
    )
    assert main(["run", str(child), *OPT, "-q", "--no-compile"]) == 0
    assert "summaries: travel.mode_shares, from the project this one extends, is left out" in capsys.readouterr().out
    run = child / "runs" / "base"
    assert sorted(p.stem for p in (run / "outputs" / "travel" / "summaries").glob("*.csv")) == [
        "household_income",
        "tour_count",
        "tour_periods",
    ]
    kept = yaml.safe_load((run / "config" / "packages" / "travel" / "models" / "summaries.yaml").read_text())
    assert "mode_shares" not in kept["summaries"] and not kept.get("targets")  # its target went with it
    assert describe(city).dropped == {}  # the parent's own summaries are its own: never left out


def test_a_childs_own_summary_or_target_the_run_cannot_work_out_still_stops_check(city, tmp_path):
    child = _child_without_tour_mode(city, tmp_path, "summaries:\n  my_modes: {from: tours, share_of: tour_mode}\n")
    assert any("summaries.my_modes: reads tours.tour_mode" in p for p in describe(child).problems)
    (child / "packages" / "travel" / "models" / "targets").mkdir()
    (child / "packages" / "travel" / "models" / "targets" / "m.csv").write_text("tour_mode,target\ncar,0.5\n")
    target = "targets:\n  mode_shares: {file: targets/m.csv, tolerance: 0.1}\n"
    (child / "packages" / "travel" / "models" / "summaries.yaml").write_text(target)
    problems = describe(child).problems
    assert any("targets.mode_shares: its summary, from the project this one extends, cannot be" in p for p in problems)


def test_summaries_written_empty_take_none_of_the_parents(city, tmp_path):
    child = _child_without_tour_mode(city, tmp_path, "summaries: {}\n")
    g = describe(child)
    assert g.problems == [] and g.dropped == {}
    assert ProjectDecl.load(child).load_package("travel").summaries == {}


def test_check_warns_when_a_child_writes_again_a_summary_a_parents_python_summary_takes(city, tmp_path):
    travel = city / "packages" / "travel"
    (travel / "summaries.py").write_text("def per(tour_count):\n    return tour_count\n")
    file = travel / "models" / "summaries.yaml"
    raw = yaml.safe_load(file.read_text())
    raw["summaries"]["per"] = {"python": "summaries.per", "summaries": ["tour_count"]}
    file.write_text(yaml.safe_dump(raw))
    assert describe(city).problems == [] and not any("writes again" in n for n in describe(city).notes)
    child = tmp_path / "child"
    (child / "packages" / "travel" / "models").mkdir(parents=True)
    (child / "project.yaml").write_text(yaml.safe_dump({"extends": str(city)}))
    (child / "packages" / "travel" / "models" / "summaries.yaml").write_text(
        "summaries:\n  tour_count: {from: tours, stat: count, by: [purpose]}\n"
    )
    g = describe(child)
    assert g.problems == []
    assert any(
        "summaries.per: this summary, from the project this one extends, takes tour_count, which this project's" in n
        for n in g.notes
    )


def test_a_run_of_a_child_with_a_target_of_its_own_writes_each_summary_beside_its_target(city, tmp_path, capsys):
    child = tmp_path / "child"
    models = child / "packages" / "travel" / "models"
    (models / "targets").mkdir(parents=True)
    (child / "project.yaml").write_text(yaml.safe_dump({"extends": str(city)}))
    (models / "targets" / "periods.csv").write_text("purpose,period,target\nwork,am,0.5\n")
    (models / "summaries.yaml").write_text("targets:\n  tour_periods: {file: targets/periods.csv, tolerance: 5%}\n")
    pkg = ProjectDecl.load(child).declarations(["travel"]).packages["travel"]
    assert set(pkg.targets) == {"mode_shares", "tour_periods"} and "tour_count" in pkg.summaries
    assert pkg.targets["tour_periods"].relative and pkg.targets["tour_periods"].file.parent == models / "targets"
    assert main(["run", str(child), *OPT, "-q", "--no-compile"]) == 0
    assert "targets: mode_shares: " in capsys.readouterr().out
    run = child / "runs" / "base"
    table = pl.read_csv(run / "outputs" / "travel" / "targets" / "mode_shares.csv")
    assert table.columns == ["tour_mode", "model", "target", "gap", "tolerance", "inside", "noise"]
    shares = pl.read_csv(run / "outputs" / "travel" / "summaries" / "mode_shares.csv")
    assert dict(zip(table["tour_mode"], table["model"])) == dict(zip(shares["tour_mode"], shares["share"]))
    assert not table["inside"].all()  # the project is not calibrated yet
    kept = yaml.safe_load((run / "config" / "packages" / "travel" / "models" / "summaries.yaml").read_text())
    assert set(kept["targets"]) == {"mode_shares", "tour_periods"}  # the run's own copy holds both files' entries


# ------------------------------------------------------------------ the calibration file
def test_a_calibration_file_is_read_and_its_mistakes_named(city):
    cal = calibration.read(ProjectDecl.load(city).chain, "modes")
    assert [g.name for g in cal.targets] == ["mode_shares"] and cal.models == ["tour_mode"]
    assert cal.label == "calibrations/modes/calibration.yaml" and cal.through is None
    entry = cal.parameters[0]
    assert (entry.group, entry.lo, entry.hi, entry.bounds, entry.keep_sign) == (("alt",), -2.0, 2.0, None, False)
    with pytest.raises(SpecError, match="the project has no calibrations/mode/calibration.yaml; closest: modes"):
        calibration.read(ProjectDecl.load(city).chain, "mode")
    good = yaml.safe_load(CALIBRATION)
    rows = {"rows": {"tour_mode": "asc"}}
    for change, problem in [
        ({"targets": []}, "needs targets:"),
        ({"targets": {"mode_shares": {"objective": False}}}, "there is nothing to calibrate"),
        ({"parameters": []}, "needs parameters:"),
        ({"watch": ["mode_shares"]}, "under targets: and watch:"),
        ({"passes": 0}, "passes: is a whole number"),
        ({"match": ["mode_shares"]}, "no key 'match'"),
        ({"run": {"until": "tour_mode"}}, "run: takes through:"),
        ({"parameters": [{**rows, "move": [1, 2]}]}, r"move: is \[lowest, highest\] around 0"),
        ({"parameters": [{**rows, "bounds": [2, 1]}]}, "bounds: the lowest is below the highest"),
        ({"parameters": [{**rows, "keep_sign": "yes"}]}, "keep_sign: is true or false"),
        ({"parameters": [{**rows, "group": "zone"}]}, "group: is one .* or one or more of name, index, alt"),
        ({"parameters": [{**rows, "per": "alt"}]}, "unknown key 'per'"),
        ({"parameters": [{"rows": {"tour_mode": "asc[low"}}]}, "is not a row pattern"),
        ({"parameters": [{"rows": {"tour_mode": {"re": "asc[("}}}]}, "is not a regular expression"),
        ({"targets": {"x": {"summary": {"from": "tours", "share_of": "tour_mode"}}}}, "needs file:"),
        ({"targets": {"x": {"file": "x.csv"}}}, "needs tolerance:"),
        ({"targets": {"mode_shares": {"tolerance": 0.1}}}, "tolerance: goes with file:"),
        ({"targets": {"mode_shares": {"loss": "cubed"}}}, "loss: is squared or absolute"),
        ({"targets": {"mode_shares": {"wieght": 2}}}, "did you mean 'weight'"),
    ]:
        with pytest.raises(SpecError, match=problem):
            calibration.parse({**good, **change}, "modes", city / "calibrations" / "modes" / "calibration.yaml")
    run = calibration.parse(
        {**good, "run": {"through": "tour_mode", "flow": "once"}}, "modes", city / "calibrations" / "modes" / "c.yaml"
    )
    assert (run.through, run.flow) == ("tour_mode", "once")


def _shifts(city, entries):
    cal = calibration.parse(
        {"targets": ["mode_shares"], "parameters": entries}, "x", city / "calibrations" / "x" / "calibration.yaml"
    )
    light = Project(ProjectDecl.load(city), None, build=False)
    table = light._compiled(light._step("tour_mode")[1])[1].coefficients
    return parameters.groups(cal.parameters, {"tour_mode": table})


def test_row_patterns_pick_cells_of_the_csv_and_group_splits_them_into_shifts(city):
    found, _ = _shifts(city, [{"rows": {"tour_mode": "asc[*/train|bike]"}, "group": "alt", "name": "asc"}])
    assert [(s.name, [(c.index, c.alt, c.value) for c in s.cells]) for s in found] == [
        ("asc {train}", [("low", "train", 0.1), ("*", "train", -0.2)]),
        ("asc {bike}", [("*", "bike", -2.5), ("high", "bike", -3.0)]),
    ]
    one, _ = _shifts(city, [{"rows": {"tour_mode": ["b_cost", "wtp_ivt[bus]"]}}])
    assert len(one) == 1 and [c.name for c in one[0].cells] == ["b_cost", "wtp_ivt"]
    each, _ = _shifts(city, [{"rows": {"tour_mode": "asc[*/train|bike]"}, "group": "each", "name": "asc"}])
    assert [len(s.cells) for s in each] == [1, 1, 1, 1]  # a shift for every cell
    # an expression picks cells as the spec reads them
    regex = {"re": r"^asc\[.*/(train|bike)\]$"}
    by_regex, _ = _shifts(city, [{"rows": {"tour_mode": regex}, "group": "alt", "name": "asc"}])
    assert [s.cells for s in by_regex] == [s.cells for s in found]
    mixed, _ = _shifts(city, [{"rows": {"tour_mode": ["b_cost", {"re": "^wtp_ivt"}]}}])
    assert {c.name for c in mixed[0].cells} == {"b_cost", "wtp_ivt"}
    rows = parameters.rows(found, [0.5, 0.0])["tour_mode"]  # a shift at 0 changes nothing
    assert rows.to_dicts() == [
        {"name": "asc", "index": "low/train", "value": 0.6},
        {"name": "asc", "index": "*/train", "value": 0.3},
    ]
    for entries, problem in [
        ([{"rows": {"tour_mode": "asc[*/tram]"}}], "is no cell of its coefficients file"),
        ([{"rows": {"tour_mode": {"re": "^asc.*tram"}}}], "An expression is searched for in a cell written"),
        ([{"rows": {"tour_mod": "asc"}}], "the run has no model tour_mod .*closest: tour_mode"),
        ([{"rows": {"tour_mode": "asc"}}, {"rows": {"tour_mode": "asc[low/bus]"}, "name": "b"}], "is in two groups"),
    ]:
        with pytest.raises(SpecError, match=problem):
            _shifts(city, entries)


def test_bounds_and_keep_sign_cut_how_far_a_shift_may_move(city):
    rows = {"rows": {"tour_mode": "asc[*/train|bike]"}, "group": "alt", "name": "asc"}
    # train's cells are 0.1 and -0.2, bike's -2.5 and -3.0
    found, _ = _shifts(city, [{**rows, "move": [-2, 2], "bounds": [-3.5, 0.5]}])
    assert [(round(s.lo, 6), round(s.hi, 6)) for s in found] == [(-2.0, 0.4), (-0.5, 2.0)]
    signed, notes = _shifts(city, [{**rows, "move": [-2, 2], "keep_sign": True}])
    assert [(round(s.lo, 6), round(s.hi, 6)) for s in signed] == [(-0.1, 0.2), (-2.0, 2.0)] and notes == []
    open_end, _ = _shifts(city, [{**rows, "bounds": [None, 0.5]}])
    assert [(s.lo, round(s.hi, 6)) for s in open_end] == [(-5.0, 0.4), (-5.0, 3.0)]
    with pytest.raises(SpecError, match=r"tour_mode: asc\[low/train\] is 0.1 in its file, outside bounds: \[-5, 0\]"):
        _shifts(city, [{**rows, "bounds": [-5, 0]}])
    stuck, notes = _shifts(city, [{"rows": {"tour_mode": "asc[low/train]"}, "bounds": [0.1, 0.1 + 1e-9]}])
    assert "cannot move" in notes[0]
    table = calibration.table(found, lambda c: "packages/travel/models/tour_mode.csv", {"asc {train}": ["x"]})
    assert table.columns[:4] == ["shift", "group", "model", "file"] and table.height == 4
    first = table.row(0, named=True)
    assert (first["group"], first["value"], first["move_highest"], first["bound_highest"]) == ("alt", 0.1, 0.4, 0.5)
    assert first["targets"] == "x" and table["targets"].to_list()[2:] == ["", ""]


# ------------------------------------------------------------------ the solve
def test_the_solve_finds_shifts_that_meet_shares_and_stops_at_limits():
    rng = np.random.default_rng(0)
    utilities, group = rng.normal(size=(4000, 5)) * 1.5, rng.integers(0, 2, 4000)

    def shares(x):
        v = utilities.copy()
        v[:, 1:] += x[:4]
        v[group == 1, 2] += x[4]
        p = np.exp(v)
        p /= p.sum(1, keepdims=True)
        return np.concatenate([p.mean(0), [p[group == 1, 2].mean()]])

    truth = np.array([0.8, -1.2, 0.5, 1.5, 0.7])
    wide = np.full(5, 5.0)
    found = solve(shares, np.zeros(5), -wide, wide, shares(truth), np.full(6, 0.005))
    assert found.reason == "inside" and found.calls < 20
    assert np.abs(found.x - truth).max() < 0.05 and np.abs(found.values - shares(truth)).max() < 0.005
    held = solve(shares, np.zeros(5), -np.ones(5), np.ones(5), shares(truth), np.full(6, 0.005))
    assert held.reason == "limits" and held.x.max() == 1.0 and held.x.min() == -1.0


@pytest.mark.parametrize("seed, least", [(11, 42.6), (5, 2.3)])
def test_a_solve_that_ends_at_limits_leaves_no_shift_that_would_still_help(seed, least):
    """In the first a shift held at a limit has to be let go again, as the others pull it back once they have moved. In
    the second the table that the moves corrected says too early that nothing helps any more."""
    rng = np.random.default_rng(seed)
    utilities = rng.normal(size=(200, 6)) + 1.5 * rng.normal(size=6)
    p = lambda x: np.exp(utilities + np.append(0.0, x))
    shares = lambda x: (p(x) / p(x).sum(1, keepdims=True)).mean(0)
    target, tolerance, one = shares(rng.normal(size=5)), np.full(6, 0.01), np.ones(5)
    far = lambda x: loss(shares(x) - target, tolerance, np.ones(6))
    found = solve(shares, np.zeros(5), -one, one, target, tolerance)
    assert found.reason == "limits" and far(found.x) < least
    nudged = [np.clip(found.x + h * np.eye(5)[k], -one, one) for k in range(5) for h in (-0.05, 0.05)]
    assert min(far(x) for x in nudged) > 0.999 * far(found.x)


def test_the_solve_has_its_moves_left_after_measuring_more_shifts_than_it_has_calls():
    """max_calls: is what the moves may take; the table's one call a shift is not of them."""
    n = 80
    rng = np.random.default_rng(1)
    effect = np.eye(n) + 0.1 * rng.normal(size=(n, n)) / n**0.5
    truth = rng.uniform(-1, 1, n)
    values = lambda x: effect @ np.tanh(x / 2)
    limits = np.full(n, 5.0)
    found = solve(values, np.zeros(n), -limits, limits, values(truth), np.full(n, 0.01))
    assert found.reason == "inside" and np.abs(found.x - truth).max() < 0.05
    assert n < found.calls < n + 60
    short = solve(values, np.zeros(n), -limits, limits, values(truth), np.full(n, 0.01), max_calls=1)
    assert short.reason == "calls" and short.calls == 1 + n + 1  # where it starts, the table, one move
    # nor are the calls that measure again, where the table it was given shows no move
    nothing = np.zeros((n, n))
    again = solve(values, np.zeros(n), -limits, limits, values(truth), np.full(n, 0.01), table=nothing, max_calls=20)
    assert again.reason == "inside" and again.calls > n


def test_an_absolute_loss_lets_one_value_that_cannot_be_met_stay_far():
    # three values answer one shift alike; the third's target is one no shift reaches together with the others
    values = lambda x: np.array([x[0], x[0], x[0]])
    target, tolerance, weight = np.array([1.0, 1.0, 3.0]), np.full(3, 0.1), np.ones(3)
    args = (values, np.zeros(1), np.array([-5.0]), np.array([5.0]), target, tolerance)
    squared = solve(*args)
    absolute = solve(*args, absolute=np.ones(3, bool))
    assert squared.x[0] == pytest.approx(5 / 3, abs=0.02)  # the mean: the far value pulls by its square
    assert absolute.x[0] == pytest.approx(1.0, abs=0.05)  # the median: it pulls no harder than a near one
    assert loss(np.array([0.2, -0.1]), np.full(2, 0.1), weight[:2]) == pytest.approx(5.0)
    assert loss(np.array([0.2, -0.1]), np.full(2, 0.1), weight[:2], np.array([True, False])) == pytest.approx(3.0)


def _by_minutes(choosers=4000):
    """A logit of three modes: shares of all and of the far half, moved by a coefficient of minutes and two constants."""
    rng = np.random.default_rng(3)
    minutes = rng.uniform(5, 90, (choosers, 3)) * np.array([1.0, 1.6, 2.2])
    far = minutes[:, 0] > 45

    def values(x):
        v = -0.03 * minutes + x[0] * minutes + np.array([0.0, x[1], x[2]])
        p = np.exp(v - v.max(1, keepdims=True))
        p /= p.sum(1, keepdims=True)
        return np.concatenate([p[far].mean(0), p[~far].mean(0)])

    return values


def test_the_table_is_measured_within_the_limits_by_a_nudge_small_enough_for_a_coefficient_of_minutes():
    values, seen = _by_minutes(), []
    lo, hi = np.array([-0.012, -2.0, 0.0]), np.array([0.0004, 2.0, 0.0])

    def f(x):
        seen.append(x)
        return values(x)

    x = np.array([0.0002, 2.0, 0.0])  # hardly room to go up, at its upper limit, and one that cannot move
    table = measure(f, x, values(x), lo, hi)
    assert len(seen) == 2 and all((lo <= p).all() and (p <= hi).all() for p in seen)
    exact = (values(x + [1e-6, 0, 0]) - values(x - [1e-6, 0, 0])) / 2e-6
    assert np.allclose(table[:, 0], exact, rtol=0.01, atol=0.1) and not table[:, 2].any()


def test_the_solve_measures_again_before_it_says_that_nothing_helps():
    """From a table that has the slope of one shift wrong, the solve sees no move that helps, though there is one."""
    values = _by_minutes()
    lo, hi = np.array([-0.02, -3.0, -3.0]), np.array([0.02, 3.0, 3.0])
    target, tolerance = values(np.array([0.006, 0.8, -0.5])), np.full(6, 0.002)
    start = np.zeros(3)
    wrong = np.zeros((6, 3))  # as if no shift did anything
    found = solve(values, start, lo, hi, target, tolerance, table=wrong)
    assert found.reason == "inside" and np.abs((found.values - target) / tolerance).max() <= 0.25
    # targets that cannot all be met: it stops where the slope of the loss is 0 along every shift, not before
    apart = target + np.array([0.03, -0.03, 0.0, 0.0, 0.03, -0.03])
    found = solve(values, start, lo, hi, apart, tolerance)
    assert found.reason == "settled"
    slopes = measure(values, found.x, found.values, lo, hi) / tolerance[:, None]
    step = np.linalg.lstsq(slopes, (apart - found.values) / tolerance, rcond=None)[0]
    left = loss(found.values - apart, tolerance, np.ones(6))
    assert loss(values(found.x + step) - apart, tolerance, np.ones(6)) > 0.99 * left


def test_the_solve_takes_the_shifts_with_every_value_inside_where_the_nearest_leave_one_outside():
    """Three values want the shift at 0 and one wants it at 1.8: at 0.45 they are nearest, and from 0.8 to 1 all inside."""
    seen = []

    def values(x):
        seen.append(x.copy())
        return np.tanh(np.repeat(x[:1], 4) / 10) * 10

    ones = np.ones(4)
    inside = solve(values, [0.0], [-5.0], [5.0], [0.0, 0.0, 0.0, 1.8], ones)
    assert inside.reason == "inside" and 0.8 <= inside.x[0] <= 1.0
    # no shift has them all inside: the nearest is kept, and the table says so without a call
    seen.clear()
    apart = solve(values, [0.0], [-5.0], [5.0], [0.0, 0.0, 0.0, 2.4], ones)
    assert apart.reason == "settled" and apart.x[0] == pytest.approx(0.6, abs=0.01)
    assert max(x[0] for x in seen) < 0.7
    # one row is found its place beside three that weigh 50 times as much, and beside a hundred
    for others, heavy in ((3, 50.0), (100, 1.0)):
        many = lambda x, n=others + 1: np.repeat(x[:1], n)
        aim, weight = np.append(np.zeros(others), 1.5), np.append(np.full(others, heavy), 1.0)
        far_out = solve(many, [0.0], [-5.0], [5.0], aim, np.ones(others + 1), weight=weight)
        assert far_out.reason == "inside" and 0.5 <= far_out.x[0] <= 0.6
    # nor is a limit passed, or a value with no weight waited for
    assert solve(values, [0.0], [-5.0], [0.7], [0.0, 0.0, 0.0, 1.8], ones).x[0] == pytest.approx(0.45, abs=0.01)
    free = solve(values, [0.0], [-5.0], [5.0], [0.0, 0.0, 0.0, 9.0], ones, weight=[1, 1, 1, 0])
    assert free.reason == "inside" and free.x[0] == 0


def test_the_solve_measures_no_second_time_when_every_value_is_inside():
    values = lambda x: np.array([x[0], x[0], x[1]])
    found = solve(values, [0.0, 0.0], [-5.0] * 2, [5.0] * 2, [2.0, 3.0, 1.0], np.ones(3))  # the first two half inside
    assert found.reason == "settled" and found.x == pytest.approx([2.5, 1.0], abs=0.01) and found.calls <= 1 + 2 + 5


def test_leeway_is_how_far_a_shift_may_go_with_the_others_following_before_the_values_are_a_tolerance_off():
    lo, hi, tolerance, used = np.full(3, -5.0), np.full(3, 5.0), np.full(2, 0.01), np.ones(2, bool)
    table = np.array([[0.1, 0.0, 0.0], [0.0, 0.002, 0.0]])
    # a tenth of a unit for the first; the second would need 5, all the way to a limit; no value answers the third
    assert np.allclose(leeway(table, tolerance, used, lo, hi), [0.1, 5.0, 10.0], rtol=0.01)
    assert np.allclose(leeway(table, tolerance, np.array([True, False]), lo, hi)[1:], 10.0)
    # two shifts that do the same hold each other's place: either may go anywhere
    same = np.array([[0.1, 0.1, 0.0], [0.05, 0.05, 0.1]])
    assert np.allclose(leeway(same, tolerance, used, lo, hi), [10.0, 10.0, 0.1], rtol=0.35)
    # but one of them with little room of its own leaves little room to the other
    narrow = np.array([5.0, 0.2, 5.0])
    wide, small_ = leeway(same, tolerance, used, -narrow, narrow)[:2]
    assert 0.3 <= wide < 0.45 and small_ == pytest.approx(0.4)
    # a coefficient of minutes is as well held as a constant when both are told in tolerances
    small = leeway(table[:, :1] * 100, tolerance, used, lo[:1] / 100, hi[:1] / 100)
    assert np.allclose(small, 0.001, rtol=0.01)


# ------------------------------------------------------------------ summaries from probabilities
def test_a_summary_worked_out_from_probabilities_is_the_expected_one(city):
    cg = choicegraph.open(city, options={"households": 600})
    wanted = {
        name: cg.declarations.packages["travel"].summaries[name]
        for name in ("mode_shares", "modes_by_income", "cost_by_mode")
    }
    found, notes = calibrate.drivers(cg, wanted)
    assert notes == [] and {name: [d.name for d in ds] for name, ds in found.items()} == dict.fromkeys(
        wanted, ["tour_mode"]
    )
    call = calibrate._walk(cg, found["mode_shares"], len(cg.plan))[0]["tour_mode"]
    p = {"tour_mode": call._bound.probabilities()}
    shares = calibrate.View(cg, "travel", wanted["mode_shares"], [(found["mode_shares"][0], call)]).table(p)
    expected = call.shares().sort("alternative")
    assert shares["tour_mode"].to_list() == expected["alternative"].to_list()
    assert np.allclose(shares["share"], expected["share"]) and np.allclose(shares["count"], expected["weight"])
    by = calibrate.View(cg, "travel", wanted["modes_by_income"], [(found["modes_by_income"][0], call)]).table(p)
    income = cg.view("tours").select(pl.col(call._key).alias("key"), "income_group")
    grouped = (
        call.probabilities().join(income, on="key").group_by("income_group", "alternative").agg(pl.col("prob").sum())
    )
    grouped = grouped.with_columns(share=pl.col("prob") / pl.col("prob").sum().over("income_group"))
    assert np.allclose(
        by.sort("income_group", "tour_mode")["share"], grouped.sort("income_group", "alternative")["share"]
    )
    # a mean by mode: each tour's value counts by the probability of the mode
    mean = calibrate.View(cg, "travel", wanted["cost_by_mode"], [(found["cost_by_mode"][0], call)]).table(p)
    am = call.choosers.select(pl.col(call._key).alias("key"), (10.0 * (pl.col("period") == "am")).alias("v"))
    long = (
        call.probabilities()
        .join(am, on="key")
        .group_by("alternative")
        .agg(mean=(pl.col("prob") * pl.col("v")).sum() / pl.col("prob").sum())
    )
    assert np.allclose(mean.sort("tour_mode")["mean"], long.sort("alternative")["mean"])
    drawn = cg.summaries()["mode_shares"]  # and the run's own draw is near it
    assert np.abs(drawn.sort("tour_mode")["share"] - shares.sort("tour_mode")["share"]).max() < 0.06


# ------------------------------------------------------------------ calibrate
def test_calibrate_recovers_known_shifts_keeps_them_as_a_scenario_and_accept_writes_the_cells(city, capsys):
    assert main(["check", str(city), "--calibration", "modes"]) == 0
    out = capsys.readouterr().out
    assert "3 shifts on 5 cells of tour_mode.csv" in out and "worked out from the probabilities of tour_mode" in out
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "pass 2: 7 of 7 target rows inside" in out and "the shifts are the scenario modes" in out
    run = city / "runs" / "modes"
    shifts = pl.read_csv(run / "calibration" / "shifts.csv")
    assert shifts["shift"].to_list() == ["asc {train}", "asc {walk}", "asc {bike}"]
    assert np.abs(shifts["value"].to_numpy() - [0.6, 0.4, -0.8]).max() < 0.08 and not shifts["at_limit"].any()
    targets = pl.read_csv(run / "calibration" / "targets.csv")
    assert targets["inside"].all() and (targets["gap_before"].abs() > targets["tolerance"]).sum() >= 3
    for name in (
        "cells.csv",
        "parameters.csv",
        "passes.csv",
        "sensitivity.csv",
        "report.html",
        "watch/modes_by_income.csv",
    ):
        assert (run / "calibration" / name).is_file()
    assert not (run / "calibration" / "work").exists()
    assert json.loads((run / "run.json").read_text())["scenario"] == "modes"
    # the scenario is an ordinary one: the same run again, and status finds nothing stale
    scenario = (city / "scenarios" / "modes.yaml").read_text()
    assert scenario.startswith(calibration.MARK) and "tour_mode: modes_tour_mode.csv" in scenario
    assert main(["status", "modes", str(city)]) == 0
    assert main(["run", str(city), "--scenario", "modes", "--name", "again", *OPT, "-q", "--no-compile"]) == 0
    both = [
        pl.read_csv(city / "runs" / n / "outputs" / "travel" / "summaries" / "mode_shares.csv")
        for n in ("modes", "again")
    ]
    assert both[0].equals(both[1])
    # accept: the five cells change in the CSV, every other character stays, and the scenario goes
    csv = city / "packages" / "travel" / "models" / "tour_mode.csv"
    before = csv.read_text().splitlines()
    later = city / "scenarios" / "later.yaml"
    later.write_text("extends: modes  # as people are\noptions: {households: 40}\n")
    capsys.readouterr()
    assert main(["calibrate", "modes", str(city), "--accept"]) == 0
    assert "tour_mode.csv: 5 cells written" in capsys.readouterr().out
    assert later.read_text() == "options: {households: 40}\n"  # what it started from is the project now
    after = csv.read_text().splitlines()
    changed = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
    assert len(before) == len(after) and changed == [1, 2, 3] and after[2].endswith(",mid and high income")
    assert not (city / "scenarios" / "modes.yaml").exists() and not list((city / "scenarios").glob("modes_*.csv"))
    assert main(["run", str(city), "--name", "accepted", *OPT, "-q", "--no-compile"]) == 0
    accepted = pl.read_csv(city / "runs" / "accepted" / "outputs" / "travel" / "summaries" / "mode_shares.csv")
    assert np.allclose(accepted["share"], both[0]["share"])
    assert main(["calibrate", "modes", str(city), "--accept"]) == 2  # nothing left to accept
    assert "accepted already" in capsys.readouterr().err


def test_calibrate_says_what_it_cannot_do(city):
    decl = ProjectDecl.load(city)

    def problem(change):
        cal = calibration.parse(
            {**yaml.safe_load(CALIBRATION), **change}, "modes", city / "calibrations" / "modes" / "calibration.yaml"
        )
        return calibrate.problems(Project(decl, None, build=False), cal)[1]

    assert problem({}) == []
    assert "the summary has no target" in problem({"targets": ["modes_by_income"], "watch": []})[0]
    assert "no summary of that name" in problem({"targets": ["mode_share"]})[0]
    assert (
        "no model that a call can stand in for" in problem({"targets": ["tour_count"]})[0]
        or "has no target" in problem({"targets": ["tour_count"]})[0]
    )
    assert "watch: nothing" in problem({"watch": ["nothing"]})[0]
    assert (
        "run: through: tour_mod: the run has no step of that name; closest: tour_mode"
        in (problem({"run": {"through": "tour_mod"}})[0])
    )
    assert (
        "a pass would stop before tour_mode, which the target mode_shares is worked out from"
        in (problem({"run": {"through": "make_tours"}})[0])
    )
    inline = {"summary": {"from": "tours", "share_of": "tour_mode"}, "file": "none.csv", "tolerance": 0.01}
    assert "no file none.csv beside calibration.yaml" in problem({"targets": {"mine": inline}})[0]
    assert "has a summary mode_shares already" in problem({"targets": {"mode_shares": {**inline, "file": "t.csv"}}})[
        0
    ] or ("no file t.csv" in problem({"targets": {"mode_shares": {**inline, "file": "t.csv"}}})[0])
    # a scenario someone wrote under the calibration's name is not replaced
    (city / "scenarios").mkdir()
    (city / "scenarios" / "modes.yaml").write_text("description: mine\nconstants: {}\n")
    assert main(["calibrate", "modes", str(city), *OPT]) == 2
    assert (city / "scenarios" / "modes.yaml").read_text().startswith("description: mine")


FLOWS = """run:
  looped:
    - travel.tours
    - loop: {name: demand_supply, max_iterations: 12, until: {demand_change: 0.05}, steps: [travel.demand_supply]}
  once: [travel]
"""


def test_a_model_inside_a_loop_is_calibrated_on_a_flow_without_the_loop(tmp_path, capsys):
    from citydata import LOOP_RUN, copy_loop

    proj = copy_loop(tmp_path / "loop")
    models = proj / "packages" / "travel" / "models"
    (models / "targets").mkdir()
    (models / "targets" / "mode_share.csv").write_text("tour_mode,target\ntrain,0.2\nbike,0.1\n")
    with (models / "summaries.yaml").open("a") as f:
        f.write("targets:\n  mode_share: {file: targets/mode_share.csv, tolerance: 0.005}\n")
    (proj / "calibrations" / "modes").mkdir(parents=True)
    body = 'targets: [mode_share]\nparameters:\n  - {rows: {tour_mode: "asc[*/train|bike]"}, group: alt}\n'
    (proj / "calibrations" / "modes" / "calibration.yaml").write_text(body)
    assert main(["check", str(proj), "--calibration", "modes"]) == 1
    out = capsys.readouterr().out
    assert "tour_mode is inside a loop" in out and "run: {flow: NAME}" in out
    # the same steps once, with no loop: a flow the calibration names
    project = proj / "project.yaml"
    project.write_text(project.read_text().replace(LOOP_RUN.rstrip("\n"), FLOWS))
    (proj / "calibrations" / "modes" / "calibration.yaml").write_text(body + "run: {flow: once}\n")
    assert main(["check", str(proj), "--calibration", "modes"]) == 0
    assert main(["calibrate", "modes", str(proj), *OPT]) == 0
    out = capsys.readouterr().out
    assert "2 of 2 target rows inside" in out
    # the loop, run with what the calibration found
    assert main(["run", str(proj), "--scenario", "modes", *OPT]) == 0
    assert "targets: mode_share:" in capsys.readouterr().out


def test_a_shift_stops_at_its_limit_and_the_report_says_so(city, capsys):
    file = city / "calibrations" / "modes" / "calibration.yaml"
    file.write_text(file.read_text().replace("move: [-2, 2]", "move: [-0.2, 0.2]"))
    assert main(["calibrate", "modes", str(city), *OPT, "--passes", "3"]) == 0
    lines = [json.loads(line) for line in (city / "runs" / "modes" / "progress.jsonl").read_text().splitlines()]
    assert {e["where"] for e in lines} >= {"calibration pass 1", "calibration pass 2"}  # for programs that follow it
    assert sum(e["event"] == "start" for e in lines) == sum(e["event"] == "end" for e in lines) > 0
    out = capsys.readouterr().out
    assert "(at its limit)" in out and "7 of 7 target rows inside" not in out
    shifts = pl.read_csv(city / "runs" / "modes" / "calibration" / "shifts.csv")
    assert shifts["at_limit"].all() and np.abs(shifts["value"]).max() <= 0.2 + 1e-12
    assert Path(city / "runs" / "modes" / "calibration" / "report.html").read_text(encoding="utf-8").count("<svg") == 1


def _nested(city, parameters, rows=("mu,motor,0.9",)):
    """The city's tour mode choice with a nest `motor` around its two, and a calibration that moves their scales."""
    models = city / "packages" / "travel" / "models"
    spec = models / "tour_mode.yaml"
    spec.write_text(
        spec.read_text().replace("  auto: auto\n  pt: pt\n", "  auto: auto\n  pt: pt\n  motor: [auto, pt]\n")
    )
    csv = models / "tour_mode.csv"
    commas = "," * (csv.read_text().splitlines()[0].count(",") - 2)
    csv.write_text(csv.read_text() + "".join(f"{row}{commas}\n" for row in rows))
    file = city / "calibrations" / "modes" / "calibration.yaml"
    file.write_text("targets: [mode_shares]\nparameters:\n" + "".join(f"  - {p}\n" for p in parameters))


def _limits(city):
    decl = ProjectDecl.load(city)
    at = calibrate.plan(Project(decl, None, {}, build=False), calibration.read(decl.chain, "modes"))
    return {s.name: (round(s.lo, 6), round(s.hi, 6)) for s in at.shifts}, at.notes


def test_a_shift_of_a_nests_scale_stays_where_the_engine_takes_it(city):
    each = "{rows: {tour_mode: 'mu[*]'}, group: index, name: mu}"
    file = city / "calibrations" / "modes" / "calibration.yaml"
    head = "targets: [mode_shares]\nparameters:\n"
    file.write_text(head + f"  - {each}\n")
    found, notes = _limits(city)  # auto 0.7 and pt 0.6, inside no other nest
    assert found == {"mu {auto}": (-0.69, 0.3), "mu {pt}": (-0.59, 0.4)}
    assert "mu {auto}: may move from -0.69 to +0.3, so that each nest's scale stays above 0" in "; ".join(notes)
    file.write_text(head + f"  - {each.replace('group', 'bounds: [0.5, 0.8], group')}\n")
    tighter, notes = _limits(city)
    assert tighter == {"mu {auto}": (-0.2, 0.1), "mu {pt}": (-0.1, 0.2)} and not any("nest" in n for n in notes)


def test_nests_in_a_nest_keep_their_order_wherever_their_shifts_go(city):
    pt = "{rows: {tour_mode: 'mu[pt]'}, name: pt}"
    motor = "{rows: {tour_mode: 'mu[motor]'}, name: motor}"
    _nested(city, [pt])
    assert _limits(city)[0] == {"pt": (-0.59, 0.3)}  # up to the scale around it, which stays
    file = city / "calibrations" / "modes" / "calibration.yaml"
    head = "targets: [mode_shares]\nparameters:\n"
    file.write_text(head + f"  - {motor}\n")
    assert _limits(city)[0] == {"motor": (-0.2, 0.1)}  # down to the larger of the two inside it
    file.write_text(head + f"  - {motor}\n  - {pt}\n")
    assert _limits(city)[0] == {"motor": (-0.15, 0.1), "pt": (-0.59, 0.15)}  # they meet halfway, at 0.75
    file.write_text(head + f"  - {motor[:-1]}, bounds: [0.8, 1]}}\n  - {pt}\n")
    assert _limits(city)[0] == {"motor": (-0.1, 0.1), "pt": (-0.59, 0.2)}  # or at the limit one was given
    file.write_text(head + "  - {rows: {tour_mode: 'mu[pt|motor|auto]'}, name: all}\n")
    assert _limits(city)[0] == {"all": (-0.59, 0.1)}  # one shift for all keeps their order
    file.write_text(head + f"  - {motor}\n  - {pt[:-1]}, bounds: [0.5, 0.72]}}\n")
    assert _limits(city)[0] == {"motor": (-0.18, 0.1), "pt": (-0.1, 0.12)}  # the inner one's own limit too


def test_the_rounding_of_a_shift_takes_no_nests_scale_past_its_limit(city):
    _nested(city, [])
    csv, file = (city / "packages/travel/models/tour_mode.csv", city / "calibrations/modes/calibration.yaml")
    text = csv.read_text().replace("mu,auto,0.7,", "mu,auto,0.2,")
    for pt, motor, bounds in [
        ("0.6", "0.9000007", ""),  # 0.300001 as a shift is written, which would be past the scale around it
        ("0.6123464", "1", ", bounds: [0.1, 1]"),  # the entry's own limit is the nest's too
        ("0.1225", "0.24499999999999997", ""),  # 0.7 * 0.35, as an import multiplies them
        ("0.6000000005", "1", ""),
    ]:
        csv.write_text(text.replace("mu,pt,0.6,", f"mu,pt,{pt},").replace("mu,motor,0.9,", f"mu,motor,{motor},"))
        file.write_text(
            f"targets: [mode_shares]\nparameters:\n  - {{rows: {{tour_mode: 'mu[pt]'}}, name: pt{bounds}}}\n"
        )
        decl = ProjectDecl.load(city)
        (shift,) = calibrate.plan(Project(decl, None, {}, build=False), calibration.read(decl.chain, "modes")).shifts
        top = parameters.moved(shift.cells[0], shift.hi)
        assert float(motor) - 3e-6 < top <= float(motor), (pt, motor)
        assert parameters.moved(shift.cells[0], shift.lo) >= 0.01, (pt, motor)


def test_a_nests_limits_hold_for_every_model_that_reads_its_file(city):
    """The ways back are chosen with the same coefficients, where the nest is inside another one."""
    _nested(city, ["{rows: {tour_mode: 'mu[pt]'}, name: pt}"], rows=("mu,motor,0.75",))
    models = city / "packages" / "travel" / "models"
    spec = (models / "tour_mode.yaml").read_text()
    back = models / "back_mode.yaml"
    back.write_text(spec.replace("model: tour_mode", "model: back_mode"))
    (models / "tour_mode.yaml").write_text(spec.replace("  motor: [auto, pt]\n", ""))
    package = city / "packages" / "travel" / "package.yaml"
    step = "  - model: models/tour_mode.yaml\n    as: tour_mode\n"
    package.write_text(
        package.read_text().replace(step, step + "  - model: models/back_mode.yaml\n    as: back_mode\n")
    )
    assert _limits(city)[0] == {"pt": (-0.59, 0.15)}  # 0.75 there, though 1 in tour_mode
    file = city / "calibrations" / "modes" / "calibration.yaml"
    file.write_text(file.read_text().replace("{tour_mode: 'mu", "{back_mode: 'mu"))
    back.write_text(
        spec.replace("model: tour_mode", "model: back_mode").replace("nested_logit", "mnl").split("nests:")[0]
    )
    assert _limits(city)[0] == {"pt": (-0.59, 0.4)}  # named under a model without nests: those of the other


def test_a_calibration_that_wants_a_nests_scale_past_its_range_stops_at_the_limit(city, capsys):
    mu = "{rows: {tour_mode: 'mu[pt|motor]'}, group: index, name: mu}"
    _nested(city, [mu])
    csv = city / "packages" / "travel" / "models" / "targets" / "mode_shares.csv"
    # far more by bus and ferry than a choice this sensitive gives them
    shares = {
        "drive_alone": 0.2,
        "shared_ride": 0.2,
        "train": 0.1,
        "bus": 0.2,
        "ferry": 0.2,
        "walk": 0.05,
        "bike": 0.05,
    }
    pl.DataFrame({"tour_mode": list(shares), "target": list(shares.values())}).write_csv(csv)
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "(at its limit)" in out and "must be" not in out
    cells = pl.read_csv(city / "runs" / "modes" / "calibration" / "cells.csv")
    after = dict(cells.select("index", "after").iter_rows())
    assert 0 < after["pt"] <= after["motor"] <= 1


def test_shifts_the_targets_barely_hold_are_warned_of_everywhere(city, capsys):
    """One row, the share that walks, says nothing of how the walk constant and the bend of its distance split the work:
    the targets are met, and both shifts are named."""
    from choicegraph.ui import calibration_results as shown

    file = city / "calibrations" / "modes" / "calibration.yaml"
    file.write_text(file.read_text().replace("watch:", "  - {rows: {tour_mode: 'lambda_walk'}, name: bend}\nwatch:"))
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "warning: the targets barely hold 2 of the 4 shifts: bend (" in out and "; asc {walk} (" in out
    assert "7 of 7 target rows inside" in out
    folder = city / "runs" / "modes" / "calibration"
    shifts = pl.read_csv(folder / "shifts.csv")
    off = dict(shifts.select("shift", "could_be_off").iter_rows())
    assert off["bend"] > 2.5 and off["asc {walk}"] > 1 and max(off["asc {train}"], off["asc {bike}"]) < 0.2
    about = json.loads((folder / "about.json").read_text())
    assert len(about["loose"]) == 1 and about["few"] == []
    page = (folder / "report.html").read_text(encoding="utf-8")
    assert "<h2>Barely held</h2>" in page and "could be off" in page
    seen = shown.view(city / "runs" / "modes", None)
    assert seen["loose"] == about["loose"] and seen["shifts"][3]["could_be_off"] == pytest.approx(off["bend"])
    del about["loose"]  # a run an earlier version saved
    (folder / "about.json").write_text(json.dumps(about))
    shifts.drop("could_be_off").write_csv(folder / "shifts.csv")
    old = shown.view(city / "runs" / "modes", None)
    assert old["loose"] == [] and old["shifts"][0]["could_be_off"] is None


def test_a_shift_is_barely_held_by_its_share_of_its_own_range():
    shifts = [SimpleNamespace(name="minutes", lo=-0.05, hi=0.05), SimpleNamespace(name="asc", lo=-2.0, hi=2.0)]
    (line,) = calibrate._barely_held(SimpleNamespace(shifts=shifts), np.zeros(2), np.array([0.04, 0.4]))
    assert "1 of the 2 shifts: minutes (" in line and "asc (" not in line


def test_a_pass_stops_after_the_last_model_a_target_needs_and_one_full_run_is_saved(city, capsys):
    """The travel package runs accessibility after tour_mode: a pass stops before it, and the run saved is whole.
    A target written in the calibration file has its CSV beside it; with objective: false it is reported only."""
    folder = city / "calibrations" / "modes"
    shares = pl.read_csv(city / "packages" / "travel" / "models" / "targets" / "mode_shares.csv")
    shares.write_csv(folder / "shares.csv")
    (folder / "by_income.csv").write_text("income_group,tour_mode,target\nlow,train,0.5\n")
    (folder / "calibration.yaml").write_text(
        """targets:
  my_shares:
    summary: {from: tours, share_of: tour_mode}
    file: shares.csv
    tolerance: 0.005
    loss: absolute
  by_income:
    summary: {from: tours, share_of: tour_mode, within: [income_group]}
    file: by_income.csv
    tolerance: 0.02
    objective: false
parameters:
  - rows: {tour_mode: {re: "^asc\\\\[.*/(train|bike|walk)\\\\]"}}
    group: alt
    bounds: [-6, 4]
    name: asc
"""
    )
    assert main(["check", str(city), "--calibration", "modes"]) == 0
    out = capsys.readouterr().out
    assert (
        "a pass reruns from tour_mode and stops after tour_mode; the pass kept runs on to the end and is saved" in out
    )
    assert "target my_shares: 7 rows, absolute loss, worked out from the probabilities of tour_mode" in out
    assert "target by_income: 1 rows, reported and not calibrated (objective: false)" in out
    assert (
        "asc {train}: 2 cells of tour_mode, now -0.2 to 0.1; may move -5 to +3.9, bounds [-6, 4]; targets: my_shares"
        in out
    )
    table = pl.read_csv(folder / "parameters.csv")
    assert table.height == 5 and table["file"].unique().to_list() == ["packages/travel/models/tour_mode.csv"]
    assert table["targets"].unique().to_list() == ["my_shares"] and table["bound_lowest"].unique().to_list() == [-6.0]
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "pass 1 ran on to the end of the run" in out  # by_income before is read from a full run
    assert "7 of 7 target rows inside" in out and "is kept and run to the end, the run that is saved" in out
    run = city / "runs" / "modes"
    targets = pl.read_csv(run / "calibration" / "targets.csv")
    fitted, only = targets.filter(pl.col("objective")), targets.filter(~pl.col("objective"))
    assert fitted["inside"].all() and fitted["loss"].unique().to_list() == ["absolute"] and fitted.height == 7
    assert only["summary"].to_list() == ["by_income"] and only["before"][0] != only["after"][0]
    # the run saved ran to its end, and wrote the calibration's own summaries and targets as any run writes them
    outputs = run / "outputs" / "travel"
    drawn = pl.read_csv(outputs / "targets" / "by_income.csv")
    assert drawn["model"][0] == pytest.approx(only["after"][0]) and (outputs / "summaries" / "my_shares.csv").is_file()
    assert "Reported, not calibrated" in (run / "calibration" / "report.html").read_text(encoding="utf-8")
    assert json.loads((run / "run.json").read_text())["scenario"] == "modes"
    again = "again"
    assert main(["run", str(city), "--scenario", "modes", "--name", again, *OPT, "-q", "--no-compile"]) == 0
    same = [
        pl.read_csv(city / "runs" / n / "outputs" / "travel" / "summaries" / "mode_shares.csv")
        for n in ("modes", again)
    ]
    assert same[0].equals(same[1])  # the full run is the run the scenario gives


def test_through_names_a_later_step_for_a_pass_to_stop_after(city, capsys):
    file = city / "calibrations" / "modes" / "calibration.yaml"
    file.write_text(file.read_text().replace("watch: [modes_by_income]\n", "run: {through: accessibility}\n"))
    assert main(["check", str(city), "--calibration", "modes"]) == 0
    assert "a pass reruns from tour_mode to the end of the run" in capsys.readouterr().out


# a step after the mode choice that changes part of what it chose, as school escorting does: every third tour is driven
LIFTS = '''import polars as pl


def lifts(step):
    """Every third tour gets a lift, whatever it chose."""
    mode = pl.when(pl.col("tour_id") % 3 == 0).then(pl.lit("shared_ride")).otherwise(pl.col("tour_mode"))
    step.project.attach("tours", step.table("tours").select("tour_id", tour_mode=mode))
'''


def _with_lifts(city, writes="tours.tour_mode"):
    package = city / "packages" / "travel" / "package.yaml"
    after = "    as: tour_mode\n"
    step = f"  - python: lifting.lifts\n    reads: [tours]\n    writes: [{writes}]\n"
    package.write_text(package.read_text().replace(after, after + step))
    (city / "packages" / "travel" / "lifting.py").write_text(LIFTS)


@pytest.mark.slow
@pytest.mark.parametrize("writes", ["tours.tour_mode", "tours"])
def test_a_target_whose_column_a_later_step_changes_is_fitted_as_the_run_ends_with_it(city, capsys, writes):
    """A step that changes the choice alone: what it did is added to the expected values. One that may change
    anything of the table: the drawn values themselves are calibrated."""
    _with_lifts(city, writes)
    # the targets: what a run at known shifts ends with, lifts included
    (city / "scenarios").mkdir()
    (city / "scenarios" / "truth_tour_mode.csv").write_text(
        "name,index,value\nasc,*/train,0.4\nasc,*/walk,1.3\nasc,low/train,0.7\n"
    )
    (city / "scenarios" / "truth.yaml").write_text("coefficients: {tour_mode: truth_tour_mode.csv}\n")
    assert main(["run", str(city), "--scenario", "truth", *OPT, "-q", "--no-compile"]) == 0
    folder = "outputs/travel/summaries/mode_shares.csv"
    truth = pl.read_csv(city / "runs" / "truth" / folder).select("tour_mode", target="share")
    truth.write_csv(city / "packages" / "travel" / "models" / "targets" / "mode_shares.csv")
    settings = city / "packages" / "travel" / "models" / "summaries.yaml"
    settings.write_text(settings.read_text().replace("tolerance: 0.005", "tolerance: 0.01"))  # drawn targets, 559 tours
    # the target reads one of the project's constants
    (city / "constants.yaml").write_text("first_tour: 1\n")
    body = "mode_shares: {from: tours, "
    assert body in settings.read_text()
    settings.write_text(settings.read_text().replace(body, body + "where: tour_id >= c.first_tour, "))
    file = city / "calibrations" / "modes" / "calibration.yaml"
    file.write_text(file.read_text().replace("train|bike|walk", "train|walk").replace("watch: [modes_by_income]\n", ""))
    capsys.readouterr()
    assert main(["check", str(city), "--calibration", "modes"]) == 0
    out = capsys.readouterr().out
    assert "a pass reruns from tour_mode and stops after lifts" in out
    said = "mode_shares follows the run: lifts" if writes == "tours" else "mode_shares: lifts"
    assert f"{said} changes tours{'' if writes == 'tours' else '.tour_mode'} after tour_mode" in out
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "6 of 6 target rows inside" in out and "in the run saved" not in out
    # nothing watched: no pass runs past the lifts, and the last one runs on to the end
    assert "pass 1 ran on" not in out and " is kept and run to the end, the run that is saved" in out
    notes = pl.read_csv(city / "runs" / "modes" / "calibration" / "passes.csv")["note"].to_list()
    assert notes[-1].startswith("run on to the end, the run saved")
    # the share that walks is so small that a tolerance of 0.01 says little of its constant, and the file's is not found
    walk = pl.read_csv(city / "runs" / "modes" / "calibration" / "shifts.csv").row(1, named=True)
    assert walk["shift"] == "asc {walk}" and walk["could_be_off"] > max(1, abs(walk["value"] - 0.4))
    assert "the targets barely hold 1 of the 2 shifts: asc {walk}" in out
    targets = pl.read_csv(city / "runs" / "modes" / "calibration" / "targets.csv")
    drawn = pl.read_csv(city / "runs" / "modes" / folder).select("tour_mode", "share")
    both = targets.join(drawn, left_on="row", right_on="tour_mode")
    assert both.height == 6 and np.allclose(both["saved_run"], both["share"])
    noise = 0.0 if writes == "tours" else (both["share"] * (1 - both["share"]) / 550).to_numpy() ** 0.5
    assert (np.abs((both["after"] - both["share"]).to_numpy()) <= 3 * noise + 1e-9).all()
    assert both.filter(pl.col("row") == "shared_ride")["after"][0] > 1 / 3  # every third tour, and those that chose it
    file.write_text(file.read_text() + "run: {through: tour_mode}\n")
    assert main(["check", str(city), "--calibration", "modes"]) == 1
    assert "would stop before lifts, which the target mode_shares is changed by" in capsys.readouterr().out


# a step before the mode choice that runs its model, as activitysim.disaggregate_accessibility runs a destination model
WORTH = """import polars as pl


def worth(step):
    sub, model, compiled = step.other_step("tour_mode")
    mean = float(sub.run(model, compiled, sub.table("tours")).logsum.mean())
    step.project.attach("zones", step.table("zones").select("zone_id", worth=pl.lit(mean)))
"""


def test_a_pass_starts_at_a_step_that_runs_a_model_the_shifts_change(city, capsys):
    package = city / "packages" / "travel" / "package.yaml"
    step = "  - python: worth.worth\n    reads: [zones, tours]\n    writes: [zones.worth]\n"
    package.write_text(package.read_text().replace("  - model:", step + "  - model:", 1))
    (city / "packages" / "travel" / "worth.py").write_text(WORTH)
    assert main(["check", str(city), "--calibration", "modes"]) == 0
    assert "a pass reruns from worth and stops after tour_mode" in capsys.readouterr().out
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    assert main(["run", str(city), "--scenario", "modes", "--name", "again", *OPT, "-q", "--no-compile"]) == 0
    saved, again = (choicegraph.load(city / "runs" / name).view("zones")["worth"][0] for name in ("modes", "again"))
    assert saved == again


# a step that runs the mode choice, which is no step of the run itself, and writes what it chose
CHOOSE = """import polars as pl


def choose(step):
    sub, model, compiled = step.other_step("tour_mode")
    ran = sub.run(model, compiled, sub.table("tours"))
    step.world.update("tours", pl.DataFrame({"tour_id": ran.keys, "tour_mode": [ran.labels[i] for i in ran.options]}))
"""


def test_a_model_that_only_a_step_runs_is_moved_and_accepted(city, capsys):
    package = city / "packages" / "travel" / "package.yaml"
    model = "  - model: models/tour_mode.yaml\n    as: tour_mode\n"
    step = "  - python: own.choose\n    reads: [tours]\n    writes: [tours.tour_mode]\n"
    make, rest = package.read_text().split(model)
    make = make.replace("publishes:\n  logsum: {key: zones, by: [purpose]}\n", "").replace(
        "steps:\n", "steps:\n  day:\n"
    )
    package.write_text(make + step + "  called:\n" + model)
    project = city / "project.yaml"
    project.write_text(project.read_text().replace("run: [travel]", "run: [travel.day]"))
    (city / "packages" / "travel" / "own.py").write_text(CHOOSE)
    entities = city / "packages" / "travel" / "entities.yaml"
    mode = "{codes: [drive_alone, shared_ride, train, bus, ferry, walk, bike], missing: ok}"
    entities.write_text(
        entities.read_text().replace("[purpose, period]", f"{{purpose: {{}}, period: {{}}, tour_mode: {mode}}}")
    )
    make_tours = city / "packages" / "travel" / "steps.py"
    empty = "tours.with_columns(tour_mode=pl.lit(None, pl.String))"
    make_tours.write_text(make_tours.read_text().replace('world.add("tours", tours)', f'world.add("tours", {empty})'))
    moved = [
        f"  - {{rows: {{tour_mode: 'asc[*/{m}]'}}, name: {m}, group: alt, move: [-2, 2], link: {{target: mode_shares, where: {{tour_mode: {m}}}}}}}\n"
        for m in ("train", "bike", "walk")
    ]
    file = city / "calibrations" / "modes" / "calibration.yaml"
    file.write_text("targets: [mode_shares]\nparameters:\n" + "".join(moved))
    summaries = city / "packages" / "travel" / "models" / "summaries.yaml"
    summaries.write_text(summaries.read_text().replace("tolerance: 0.005", "tolerance: 0.02"))  # counted, not expected
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    assert "3 shifts on 5 cells of tour_mode.csv" in capsys.readouterr().out
    before = (city / "packages" / "travel" / "models" / "tour_mode.csv").read_text()
    assert main(["calibrate", "modes", str(city), "--accept"]) == 0
    assert (city / "packages" / "travel" / "models" / "tour_mode.csv").read_text() != before


def test_a_change_no_step_declares_is_found_in_the_run_saved(city, capsys):
    _with_lifts(city, writes="tours.lifted")
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "target rows are further from the calibrated value in the run saved than drawing noise explains" in out
    assert "changed what they count: mode_shares shared_ride is" in out  # the furthest first


def test_an_earlier_pass_that_was_nearer_is_run_again_from_its_shifts(city, capsys, monkeypatch):
    """Only the last pass is in memory: when an earlier one is kept, its run is made again, and is the scenario's."""
    real, calls = calibrate.solve, []

    def worse_the_second_time(f, x, *args, **kw):
        calls.append(1)
        found = real(f, x, *args, **kw)
        if len(calls) == 1:  # stop half way, so that a second solve is called for
            found.x = 0.6 * found.x
            found.values = f(found.x)
        else:  # a solve that promises what its shifts do not give
            found.x = found.x - 1.0
        return found

    monkeypatch.setattr(calibrate, "solve", worse_the_second_time)
    assert main(["calibrate", "modes", str(city), *OPT, "--passes", "3"]) == 0
    out = capsys.readouterr().out
    assert "pass 2 is kept and run to the end" in out
    run = city / "runs" / "modes"
    assert pl.read_csv(run / "calibration" / "passes.csv")["note"][2] == "pass 2 is kept"
    assert main(["run", str(city), "--scenario", "modes", "--name", "again", *OPT, "-q", "--no-compile"]) == 0
    both = [city / "runs" / n / "outputs" / "travel" / "summaries" / "mode_shares.csv" for n in ("modes", "again")]
    assert pl.read_csv(both[0]).equals(pl.read_csv(both[1]))


def test_the_pass_that_finds_every_row_inside_is_the_one_kept(city, capsys, monkeypatch):
    """Also when all its rows are a little off, which adds up to more than the one row outside of an earlier pass."""
    furthest = [9.0, 1.2, 1.3, 0.9]

    def values(self, x):
        rows, number = self.plan.matched[0].rows, round(float(x[0]) / 0.01)
        gaps = np.full(rows.height, furthest[number])
        gaps[1:] *= number + 1 == len(furthest)  # the first row alone is off, until the last pass
        return rows["target"].to_numpy() + gaps * rows["tolerance"].to_numpy()

    monkeypatch.setattr(calibrate.Pass, "values", values)
    monkeypatch.setattr(
        calibrate, "solve", lambda f, x, lo, hi, target, *_, **kw: Solved(x + 0.01, target, None, 1, "")
    )
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "pass 4 is kept" in out and "after 4 passes: 7 of 7 target rows inside (every calibrated" in out
    assert pl.read_csv(city / "runs" / "modes" / "calibration" / "targets.csv")["inside"].all()


@pytest.mark.slow
def test_a_mistake_leaves_the_earlier_calibrations_result_as_it_was(done, capsys):
    """And a calibration takes away only the files of its own scenario."""
    city = done
    other = city / "calibrations" / "modes_by_income"
    other.mkdir()
    file = city / "calibrations" / "modes" / "calibration.yaml"
    (other / "calibration.yaml").write_text(file.read_text())
    assert main(["calibrate", "modes_by_income", str(city), *OPT, "--passes", "2"]) == 0
    (city / "scenarios" / "modes_mine.csv").write_text("name,index,value\n")
    assert main(["calibrate", "modes", str(city), *OPT, "--passes", "2"]) == 0
    kept = ["modes.yaml", "modes_by_income.yaml", "modes_by_income_tour_mode.csv", "modes_mine.csv"]
    kept.append("modes_tour_mode.csv")
    assert sorted(p.name for p in (city / "scenarios").iterdir()) == kept
    good = file.read_text()
    for wrong in (good.replace("asc[*/train", "ascc[*/train"), good.replace("[mode_shares]", "[mode_share]")):
        file.write_text(wrong)
        assert main(["calibrate", "modes", str(city), *OPT]) == 2
        assert sorted(p.name for p in (city / "scenarios").iterdir()) == kept
        assert (city / "runs" / "modes" / "calibration" / "cells.csv").is_file()


def test_accept_takes_the_run_its_scenario_came_from(done, capsys):
    city = done
    file = city / "calibrations" / "modes" / "calibration.yaml"
    csv = city / "packages" / "travel" / "models" / "tour_mode.csv"
    before = csv.read_bytes()
    file.write_text(file.read_text().replace("[-2, 2]", "[-0.1, 0.1]"))
    assert main(["calibrate", "modes", str(city), *OPT, "--name", "b"]) == 0
    capsys.readouterr()
    assert main(["calibrate", "modes", str(city), "--accept", "--name", "modes"]) == 2
    assert "holds the shifts of the run b, not of modes; accept that one" in capsys.readouterr().err
    assert csv.read_bytes() == before
    assert main(["calibrate", "modes", str(city), "--accept", "--name", "b"]) == 0
    assert csv.read_bytes() != before


def test_the_run_saved_keeps_its_state_as_the_project_says(city):
    project = city / "project.yaml"
    project.write_text(project.read_text().replace("save:\n", "save:\n  state: false\n", 1))
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    run = city / "runs" / "modes"
    assert (run / "outputs").is_dir()
    assert not (run / "state" / "world").exists() and not (run / "state" / "log" / "choices").exists()
    assert main(["calibrate", "modes", str(city), "--accept"]) == 0


def test_a_watched_python_summary_that_counts_stands_beside_itself(city, capsys):
    """A count is a whole number, and still no name of a row."""
    travel = city / "packages" / "travel"
    (travel / "counts.py").write_text(
        "import polars as pl\n\n\ndef by_mode(tours):\n    return tours.group_by('tour_mode').agg(tours=pl.len())\n"
    )
    file = travel / "models" / "summaries.yaml"
    line = "  by_mode: {python: counts.by_mode, reads: [tours.tour_mode]}\n"
    file.write_text(file.read_text().replace("targets:\n", line + "targets:\n"))
    rules = city / "calibrations" / "modes" / "calibration.yaml"
    rules.write_text(rules.read_text().replace("watch: [modes_by_income]", "watch: [by_mode]"))
    assert main(["run", str(city), *OPT, "-q", "--no-compile"]) == 0
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    watched = pl.read_csv(city / "runs" / "modes" / "calibration" / "watch" / "by_mode.csv")
    assert watched.columns == ["tour_mode", "tours_before", "tours_after"]
    for run, column in (("base", "tours_before"), ("modes", "tours_after")):
        drawn = pl.read_csv(city / "runs" / run / "outputs" / "travel" / "summaries" / "by_mode.csv")
        assert dict(watched.select("tour_mode", column).drop_nulls().iter_rows()) == dict(drawn.iter_rows())


def test_the_scenario_can_be_run_again_before_it_is_accepted(done, capsys):
    city = done
    csv = city / "packages" / "travel" / "models" / "tour_mode.csv"
    before = csv.read_bytes()
    assert main(["run", str(city), "--scenario", "modes", *OPT, "--no-compile"]) == 0
    assert "replacing the run in" in capsys.readouterr().out
    assert (city / "runs" / "modes" / "calibration" / "report.html").is_file()
    assert main(["calibrate", "modes", str(city), "--accept"]) == 0
    assert csv.read_bytes() != before


@pytest.mark.parametrize(
    "written",
    [
        lambda b: b.replace(b"\n", b"\r\n"),
        lambda b: b"\xef\xbb\xbf" + b,
        lambda b: b"# constants of the 2023 survey\n\n" + b,
    ],
    ids=["crlf", "byte order mark", "comment first"],
)
def test_accept_leaves_every_other_byte_of_the_csv(tmp_path, written):
    file = tmp_path / "c.csv"
    plain = b'name,index,value,car,bus,note\nasc,low,,0.1,0.2,\nasc,high,,0.3,0.4,"rich, or so"\nb,,1.5,,,\n'
    file.write_bytes(written(plain))
    asc, b = coefficient_rows.row("asc", "high"), coefficient_rows.row("b", "")
    edits = fitted_values.Edits(SimpleNamespace())
    edits.csv(file, {(asc, "car"): 1.0, (asc, "bus"): 2.0, (b, "value"): -3.25})
    want = plain.replace(b"high,,0.3,0.4", b"high,,1,2").replace(b"b,,1.5", b"b,,-3.25")
    assert edits.texts == {file: written(want)}


@pytest.mark.slow
def test_accept_gives_a_child_project_the_changed_rows_only(city, tmp_path, capsys, monkeypatch):
    """The CSV is the parent's: the cells go to a CSV of changed rows, which project.yaml's coefficients: names."""
    child = tmp_path / "child"
    child.mkdir()
    (child / "project.yaml").write_text("extends: ../city  # the city\nname: child\n")
    csv = city / "packages" / "travel" / "models" / "tour_mode.csv"
    before = csv.read_bytes()
    assert main(["calibrate", "modes", str(child), *OPT]) == 0
    cells = pl.read_csv(child / "runs" / "modes" / "calibration" / "cells.csv")
    assert set(cells["file"]) == {str(csv)}

    def check(project, packages, cells, column, wrong):  # what was written does not read as it should
        if column == "after":
            assert (child / "coefficients" / "tour_mode.csv").is_file()
            raise SpecError("no")

    with monkeypatch.context() as patch:
        patch.setattr(fitted_values, "check", check)
        assert main(["calibrate", "modes", str(child), "--accept"]) == 2
    assert (child / "project.yaml").read_text() == "extends: ../city  # the city\nname: child\n"
    assert not (child / "coefficients").exists() and (child / "scenarios" / "modes.yaml").is_file()
    assert main(["calibrate", "modes", str(child), "--accept"]) == 0
    said = capsys.readouterr().out
    assert "coefficients/tour_mode.csv: 5 rows added" in said and "project.yaml: coefficients: names" in said
    assert csv.read_bytes() == before and not (child / "packages").exists()
    assert (child / "project.yaml").read_text().startswith("extends: ../city  # the city\nname: child\n")
    assert yaml.safe_load((child / "project.yaml").read_text())["coefficients"] == {
        "tour_mode": "coefficients/tour_mode.csv"
    }

    def values():
        light = choicegraph.open(child, options={"households": 60})
        table = light._compiled(light._step("tour_mode")[1])[1].coefficients
        return {(r["name"], r["index"], r["alt"]): r["value"] for r in table.iter_rows(named=True)}

    now = values()
    for r in cells.with_columns(pl.col("index").fill_null("")).iter_rows(named=True):
        assert now[r["name"], r["index"], r["alt"]] == pytest.approx(r["after"])
    # calibrated again to another target, the rows it has change where they are
    folder = child / "calibrations" / "again"
    folder.mkdir(parents=True)
    (folder / "calibration.yaml").write_text(
        CALIBRATION.replace("[mode_shares]", "{s: {summary: BODY, file: s.csv, tolerance: 0.005}}").replace(
            "BODY", "{from: tours, share_of: tour_mode}"
        )
    )
    target = pl.read_csv(city / "packages" / "travel" / "models" / "targets" / "mode_shares.csv")
    share = dict(target.iter_rows())
    share["train"], share["walk"] = share["train"] - 0.03, share["walk"] + 0.03
    pl.DataFrame({"tour_mode": list(share), "target": list(share.values())}).write_csv(folder / "s.csv")
    assert main(["calibrate", "again", str(child), *OPT]) == 0
    cells = pl.read_csv(child / "runs" / "again" / "calibration" / "cells.csv")
    assert set(cells["file"]) == {"coefficients/tour_mode.csv"}
    capsys.readouterr()
    assert main(["calibrate", "again", str(child), "--accept"]) == 0
    assert "coefficients/tour_mode.csv: 5 rows changed" in capsys.readouterr().out
    assert len((child / "coefficients" / "tour_mode.csv").read_text().splitlines()) == 6
    now = values()
    for r in cells.with_columns(pl.col("index").fill_null("")).iter_rows(named=True):
        assert now[r["name"], r["index"], r["alt"]] == pytest.approx(r["after"])


def test_accept_changes_a_value_that_project_yaml_gives_itself(city, capsys):
    """There and nowhere else: cells.csv names project.yaml as its file, and the other cells go to the model's CSV."""
    project = city / "project.yaml"
    project.write_text(project.read_text() + "coefficients:\n  tour_mode:\n    asc[*/train]: -0.1  # ours\n")
    was = project.read_text()
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    cells = pl.read_csv(city / "runs" / "modes" / "calibration" / "cells.csv").with_columns(pl.col("alt").fill_null(""))
    of = {(r["index"], r["alt"]): (r["file"], r["before"], r["after"]) for r in cells.iter_rows(named=True)}
    csv = "packages/travel/models/tour_mode.csv"
    assert of["*", "train"][:2] == ("project.yaml", -0.1) and of["*", "bike"][:2] == (csv, -2.5)
    capsys.readouterr()
    assert main(["calibrate", "modes", str(city), "--accept"]) == 0
    assert "project.yaml: coefficients: asc[*/train] changed" in capsys.readouterr().out
    assert project.read_text() == was.replace(": -0.1 ", f": {of['*', 'train'][2]:.10g} ")
    (changed,) = ProjectDecl.load(city).load_package("travel").changed.values()
    table = load_coefficients(changed).filter(pl.col("name") == "asc")
    now = {(r["index"], r["alt"]): r["value"] for r in table.iter_rows(named=True)}
    assert all(now[at] == pytest.approx(after) for at, (_, _, after) in of.items())


def test_project_yaml_names_a_new_csv_of_changed_rows():
    for top, want in [
        ("name: x\n", "name: x\n\ncoefficients:\n  m: c/m.csv\n"),
        ("coefficients:  # none yet\nname: x\n", "coefficients:\n  m: c/m.csv\nname: x\n"),
        (
            "coefficients:\n    a: a.csv  # mine\nname: x\n",
            "coefficients:\n    m: c/m.csv\n    a: a.csv  # mine\nname: x\n",
        ),
        ("coefficients: {a: a.csv}\nname: x\n", "coefficients: {m: c/m.csv, a: a.csv}\nname: x\n"),
    ]:
        assert coefficient_rows.named(top, "m", "c/m.csv") == want
    with pytest.raises(SpecError, match="name the changed rows yourself"):
        coefficient_rows.named("coefficients: {m: null, a: a.csv}\n", "m", "c/m.csv")


def test_check_checks_the_columns_and_tolerances_of_the_files_own_targets(city, capsys):
    folder = city / "calibrations" / "modes"
    (folder / "s.csv").write_text("tour_mode,target\ntrain,0.2\nferry,0\n")
    text = "parameters: [{rows: {tour_mode: 'asc[*/train]'}}]\ntargets:\n  s:\n    summary: SUMMARY\n    file: s.csv\n"
    body = "{from: tours, where: purpos == 'work', share_of: tour_mode}"
    (folder / "calibration.yaml").write_text(text.replace("SUMMARY", body) + "    tolerance: 0.01\n")
    assert main(["check", str(city), "--calibration", "modes"]) == 1
    assert "reads tours.purpos, which tours does not declare and no step makes" in capsys.readouterr().out
    body = "{from: tours, share_of: tour_mode}"
    (folder / "calibration.yaml").write_text(text.replace("SUMMARY", body) + "    tolerance: 5%\n")
    assert main(["check", str(city), "--calibration", "modes"]) == 1
    assert "s.csv: ferry: the tolerance is a share of the target and the target is 0" in capsys.readouterr().out
    (folder / "s.csv").write_text("tour_mode,target,tolerance\ntrain,0.2,\nferry,0,0.005\n")
    assert main(["check", str(city), "--calibration", "modes"]) == 0


# ------------------------------------------------------------------ two models at once, on the MTC slice
JOINT = """description: work tour modes and the distance to work, together
run: {through: atwork_subtour_mode_choice}
targets:
  work_tour_modes:
    summary: {from: tours, where: tour_type == 'work', share_of: tour_mode}
    file: work_tour_modes.csv
    tolerance: 0.01
  work_distance:
    summary: {from: persons, value: distance_to_work, bins: [0, 0.4, 0.8, 1.2, .inf]}
    file: work_distance.csv
    tolerance: 0.01
parameters:
  - rows: {tour_mode_choice: {re: "^ASC_.*\\\\[work/SHARED"}}
    name: shared ride
  - rows: {tour_mode_choice: "ASC_*[work/WALK_*]"}
    name: walk to transit
  - rows: {workplace_location: "dist_0_1|dist_1_2"}
    group: name
    move: [-1, 1]
    name: distance
"""


def test_spsa_lowers_the_same_loss_within_the_limits_and_is_repeatable():

    truth = np.array([0.6, -0.4, 0.2])

    def shares(x):  # a logit of four alternatives, the last three shifted
        u = np.array([0.0, 0.3 + x[0], -0.5 + x[1], -1.0 + x[2]])
        return np.exp(u) / np.exp(u).sum()

    lo, hi = np.full(3, -2.0), np.full(3, 2.0)
    args = (shares, np.zeros(3), lo, hi, shares(truth), np.full(4, 0.005))
    found = spsa(*args, iterations=300)
    assert np.abs(found.values - shares(truth)).max() < 0.005 and found.calls <= 1 + 2 * 5 + 2 * 300 + 1
    assert found.table is None and (found.x >= lo).all() and (found.x <= hi).all()
    again = spsa(*args, iterations=300)
    assert np.array_equal(found.x, again.x)  # the same seed, the same nudges
    assert not np.array_equal(found.x, spsa(*args, iterations=300, seed=1).x)
    # the gains shrink over the iterations of every solve that shares the state
    state = SpsaState.start()
    spsa(*args, iterations=10, state=state)
    assert state.k == 10 and state.gain is not None
    # a limit holds a shift that the target would take past it
    held = spsa(shares, np.zeros(3), lo, np.array([0.2, 2.0, 2.0]), shares(truth), np.full(4, 0.005), iterations=50)
    assert held.x[0] <= 0.2 + 1e-12 and held.reason == "calls"
    # newton finds the same shares in far fewer calls: the comparison the method is kept for
    assert solve(*args).calls < found.calls / 5


def test_spsa_with_a_scale_for_each_shift_copes_with_shifts_of_unlike_effect():

    truth = np.array([0.5, 0.5])

    def values(x):  # the second shift does a twentieth of what the first does
        return np.array([x[0], 0.05 * x[1]])

    args = (values, np.zeros(2), np.full(2, -2.0), np.full(2, 2.0), values(truth), np.full(2, 0.01))
    one = spsa(*args, iterations=100)
    each = spsa(*args, iterations=100, per_parameter=True)
    gap = lambda found: np.abs(found.x - truth).max()
    assert gap(each) < gap(one) / 3
    assert each.reason == "inside" and each.calls <= 1 + 2 + 2 * 5 + 2 * 100 + 1  # one call more for each shift


def test_method_names_the_solve_and_its_options(city, capsys):
    path = city / "calibrations" / "modes" / "calibration.yaml"

    def read(method):
        return calibration.parse({**yaml.safe_load(CALIBRATION), "method": method}, "modes", path)

    assert read(None).method.use == "newton" and dict(read(None).method.options) == {"max_calls": 60}
    chosen = read({"use": "spsa", "spsa": {"iterations": 40, "per_parameter": True}, "newton": {"max_calls": 9}})
    assert chosen.method.use == "spsa" and dict(chosen.method.options)["iterations"] == 40
    assert (
        dict(chosen.method.options)["alpha"] == 0.602
        and chosen.method.shown == "spsa (iterations: 40, per_parameter: True)"
    )
    assert read("spsa").method.use == "spsa"
    for method, problem in [
        ({"use": "spsaa"}, "did you mean 'spsa'"),
        ({"use": "spsa", "spsa": {"iteration": 5}}, "did you mean 'iterations'"),
        ({"use": "spsa", "spsa": {"c": -1}}, "is above 0"),
        ({"use": "spsa", "spsa": {"per_parameter": 1}}, "true or false"),
        ({"uses": "spsa"}, "did you mean 'use'"),
        ({"use": "newton", "spsa": {"alpha": "big"}}, "is a number"),
    ]:
        with pytest.raises(SpecError, match=problem):
            read(method)
    # the whole command with SPSA between the passes: the same targets, more model calls
    path.write_text(CALIBRATION + "method: {use: spsa, spsa: {iterations: 25}}\n")
    assert main(["calibrate", "modes", str(city), "--passes", "2", *OPT]) == 0
    out = capsys.readouterr().out
    assert "method: spsa (iterations: 25)" in out
    targets = pl.read_csv(city / "runs" / "modes" / "calibration" / "targets.csv")
    assert targets["gap_after"].abs().max() < targets["gap_before"].abs().max() / 2
    assert not (city / "runs" / "modes" / "calibration" / "sensitivity.csv").exists()  # SPSA learns no table


def test_log_ratio_moves_each_shift_by_the_rows_it_is_linked_to():

    truth = np.array([0.6, -0.4, 0.2])

    def shares(x):  # a logit of four alternatives, the last three shifted
        u = np.array([0.0, 0.3 + x[0], -0.5 + x[1], -1.0 + x[2]])
        return np.exp(u) / np.exp(u).sum()

    lo, hi, tolerance = np.full(3, -2.0), np.full(3, 2.0), np.full(4, 0.005)
    links = np.zeros((3, 4), bool)
    links[[0, 1, 2], [1, 2, 3]] = True  # each shift follows its own alternative's share
    found = log_ratio(shares, np.zeros(3), lo, hi, shares(truth), tolerance, links)
    assert found.reason == "inside" and found.calls <= 20 and found.table is None
    assert np.abs(found.values - shares(truth)).max() < 0.005 and np.abs(found.x - truth).max() < 0.05
    # a smaller step for one shift, or for all, takes more calls to the same place
    slow = log_ratio(shares, np.zeros(3), lo, hi, shares(truth), tolerance, links, damping=np.array([1, 1, 0.3]))
    half = log_ratio(shares, np.zeros(3), lo, hi, shares(truth), tolerance, links, damping=0.5, iterations=60)
    assert found.calls < slow.calls and found.calls < half.calls and half.reason == "inside"

    def paired(x):  # one shift for two alternatives: it follows the sum of their rows
        return shares(np.array([x[0], x[0], x[1]]))

    both = np.array([[False, True, True, False], [False, False, False, True]])
    target = paired(np.array([0.5, 0.2]))
    pair = log_ratio(paired, np.zeros(2), lo[:2], hi[:2], target, tolerance, both)
    assert np.abs(pair.x - [0.5, 0.2]).max() < 0.02
    # a limit holds a shift, and the others go on
    held = log_ratio(shares, np.zeros(3), lo, np.array([0.2, 2.0, 2.0]), shares(truth), tolerance, links)
    assert held.x[0] == pytest.approx(0.2) and held.reason != "inside" and abs(held.x[1]) > 0.1
    # direction: down, for a value that falls as its shift rises; without it the shift moves away and nothing is kept
    falls = lambda x: np.array([np.exp(-x[0])])
    one = (np.zeros(1), [-2.0], [2.0], [0.5], [0.005], np.array([[True]]))
    assert log_ratio(falls, *one, down=[True]).x[0] == pytest.approx(np.log(2), abs=1e-3)
    assert log_ratio(falls, *one).x[0] == 0
    # a target of 0 has no ratio: its shift stays, the others move
    none = shares(truth) * np.array([1, 1, 0, 1])
    stays = log_ratio(shares, np.zeros(3), lo, hi, none, tolerance, links, iterations=3)
    assert stays.x[1] == 0 and stays.x[0] != 0


def test_a_link_names_the_target_rows_a_shift_follows_under_log_ratio(city, capsys):
    decl = ProjectDecl.load(city)
    path = city / "calibrations" / "modes" / "calibration.yaml"
    good = yaml.safe_load(CALIBRATION)
    rows = {"rows": {"tour_mode": "asc[*/train|bike|walk]"}, "name": "asc"}

    def plan(parameters, method="log_ratio"):
        cal = calibration.parse({**good, "parameters": parameters, "method": method}, "modes", path)
        return calibrate.problems(Project(decl, None, build=False), cal)

    at, problems = plan([{**rows, "group": "alt", "link": "mode_shares"}])
    assert problems == [] and at.links.sum(axis=1).tolist() == [1, 1, 1]  # the row of the shift's alternative
    assert at.link_shown["asc {train}"] == "mode_shares: train" and np.isnan(at.damping).all()
    assert any("rows of mode_shares are linked to no shift" in n for n in at.notes)
    at, _ = plan([{**rows, "link": "mode_shares"}])  # one shift for three alternatives: their three rows together
    assert at.links.sum() == 3
    narrowed = {"target": "mode_shares", "where": {"tour_mode": ["train", "bike"]}, "direction": "down", "damping": 0.5}
    at, _ = plan([{**rows, "link": narrowed}])
    assert at.links.sum() == 2 and at.down.tolist() == [True] and at.damping.tolist() == [0.5]
    assert at.link_shown["asc"].endswith(", down, damping 0.5")
    table = calibration.table(at.shifts, lambda c: "", at.linked, at.link_shown)
    assert table.columns[-1] == "link" and set(table["link"]) == {at.link_shown["asc"]}
    for entries, problem in [
        ([{**rows, "group": "alt"}], "method: log_ratio moves a shift by the target rows it is linked to"),
        ([{**rows, "link": "mode_share"}], "has no target mode_share; did you mean 'mode_shares'"),
        ([{**rows, "link": {"target": "mode_shares", "where": {"mode": "train"}}}], "mode is no column of mode_shares"),
        ([{**rows, "link": {"target": "mode_shares", "where": {"tour_mode": "tram"}}}], "is linked to no row"),
        ([{"rows": {"tour_mode": "b_cost"}, "link": "mode_shares"}], "would follow all"),
    ]:
        assert problem in plan(entries)[1][0]
    # another method reads no link, but a link that is written is checked
    assert plan([{**rows, "group": "alt"}], "newton")[0].links is None
    assert "has no target mode_share" in plan([{**rows, "link": "mode_share"}], "newton")[1][0]
    for link, problem in [
        (5, "is the name of a target, or"),
        ({"target": "mode_shares", "rows": ["train"]}, "unknown key 'rows'"),
        ({"target": "mode_shares", "direction": "sideways"}, "direction: is up .* or down"),
        ({"target": "mode_shares", "damping": 2}, "damping: is above 0 and at most 1"),
        ({"target": "mode_shares", "where": {"tour_mode": {"a": 1}}}, "is a value or a list of values"),
    ]:
        with pytest.raises(SpecError, match=problem):
            calibration.parse({**good, "parameters": [{**rows, "link": link}]}, "modes", path)
    with pytest.raises(SpecError, match="log_ratio: damping: is above 0 and at most 1"):
        calibration.parse({**good, "method": {"use": "log_ratio", "log_ratio": {"damping": 1.5}}}, "modes", path)
    # the whole command with the log-ratio adjustment between the passes
    path.write_text(
        CALIBRATION.replace("    name: asc\n", "    name: asc\n    link: mode_shares\n") + "method: log_ratio\n"
    )
    assert main(["check", str(city), "--calibration", "modes", *OPT]) == 0
    assert "link: mode_shares: train" in capsys.readouterr().out
    assert main(["calibrate", "modes", str(city), "--passes", "3", *OPT]) == 0
    out = capsys.readouterr().out
    assert "method: log_ratio" in out
    folder = city / "runs" / "modes" / "calibration"
    targets = pl.read_csv(folder / "targets.csv")
    assert targets["gap_after"].abs().max() < targets["gap_before"].abs().max() / 2
    assert "link" in pl.read_csv(folder / "parameters.csv").columns and not (folder / "sensitivity.csv").exists()


@pytest.mark.slow
def test_tour_mode_and_workplace_are_calibrated_together_on_the_mtc_slice(tmp_path, capsys):
    from mtcdata import copy_slice, copy_starter

    root, data = copy_starter(tmp_path / "mtc"), copy_slice(tmp_path / "data")
    with (root / "project.yaml").open("a") as f:  # a sample this small has no use for shadow prices
        f.write("steps:\n  activitysim.school_location: {shadow_pricing: null}\n")
        f.write("  activitysim.workplace_location: {shadow_pricing: null}\n")
    folder = root / "calibrations" / "joint"  # the summaries and their targets are the calibration's own
    folder.mkdir(parents=True)
    (folder / "work_tour_modes.csv").write_text("tour_mode,target\nWALK,0.1\n")  # filled in below
    (folder / "work_distance.csv").write_text("lo,hi,target\n0,0.4,0.1\n")
    (folder / "calibration.yaml").write_text(JOINT)
    # the targets: what the models' probabilities give at shifts the calibration should find again
    decl = ProjectDecl.load(root)
    cal = calibration.read(decl.chain, "joint")
    project = Project(decl, None, {INPUTS_OPTION: str(data)}, run_id="first", run_dir=tmp_path / "first")
    at = calibrate.plan(project, cal)
    assert [d.name for d in at.listed] == ["workplace_location", "tour_mode_choice", "atwork_subtour_mode_choice"]
    assert project._label_at(at.start) == "school_location"  # it reads tour_mode_choice.csv for its mode logsum
    truth = np.array([0.5, 0.6, -0.4, 0.3])
    tables = calibrate.Pass(project, at, np.zeros(4)).tables(truth)
    assert not at.whole and project._label_at(at.stop - 1) == "atwork_subtour_mode_choice"
    assert at.homes == {"work_tour_modes": "activitysim", "work_distance": "activitysim"}
    assert at.linked["distance {dist_0_1}"] == ["work_tour_modes", "work_distance"]  # mode shares answer it too
    assert at.linked["shared ride"] == ["work_tour_modes", "work_distance"]  # the mode logsum reaches the workplace
    tables["work_tour_modes"].select("tour_mode", pl.col("share").alias("target")).write_csv(
        folder / "work_tour_modes.csv"
    )
    tables["work_distance"].select("lo", "hi", pl.col("share").alias("target")).write_csv(folder / "work_distance.csv")
    assert main(["calibrate", "joint", str(root), "--inputs-dir", str(data)]) == 0
    out = capsys.readouterr().out
    assert "worked out from the probabilities of workplace_location" in out
    assert "stops after atwork_subtour_mode_choice; the pass kept runs on to the end and is saved" in out
    assert "is kept and run to the end, the run that is saved" in out
    # the run saved is whole: it has the trips, and reports the calibration's own targets as any run does
    outputs = root / "runs" / "joint" / "outputs" / "activitysim"
    assert (outputs / "targets" / "work_distance.csv").is_file() and (outputs / "final_trips.parquet").is_file()
    targets = pl.read_csv(root / "runs" / "joint" / "calibration" / "targets.csv")
    assert targets["inside"].all() and (targets["gap_before"].abs() > targets["tolerance"]).any()
    shifts = pl.read_csv(root / "runs" / "joint" / "calibration" / "shifts.csv")
    assert np.abs(shifts["value"].to_numpy() - truth).max() < 0.15
    assert pl.read_csv(root / "runs" / "joint" / "calibration" / "passes.csv").height <= 4
    assert set(yaml.safe_load((root / "scenarios" / "joint.yaml").read_text())["coefficients"]) == {
        "tour_mode_choice",
        "workplace_location",
    }


# ------------------------------------------------------------------ target rows no choice can give, and samples
def _own_target(city, csv, summary="{from: tours, share_of: tour_mode}", tolerance="0.005"):
    folder = city / "calibrations" / "modes"
    (folder / "s.csv").write_text(csv)
    (folder / "calibration.yaml").write_text(
        f"parameters: [{{rows: {{tour_mode: 'asc[*/train|bike|walk]'}}, group: alt, move: [-2, 2], name: asc}}]\n"
        f"targets:\n  s: {{summary: {summary}, file: s.csv, tolerance: {tolerance}}}\n"
    )


def test_check_names_a_value_no_model_can_choose_and_a_row_that_is_not_a_bin(city, capsys):
    _own_target(city, "tour_mode,target\ntrian,0.2\nwalk,0.3\n")
    assert main(["check", str(city), "--calibration", "modes"]) == 1
    out = capsys.readouterr().out
    assert "s.csv: tour_mode is never 'trian' (did you mean 'train'?): tour_mode chooses among bike, bus" in out
    walks = "{from: tours, value: \"where(tour_mode == 'walk', 1, 0)\", bins: [0, 0.5, 1]}"
    _own_target(city, "lo,hi,target\n0,0.5,0.5\n0.5,2,0.5\n", walks)
    assert main(["check", str(city), "--calibration", "modes"]) == 1
    assert "s.csv: 0.5 to 2 is not a bin of the summary; its bins are 0 to 0.5, 0.5 to 1" in capsys.readouterr().out


def test_a_target_row_no_choice_can_give_is_left_out_and_the_others_still_move(city, capsys):
    # an income group the city has none of: check cannot know it, the run finds it and calibrates the other rows
    shares = pl.read_csv(city / "packages" / "travel" / "models" / "targets" / "mode_shares.csv")
    rows = [f"{g},{m},{t}" for g in ("low", "mid", "high", "very high") for m, t in shares.iter_rows()]
    _own_target(
        city,
        "income_group,tour_mode,target\n" + "\n".join(rows) + "\n",
        "{from: tours, share_of: tour_mode, within: [income_group]}",
        "0.05",
    )
    assert main(["check", str(city), "--calibration", "modes"]) == 0
    capsys.readouterr()
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "target s: 7 of 28 rows are left out, as no chooser of tour_mode could give them" in out
    assert "very high, drive_alone" in out and "pass 1: " in out and " of 21 target rows inside" in out
    assert " of 21 target rows inside (" in out.partition("done in")[2] and "of 28 target rows inside (" not in out
    targets = pl.read_csv(city / "runs" / "modes" / "calibration" / "targets.csv")
    assert targets.filter(pl.col("row").str.starts_with("very high"))["objective"].to_list() == [False] * 7
    shown = view(city / "runs" / "modes", None)["targets"][0]  # as the app has it
    assert len(shown["rows"]) == 21 and len(shown["left_out"]) == 7
    assert all(any(r["moves"]) for r in shown["rows"])
    shifts = pl.read_csv(city / "runs" / "modes" / "calibration" / "shifts.csv")
    assert (shifts["value"].abs() > 0.01).any()  # the rows that can be met moved the shifts


def test_a_mean_of_a_group_the_data_has_none_of_is_left_out_too(city, capsys):
    """A mean of nobody is no number: its row has no value, and the others are calibrated without it."""
    _own_target(
        city,
        "income_group,tour_mode,target\nmid,train,3\nvery high,train,3\n",
        "{from: tours, value: 10 * (period == 'AM'), stat: mean, by: [income_group, tour_mode]}",
        "0.5",
    )
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "target s: 1 of 2 rows is left out" in out and "very high, train" in out
    assert " of 1 target rows inside, the furthest gap" in out and "of 2 target rows inside (" not in out
    rows = pl.read_csv(city / "runs" / "modes" / "calibration" / "targets.csv").rows(named=True)
    assert np.isnan([rows[1][c] for c in ("before", "after")]).all() and not rows[1]["objective"]
    assert rows[0]["objective"] and rows[0]["before"] > rows[0]["after"] > 3
    shown = view(city / "runs" / "modes", None)["targets"][0]
    assert len(shown["rows"]) == len(shown["left_out"]) == 1


def test_a_shift_that_wins_too_little_at_its_limit_is_not_said_to_be_there(city, capsys):
    """A rerun with the shifts at these limits would hardly bring the shares nearer, so they stay where they were."""
    file = city / "calibrations" / "modes" / "calibration.yaml"
    file.write_text(file.read_text().replace("move: [-2, 2]", "move: [-0.0005, 0.0005]"))
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "asc {train}: +0.0000\n" in out and "is at its limit" not in out
    assert "(a shift taken to its limit would hardly bring the values nearer, so none was moved further)" in out


@pytest.mark.parametrize("skip", [True, False])
def test_a_calibration_goes_on_without_the_choosers_that_a_run_goes_on_without(city, capsys, skip):
    """skip_failed_households takes their households out; allow_zero_probs leaves their tours without a mode."""
    model, project = city / "packages" / "travel" / "models" / "tour_mode.yaml", city / "project.yaml"
    text = (
        model.read_text()
        .replace("< 999\n", "< 999 and od.dist > 9\n  shared_ride: hh.cars > 0\n")
        .replace("od.dist <= 12", "od.dist <= 6")
    )
    model.write_text(text if skip else "allow_zero_probs: true\n" + text)
    if skip:
        project.write_text(project.read_text() + "skip_failed_households: 10%\n")
    assert main(["run", str(city), "--name", "plain", "-q", *OPT]) == 0
    run = choicegraph.load(city / "runs" / "plain")
    p, tours = run.model("tour_mode").probabilities(), run.view("tours").height
    assert (p["key"].n_unique() == tours) == skip  # all that are left chose, or some have no mode
    capsys.readouterr()
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    rows = pl.read_csv(city / "runs" / "modes" / "calibration" / "targets.csv")
    shares = dict(p.group_by("alternative").agg(pl.col("prob").sum() / tours).iter_rows())
    assert rows["before"].to_list() == pytest.approx([shares[mode] for mode in rows["row"]])


def test_a_count_on_a_sample_is_held_to_the_samples_share_of_its_target(city, capsys, monkeypatch):
    # tours by mode as counts of every household, from a run of them all; the calibration runs "half" of them (the
    # test city makes its households itself, so the sample's share is given here)
    assert main(["run", str(city), "--name", "all", *OPT, "-q", "--no-compile"]) == 0
    counts = pl.read_csv(city / "runs" / "all" / "outputs" / "travel" / "summaries" / "mode_shares.csv")
    rows = "".join(f"{m},{2 * c}\n" for m, c in counts.select("tour_mode", "count").iter_rows())
    folder = city / "calibrations" / "modes"
    (folder / "s.csv").write_text("tour_mode,target\n" + rows)
    (folder / "calibration.yaml").write_text(
        "parameters: [{rows: {tour_mode: 'asc[*/train|bike|walk]'}, group: alt, move: [-2, 2], name: asc}]\n"
        "targets:\n  s: {summary: {from: tours, share_of: tour_mode}, value: count, file: s.csv, tolerance: 10%}\n"
        "  seen: {summary: {from: tours, share_of: tour_mode}, value: count, file: s.csv, tolerance: 10%, objective: false}\n"
    )
    monkeypatch.setattr(Project, "sample_rate", lambda self, entity: 0.5)
    capsys.readouterr()
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "target s: the run has 50% of tours, so its counts are calibrated to 50% of the targets" in out
    assert "target seen: the run has 50% of tours, so its counts are compared with 50% of the targets" in out
    targets = pl.read_csv(city / "runs" / "modes" / "calibration" / "targets.csv")
    for name in ("s", "seen"):  # calibrated to, and only reported
        rows = targets.filter(pl.col("summary") == name)
        assert np.allclose(rows["target"].to_numpy(), counts["count"].to_numpy())
        assert np.allclose(rows["tolerance"].to_numpy(), 0.1 * counts["count"].to_numpy())


def test_a_targets_count_or_sum_is_scaled_by_a_samples_share_and_a_share_is_not():

    count = _parse("c", {"from": "tours", "stat": "count", "by": ["m"]}, "x")
    share = _parse("s", {"from": "tours", "share_of": "m"}, "x")
    t = Target("x", Path("x.csv"), 0.01, False)
    assert sample_scale(count, t, 0.1) == 0.1 and sample_scale(share, t, 0.1) == 1.0
    assert sample_scale(share, Target("x", Path("x.csv"), 0.01, False, value="count"), 0.1) == 0.1
    assert sample_scale(count, t, 1.0) == 1.0


@pytest.mark.slow
def test_check_on_the_mtc_slice_fits_other_tour_frequency_time_of_day_and_day_pattern(tmp_path, capsys):
    from mtcdata import copy_slice, copy_starter

    root, data = copy_starter(tmp_path / "mtc"), copy_slice(tmp_path / "data")

    def check(summary, csv, rows):
        folder = root / "calibrations" / "c"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "t.csv").write_text(csv)
        (folder / "calibration.yaml").write_text(
            f"targets:\n  t: {{summary: {summary}, file: t.csv, tolerance: 0.01}}\n"
            f"parameters:\n- rows: {rows}\n  group: name\n"
        )
        code = main(["check", str(root), "--calibration", "c", "--inputs-dir", str(data)])
        return code, capsys.readouterr().out

    # the model's alternatives are a table of its own, not zones: its own choice column is calibrated
    code, out = check(
        "{from: persons, where: \"cdap_activity != 'H'\", share_of: non_mandatory_tour_frequency}",
        "non_mandatory_tour_frequency,target\n0,0.6\n1,0.4\n",
        "{non_mandatory_tour_frequency: {re: constant}}",
    )
    assert code == 0 and "worked out from the probabilities of non_mandatory_tour_frequency" in out
    code, out = check(
        "{from: tours, where: \"tour_type == 'work'\", value: start, bins: [5, 8, 23]}",
        "lo,hi,target\n5,8,0.5\n8,23,0.5\n",
        "{mandatory_tour_scheduling_work: {re: constant}}",
    )
    assert code == 0 and "worked out from the probabilities of mandatory_tour_scheduling_work" in out  # its rounds
    code, out = check(
        "{from: persons, share_of: cdap_activity}", "cdap_activity,target\nM,0.5\nN,0.3\nH,0.2\n", "{cdap: '*'}"
    )
    assert code == 0 and "worked out from the probabilities of cdap" in out  # each member's own, of the household's


# ------------------------------------------------------------------ models that choose in rounds
def test_a_summary_of_what_rounds_keep_is_worked_out_from_each_rounds_probabilities(tmp_path):
    from sequence_project import ENTITIES, make

    root = make(tmp_path)
    pkg = root / "packages" / "travel"
    (pkg / "entities.yaml").write_text(
        ENTITIES.replace("attrs: [kind, tour_num]", "attrs: [kind, tour_num, start, end]")
    )
    data = (root / "data.py").read_text()  # the hours are empty until the rounds keep them
    (root / "data.py").write_text(
        data.replace(
            '"tour_num": [1, 2, 3, 1, 1, 2, 1]}))',
            '"tour_num": [1, 2, 3, 1, 1, 2, 1]}).with_columns('
            "start=pl.lit(None, pl.Int64), end=pl.lit(None, pl.Int64)))",
        )
    )
    for k in ("work", "other"):
        spec = pkg / "models" / f"{k}_schedule.yaml"
        spec.write_text(spec.read_text().replace("carry: [start, end]}", "carry: [start, end], keep: [start, end]}"))
    (pkg / "models" / "summaries.yaml").write_text(
        "summaries:\n  work_start: {from: tours, where: \"kind == 'work'\", value: start, bins: [8, 10, 12, 15]}\n"
    )
    cg = choicegraph.open(root)
    wanted = {"work_start": cg.declarations.packages["travel"].summaries["work_start"]}
    found, notes = calibrate.drivers(cg, wanted)
    assert notes == [] and [(d.name, d.column, d.keep) for d in found["work_start"]] == [
        ("work_schedule", "start", ("start", "end")),
        ("other_schedule", "start", ("start", "end")),
    ]
    calls = calibrate._walk(cg, found["work_start"], len(cg.plan))[0]
    view = calibrate.View(cg, "travel", wanted["work_start"], [(d, calls[d.name]) for d in found["work_start"]])
    got = view.table({name: calibrate._bound(call).probabilities() for name, call in calls.items()})
    # each work tour's chance of a start in each bin, the second round's on the first round's logged choice
    call = cg.model("work_schedule")
    starts = call.spec.alternatives_table.select(pl.col("tdd").cast(pl.String).alias("alternative"), "start")
    p = call.probabilities().with_columns(pl.col("alternative").cast(pl.String)).join(starts, on="alternative")
    assert sorted(p["key"].unique().to_list()) == [10, 11, 20, 32]
    p = p.with_columns(bin=pl.Series(summaries.bin_index(wanted["work_start"], p["start"].to_numpy(), "work_start")))
    expected = p.group_by("bin").agg(pl.col("prob").sum()).sort("bin")["prob"].to_numpy() / 4
    assert np.allclose(got.sort("lo")["share"].to_numpy(), expected)


# ------------------------------------------------------------------ rows a model makes from its choice
def test_summaries_of_the_rows_a_frequency_makes_are_worked_out_from_its_probabilities(tmp_path):
    from generation_project import ENTITIES, make

    root = make(tmp_path)
    pkg = root / "packages" / "travel"
    (pkg / "entities.yaml").write_text(
        ENTITIES.replace(
            "persons: {key: person_id, attrs: [worker]}",
            "persons: {key: person_id, attrs: [worker], derived: "
            "{work_tours: \"count(tours, tour_type == 'work')\", joint_tours: \"count(tours, tour_category == 'joint')\"}}",
        ).replace("links: {person: {to: persons}}", "links: {person: {to: persons, back: tours}}")
    )
    (pkg / "models" / "summaries.yaml").write_text(
        "summaries:\n"
        "  per_person: {from: persons, value: work_tours, stat: mean}\n"
        "  by_type: {from: tours, share_of: tour_type}\n"
        "  others: {from: persons, value: joint_tours, stat: mean}\n"
    )
    cg = choicegraph.open(root)
    summaries_ = cg.declarations.packages["travel"].summaries
    wanted = {name: summaries_[name] for name in ("per_person", "by_type", "others")}
    found, _ = calibrate.drivers(cg, wanted)
    assert [(d.name, d.makes) for d in found["per_person"]] == [("mtf", "tours")]
    assert [d.makes for d in found["by_type"]] == ["tours"]
    assert found["others"] == []  # it makes no joint tours: their count is not its to answer
    calls = calibrate._walk(cg, found["per_person"], len(cg.plan))[0]
    call = calls["mtf"]
    p = {"mtf": calibrate._bound(call).probabilities()}
    # alternatives none, work1, work_and_school: 0, 1, 1 work tours and 0, 0, 1 school tours
    probs = call.probabilities().group_by("alternative").agg(pl.col("prob").sum())
    share = dict(zip(probs["alternative"], probs["prob"]))
    view = calibrate.View(cg, "travel", wanted["per_person"], [(found["per_person"][0], call)])
    work = share["work1"] + share["work_and_school"]
    assert np.isclose(view.table(p)["mean"][0], work / 4)
    by = calibrate.View(cg, "travel", wanted["by_type"], [(found["by_type"][0], call)]).table(p).sort("tour_type")
    assert by["tour_type"].to_list() == ["school", "work"]
    assert np.allclose(by["count"], [share["work_and_school"], work])
    before = cg.view("tours")  # the tables are as the run left them
    assert before.height == len(call.__dict__["_made"]) and np.isclose(
        calibrate.View(cg, "travel", wanted["per_person"], [(found["per_person"][0], call)]).table(p)["mean"][0],
        work / 4,
    )
    assert cg.view("tours").equals(before)


DROPS = """import polars as pl


def drops(step):
    \"\"\"Person 1's tours are taken away, as school escorting replaces a half tour's trips.\"\"\"
    tours = step.table("tours")
    step.project.world.remove("tours", tours.filter(pl.col("person") == 1)["tour_id"].to_numpy())
"""


def test_the_rows_of_a_chooser_that_a_later_step_took_away_count_as_they_are_now(tmp_path, capsys):
    """Trips per tour after school escorting: the choosers whose rows a later step took away or gave new keys count
    as the run left them and answer no shift; the others' rows are made again for each alternative."""
    from generation_project import ENTITIES, make

    root = make(tmp_path)
    pkg = root / "packages" / "travel"
    (pkg / "entities.yaml").write_text(
        ENTITIES.replace(
            "persons: {key: person_id, attrs: [worker]}",
            "persons: {key: person_id, attrs: [worker], derived: "
            "{work_tours: \"count(tours, tour_type == 'work')\", joint_tours: \"count(tours, tour_category == 'joint')\"}}",
        ).replace("links: {person: {to: persons}}", "links: {person: {to: persons, back: tours}}")
    )
    package = pkg / "package.yaml"
    package.write_text(package.read_text() + "  - python: dropping.drops\n    reads: [tours]\n    writes: [tours]\n")
    (pkg / "dropping.py").write_text(DROPS)
    (pkg / "models" / "summaries.yaml").write_text(
        "summaries:\n  per_person: {from: persons, value: work_tours, stat: mean}\n"
    )
    cg = choicegraph.open(root)
    wanted = {"per_person": cg.declarations.packages["travel"].summaries["per_person"]}
    found, _ = calibrate.drivers(cg, wanted)
    later = calibrate.later_changes(cg, wanted, found)
    assert [(s.label, s.changes) for s in later["per_person"]] == [("drops", "tours")]
    calls = calibrate._walk(cg, found["per_person"], len(cg.plan))[0]
    call = calls["mtf"]
    bound = calibrate._bound(call)
    probs = call.probabilities().filter(pl.col("key") != 1).group_by("alternative").agg(pl.col("prob").sum())
    share = dict(zip(probs["alternative"], probs["prob"]))
    view = calibrate.View(cg, "travel", wanted["per_person"], [(found["per_person"][0], call)])
    p = bound.probabilities()
    # person 1 has no tours now, whatever its choice; persons 2 to 4 by their chances of a work tour
    assert np.isclose(view.table({"mtf": p})["mean"][0], (share["work1"] + share["work_and_school"]) / 4)
    one = np.flatnonzero(bound.ids == 1)[0]
    moved = p.copy()
    moved[one] = [0.0, 1.0, 0.0]  # person 1 sure of a work tour: it answers no shift
    assert np.isclose(view.table({"mtf": moved})["mean"][0], view.table({"mtf": p})["mean"][0])
    # check says so, where it used to say the calibration stops after its first pass
    folder = root / "calibrations" / "c"
    folder.mkdir(parents=True)
    (folder / "t.csv").write_text("target\n0.5\n")
    (folder / "calibration.yaml").write_text(
        "targets:\n  per_person: {file: t.csv, tolerance: 0.05}\nparameters:\n- {rows: {mtf: b_work}}\n"
    )
    capsys.readouterr()
    assert main(["check", str(root), "--calibration", "c"]) == 0
    out = capsys.readouterr().out
    assert "where it takes some of those rows away or gives them new keys, the tours of that person count as" in out


# ------------------------------------------------------------------ choosers who choose together
def test_a_day_pattern_chosen_together_is_fitted_from_each_members_own_probabilities(tmp_path, capsys):
    from cdap_project import CDAP, DATA, ENTITIES, INDIV

    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("seed: 2\ndata: data.py:build\nrun: [travel]\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "package.yaml").write_text(
        "package: travel\nsteps:\n  - model: models/cdap.yaml\n    kind: activitysim.cdap\n"
        "    with: {workers: [1, 2], children: [6, 7, 8]}\n    as: cdap_activity\n"
    )
    (pkg / "models" / "cdap.yaml").write_text(CDAP)
    (pkg / "models" / "cdap_indiv.yaml").write_text(INDIV)
    (pkg / "models" / "cdap.csv").write_text("name,index,value\nb_m,,1.5\nasc_n,,-0.3\ncoef_H_11,,4.0\n")
    folder = tmp_path / "calibrations" / "days"
    folder.mkdir(parents=True)
    (folder / "t.csv").write_text("cdap_activity,target\nM,0.4\nN,0.3\nH,0.3\n")
    (folder / "calibration.yaml").write_text(
        "targets:\n  days: {summary: {from: persons, share_of: cdap_activity}, file: t.csv, tolerance: 0.002}\n"
        "parameters:\n- {rows: {cdap: asc_n}, name: non-mandatory}\n- {rows: {cdap: coef_H_11}, name: home together}\n"
    )
    assert main(["check", str(tmp_path), "--calibration", "days"]) == 0
    assert "worked out from the probabilities of cdap" in capsys.readouterr().out
    decl = ProjectDecl.load(tmp_path)
    cal = calibration.read(decl.chain, "days")
    project = Project(decl, None, run_id="first", run_dir=tmp_path / "first")
    at = calibrate.plan(project, cal)
    first = calibrate.Pass(project, at, np.zeros(2))
    call = first.calls["cdap"]
    p = calibrate._bound(call).probabilities()
    assert p.shape == (5, 3) and np.allclose(p.sum(axis=1), 1)
    # a household's members' own probabilities: the shares are their sums, and both shifts reach them, the
    # member model's constant and the interaction of two workers at home
    shares = first.tables(np.zeros(2))["days"].sort("cdap_activity")
    assert np.allclose(shares["count"], p.sum(axis=0)[[2, 0, 1]])
    moved = [first.tables(np.array(x))["days"].sort("cdap_activity")["share"] for x in ([0.5, 0], [0, 1.0])]
    assert not np.allclose(moved[0], shares["share"]) and not np.allclose(moved[1], shares["share"])
    # targets the shifts give, found again
    truth = np.array([0.4, -0.8])
    target = first.tables(truth)["days"].select("cdap_activity", pl.col("share").round(6).alias("target"))
    target.write_csv(folder / "t.csv")
    assert main(["calibrate", "days", str(tmp_path)]) == 0
    shifts = pl.read_csv(tmp_path / "runs" / "days" / "calibration" / "shifts.csv")
    assert np.abs(shifts["value"].to_numpy() - truth).max() < 0.05
    assert set(yaml.safe_load((tmp_path / "scenarios" / "days.yaml").read_text())["coefficients"]) == {"cdap"}


# ------------------------------------------------------------------ two models behind one target
PERIOD = """model: tour_period
type: mnl
unit: tours
coefficients: tour_period.csv
alternatives: [AM, IP]
utilities:
  - p.asc[alt]
  - p.b_low[alt] * (chooser.income_group == 'low')
"""


def _period_then_mode(city: Path, seed: int = 42, low: float = -1.0) -> None:
    """A period chosen for each tour before its mode, by income, and a mode that leans to the train in the AM: a
    target of the modes of AM tours reads both models' choices on the same rows."""
    models = city / "packages" / "travel" / "models"
    (models / "tour_period.yaml").write_text(PERIOD)
    (models / "tour_period.csv").write_text(f"name,value,AM,IP\nasc,,0.85,\nb_low,,{low},\n")
    mode = models / "tour_mode.yaml"
    if "b_am" not in mode.read_text():
        mode.write_text(
            mode.read_text().replace("utilities:\n", "utilities:\n  - p.b_am[alt] * (chooser.period == 'AM')\n")
        )
        with (models / "tour_mode.csv").open("a") as f:
            f.write("b_am,,,,,1.5,,,,,\n")
        package = city / "packages" / "travel" / "package.yaml"
        step = "  - model: models/tour_mode.yaml\n"
        package.write_text(
            package.read_text().replace(step, "  - model: models/tour_period.yaml\n    as: period\n" + step)
        )
        with (models / "summaries.yaml").open() as f:
            text = f.read()
        text = text.replace(
            "targets:", "  am_modes: {from: tours, where: \"period == 'AM'\", share_of: tour_mode}\ntargets:"
        )
        (models / "summaries.yaml").write_text(text)
    top = city / "project.yaml"
    top.write_text("\n".join(f"seed: {seed}" if x.startswith("seed:") else x for x in top.read_text().splitlines()))


def _am_modes(city: Path, low: float | None = None) -> tuple[dict, dict]:
    """({mode: share} as the view works it out with the period's coefficient of low income at low, and as the run
    drew it)."""
    cg = choicegraph.open(city, options={"households": 600})
    s = cg.declarations.packages["travel"].summaries["am_modes"]
    found = calibrate.drivers(cg, {"am_modes": s})[0]["am_modes"]
    assert [d.name for d in found] == ["tour_period", "tour_mode"]
    calls = calibrate._walk(cg, found, len(cg.plan))[0]
    view = calibrate.View(cg, "travel", s, [(d, calls[d.name]) for d in found])
    assert view.models == ["tour_mode", "tour_period"]  # the mode is worked out, the period's draw is weighted
    p = {name: calibrate._bound(call).probabilities() for name, call in calls.items()}
    if low is not None:
        p["tour_period"] = calls["tour_period"].with_coefficients({"b_low[AM]": low})._bound.probabilities()
    got = view.table(p)
    drawn = cg.summaries()["am_modes"]
    return dict(zip(got["tour_mode"], got["share"])), dict(zip(drawn["tour_mode"], drawn["share"]))


@pytest.mark.slow
def test_a_target_of_two_models_choices_on_the_same_rows_agrees_with_what_runs_draw(city):
    """The modes of AM tours: the mode is worked out from its probabilities, and the period each tour drew weights it
    by its chance at the shifts tried. Over several seeds this agrees with what runs draw at a moved
    coefficient; working the two out apart (each tour's chance of AM times its modes given the period it drew)
    would not, as the mode follows the period."""
    worked, drawn = [], []
    for seed in range(1, 9):
        _period_then_mode(city, seed)
        worked.append(_am_modes(city, 1.0)[0])
        _period_then_mode(city, seed, low=1.0)
        drawn.append(_am_modes(city)[1])
    for mode in ("drive_alone", "train"):
        w = np.array([x.get(mode, 0.0) for x in worked])
        d = np.array([x.get(mode, 0.0) for x in drawn])
        assert abs(w.mean() - d.mean()) < 3 * np.hypot(w.std(), d.std()) / np.sqrt(len(w)) + 0.005, mode


OTHER = """
model: other_frequency
unit: persons
alternatives: [none, shop1]
attributes:
  shop1: {is_shop: 1}
utilities:
  - is_shop * p.b_shop
coefficients: other.csv
files: {other_alts: other_counts.csv}
"""


TOURS = "tour_type, tour_category, tour_num, tour_count, tour_type_num, tour_type_count"


def _two_frequencies(root: Path, all_tours: str, marked: str = "") -> Path:
    """The project of two tour frequencies, whose tours a person counts by `all_tours`. marked: a Python step that says of each tour there is
    that it is no errand, `before` the second frequency or `after` it."""
    from generation_project import ENTITIES, WITH, make

    make(root)
    pkg = root / "packages" / "travel"
    (pkg / "entities.yaml").write_text(
        ENTITIES.replace(
            "persons: {key: person_id, attrs: [worker]}",
            f'persons: {{key: person_id, attrs: [worker], derived: {{all_tours: "{all_tours}"}}}}',
        )
        .replace(
            "links: {person: {to: persons}}",
            "links: {person: {to: persons, back: tours}}, derived: {errand: isnull(label)}",
        )
        .replace(f"[{TOURS}, label]", "{" + TOURS.replace(",", ": {},") + ": {}, label: {type: str, missing: ok}}")
        + "  other_alts: {key: row, attrs: [alt, shop]}\n"
    )
    other = WITH.replace("counts: mtf_alts, types: [work, school]", "counts: other_alts, types: [shop]")
    other = other.replace("tour_category: mandatory", "tour_category: other")
    other = f"  - model: models/other.yaml\n    kind: activitysim.generation\n    with: {other}\n"
    mark = "  - python: steps.mark\n    reads: [tours.tour_id]\n    writes: [tours.label]\n"
    with (pkg / "package.yaml").open("a") as f:
        f.write({"": other, "before": mark + other, "after": other + mark}[marked])
    (pkg / "steps.py").write_text(
        'import polars as pl\n\ndef mark(tours):\n    return tours.select("tour_id", label=pl.lit("no errand"))\n'
    )
    (pkg / "models" / "other.yaml").write_text(OTHER)
    (pkg / "models" / "other.csv").write_text("name,index,value,note\nb_shop,*,0.4,\n")
    (pkg / "models" / "other_counts.csv").write_text("alt,shop\nnone,0\nshop1,1\n")
    (pkg / "models" / "summaries.yaml").write_text(
        "summaries:\n"
        "  by_type: {from: tours, share_of: tour_type}\n"
        "  per_person: {from: persons, value: all_tours, stat: mean}\n"
    )
    return root


def test_rows_two_frequencies_make_are_each_ones_own_and_a_persons_count_weights_the_earlier_draw(tmp_path):
    """Tours by type from two frequencies: each model's tours are its own, worked out from its own probabilities. A
    person's count of all tours reads both: the later frequency is worked out, the earlier one's draw weights it."""
    cg = choicegraph.open(_two_frequencies(tmp_path, "count(tours)"))
    found_s = cg.declarations.packages["travel"].summaries
    wanted = {name: found_s[name] for name in ("by_type", "per_person")}
    found, _ = calibrate.drivers(cg, wanted)
    assert [d.name for d in found["by_type"]] == [d.name for d in found["per_person"]] == ["mtf", "other"]
    calls = calibrate._walk(cg, found["by_type"], len(cg.plan))[0]
    p = {name: calibrate._bound(call).probabilities() for name, call in calls.items()}
    share = {
        name: dict(call.probabilities().group_by("alternative").agg(pl.col("prob").sum()).iter_rows())
        for name, call in calls.items()
    }
    work = share["mtf"]["work1"] + share["mtf"]["work_and_school"]
    by = calibrate.View(cg, "travel", wanted["by_type"], [(d, calls[d.name]) for d in found["by_type"]])
    assert by.models == ["other", "mtf"]
    counts = dict(zip(*by.table(p).select("tour_type", "count").to_dict(as_series=False).values()))
    assert np.allclose(
        [counts["work"], counts["school"], counts["shop"]],
        [work, share["mtf"]["work_and_school"], share["other"]["shop1"]],
    )
    # a person's count: the shops worked out, the mandatory tours as drawn (each with its chance, 1 at these shifts)
    per = calibrate.View(cg, "travel", wanted["per_person"], [(d, calls[d.name]) for d in found["per_person"]])
    assert per.models == ["other", "mtf"]
    drawn = cg.view("tours").filter(pl.col("tour_category") == "mandatory").height
    assert np.isclose(per.table(p)["mean"][0], (drawn + share["other"]["shop1"]) / 4)


@pytest.mark.parametrize("marked", ["before", "after"])
def test_a_count_can_leave_out_the_rows_that_an_earlier_step_marked(tmp_path, marked):
    """A person's errands: the tours that a step marked are none. It marks before the second frequency makes its tours, so theirs stay
    blank, and the count is worked out from that model alone. A step that marks after it could mark any of them."""
    cg = choicegraph.open(_two_frequencies(tmp_path, "count(tours, errand)", marked))
    errands = cg.declarations.packages["travel"].summaries["per_person"]
    found = calibrate.drivers(cg, {"errands": errands})[0]["errands"]
    assert [d.name for d in found] == (["other"] if marked == "before" else [])
    if marked == "before":
        call = calibrate._walk(cg, found, len(cg.plan))[0]["other"]
        p = {"other": calibrate._bound(call).probabilities()}
        shops = call.probabilities().filter(pl.col("alternative") == "shop1")["prob"].sum()
        assert np.isclose(calibrate.View(cg, "travel", errands, [(found[0], call)]).table(p)["mean"][0], shops / 4)


def test_a_target_that_reads_a_choice_of_other_rows_too_is_not_worked_out_row_by_row(city):
    """The modes of tours whose person goes by train on some tour: a mode worked out tour by tour cannot give that."""
    entities = city / "packages" / "travel" / "entities.yaml"
    text = entities.read_text().replace("links: {person: {to: persons}}", "links: {person: {to: persons, back: tours}}")
    text = text.replace(
        "attrs: [purpose, period]", "attrs: {purpose: {}, period: {}, tour_mode: {type: str, missing: ok}}"
    )
    text = text.replace(
        "      has_transit_pass: age < 26 or age >= 65\n",
        "      has_transit_pass: age < 26 or age >= 65\n      trains: count(tours, tour_mode == 'train')\n",
    ).replace(
        "      income_group: person.household.income_group\n",
        "      income_group: person.household.income_group\n      by_train: person.trains > 0\n",
    )
    entities.write_text(text)
    (city / "calibrations" / "modes" / "calibration.yaml").write_text(
        CALIBRATION.replace(
            "targets: [mode_shares]",
            "targets:\n  t:\n    summary: {from: tours, where: by_train, share_of: tour_mode}\n"
            "    file: t.csv\n    tolerance: 0.01",
        )
    )
    (city / "calibrations" / "modes" / "t.csv").write_text("tour_mode,target\ntrain,1.0\n")
    cal = calibration.read(ProjectDecl.load(city).chain, "modes")
    problems = calibrate.problems(Project(ProjectDecl.load(city), None, build=False), cal)[1]
    assert (
        len(problems) == 1 and "tour_mode is worked out row by row, and t reads the column of other rows" in problems[0]
    )


def test_accept_takes_the_values_the_scenario_holds_now(done, capsys):
    """What `run --scenario` runs is what is accepted: a value changed in the scenario by hand is the one written. A
    row the calibration did not move is refused."""
    city = done
    rows = city / "scenarios" / "modes_tour_mode.csv"
    table = pl.read_csv(rows)
    name, index = table["name"][0], table["index"][0]
    rows.write_text(
        table.with_columns(pl.when(pl.int_range(pl.len()) == 0).then(0.0).otherwise("value").alias("value")).write_csv()
    )
    good = rows.read_text()
    rows.write_text(good + "b_cost,,-0.3\n")
    capsys.readouterr()
    assert main(["calibrate", "modes", str(city), "--accept"]) == 2
    assert "the scenario has rows the calibration did not change (tour_mode: b_cost[])" in capsys.readouterr().err
    rows.write_text(good)
    assert main(["calibrate", "modes", str(city), "--accept"]) == 0
    out = capsys.readouterr().out
    assert f"{name}[" in out and "the scenario holds 0, not the calibration's" in out
    keys, _, alt = index.rpartition("/")
    written = pl.read_csv(city / "packages" / "travel" / "models" / "tour_mode.csv", comment_prefix="#")
    row = written.filter((pl.col("name") == name) & (pl.col("index").fill_null("") == keys))
    assert row[alt].item() == 0.0


def test_a_stop_while_the_scenario_is_written_leaves_no_half_of_it(tmp_path, monkeypatch):
    """Ctrl-C between opening the scenario's file and writing it left an empty one, which every later calibration of the
    name took for a scenario of the project and refused."""
    held = calibration.scenario(tmp_path, "modes")
    rows = {"tour_mode": pl.DataFrame({"name": ["asc"], "index": [""], "value": [0.5]})}
    whole = Path.write_text

    def stopped(path, text, **kwargs):
        whole(path, "", **kwargs)
        raise KeyboardInterrupt

    monkeypatch.setattr(Path, "write_text", stopped)
    with pytest.raises(KeyboardInterrupt):
        held.write([calibration.MARK], "a pass", rows)
    monkeypatch.undo()
    assert not held.path.exists()
    held.free()  # raises when the name is taken
    assert held.write([calibration.MARK], "a pass", rows) == held.path and held.there
    assert sorted(p.name for p in held.path.parent.iterdir()) == ["modes.yaml", "modes_tour_mode.csv"]


def test_an_interrupted_calibration_puts_the_last_result_back(done, capsys, monkeypatch):
    """Ctrl-C during a calibration leaves the last one's scenario and saved run as they were, and no pass's scenario
    in their place."""
    city = done
    scenarios = {p.name: p.read_bytes() for p in (city / "scenarios").iterdir()}
    cells = (city / "runs" / "modes" / "calibration" / "cells.csv").read_bytes()
    write = calibration.write_scenario

    def stopped(*args, **kwargs):  # a pass's scenario is written, then Ctrl-C
        write(*args, **kwargs)
        raise KeyboardInterrupt

    put, again = runs.put, []

    def pressed_again(path, what):  # Ctrl-C once more, while the run that stopped is deleted
        put(path, what)
        if what == {"status": "deleted"}:
            again.append(path)
            signal.raise_signal(signal.SIGINT)

    monkeypatch.setattr(runs, "put", pressed_again)
    monkeypatch.setattr(calibration, "write_scenario", stopped)
    capsys.readouterr()
    assert main(["calibrate", "modes", str(city), *OPT, "--passes", "3"]) == 130 and again
    assert "the last result of calibration modes is put back as it was" in capsys.readouterr().out
    assert {p.name: p.read_bytes() for p in (city / "scenarios").iterdir()} == scenarios
    assert (city / "runs" / "modes" / "calibration" / "cells.csv").read_bytes() == cells
    assert sorted(p.name for p in (city / "runs").iterdir()) == ["modes"]  # nothing left aside

    # killed (kill -9): nothing puts the last result back, and the next calibration puts its scenario back first
    monkeypatch.setattr(calibrate.Previous, "restore", lambda self: None)
    assert main(["calibrate", "modes", str(city), *OPT, "--passes", "3"]) == 130
    assert (city / "runs" / "modes.before" / "calibration" / "scenario_before").is_dir()
    assert {p.name: p.read_bytes() for p in (city / "scenarios").iterdir()} != scenarios  # a pass's
    capsys.readouterr()
    assert main(["calibrate", "modes", str(city), "--accept"]) == 2  # neither accepted nor run without a word
    assert "scenarios/modes.yaml is not its last result (it is a trial of one of its passes" in capsys.readouterr().err
    assert main(["run", str(city), *OPT, "--scenario", "modes", "--name", "modes", "-q", "--no-compile"]) == 2
    assert "--scenario modes: calibration modes was stopped before it finished" in capsys.readouterr().err
    monkeypatch.undo()
    monkeypatch.setattr(calibration, "write_scenario", stopped)
    capsys.readouterr()
    assert main(["calibrate", "modes", str(city), *OPT, "--passes", "3"]) == 130
    out = capsys.readouterr().out
    assert "the scenario of calibration modes, left aside by a run that was killed, was put back first" in out
    assert {p.name: p.read_bytes() for p in (city / "scenarios").iterdir()} == scenarios
    assert (city / "runs" / "modes" / "calibration" / "cells.csv").read_bytes() == cells
    assert sorted(p.name for p in (city / "runs").iterdir()) == ["modes"]


def test_accept_reads_the_calibration_a_stopped_run_of_its_scenario_set_aside(done, capsys):
    """run --scenario modes stopped: the calibration waits in runs/modes.before, and accept takes it from there."""
    city = done
    run = city / "runs" / "modes"
    meta = json.loads((run / "run.json").read_text())
    run.rename(run.with_name("modes.before"))
    run.mkdir()
    (run / "run.json").write_text(json.dumps({**meta, "status": "stopped"}))
    capsys.readouterr()
    assert main(["calibrate", "modes", str(city), "--accept"]) == 0
    assert not (city / "scenarios" / "modes.yaml").exists()


def test_a_calibration_on_another_disk_is_looked_for_there_when_it_was_set_aside(city, tmp_path, capsys):
    """runs/modes is a link: what a killed calibration, or a stopped run of its scenario, set aside is beside the folder
    that the link leads to."""
    run, disk = city / "runs" / "modes", tmp_path / "disk" / "modes"
    run.parent.mkdir()
    run.symlink_to(disk, target_is_directory=True)
    assert main(["calibrate", "modes", str(city), *OPT, "--passes", "2"]) == 0
    aside = disk.rename(disk.with_name("modes.before"))
    disk.mkdir()
    (disk / "run.json").write_text(json.dumps({"status": "stopped"}))
    (aside / "calibration" / "scenario_before").mkdir()  # as a calibration that is killed leaves it
    capsys.readouterr()
    for command in (["calibrate", "modes", str(city), "--accept"], ["run", str(city), *OPT, "--scenario", "modes"]):
        assert main(command) == 2
        said = capsys.readouterr().err
        assert "calibration modes was stopped before it finished" in said and f"waits in {aside}. Run" in said
    (aside / "calibration" / "scenario_before").rmdir()  # and as a run of its scenario does
    assert main(["calibrate", "modes", str(city), "--accept"]) == 0
    assert not (city / "scenarios" / "modes.yaml").exists()


def test_the_same_calibration_started_again_while_it_runs_is_refused_and_changes_nothing(done, capsys):
    """A second terminal: the run being written, and the last result it set aside, are left as they are."""
    import subprocess
    import sys

    city = done
    run = city / "runs" / "modes"
    meta = json.loads((run / "run.json").read_text())
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        (run / "run.json").write_text(json.dumps({**meta, **runs.process(), "status": "running", "pid": other.pid}))
        before = {p.relative_to(city): p.read_bytes() for p in city.rglob("*") if p.is_file()}
        capsys.readouterr()
        assert main(["calibrate", "modes", str(city), *OPT, "--passes", "2"]) == 2
        assert "is being written by a run that is still going" in capsys.readouterr().err
        assert {p.relative_to(city): p.read_bytes() for p in city.rglob("*") if p.is_file()} == before
        (city / "runs" / "modes.before" / "calibration" / "scenario_before").mkdir(parents=True)  # as it runs
        assert main(["calibrate", "modes", str(city), "--accept"]) == 2
        assert f"calibration modes is still running (process {other.pid}); wait for it" in capsys.readouterr().err
    finally:
        other.kill()
        other.wait()


def test_a_summarys_link_path_from_its_own_row_is_not_read_of_other_rows():
    """tours by destination county (destination.county_id) reads the tour's own destination: a model that chooses
    it is worked out row by row."""
    decl = ProjectDecl.load(Path(__file__).parent / "data" / "city").declarations()
    s = summaries.Summary("t", "stat", table="tours", where="person.age > 30", stat="count")
    assert calibrate._through_others(decl, s) == {("persons", "age")}  # not tours.person


# ------------------------------------------------------------------ targets counted from each rerun
def test_a_python_summary_is_calibrated_by_counting_it_again_in_each_pass(city, capsys):
    """Beside a target worked out from probabilities, which a rerun's own learning leaves alone."""
    calibration_city.counted(city, 0.3)
    assert main(["check", str(city), "--calibration", "modes"]) == 0
    out = capsys.readouterr().out
    assert "target low_train: 1 row, counted from each rerun" in out and "stops after tour_mode" in out
    assert "low_train is counted from each rerun, up to tour_mode, the last step that changes what it reads" in out
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "counted: low_train is " in out and "the other way" not in out
    folder = city / "runs" / "modes" / "calibration"
    rows = {r["row"]: r for r in pl.read_csv(folder / "targets.csv").iter_rows(named=True)}
    assert len(rows) == 3 and all(r["inside"] for r in rows.values())
    low = rows["low_train"]
    assert abs(low["gap_before"]) > 0.02 and low["inside"] and low["after"] == low["saved_run"]  # as the run drew it
    tours = pl.read_csv(city / "runs" / "modes" / "outputs" / "travel" / "summaries" / "low_train.csv")
    assert tours["share"][0] == pytest.approx(low["after"])
    assert "Counted from each rerun instead, as drawn: low_train." in (folder / "report.html").read_text()
    off = dict(pl.read_csv(folder / "shifts.csv").select("shift", "could_be_off").iter_rows())
    assert off["low train"] < 0.5 and "low train (" not in out  # held by the count, which no probabilities give


def _rare(city, body: str, csv: str, target: str) -> None:
    """Calibrate the train constant of the test city to the Python summary `counted`, which this body makes of the tours."""
    travel, folder = city / "packages" / "travel", city / "calibrations" / "modes"
    (travel / "counts.py").write_text(f"import polars as pl\n\n\ndef counted(tours):\n    {body}\n")
    file = travel / "models" / "summaries.yaml"
    line = "{python: counts.counted, reads: [tours.tour_mode, tours.income_group]}\n"
    file.write_text(file.read_text().replace("targets:\n", f"  counted: {line}  seen: {line}targets:\n"))
    (folder / "counted.csv").write_text(csv)
    (folder / "calibration.yaml").write_text(
        f"targets:\n  counted: {{file: counted.csv, {target}}}\n"
        "parameters:\n- {rows: {tour_mode: 'asc[*/train]'}, name: train, move: [-9, 9], link: counted}\n"
    )


def test_a_counted_row_that_a_later_pass_has_nobody_in_is_zero(city, capsys):
    """A group-by has no row for a mode that nobody chose. In the first pass that is a misspelt name."""
    shares = "return tours['tour_mode'].value_counts(name='share', normalize=True)"
    _rare(city, shares, "tour_mode,target\ntrain,0\n", "value: share, tolerance: 0.002")
    folder = city / "calibrations" / "modes"
    (folder / "seen.csv").write_text("tour_mode,target\ntrain,0\nhelicopter,0\n")
    seen = "  seen: {file: seen.csv, value: share, tolerance: 0.002, objective: false}\n"
    file = folder / "calibration.yaml"
    file.write_text(file.read_text().replace("parameters:\n", f"{seen}parameters:\n"))
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    out = capsys.readouterr().out
    assert "pass 2: 1 of 1 target rows inside, the furthest gap at 0.00 tolerances" in out
    assert "targets: counted: 0 of 1 target rows inside; no value for train\n" in out
    run = city / "runs" / "modes"
    table = pl.read_csv(run / "outputs" / "travel" / "summaries" / "counted.csv")
    assert "train" not in table["tour_mode"].to_list()
    rows = {(r["summary"], r["row"]): r for r in pl.read_csv(run / "calibration" / "targets.csv").iter_rows(named=True)}
    for name in ("counted", "seen"):  # calibrated to, and only reported
        row = rows[name, "train"]
        assert row["before"] > 0.1 and row["after"] == row["saved_run"] == 0 and row["inside"]
    never = rows["seen", "helicopter"]  # not in the first pass either
    assert np.isnan(never["before"]) and np.isnan(never["after"]) and not never["inside"]
    (folder / "counted.csv").write_text("tour_mode,target\ntrian,0\n")
    assert main(["calibrate", "modes", str(city), *OPT]) == 1
    assert "targets.counted: the run has no rows for the target row trian" in capsys.readouterr().err


def test_equal_bins_keep_their_values_after_the_first_pass(city, capsys):
    """Bins 0.1 wide, whose edge 0.30000000000000004 the target's file has as 0.3: counted from each rerun, and only reported."""
    travel, folder = city / "packages" / "travel", city / "calibrations" / "modes"
    (travel / "reach.py").write_text(
        "import polars as pl\n\n\n"
        "def reach(tours):\n"
        "    train = pl.col('tour_mode') == 'train'\n"
        "    return tours.select('tour_id', reach=pl.when(train).then(0.25).otherwise(0.05))\n"
    )
    package, model = travel / "package.yaml", "    as: tour_mode\n"
    step = "  - python: reach.reach\n    reads: [tours.tour_mode]\n    writes: [tours.reach]\n"
    package.write_text(package.read_text().replace(model, model + step))
    (folder / "bins.csv").write_text("lo,hi,target\n0.2,0.3,0.4\n")
    bins = "summary: {from: tours, value: reach, bins: {start: 0, width: 0.1}}, file: bins.csv, tolerance: 0.03"
    (folder / "calibration.yaml").write_text(
        f"targets:\n  counted: {{{bins}}}\n  seen: {{{bins}, objective: false}}\n"
        "parameters:\n- {rows: {tour_mode: 'asc[*/train]'}, name: train, move: [-3, 3], link: counted}\n"
    )
    assert main(["calibrate", "modes", str(city), *OPT]) == 0
    assert "the other way" not in capsys.readouterr().out
    run = city / "runs" / "modes"
    drawn = pl.read_csv(run / "outputs" / "travel" / "targets" / "counted.csv")["model"][0]
    for row in pl.read_csv(run / "calibration" / "targets.csv").iter_rows(named=True):
        assert row["before"] < 0.3 and row["inside"] and row["after"] == row["saved_run"] == pytest.approx(drawn)


@pytest.mark.parametrize(
    ("body", "csv", "target", "said"),
    [
        (  # the row is there, and nobody on the train leaves its share without a number
            "return tours.filter(pl.col('tour_mode') == 'train').select(share=(pl.col('income_group') == 'high').mean())",
            "target\n0.05\n",
            "value: share, tolerance: 0.01",
            "has an empty share for the target row counted, as a share of nobody is",
        ),
        (
            "return tours.group_by('tour_mode').agg(trips=pl.len())",
            "tour_mode,target\ntrain,0.4\n",
            "value: trips, tolerance: 0.5",
            "has no trips for the target row train, which the first pass had. A row that a pass lacks is 0 when value: is "
            "a column named count, sum or share",
        ),
    ],
    ids=["a share of nobody", "a column of another name"],
)
def test_a_counted_row_without_a_value_that_is_no_zero_stops_a_later_pass(city, capsys, body, csv, target, said):
    _rare(city, body, csv, target)
    assert main(["calibrate", "modes", str(city), *OPT]) == 1
    err = capsys.readouterr().err
    assert said in err and "targets.counted: calibration pass " in err


def test_a_target_no_probabilities_give_says_to_link_a_shift_to_it(city):
    decl = ProjectDecl.load(calibration_city.counted(city, 0.3, link=""))
    file = city / "calibrations" / "modes" / "calibration.yaml"

    def problem(raw):
        return calibrate.problems(Project(decl, None, build=False), calibration.parse(raw, "modes", file))[1][0]

    raw = yaml.safe_load(file.read_text())
    said = problem(raw)
    assert "a Python summary cannot be worked out from probabilities" in said and "with link: low_train under" in said
    # one that no step a shift reaches changes
    (file.parent / "count.csv").write_text("target\n500\n")
    raw["targets"] = {"tour_count": {"file": "count.csv", "tolerance": "5%"}}
    raw["parameters"][0]["link"] = "tour_count"
    assert "changes a column the summary reads, so no shift reaches it" in problem(raw)


def _replies(targets, links, down=(False,), column="share"):
    n = len(targets)
    target = SimpleNamespace(column=lambda s: column)
    m = SimpleNamespace(name="t", rerun=True, rows=pl.DataFrame({"x": range(n)}), target=target, summary=None)
    m.labels = [f"row {i}" for i in range(n)]
    shifts = [SimpleNamespace(name=f"s{k}") for k in range(len(links))]
    at = SimpleNamespace(matched=[m], links=np.array(links, bool), down=np.array(down), shifts=shifts)
    return at, lambda values: calibrate.Replies.first(at, np.array(targets, float), np.array(values, float))


def test_a_counted_share_first_answers_as_a_constant_does_then_as_the_reruns_showed():
    at, first = _replies([0.06], [[True]])
    r = first([0.041])
    shift = np.log(0.06 * 0.959 / (0.041 * 0.94))  # the difference of ln(p / (1 - p))
    assert r.at(np.array([0.041]), np.array([shift]))[0] == pytest.approx(0.06)
    assert r.table(np.array([0.041]))[0, 0] == pytest.approx(0.041 * 0.959)
    tolerance, logit = np.array([0.0025]), lambda p: np.log(p / (1 - p))
    assert r.learn(at, np.array([0.4]), np.array([0.0486]), tolerance) == []
    assert r.slope[0, 0] == pytest.approx((logit(0.0486) - logit(0.041)) / 0.4)
    # past the target: the next step goes between the two nearest passes on either side of it
    r.learn(at, np.array([1.0]), np.array([0.105]), tolerance)
    assert r.slope[0, 0] == pytest.approx((logit(0.105) - logit(0.0486)) / 0.6)
    r.learn(at, np.array([0.5]), np.array([0.055]), tolerance)
    assert r.slope[0, 0] == pytest.approx((logit(0.105) - logit(0.055)) / 0.5)


def test_a_counted_value_that_goes_the_other_way_is_named_and_keeps_its_direction():
    at, first = _replies([7.5], [[True]], column="miles")
    r = first([8.9])
    assert r.at(np.array([8.9]), np.array([0.1]))[0] == pytest.approx(8.9 * np.exp(0.1))  # a value above 0: by ratio
    (said,) = r.learn(at, np.array([-0.1]), np.array([9.9]), np.array([0.1]))
    assert "t: row 0 went from 8.9 to 9.9, the other way than its link says: check direction: of s0" in said
    assert r.slope[0, 0] == pytest.approx(calibrate.TRUST)
    # one that hardly moved is chance: nothing is said, and the next step is at most 1 / TRUST longer
    r = first([8.9])
    assert r.learn(at, np.array([-0.1]), np.array([8.95]), np.array([0.1])) == []
    assert r.slope[0, 0] == pytest.approx(calibrate.TRUST)
    down = _replies([7.5], [[True]], (True,), "miles")[1]([8.9])
    assert down.slope[0, 0] == -1


def test_two_shifts_linked_to_one_counted_row_share_what_it_did():
    at, first = _replies([0.5, 0.2], [[True, False], [True, False], [False, True]], (False,) * 3)
    r = first([0.4, 0.3])
    r.learn(at, np.array([0.2, 0.2, 0.0]), np.array([0.6, 0.3]), np.full(2, 0.01))
    did = np.log(0.6 / 0.4) - np.log(0.4 / 0.6)
    assert r.slope[0].tolist() == pytest.approx([did / 0.4, did / 0.4, 0.0])
    assert r.slope[1].tolist() == [0.0, 0.0, 1.0]  # its own shift did not move


def test_counted_shares_that_take_from_each_other_are_met():
    """More trains leave fewer on the bus: what each shift does to the other's row is learned too, or the solve would
    think that its own shift does too little there, or the opposite."""
    e = lambda x: np.exp(np.array([0.0, -0.5, -0.5]) + np.append(0.0, x))
    shares = lambda x: (e(x) / e(x).sum())[1:]
    x, target, tolerance, five = np.zeros(2), shares([1.2, 0.4]), np.full(2, 0.01), np.full(2, 5.0)
    at, first = _replies(target, np.eye(2), (False, False))
    values, r = shares(x), first(shares(x))
    for _ in range(4):
        expected = lambda to, x=x, values=values: r.at(values, to - x)
        x = solve(expected, x, -five, five, target, tolerance, table=r.table(values), at=values).x
        values = shares(x)
        assert r.learn(at, x, values, tolerance) == []
    assert np.abs(values - target).max() < 0.1 * tolerance[0] and x.tolist() == pytest.approx([1.2, 0.4], abs=0.01)
    assert (np.sign(r.slope) == [[1, -1], [-1, 1]]).all()
