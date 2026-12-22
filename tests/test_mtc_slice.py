"""The MTC starter and its demand and supply loop, run whole on a checked-in slice of prototype_mtc.

tests/data/mtc holds 25 zones and 200 households (see its README.md), so CI runs every step of the starter and the
loop of examples/mtc_small with no download. The loop runs on a small invented road network, not MTC's."""

import re
import shutil
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from mtcdata import copy_slice, copy_starter, toy_roads, toy_transit

from choicegraph.cli import main as cli
from choicegraph.core.graph import describe
from choicegraph.skimstore import SkimStore

pytestmark = pytest.mark.slow

ROOT = Path(__file__).resolve().parents[1]
FINAL = ("final_households", "final_persons", "final_tours", "final_trips")


def _run(project: Path, data: Path, *args: str) -> None:
    assert cli(["run", str(project), "--option", f"data_dir={data}", "--no-compile", *args]) in (0, None)


def _final(project: Path, name: str) -> pl.DataFrame:
    return pl.read_parquet(project / "runs/base/outputs/activitysim" / f"{name}.parquet")


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    return copy_slice(tmp_path_factory.mktemp("slice"))


@pytest.fixture(scope="module")
def whole(tmp_path_factory, data):
    """The starter, run in one piece."""
    project = copy_starter(tmp_path_factory.mktemp("whole") / "mtc")
    _run(project, data)
    return project


def test_the_starter_runs_every_step_on_the_slice(whole):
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


def test_in_two_blocks_the_starter_makes_the_same_tables(whole, data, tmp_path, monkeypatch):
    """Households are drawn by their own streams, so the blocks choose what the one piece did, but for the trips'
    departure times (which a block's own tours shift): the same rows, the same tours. Each block adds up its share of
    the summaries, so the combine phase loads no household table for them, and what they add up to is what the
    summaries of the saved run's whole tables are."""
    from choicegraph.core import combine
    from choicegraph.core.project import Project

    project = copy_starter(tmp_path / "mtc")
    with (project / "project.yaml").open("a") as f:
        f.write("outputs: {saved_run: true}\n")  # keeps the tables, to work the summaries out again below
    loaded = []
    needed = combine.needed
    monkeypatch.setattr(combine, "needed", lambda *a: loaded.append(needed(*a)) or loaded[-1])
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
        a, b = _final(whole, name), _final(project, name)
        assert a.height == b.height, name
        assert a.columns == b.columns, name
    key = "tour_id"
    cols = ["tour_category", "tour_type", "destination_id", "tour_mode"]
    a, b = (_final(p, "final_tours").sort(key).select(key, *cols) for p in (whole, project))
    assert a.equals(b)


@pytest.mark.parametrize("blocks", [1, 2])
def test_the_loop_runs_a_pass_on_the_slice(data, tmp_path, blocks):
    """examples/mtc_small, one pass, on the slice and a small invented road network: the empty roads give the skims,
    the demand models run on them, the car trips are assigned, and the final tables come out. In one piece, and in two
    blocks, where the step after the loop makes a column that a summary reads."""
    pytest.importorskip("aequilibrae")
    project = tmp_path / "mtc_small"
    shutil.copytree(
        ROOT / "examples/mtc_small", project, ignore=shutil.ignore_patterns("__pycache__", "inputs", "runs")
    )
    text = (project / "project.yaml").read_text()
    assert "max_iterations: 10" in text
    (project / "project.yaml").write_text(text.replace("max_iterations: 10", "max_iterations: 1"))
    links = tmp_path / "links.parquet"
    toy_roads().write_parquet(links)
    segments, walks = toy_transit()
    segments.write_parquet(tmp_path / "transit_segments.parquet")
    walks.write_parquet(tmp_path / "walk_links.parquet")
    _run(
        project,
        data,
        "--option",
        f"links={links}",
        "--option",
        f"transit_segments={tmp_path / 'transit_segments.parquet'}",
        "--option",
        f"walk_links={tmp_path / 'walk_links.parquet'}",
        *(("--blocks", str(blocks)) if blocks > 1 else ()),
    )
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
    # the road assignment skimmed the lines on the roads it found, beside the road skims: the newest skim version
    newest = sorted((project / "runs/base/state/skims").glob("iter_*"))[-1]
    skims = SkimStore(newest)
    assert {"SOV_TIME", "WLK_LOC_WLK_TOTIVT", "WLK_TRN_WLK_IVT", "WLK_HVY_WLK_KEYIVT"} <= skims.names()
    local = np.asarray(skims.matrix("WLK_LOC_WLK_TOTIVT", "AM"))
    assert (local > 0).mean() > 0.5 and np.all(np.diag(local) == 0)  # hundredths of a minute, as MTC's
