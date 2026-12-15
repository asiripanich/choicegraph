"""A run saved before a step, or after all of them, can be called: choicegraph.load(folder).model(name)."""

import shutil
import warnings
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.depends import Touched, later_writes
from choicegraph.timetable import Timetable

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def sort(df):
    return df.sort("key", "alternative")


@pytest.fixture()
def urban(tmp_path):
    proj = tmp_path / "urban"
    shutil.copytree(
        EXAMPLES / "urban", proj, ignore=shutil.ignore_patterns("demography", "landuse", "__pycache__", "runs")
    )
    y = (proj / "project.yaml").read_text().replace("[demography, landuse, travel]", "[travel]")
    (proj / "project.yaml").write_text(y)
    return proj


@pytest.fixture()
def loop(tmp_path):
    proj = tmp_path / "loop"
    shutil.copytree(EXAMPLES / "travel_loop", proj, ignore=shutil.ignore_patterns("__pycache__", "runs"))
    (proj / "project.yaml").write_text(
        (proj / "project.yaml")
        .read_text()
        .replace("data: ../urban/data.py:build", f"data: {EXAMPLES / 'urban' / 'data.py'}:build")
    )
    package = proj / "packages" / "travel" / "package.yaml"
    package.write_text(package.read_text().replace("../../../urban/", f"{EXAMPLES / 'urban'}/"))  # its mode model
    return proj


def test_a_checkpoint_calls_the_model_as_the_run_stood(urban, tmp_path):
    cg = choicegraph.open(urban, households=100)
    cg.run_until("tour_mode", save=tmp_path / "before")
    live = cg.model("tour_mode")
    saved = choicegraph.load(tmp_path / "before")
    assert saved._upto == cg._upto and saved._ran == cg._ran
    assert sort(saved.model("tour_mode").probabilities()).equals(sort(live.probabilities()))
    assert saved.log.frame.height == 0 and saved.view("tours", 2025).height == cg.view("tours", 2025).height


def test_what_steps_attach_and_scheduling_fills_in_is_saved_and_comes_back(urban, tmp_path):
    cg = choicegraph.open(urban, households=50)
    cg.run_until("tour_mode")
    cg._extra[2025, "persons"] = pl.DataFrame({"person_id": [1, 2], "shoe": [3, 4]})
    alts = pl.DataFrame({"tdd": [1, 2, 3], "start": [5, 6, 7], "end": [8, 9, 9]})
    tt = Timetable.from_alternatives(alts, [10, 20])
    tt.windows[0, 2:4] = 7
    cg._timetables[2025, "persons", "tdd"] = tt
    cg._chains[2025, "tours", "household", "tdd"] = {1: 5, 2: 7}
    cg.save(tmp_path / "ck")
    back = choicegraph.load(tmp_path / "ck")
    assert back._extra[2025, "persons"].equals(cg._extra[2025, "persons"])
    got = back._timetables[2025, "persons", "tdd"]
    assert np.array_equal(got.windows, tt.windows) and np.array_equal(got.owners, tt.owners)
    assert np.array_equal(got.fp, tt.fp)
    assert back._chains == cg._chains


def test_a_finished_run_is_called_on_the_rows_that_chose_and_the_skims_they_read(loop, tmp_path):
    ran = choicegraph.open(loop, households=150)
    ran.simulate()
    ran.save(tmp_path / "done")
    stopped = choicegraph.open(loop, households=150, run_id="other")  # its own skim versions
    stopped.run_until("tour_mode")
    want = sort(stopped.model("tour_mode").probabilities())
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # nothing later wrote what tour_mode reads
        live = ran.model("tour_mode")  # the finished project itself
        assert sort(live.probabilities()).equals(want)
        loaded = choicegraph.load(tmp_path / "done").model("tour_mode")
        assert sort(loaded.probabilities()).equals(want)
    assert loaded.warnings == [] and loaded.choosers.height == ran.log.choices("tour_mode", 2025).height


def test_a_model_is_scored_on_the_rows_the_log_holds_not_those_made_since(urban):
    cg = choicegraph.open(urban, households=100)
    cg.simulate(years="2025")
    chose = cg.log.choices("tour_mode", 2025).height
    tours = cg.declarations.entities["tours"]
    stored = cg.world.snapshot(2025).table("tours").select(tours.key, *tours.attrs)
    cg.world.add(
        "tours", stored.head(3).with_columns(tour_id=pl.col("tour_id") + 10_000_000), 2025
    )  # made after the run
    assert cg.view("tours", 2025).height == chose + 3
    assert cg.model("tour_mode").choosers.height == chose


def test_steps_after_a_model_that_wrote_what_it_reads_are_named(loop, tmp_path):
    steps = loop / "packages" / "travel" / "steps.py"
    steps.write_text(steps.read_text() + "\n\ndef noop(step):\n    pass\n")
    pkg = loop / "packages" / "travel" / "package.yaml"
    pkg.write_text(pkg.read_text() + "  - python: steps.noop\n    reads: []\n    writes: [persons.age]\n")
    cg = choicegraph.open(loop, households=60)
    cg.simulate()
    with pytest.warns(UserWarning, match=r"persons\.age \(written by s:travel:\d\)"):
        m = cg.model("tour_mode")
        assert m.choosers.height > 0  # the warning comes with the first read of the tables
    assert len(m.warnings) == 1


def test_later_writes_names_columns_and_steps_that_write_them():
    class Decl:
        entities: dict = {}

    mine = Touched("s:p:0", "p", reads={("persons", "age"), ("skims", "car_time"), ("tours", "*")})
    mid = Touched("s:p:1", "p", writes={("persons", "age"), ("skims", "car_time")})
    late = Touched("s:p:2", "p", writes={("tours", "*"), ("persons", "income")})
    found = later_writes(Decl(), [mine, mid, late], 0)  # type: ignore[arg-type]
    assert found == {"persons.age": ["s:p:1"], "tours rows": ["s:p:2"]}  # skims are read last iteration's on purpose
    assert later_writes(Decl(), [mine, mid, late], 2) == {}


def test_skim_versions_that_are_gone_are_a_warning_not_a_failure(loop, tmp_path):
    ran = choicegraph.open(loop, households=150)
    ran.simulate()
    ran.save(tmp_path / "done")
    shutil.rmtree(loop / "runs")
    with pytest.warns(UserWarning, match="skim version"):
        choicegraph.load(tmp_path / "done")
