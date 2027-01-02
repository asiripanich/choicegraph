"""The calibrated Bay Area example: what build.py --calibrated adds to the project, and how targets.py turns MTC's tables into targets.
The tables here are made up; the real workbooks are never part of a test."""

import polars as pl
import pytest
import yaml

from choicegraph import cli
from choicegraph.core.check.graph import describe
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.spec_files import load_sample_spec, load_spec
from region_project import ROOT, build, load

targets = load("mtc_region_targets", ROOT / "examples" / "mtc" / "loop-region" / "targets.py")
PURPOSES = {ours: theirs for theirs, ours in targets.PURPOSES.items()}


@pytest.fixture()
def project(tmp_path):
    where = tmp_path / "data", tmp_path / "links.parquet", tmp_path / "skims"
    return build.make_project(
        tmp_path / "project", *where, 10, transit=True, shadow_pricing="expected", calibrated=True
    )


def _tour_sheet(tours: dict, total: str = "Total", names=PURPOSES) -> list[tuple]:
    """MTC's sheet of tours: a table a purpose, of a row a mode and a column for each kind of household."""
    rows: list[tuple] = [("Tour Mode Choice Targets",)]
    for purpose, theirs in names.items():
        rows += [(theirs,), (None, "Autos = 0", "Autos < Workers", "Autos >= Workers", "Total")]
        rows += [(mode, *n, sum(n)) for mode, n in tours.get(purpose, {}).items()]
        rows += [(total, 0, 0, 0, 0), (None,) * 5]
    return [*rows, ("All Tours",), ("Walk", 9e9, 9e9, 9e9, 9e9)]


def test_a_calibrated_project_adds_the_commute_terms_to_the_starters_model(project):
    chain = [ProjectDecl.load(project, flow=flow).run for flow in (None, "demand")]
    assert chain[0] != chain[1]
    mine, shipped = (
        yaml.safe_load((at / "workplace_location.yaml").read_text(encoding="utf-8"))
        for at in (project / "packages/activitysim/models", build.MODELS)
    )
    new = [u for u in mine["utilities"] if u not in shipped["utilities"]]
    terms = [f"commute_to_{area}" for area in build.WORK_AREAS]
    assert [u.split("[")[0] for u in new] == [f"p.{t}" for t in terms]
    assert mine["keys"].pop("home_area")["values"] == list(build.WORK_AREAS)
    mine["labels"].pop("home and work area")
    assert mine | {"utilities": shipped["utilities"]} == shipped
    sample = load_sample_spec(load_spec(project / "packages/activitysim/models/workplace_location.yaml"))
    assert {*terms} < sample.parameter_names()


def test_a_school_of_a_calibrated_project_takes_a_fifth_more_pupils_than_its_places(project):
    mine, shipped = (
        yaml.safe_load((at / "school_location.yaml").read_text(encoding="utf-8"))
        for at in (project / "packages/activitysim/models", build.MODELS)
    )
    given, was = mine.pop("shadow_pricing"), shipped.pop("shadow_pricing")
    assert mine == shipped
    assert was["supply"].startswith("where(")  # one term, so that the share multiplies all of it
    # a sample of one household in 10 has a tenth of the pupils
    assert given == was | {"balance": "ceiling", "supply": f"0.12 * {was['supply']}"}


def test_riders_stay_as_counted_and_the_other_modes_share_the_rest_of_the_runs_tours():
    sheet = _tour_sheet(
        {
            "work": {"Drive Alone": (0, 10, 60), "Walk": (4, 5, 20), "TNC-Single": (1, 0, 0), "Walk-Transit": (15, 5, 20)},
            "school": {"SR2": (1, 2, 3), "SR3+": (0, 1, 1), "Drive-Transit": (0, 0, 2)},
        }
    )  # fmt: skip
    observed = targets.tours_by_mode(sheet)
    assert (
        observed["school", "any", "shared ride"] == 8
    )  # too few surveyed to tell by cars, or by the people in the car
    assert observed["work", "none", "ride hail"] == 1
    # the run has 200 work tours of households with a car for each worker, where the survey has 100
    run = {("work", "enough"): 200.0, ("school", "any"): 10.0}
    found = {row[:3]: row[3:] for row in targets.mode_shares(observed, dict.fromkeys(run, 400.0), run)}
    assert found["work", "enough", "walk to transit"] == (0.1, 0.005, None)  # 20 riders, whatever the run's tours
    assert found["work", "enough", "drive alone"][0] == pytest.approx(0.9 * 60 / 80)
    assert found["work", "enough", "walk"] == (pytest.approx(0.9 * 20 / 80), pytest.approx(0.0409, abs=1e-4), 400)
    for key in run:
        assert sum(share for (*of, _), (share, *_) in found.items() if tuple(of) == key) == pytest.approx(1)
    assert ("school", "any", "drive alone") not in found
    with pytest.raises(SystemExit, match="20 transit tours were counted and the run has 21"):
        targets.mode_shares(observed, {("work", "enough"): 400.0}, {("work", "enough"): 21.0})


def test_the_commutes_keep_the_censuss_pattern_and_the_runs_workers_and_jobs():
    census = {("a", "a"): 8.0, ("a", "b"): 2.0, ("b", "a"): 1.0, ("b", "b"): 9.0}
    run = {("a", "a"): 10.0, ("a", "b"): 20.0, ("b", "a"): 5.0, ("b", "b"): 5.0}
    out = targets.balanced(census, run)
    for side in (0, 1):
        for area in "ab":
            assert sum(n for k, n in out.items() if k[side] == area) == pytest.approx(
                sum(n for k, n in run.items() if k[side] == area)
            )
    odds = lambda t: t["a", "a"] * t["b", "b"] / (t["a", "b"] * t["b", "a"])
    assert odds(out) == pytest.approx(odds(census))


def test_the_tables_of_kinds_trips_and_samples_are_read_by_their_names():
    kinds = _tour_sheet(
        {"work": {"Local": (1, 2, 3), "Ferry-Walk": (0, 0, 2)}, "university": {"Local": (1, 0, 0)}, "school": {"Local": (1, 0, 0)}},
        names={p: t for p, t in PURPOSES.items() if p != "joint"},
    )  # fmt: skip
    assert targets.tours_by_kind(kinds) == {
        ("work", "local bus"): 6,
        ("work", "light rail and ferry"): 2,
        ("university", "local bus"): 1,
        ("school", "local bus"): 1,
    }
    head = ("Trip Mode", "Drive Alone", "SR2", "SR3+", "Walk", "Bike", "Walk-Transit")
    trips = [("Trip Mode Choice Targets",)]
    for theirs in PURPOSES.values():
        trips += [(theirs,), head, ("SR2", None, 5, 1, 0, 0, 2), ("Walk-Local", 0, 0, 0, 0, 0, 4)]
        trips += [("Drive-Local", 0, 0, 0, 0, 0, 2), ("All Trip Modes", 9, 9, 9, 9, 9, 9)]
    found = targets.trips_by_mode(trips)
    assert found["work", "walk to transit", "transit"] == 6 and ("joint", "shared ride, 2", "walk") not in found
    shares = {row[:-1]: row[-1] for row in targets.shares(found)}
    assert (
        shares["work", "walk to transit", "shared ride, 2"]
        == shares["school", "walk to transit", "shared ride"]
        == 0.25
    )
    assert found["work", "shared ride, 2", "shared ride, 2"] == 5 and found["school", "shared ride", "shared ride"] == 6
    assert ("work", "shared ride, 2", "transit") not in shares  # a way that no one went

    sheet = [
        (None, f"{name} Tours By Tour Mode and Auto Sufficiency") for name in ("Work", "Joint Maintenance", "At-Work")
    ]
    rows = [r for title in sheet for r in (title, (None, "01_Walk", 1, 1, 1), (None, "Total", 2, 3, 4, 9))]
    assert targets.surveyed(rows) == {
        ("work", "none"): 2, ("work", "fewer than workers"): 3, ("work", "enough"): 4, ("joint", "any"): 9, ("at work", "any"): 9,
    }  # fmt: skip


def test_the_calibrations_read_the_times_that_the_last_loop_settled_on(project):
    skims = lambda: yaml.safe_load((project / "project.yaml").read_text(encoding="utf-8")).get("skims")
    for run, versions in (("one", ("iter_02", "iter_03")), ("two", ("iter_11", "iter_09"))):
        for version in versions:
            (project / "runs" / run / "state/skims" / version).mkdir(parents=True)
        targets.read_settled_times(project, project / "runs" / run)
        assert skims() == ["skims.omx", (project / "runs" / run / "state/skims" / max(versions)).as_posix()]
    targets.read_settled_times(project, project / "runs/places")  # a run with no loop leaves them as they are
    assert skims()[1].endswith("iter_11")


@pytest.mark.slow  # check reads 33 specs
def test_every_line_of_a_calibration_moves_a_coefficient_and_every_target_has_a_group(project, monkeypatch, capsys):
    """targets.py on tables with a tour of each mode for each purpose, and the calibrations that they are for, checked."""
    every = {p: dict.fromkeys([*targets.MODES, *targets.KINDS], (5, 5, 5)) for p in PURPOSES}
    trip_table = [
        ("Trip Mode", *targets.CALIBRATED_TOURS),
        *((m, 5, 5, 5) for m in ("SR2", "Walk")),
        ("All Trip Modes", 0, 0, 0),
    ]
    sheets = {
        "CountyFlows": {(h, w): 10.0 for h in range(1, 10) for w in range(1, 10)},
        "CHTS AvgTripLen": [("District", "Work", "Univ", "Schl"), ("Total", 12.0, 9.0, 3.0)],
        "calibration_simplemodes": _tour_sheet(every),
        "calibration_trnsubmodes": _tour_sheet(every),
        "targets": [
            row
            for t in PURPOSES.values()
            for row in (
                (None, t.removeprefix("Individual ").replace("Joint", "Joint Maintenance") + " Tours By Tour Mode"),
                (None, "Total", 99, 99, 99, 297),
            )
        ],
        "calibration": [row for t in PURPOSES.values() for row in ((t,), *trip_table)],
    }
    monkeypatch.setattr(targets, "fetch", lambda *_: {"a": None, "b": None, "c": None})
    monkeypatch.setattr(targets, "read_sheet", lambda _, sheet: sheets[sheet])
    monkeypatch.setattr(targets, "workers_by_county", lambda rows: rows)
    made = project / "runs/base/outputs/activitysim/summaries"
    made.mkdir(parents=True)
    areas = list(build.WORK_AREAS)
    pl.DataFrame(
        [(h, w, 50) for h in areas for w in areas], schema=["home_area", "work_area", "count"], orient="row"
    ).write_csv(made / "commutes.csv")
    groups = dict.fromkeys(targets.group(p, c) for p in PURPOSES for c in targets.CARS)
    pl.DataFrame(
        [(*g, "walk", 500) for g in groups], schema=["mtc_purpose", "mtc_cars", "mtc_mode", "count"], orient="row"
    ).write_csv(made / "tour_modes.csv")
    targets.main(project, project / "runs/base", project)
    graphs = {}  # of each flow, made once: the project is the same for the three
    monkeypatch.setattr(
        cli,
        "describe",
        lambda *a, flow=None, **k: graphs.get(flow) or graphs.setdefault(flow, describe(*a, flow=flow, **k)),
    )
    for name in ("places", "tours", "trips"):
        assert cli.main(["check", str(project), "--calibration", name]) in (None, 0), capsys.readouterr().out
        assert "no problems" in capsys.readouterr().out, name
