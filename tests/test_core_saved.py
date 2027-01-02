"""A run saved before a step, or after all of them, can be called: choicegraph.load(folder).model(name)."""

import shutil
import warnings

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.choices.choice_rounds import Chain
from choicegraph.core.packages.step_dependencies import Touched, later_writes
from choicegraph.time_windows import Timetable
from citydata import copy_city


def sort(df):
    return df.sort("key", "alternative")


def test_a_checkpoint_calls_the_model_as_the_run_stood(city, tmp_path):
    cg = choicegraph.open(city, options={"households": 100})
    cg.run_until("tour_mode", save=tmp_path / "before")
    live = cg.model("tour_mode")
    saved = choicegraph.load(tmp_path / "before")
    assert saved._upto == cg._upto and saved._ran == cg._ran
    assert sort(saved.model("tour_mode").probabilities()).equals(sort(live.probabilities()))
    assert saved.log.frame.height == 0 and saved.view("tours").height == cg.view("tours").height


def test_what_steps_attach_and_scheduling_fills_in_is_saved_and_comes_back(city, tmp_path):
    cg = choicegraph.open(city, options={"households": 50})
    cg.run_until("tour_mode")
    cg.attach("persons", pl.DataFrame({"person_id": [1, 2], "shoe": [3, 4]}))
    alts = pl.DataFrame({"tdd": [1, 2, 3], "start": [5, 6, 7], "end": [8, 9, 9]})
    tt = Timetable.from_alternatives(alts, [10, 20])
    tt.windows[0, 2:4] = 7
    cg._held.timetables["persons", "tdd"] = tt
    cg._held.chains["tours", "household", "tdd"] = Chain([1, 2], [5, 7], [11, 21])
    cg.save(tmp_path / "ck")
    back = choicegraph.load(tmp_path / "ck")
    assert back.view("persons").equals(cg.view("persons")) and back.view("persons")["shoe"].max() == 4
    got = back._held.timetables["persons", "tdd"]
    assert np.array_equal(got.windows, tt.windows) and np.array_equal(got.owners, tt.owners)
    assert np.array_equal(got.fp, tt.fp)
    assert back._held.chains == cg._held.chains


def test_a_finished_run_is_called_on_the_rows_that_chose_and_the_skims_they_read(loop, tmp_path):
    ran = choicegraph.open(loop, options={"households": 50})
    ran.simulate()
    ran.save(tmp_path / "done")
    stopped = choicegraph.open(loop, options={"households": 50})  # its own skim versions
    stopped.run_until("tour_mode")
    want = sort(stopped.model("tour_mode").probabilities())
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # nothing later wrote what tour_mode reads
        live = ran.model("tour_mode")  # the finished project itself
        assert sort(live.probabilities()).equals(want)
        loaded = choicegraph.load(tmp_path / "done").model("tour_mode")
        assert sort(loaded.probabilities()).equals(want)
    assert loaded.warnings == [] and loaded.choosers.height == ran.log.choices("tour_mode").height


def test_a_model_is_computed_on_the_rows_the_log_holds_not_those_made_since(city):
    cg = choicegraph.open(city, options={"households": 100})
    cg.simulate()
    chose = cg.log.choices("tour_mode").height
    tours = cg.declarations.entities["tours"]
    stored = cg.world.snapshot().table("tours").select(tours.key, *tours.attrs)
    cg.world.add("tours", stored.head(3).with_columns(tour_id=pl.col("tour_id") + 10_000_000))  # made after the run
    assert cg.view("tours").height == chose + 3
    assert cg.model("tour_mode").choosers.height == chose


def test_steps_after_a_model_that_wrote_what_it_reads_are_named(loop, tmp_path):
    steps = loop / "packages" / "travel" / "steps.py"
    steps.write_text(steps.read_text() + "\n\ndef noop(step):\n    pass\n")
    pkg = loop / "packages" / "travel" / "package.yaml"
    pkg.write_text(pkg.read_text() + "  - python: steps.noop\n    reads: []\n    writes: [persons.age]\n")
    cg = choicegraph.open(loop, options={"households": 60})
    cg.simulate()
    with pytest.warns(UserWarning, match=r"persons\.age \(written by travel\.\w+\)"):
        m = cg.model("tour_mode")
        assert m.choosers.height > 0  # the warning comes with the first read of the tables
    assert len(m.warnings) == 1


def test_what_the_models_own_step_writes_after_the_choice_is_named(tmp_path):
    """then: of firm_location puts new prices where the model read the old ones: the finished run has the new."""
    cg = choicegraph.open(copy_city(tmp_path / "city", "travel", "landuse"), options={"households": 60, "firms": 400})
    cg.simulate()
    logged = cg.log.choices("firm_location").select("key", was="logsum")
    with pytest.warns(UserWarning, match=r"firm_location .* its own step wrote what it reads .*: buildings\.price$"):
        m = cg.model("firm_location")
        now = m.logsums().join(logged, on="key")
    assert (now["logsum"] - now["was"]).abs().max() > 1e-4  # so there is something to warn of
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
    ran = choicegraph.open(loop, options={"households": 150})
    ran.simulate()
    ran.save(tmp_path / "done")
    shutil.rmtree(tmp_path / "done" / "state" / "skims")
    with pytest.warns(UserWarning, match="skim version"):
        choicegraph.load(tmp_path / "done")
