"""Calibration: targets beside summaries, calibrations/<name>.yaml and `choicegraph calibrate` (docs/calibration.md)."""

import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import yaml

import choicegraph
from choicegraph import SpecError
from choicegraph.cli import main
from choicegraph.core import calibrate, calibration
from choicegraph.core.calibration_solve import solve
from choicegraph.core.graph import describe
from choicegraph.core.project import Project
from choicegraph.core.project_decl import ProjectDecl
from choicegraph.core.summaries import merge_files, parse_summaries
from choicegraph.core.targets import against, parse_targets
from citydata import copy_city

OPT = ["--option", "households=600"]
TRUTH = {"asc[*/train]": 0.4, "asc[low/train]": 0.7, "asc[*/bike]": -3.3, "asc[high/bike]": -3.8, "asc[*/walk]": 1.3}
SUMMARIES = """  mode_shares: {from: tours, share_of: tour_mode}
  modes_by_income: {from: tours, share_of: tour_mode, within: [income_group]}
  cost_by_mode: {from: tours, value: 10 * (period == 'am'), stat: mean, by: [tour_mode]}
"""
CALIBRATION = """description: mode shares to invented targets
match: [mode_shares]
adjust:
  - rows: {tour_mode: "asc[*/train|bike|walk]"}
    per: alt
    limit: [-2, 2]
    name: asc
watch: [modes_by_income]
"""


@pytest.fixture()
def city(tmp_path):
    """The test city with the mode choice written to tours.tour_mode, summaries of it, a target for the mode shares
    (the shares its probabilities give at TRUTH's constants) and a calibration that moves three of the constants."""
    proj = copy_city(tmp_path / "city")
    package = proj / "packages" / "travel" / "package.yaml"
    step = "  - model: models/tour_mode.yaml\n"
    assert step in package.read_text()
    package.write_text(package.read_text().replace(step, step + "    as: tour_mode\n"))
    models = proj / "packages" / "travel" / "models"
    (models / "summaries.yaml").write_text((models / "summaries.yaml").read_text() + SUMMARIES)
    cg = choicegraph.open(proj, households=600)
    cg.run_until("tour_mode")
    shares = cg.model("tour_mode").with_coefficients(TRUTH).shares()
    (models / "targets").mkdir()
    shares.select(pl.col("alternative").alias("tour_mode"), pl.col("share").alias("target")).write_csv(
        models / "targets" / "mode_shares.csv"
    )
    with (models / "summaries.yaml").open("a") as f:
        f.write("targets:\n  mode_shares: {file: targets/mode_shares.csv, tolerance: 0.005, source: invented}\n")
    (proj / "calibrations").mkdir()
    (proj / "calibrations" / "modes.yaml").write_text(CALIBRATION)
    return proj


# ------------------------------------------------------------------ targets
def _summary(body):
    return parse_summaries({"summaries": {"s": body}}, "summaries.yaml")["s"]


def test_a_summary_is_set_beside_its_target_row_by_row(tmp_path):
    s = _summary({"from": "trips", "share_of": "mode"})
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "t.csv").write_text("mode,target,tolerance,note\ncar,0.7,,\nwalk,0.2,10%,few\nbus,0.1,,\n")
    find = lambda rel: tmp_path / rel  # noqa: E731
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
    "body, csv, problem",
    [
        ({"file": "t.csv"}, "mode,target\ncar,1\n", "needs tolerance:"),
        ({"file": "none.csv", "tolerance": 0.1}, "mode,target\ncar,1\n", "no file models/none.csv"),
        ({"file": "t.csv", "tolerance": 0}, "mode,target\ncar,1\n", "tolerance: is above 0"),
        ({"file": "t.csv", "tolerance": 0.1, "weight": 2}, "mode,target\ncar,1\n", "unknown keys"),
    ],
)
def test_a_target_that_cannot_be_read_says_why(tmp_path, body, csv, problem):
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "t.csv").write_text(csv)
    s = _summary({"from": "trips", "share_of": "mode"})
    with pytest.raises(SpecError, match=problem):
        parse_targets({"s": body}, {"s": s}, lambda rel: tmp_path / rel, "summaries.yaml")
    with pytest.raises(SpecError, match="there is no summary other"):
        parse_targets({"other": {"file": "t.csv", "tolerance": 1}}, {"s": s}, lambda rel: tmp_path / rel, "x")


def test_lint_checks_a_targets_file_against_its_summary(city):
    assert describe(city).problems == []
    file = city / "packages" / "travel" / "models" / "targets" / "mode_shares.csv"
    file.write_text("mode,target\ntrain,0.4\n")
    assert any("has the columns tour_mode, target" in p for p in describe(city).problems)
    file.write_text("tour_mode,target\ntrain,0.8\nbus,0.4\n")
    assert any("add up to at most 1" in p for p in describe(city).problems)


def test_a_run_writes_each_summary_beside_its_target(city, capsys):
    assert main(["run", str(city), *OPT, "-q", "--no-compile"]) == 0
    assert "targets: mode_shares: " in capsys.readouterr().out
    table = pl.read_csv(city / "runs" / "base" / "outputs" / "travel" / "targets" / "mode_shares.csv")
    assert table.columns == ["tour_mode", "model", "target", "gap", "tolerance", "inside", "noise"]
    shares = pl.read_csv(city / "runs" / "base" / "outputs" / "travel" / "summaries" / "mode_shares.csv")
    assert dict(zip(table["tour_mode"], table["model"])) == dict(zip(shares["tour_mode"], shares["share"]))
    assert not table["inside"].all()  # the project is not calibrated yet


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


def test_a_child_project_adds_a_target_to_its_parents_summary(city, tmp_path):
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
    kept = yaml.safe_load(
        (child / "runs" / "base" / "config" / "packages" / "travel" / "models" / "summaries.yaml").read_text()
    )
    assert set(kept["targets"]) == {"mode_shares", "tour_periods"}  # the run's own copy holds both files' entries


# ------------------------------------------------------------------ rows follow the coefficients file
def test_scenario_rows_reach_every_step_that_reads_the_coefficients_file(city):
    models = city / "packages" / "travel" / "models"
    text = (models / "tour_mode.yaml").read_text().replace("model: tour_mode", "model: mode_again")
    (models / "mode_again.yaml").write_text(text)  # a second model on the same tour_mode.csv
    package = city / "packages" / "travel" / "package.yaml"
    package.write_text(
        package.read_text().replace("    as: tour_mode\n", "    as: tour_mode\n  - model: models/mode_again.yaml\n")
    )
    (city / "scenarios").mkdir()
    (city / "scenarios" / "dear.yaml").write_text("coefficients: {tour_mode: dear.csv}\n")
    (city / "scenarios" / "dear.csv").write_text("name,index,value\nb_cost,,-0.7\n")
    base, scen = choicegraph.open(city, households=60), choicegraph.open(city, households=60, scenario="dear")
    for cg in (base, scen):
        cg.run_until("mode_again")
    expected = base.model("mode_again").with_coefficients({"b_cost": -0.7}).probabilities()
    assert scen.model("mode_again").probabilities().equals(expected)
    scen.finish()
    reads = json.loads((scen.save(city / "runs" / "dear") / "run.json").read_text())["state"]["reads"]
    assert all(any(f.endswith("dear.csv") for f in reads[step]) for step in ("travel:tour_mode", "travel:mode_again"))


# ------------------------------------------------------------------ the calibration file
def test_a_calibration_file_is_read_and_its_mistakes_named(city):
    cal = calibration.read(ProjectDecl.load(city).chain, "modes")
    assert [m.summary for m in cal.match] == ["mode_shares"] and cal.models == ["tour_mode"]
    assert (cal.adjust[0].per, cal.adjust[0].lo, cal.adjust[0].hi) == (("alt",), -2.0, 2.0)
    with pytest.raises(SpecError, match="the project has no calibrations/mode.yaml; closest: modes"):
        calibration.read(ProjectDecl.load(city).chain, "mode")
    good = yaml.safe_load(CALIBRATION)
    for change, problem in [
        ({"match": []}, "needs match:"),
        ({"adjust": []}, "needs adjust:"),
        ({"watch": ["mode_shares"]}, "under match: and watch:"),
        ({"passes": 0}, "passes: is a whole number"),
        ({"targets": {}}, "no key 'targets'"),
        ({"adjust": [{"rows": {"tour_mode": "asc"}, "limit": [1, 2]}]}, r"limit: is \[lowest, highest\]"),
        ({"adjust": [{"rows": {"tour_mode": "asc"}, "per": "zone"}]}, "per: is one or more of name, index, alt"),
        ({"adjust": [{"rows": {"tour_mode": "asc[low"}}]}, "is not a row pattern"),
    ]:
        with pytest.raises(SpecError, match=problem):
            calibration.parse({**good, **change}, "modes", city / "calibrations" / "modes.yaml")


def _shifts(city, adjust):
    cal = calibration.parse({"match": ["mode_shares"], "adjust": adjust}, "x", city / "calibrations" / "x.yaml")
    light = Project(ProjectDecl.load(city), None, build=False)
    table = light.compiled(light.step("tour_mode")[1])[1].coefficients
    return calibration.shifts(cal, {"tour_mode": table})


def test_row_patterns_pick_cells_of_the_csv_and_per_splits_them_into_shifts(city):
    found, _ = _shifts(city, [{"rows": {"tour_mode": "asc[*/train|bike]"}, "per": "alt", "name": "asc"}])
    assert [(s.name, [(c.index, c.alt, c.value) for c in s.cells]) for s in found] == [
        ("asc {train}", [("low", "train", 0.1), ("*", "train", -0.2)]),
        ("asc {bike}", [("*", "bike", -2.5), ("high", "bike", -3.0)]),
    ]
    one, _ = _shifts(city, [{"rows": {"tour_mode": ["b_cost", "wtp_ivt[bus]"]}}])
    assert len(one) == 1 and [c.name for c in one[0].cells] == ["b_cost", "wtp_ivt"]
    rows = calibration.rows(found, [0.5, 0.0])["tour_mode"]  # a shift at 0 changes nothing
    assert rows.to_dicts() == [
        {"name": "asc", "index": "low/train", "value": 0.6},
        {"name": "asc", "index": "*/train", "value": 0.3},
    ]
    for adjust, problem in [
        ([{"rows": {"tour_mode": "asc[*/tram]"}}], "is no cell of its coefficients file"),
        ([{"rows": {"tour_mod": "asc"}}], "the run has no model tour_mod .*closest: tour_mode"),
        ([{"rows": {"tour_mode": "asc"}}, {"rows": {"tour_mode": "asc[low/bus]"}, "name": "b"}], "moved by two shifts"),
    ]:
        with pytest.raises(SpecError, match=problem):
            _shifts(city, adjust)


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


# ------------------------------------------------------------------ summaries from probabilities
def test_a_summary_worked_out_from_probabilities_is_the_expected_one(city):
    cg = choicegraph.open(city, households=600)
    wanted = {
        name: cg.declarations.packages["travel"].summaries[name]
        for name in ("mode_shares", "modes_by_income", "cost_by_mode")
    }
    found, notes = calibrate.drivers(cg, wanted)
    assert notes == [] and {name: [d.name for d in ds] for name, ds in found.items()} == dict.fromkeys(
        wanted, ["tour_mode"]
    )
    call = calibrate._walk(cg, found["mode_shares"])["tour_mode"]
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
    assert main(["lint", str(city), "--calibration", "modes"]) == 0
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
    for name in ("cells.csv", "passes.csv", "sensitivity.csv", "report.html", "watch/modes_by_income.csv"):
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
    capsys.readouterr()
    assert main(["calibrate", "modes", str(city), "--accept"]) == 0
    assert "tour_mode.csv: 5 cells written" in capsys.readouterr().out
    after = csv.read_text().splitlines()
    changed = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
    assert len(before) == len(after) and changed == [1, 2, 3] and after[2].endswith(",mid and high income")
    assert not (city / "scenarios" / "modes.yaml").exists() and not list((city / "scenarios").glob("modes_*.csv"))
    assert main(["run", str(city), "--name", "accepted", *OPT, "-q", "--no-compile"]) == 0
    accepted = pl.read_csv(city / "runs" / "accepted" / "outputs" / "travel" / "summaries" / "mode_shares.csv")
    assert np.allclose(accepted["share"], both[0]["share"])
    assert main(["calibrate", "modes", str(city), "--accept"]) == 1  # nothing left to accept
    assert "accepted already" in capsys.readouterr().out


def test_calibrate_says_what_it_cannot_do(city):
    decl = ProjectDecl.load(city)
    light = Project(decl, None, build=False)

    def problem(change):
        cal = calibration.parse(
            {**yaml.safe_load(CALIBRATION), **change}, "modes", city / "calibrations" / "modes.yaml"
        )
        return calibrate.problems(light, cal)[1]

    assert problem({}) == []
    assert "the summary has no target" in problem({"match": ["modes_by_income"], "watch": []})[0]
    assert "no summary of that name" in problem({"match": ["mode_share"]})[0]
    assert (
        "no model that a call can stand in for" in problem({"match": ["tour_count"]})[0]
        or "has no target" in problem({"match": ["tour_count"]})[0]
    )
    assert "watch: nothing" in problem({"watch": ["nothing"]})[0]
    # a scenario someone wrote under the calibration's name is not replaced
    (city / "scenarios").mkdir()
    (city / "scenarios" / "modes.yaml").write_text("description: mine\nconstants: {}\n")
    assert main(["calibrate", "modes", str(city), *OPT]) == 1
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
    (proj / "calibrations").mkdir()
    body = 'match: [mode_share]\nadjust:\n  - {rows: {tour_mode: "asc[*/train|bike]"}, per: alt}\n'
    (proj / "calibrations" / "modes.yaml").write_text(body)
    assert main(["lint", str(proj), "--calibration", "modes"]) == 1
    out = capsys.readouterr().out
    assert "tour_mode is inside a loop" in out and "`flow:`" in out
    # the same steps once, with no loop: a flow the calibration names
    project = proj / "project.yaml"
    project.write_text(project.read_text().replace(LOOP_RUN.rstrip("\n"), FLOWS))
    (proj / "calibrations" / "modes.yaml").write_text(body + "flow: once\n")
    assert main(["lint", str(proj), "--calibration", "modes"]) == 0
    assert main(["calibrate", "modes", str(proj), *OPT]) == 0
    out = capsys.readouterr().out
    assert "2 of 2 target rows inside" in out
    # the loop, run with what the calibration found
    assert main(["run", str(proj), "--scenario", "modes", *OPT]) == 0
    assert "targets: mode_share:" in capsys.readouterr().out


def test_a_shift_stops_at_its_limit_and_the_report_says_so(city, capsys):
    file = city / "calibrations" / "modes.yaml"
    file.write_text(file.read_text().replace("limit: [-2, 2]", "limit: [-0.2, 0.2]"))
    assert main(["calibrate", "modes", str(city), *OPT, "--passes", "3"]) == 0
    out = capsys.readouterr().out
    assert "(at its limit)" in out and "7 of 7 target rows inside" not in out
    shifts = pl.read_csv(city / "runs" / "modes" / "calibration" / "shifts.csv")
    assert shifts["at_limit"].all() and np.abs(shifts["value"]).max() <= 0.2 + 1e-12
    assert Path(city / "runs" / "modes" / "calibration" / "report.html").read_text().count("<svg") == 1


# ------------------------------------------------------------------ two models at once, on the MTC slice
JOINT = """description: work tour modes and the distance to work, together
match: [work_tour_modes, work_distance]
adjust:
  - rows: {tour_mode_choice: "ASC_*[work/SHARED*]"}
    name: shared ride
  - rows: {tour_mode_choice: "ASC_*[work/WALK_*]"}
    name: walk to transit
  - rows: {workplace_location: "dist_0_1|dist_1_2"}
    per: name
    limit: [-1, 1]
    name: distance
"""


def test_spsa_lowers_the_same_loss_within_the_limits_and_is_repeatable():
    from choicegraph.core.calibration_solve import SpsaState, spsa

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
    from choicegraph.core.calibration_solve import spsa

    truth = np.array([0.5, 0.5])

    def values(x):  # the second shift does a twentieth of what the first does
        return np.array([x[0], 0.05 * x[1]])

    args = (values, np.zeros(2), np.full(2, -2.0), np.full(2, 2.0), values(truth), np.full(2, 0.01))
    one = spsa(*args, iterations=100)
    each = spsa(*args, iterations=100, per_parameter=True)
    gap = lambda found: np.abs(found.x - truth).max()  # noqa: E731
    assert gap(each) < gap(one) / 3
    assert each.reason == "inside" and each.calls <= 1 + 2 + 2 * 5 + 2 * 100 + 1  # one call more for each shift


def test_method_names_the_solve_and_its_options(city, capsys):
    path = city / "calibrations" / "modes.yaml"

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


@pytest.mark.slow
def test_tour_mode_and_workplace_are_calibrated_together_on_the_mtc_slice(tmp_path, capsys):
    from mtcdata import copy_slice, copy_starter

    root, data = copy_starter(tmp_path / "mtc"), copy_slice(tmp_path / "data")
    with (root / "project.yaml").open("a") as f:  # a sample this small has no use for shadow prices
        f.write("steps:\n  activitysim.school_location: {with: {shadow_pricing: null}}\n")
        f.write("  activitysim.workplace_location: {with: {shadow_pricing: null}}\n")
    models = root / "packages" / "activitysim" / "models"
    (models / "targets").mkdir()
    (models / "targets" / "work_tour_modes.csv").write_text("tour_mode,target\nWALK,0.1\n")  # filled in below
    (models / "targets" / "work_distance.csv").write_text("lo,hi,target\n0,0.4,0.1\n")
    with (models / "summaries.yaml").open("a") as f:
        f.write("  work_tour_modes: {from: tours, where: tour_type == 'work', share_of: tour_mode}\n")
        f.write("  work_distance: {from: persons, value: distance_to_work, bins: [0, 0.4, 0.8, 1.2, .inf]}\n")
        f.write("targets:\n  work_tour_modes: {file: targets/work_tour_modes.csv, tolerance: 0.01}\n")
        f.write("  work_distance: {file: targets/work_distance.csv, tolerance: 0.01}\n")
    (root / "calibrations").mkdir()
    (root / "calibrations" / "joint.yaml").write_text(JOINT)
    # the targets: what the models' probabilities give at shifts the calibration should find again
    decl = ProjectDecl.load(root)
    cal = calibration.read(decl.chain, "joint")
    project = Project(decl, None, "first", run_dir=tmp_path / "first", data_dir=str(data))
    at = calibrate.plan(project, cal)
    assert [d.name for d in at.listed] == ["workplace_location", "tour_mode_choice", "atwork_subtour_mode_choice"]
    assert project._label_at(at.start) == "school_location"  # it reads tour_mode_choice.csv for its mode logsum
    truth = np.array([0.5, 0.6, -0.4, 0.3])
    tables = calibrate.Pass(project, at, np.zeros(4)).tables(truth)
    tables["work_tour_modes"].select("tour_mode", pl.col("share").alias("target")).write_csv(
        models / "targets" / "work_tour_modes.csv"
    )
    tables["work_distance"].select("lo", "hi", pl.col("share").alias("target")).write_csv(
        models / "targets" / "work_distance.csv"
    )
    assert main(["calibrate", "joint", str(root), "--option", f"data_dir={data}"]) == 0
    out = capsys.readouterr().out
    assert "worked out from the probabilities of workplace_location" in out
    targets = pl.read_csv(root / "runs" / "joint" / "calibration" / "targets.csv")
    assert targets["inside"].all() and (targets["gap_before"].abs() > targets["tolerance"]).any()
    shifts = pl.read_csv(root / "runs" / "joint" / "calibration" / "shifts.csv")
    assert np.abs(shifts["value"].to_numpy() - truth).max() < 0.15
    assert pl.read_csv(root / "runs" / "joint" / "calibration" / "passes.csv").height <= 4
    assert set(yaml.safe_load((root / "scenarios" / "joint.yaml").read_text())["coefficients"]) == {
        "tour_mode_choice",
        "workplace_location",
    }
