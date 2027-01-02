"""The MTC starter and its demand and supply loop, run whole on a checked-in slice of prototype_mtc.

tests/data/mtc holds 25 zones and 200 households (see its README.md), so CI runs every step of the starter and the
loop of examples/mtc/loop with no download. The loop runs on a small invented road network, not MTC's."""

import re
import shutil
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.cli import main as cli
from choicegraph.core.check.graph import describe
from choicegraph.core.explain import car_routes
from choicegraph.core.explain.network_nodes import Nodes
from choicegraph.core.explain.run_to_read import OpenRun
from choicegraph.core.explain.zone_names import Places
from choicegraph.skimstore import SkimStore
from choicegraph.testing import LOG_DIGITS
from mtcdata import copy_slice, copy_starter, toy_roads, toy_transit

pytestmark = pytest.mark.slow

ROOT = Path(__file__).resolve().parents[1]
FINAL = ("final_households", "final_persons", "final_tours", "final_trips")


def _run(project: Path, data: Path, *args: str) -> None:
    assert cli(["run", str(project), "--inputs-dir", str(data), "--no-compile", *args]) in (0, None)


def _final(project: Path, name: str) -> pl.DataFrame:
    return pl.read_parquet(project / "runs/base/outputs/activitysim" / f"{name}.parquet")


SCHEDULING = tuple(f"{k}_tour_scheduling" for k in ("mandatory", "joint", "non_mandatory")) + (
    "atwork_subtour_scheduling",
)


def _chances_are_the_logged_ones(run: Path) -> None:
    """Every model that chooses hours in rounds, called on the finished run: for all its choosers, and for one alone."""
    cg = choicegraph.load(run)
    models = [m for m in cg.log.models if any(m.startswith(k) for k in SCHEDULING)]
    assert len(models) >= 4
    for model in models:
        logged = cg.log.choices(model).select("key", alternative="option", logged="prob").sort("key")
        chances = cg.model(model).probabilities()
        both = logged.join(chances, on=["key", "alternative"], how="left")
        assert both.height and both["prob"].to_list() == pytest.approx(both["logged"].to_list(), abs=LOG_DIGITS), model
        one = logged["key"][logged.height // 2]
        assert cg.model(model).probabilities(keys=[one]).equals(chances.filter(pl.col("key") == one)), model


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    return copy_slice(tmp_path_factory.mktemp("slice"))


def test_the_starter_runs_every_step_on_the_slice(starter_run):
    whole = starter_run
    steps = pl.read_csv(whole / "runs/base/steps.csv")
    planned = [n for n in describe(whole).nodes.values() if n.order]
    assert steps.height == len(planned) > 40
    assert (steps["seconds"] >= 0).all()
    households, persons, tours, trips = (_final(whole, name) for name in FINAL)
    assert households.height == 200
    assert persons.height == 322
    assert tours.height > 200 and trips.height > 500
    assert set(tours["person_id"]) <= set(persons["person_id"])
    assert set(trips["tour_id"]) <= set(tours["tour_id"])


def test_free_transit_from_age_65_changes_no_home_without_a_person_of_that_age(starter_run, data, tmp_path):
    project = copy_starter(tmp_path / "mtc")
    (project / "segments.yaml").write_text("over_65: {persons: age >= 65}\n", encoding="utf-8")
    (project / "scenarios").mkdir(exist_ok=True)
    text = 'groups: {over_65: {skims: {times: {"*_FAR": 0}}}}\n'
    (project / "scenarios/free_over_65.yaml").write_text(text, encoding="utf-8")
    _run(project, data, "--scenario", "free_over_65", "--name", "base")
    homes, persons, tours, trips = (_final(project, name) for name in FINAL)
    old = set(persons.filter(pl.col("age") >= 65)["household_id"])
    assert 0 < len(old) < homes.height
    others = ~pl.col("household_id").is_in(list(old))
    for name, table in zip(FINAL, (homes, persons, tours, trips), strict=True):
        assert table.filter(others).equals(_final(starter_run, name).filter(others)), name
    assert not trips.equals(_final(starter_run, "final_trips"))


@pytest.mark.filterwarnings("ignore:.* has its utilities computed on the tables as the run ended")
def test_a_finished_run_goes_through_the_rounds_of_its_scheduling_models_again(starter_run):
    """renumber_tours has numbered the tours again since: the numbers that the models read come from the log."""
    _chances_are_the_logged_ones(starter_run / "runs/base")


@pytest.mark.filterwarnings("ignore:.* has its utilities computed on the tables as the run ended")
def test_in_two_blocks_the_starter_makes_the_same_tables(starter_run, data, tmp_path, monkeypatch, spawned):
    """Households are drawn by their own streams, so the blocks choose what the one piece did: the same rows, the same
    tours, and trips that leave at the same hours. Each block adds up its share of
    the summaries, so the combine phase loads no household table for them, and what they add up to is what the
    summaries of the saved run's whole tables are."""
    from choicegraph.core.parallel import combine_phase
    from choicegraph.core.project import Project

    project = copy_starter(tmp_path / "mtc")
    with (project / "project.yaml").open("a") as f:
        f.write("save: {state: true}\n")  # keeps the tables, to work the summaries out again below
    loaded = []
    needed = combine_phase.needed
    monkeypatch.setattr(combine_phase, "needed", lambda *a: loaded.append(needed(*a)) or loaded[-1])
    _run(project, data, "--blocks", "2")
    assert loaded == [{"zones": {"TOTPOP", "TOTACRE"}}]  # taz_population_density_quintiles reads only zones
    written = project / "runs/base/outputs/activitysim/summaries"
    again = Project.load(project / "runs/base").summaries()
    assert len(again) == len(list(written.glob("*.csv"))) == 29
    for name, df in again.items():
        blocks = pl.read_csv(written / f"{name}.csv", schema=df.schema)
        for column in df.columns:
            if df[column].dtype == pl.Float64:
                assert blocks[column].to_list() == pytest.approx(df[column].to_list(), rel=1e-9, nan_ok=True), name
            else:
                assert blocks[column].to_list() == df[column].to_list(), (name, column)
    log = (project / "runs/base/run.log").read_text()  # every step of every process, once
    for place, step in (
        ("shared phase", "workplace_location"),
        ("block 1", "trip_mode_choice"),
        ("block 2", "trip_mode_choice"),
    ):
        assert len(re.findall(rf"^{place} \|.* {step} ", log, re.M)) == 1, place
    assert re.search(r"^combine phase \|.* write_trip_matrices ", log, re.M)
    for name in FINAL:
        a, b = _final(starter_run, name), _final(project, name)
        assert a.height == b.height, name
        assert a.columns == b.columns, name
    for name, key, cols in (
        ("final_tours", "tour_id", ["tour_category", "tour_type", "destination_id", "tour_mode"]),
        ("final_trips", "trip_id", ["purpose", "destination_id", "depart", "trip_mode"]),
    ):
        a, b = (_final(p, name).sort(key).select(key, *cols) for p in (starter_run, project))
        assert a.equals(b), name
    _chances_are_the_logged_ones(project / "runs/base")


def test_the_loop_runs_a_pass_on_the_slice(data, tmp_path):
    """examples/mtc/loop, one pass, on the slice and a small invented road network: the empty roads give the skims,
    the demand models run on them, the car trips are assigned, and the final tables come out. In two blocks,
    where the step after the loop makes a column that a summary reads; test_ext_aequilibrae.py runs loops in one piece."""
    pytest.importorskip("aequilibrae")
    project = tmp_path / "loop"
    shutil.copytree(ROOT / "examples/mtc/loop", project, ignore=shutil.ignore_patterns("__pycache__", "inputs", "runs"))
    text = (project / "project.yaml").read_text()
    assert "max_iterations: 10" in text
    (project / "project.yaml").write_text(text.replace("max_iterations: 10", "max_iterations: 1"))
    network = data / "network"
    network.mkdir(exist_ok=True)
    segments, walks = toy_transit()
    for name, table in (("links", toy_roads()), ("transit_segments", segments), ("walk_links", walks)):
        table.write_parquet(network / f"{name}.parquet")
    _run(project, data, "--blocks", "2")
    bins = project / "runs/base/outputs/activitysim/summaries/non_motorized_trip_distance_bins.csv"
    on_foot = _final(project, "final_trips").filter(pl.col("major_trip_mode") == "Non-Motorized")
    assert on_foot.height and pl.read_csv(bins)["count"].sum() == on_foot.height
    steps = pl.read_csv(project / "runs/base/steps.csv")
    assert {"assign", "free_flow", "transit_assign"} <= set(steps["name"])
    assert steps["iteration"].drop_nulls().n_unique() == 1
    assert _final(project, "final_trips").height > 500
    riders = pl.read_parquet(project / "runs/base/outputs/aequilibrae/transit.parquet")
    walked = _final(project, "final_trips").filter(pl.col("trip_mode").str.starts_with("WALK_"))
    assert walked.height and riders["boardings"].sum() >= walked["number_of_participants"].sum() * 9.7486 * 0.99
    # who uses them, from both blocks: each split has everybody who rides, and who drives but for a few that no kept load has there
    outputs = project / "runs/base/outputs/aequilibrae"
    roads = pl.read_parquet(outputs / "links.parquet")["volume"].sum()
    for file, column, whole in (
        ("road_users", "vehicles", roads),
        ("transit_users", "boardings", riders["boardings"].sum()),
    ):
        users = pl.read_parquet(outputs / f"{file}.parquet").group_by("by").agg(pl.col(column).sum())
        assert dict(users.iter_rows()) == pytest.approx({"income": whole, "purpose": whole}, rel=0.05)
    _car_trips_take_roads_from_zone_to_zone(project / "runs/base")
    # the road assignment skimmed the lines on the roads it found, beside the road skims: the newest skim version
    newest = sorted((project / "runs/base/state/skims").glob("iter_*"))[-1]
    skims = SkimStore(newest)
    assert {"SOV_TIME", "WLK_LOC_WLK_TOTIVT", "WLK_TRN_WLK_IVT", "WLK_HVY_WLK_KEYIVT"} <= skims.names()
    local = np.asarray(skims.matrix("WLK_LOC_WLK_TOTIVT", "AM"))
    assert (local > 0).mean() > 0.5 and np.all(np.diag(local) == 0)  # hundredths of a minute, as MTC's


def _car_trips_take_roads_from_zone_to_zone(folder: Path) -> None:
    """Explain draws them (core.explain.car_routes): those that the assignment had, in the class and period that it had them in."""
    run = OpenRun(folder)
    assert car_routes.can(run)
    roads, trips = car_routes.RoadsOfRun(run), _final(folder.parents[1], "final_trips")
    by_car = trips.filter(
        pl.col("trip_mode").str.starts_with("DRIVEALONE"), pl.col("origin_id") != pl.col("destination_id")
    )
    at = np.arange(1, 3000)  # a map on which node n is at n, 0
    nodes = Nodes(Places(), at, at.astype(float), np.zeros(len(at)))
    drawn = 0
    for home in by_car["household_id"].unique().sort()[:5].to_list():
        rides = roads.rides(run.household(home))
        for trip, origin, destination in (
            by_car.filter(pl.col("household_id") == home).select("trip_id", "origin_id", "destination_id").iter_rows()
        ):
            ride = rides[trip]
            assert (ride.origin, ride.destination) == (origin, destination), ride
            found = roads.split(ride, nodes)
            assert sum(share for _, share in found) == pytest.approx(1)
            for (
                line,
                _,
            ) in found:  # the first and the last end are the zones' own; a zone joins the junction of its number
                assert [line[0][0], line[-1][0]] == [2000 + origin, 2000 + destination]
            drawn += 1
    assert drawn >= 5
