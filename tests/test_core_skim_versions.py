"""Skim versions: skims a step writes during a run, laid over the catalog's store."""

from pathlib import Path

import numpy as np
import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.core.steps.step_context import StepContext
from choicegraph.core.world.catalog import SkimCatalog, SkimSource
from choicegraph.data import Skims
from choicegraph.errors import DataError, SpecError
from choicegraph.skimstore import SkimStack, SkimStore, SkimStoreWriter, store_digest
from citydata import add_step, copy_city

ZONES = [1, 2, 3]


def write(folder, mats, zones=ZONES):
    with SkimStoreWriter(folder, zones, overwrite=True) as w:
        for (name, period), value in mats.items():
            w.add(name, period, np.full((len(zones), len(zones)), float(value)))
    return Path(folder)


@pytest.fixture
def base(tmp_path):
    return SkimStore(write(tmp_path / "base", {("CAR_TIME", "AM"): 10, ("CAR_TIME", "PM"): 20, ("WALK", None): 30}))


def test_a_version_answers_what_it_holds_and_the_base_the_rest(base, tmp_path):
    stack = SkimStack(base, SkimStore(write(tmp_path / "v1", {("CAR_TIME", "AM"): 99})))
    get = lambda name, period: stack.lookup(name, [1], [2], period)[0]
    assert (get("CAR_TIME", "AM"), get("CAR_TIME", "PM"), get("WALK", "AM")) == (99, 20, 30)
    assert stack.names() == {"CAR_TIME", "WALK"} and stack.periods() == ["AM", "PM"]
    # each layer prefetches only the matrices it serves
    stack.warm({"CAR_TIME", "WALK"}, ["AM", "PM"])
    assert stack.upper[0]._warm == {("CAR_TIME", "AM")}
    assert base._warm == {("CAR_TIME", "PM"), ("WALK", "ALL")}


def test_a_version_on_other_zones_is_refused(base, tmp_path):
    other = SkimStore(write(tmp_path / "v1", {("CAR_TIME", "AM"): 1}, zones=[1, 2, 4]))
    with pytest.raises(DataError, match="other zone ids"):
        SkimStack(base, other)


def test_the_catalog_keeps_the_newest_two_versions(base, tmp_path):
    cat = SkimCatalog()
    cat.add(SkimSource(store=base.folder))
    folders = [write(tmp_path / f"iter_{i}", {("CAR_TIME", "AM"): 100 + i}) for i in (1, 2, 3)]
    for f in folders:
        cat.add_version(f)
    assert [v.iteration for v in cat.versions()] == [2, 3]
    assert not folders[0].exists() and folders[1].exists()
    assert cat.current().lookup("CAR_TIME", [1], [1], "AM")[0] == 103
    assert cat.current() is cat.current()  # one stack per version, so stores warm once
    rec = cat.record()
    assert rec["iteration"] == 3 and rec["version_digest"] == store_digest(folders[2])
    assert rec["digest"] == store_digest(base.folder) and cat.as_read_at(0).record()["version"] is None


def test_a_skim_that_a_version_does_not_hold_is_the_newest_one_written(base, tmp_path):
    cat = SkimCatalog()
    cat.add(SkimSource(store=base.folder))
    roads, walks = {("CAR_TIME", "AM"): 0}, {("WALK", None): 0}  # two steps, each of which writes its own skims

    def add(i, mats):
        cat.add_version(write(tmp_path / f"iter_{i}", dict.fromkeys(mats, 100 + i)), keep=1)

    def read(catalog):
        now = catalog.current()
        return [now.lookup(n, [1], [1], p)[0] for n, p in (("CAR_TIME", "AM"), ("CAR_TIME", "PM"), ("WALK", "PM"))]

    add(1, walks)
    add(2, roads)
    assert read(cat) == [102, 20, 101]
    add(3, roads)
    assert read(cat) == [103, 20, 101]
    assert [(v.iteration, v.over) for v in cat.versions()] == [(1, ()), (3, (1,))]  # the walk skims are still read
    assert not (tmp_path / "iter_2").exists()
    assert cat.record()["version_digest"] == "+".join(store_digest(tmp_path / f"iter_{i}") for i in (1, 3))
    again = SkimCatalog()
    again.add(SkimSource(store=base.folder))
    assert again.reopen(cat.version_records()) == [] and read(again) == [103, 20, 101]
    add(4, walks)
    assert read(cat) == [103, 20, 104] and [v.iteration for v in cat.versions()] == [3, 4]
    assert cat.gone(4) == [] and cat.gone(3) == [1]  # what version 3 was read over is gone


def test_keep_none_keeps_every_version(tmp_path):
    cat = SkimCatalog()
    cat.add(SkimSource(skims=Skims(ZONES, {("CAR_TIME", "AM"): np.zeros((3, 3))})))
    for i in (1, 2, 3):
        cat.add_version(write(tmp_path / f"iter_{i}", {("CAR_TIME", "AM"): i}), keep=None)
    assert len(cat.versions()) == 3 and cat.next_iteration() == 4


STEP = """

def congest(step):
    t = step.table("tours")
    with step.write_skims() as w:
        for period in ("AM", "IP"):
            w.add("{name}", period, np.full((25, 25), 500.0))
"""


def project(tmp_path, writes="[skims.car_time]", name="car_time"):
    step = f"  - python: steps.congest\n    reads: [tours]\n    writes: {writes}\n"
    return add_step(copy_city(tmp_path / "proj"), step, STEP.replace("{name}", name))


def test_a_step_writes_a_version_the_next_model_reads(tmp_path):
    proj = project(tmp_path)
    assert not describe(proj).problems
    assert any(e.kind == "writes" and e.label == "car_time" for e in describe(proj).edges)
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 100})
    cg.run_package("travel")
    car = cg.log.view("tour_mode")["tour_mode"].is_in(["drive_alone", "shared_ride"]).mean()
    assert car < 0.05  # 500 minutes by car, written by the step before the model
    assert cg.world.current_skims().lookup("car_time", [401], [402], "AM")[0] == 500
    assert cg.world.current_skims().lookup("car_cost", [401], [402], "AM")[0] < 500  # from data.py's skims
    used = cg.log.skims.filter(model="tour_mode")
    assert used["iteration"].to_list() == [1] and used["store"].to_list() == ["in memory"]
    assert used["version"].to_list() == [str(tmp_path / "run" / "state" / "skims" / "iter_01")]
    cg.run_package("travel")  # a second pass writes the next version
    assert cg.log.skims.filter(model="tour_mode")["iteration"].to_list() == [2]


STALE = """

def reprice(step):
    other, model, compiled = step.other_step("tour_mode")
    ready = other.prepare(model)
    zones = step.table("zones")
    step.attach("zones", zones.select("zone_id", noise=pl.lit(1.0)))
    ready.run(compiled)
    step.attach("zones", zones.select("zone_id", parking_cost=pl.col("parking_cost") + 5))
    ready.run(compiled)
"""


def test_a_prepared_handle_stops_when_a_table_it_reads_has_changed(tmp_path):
    """A column that is new, which the model cannot read, changes nothing; one with other values does."""
    step = "  - python: steps.reprice\n    reads: [tours, zones]\n    writes: [zones.parking_cost, zones.noise]\n"
    cg = choicegraph.open(add_step(copy_city(tmp_path / "proj"), step, STALE), options={"households": 50})
    told = r"tour_mode: zones.parking_cost has changed since the step called prepare\(\).*; prepare the model again"
    with pytest.raises(SpecError, match=told):
        cg.run_until("tour_mode")


REPEAT = """

def settle(step):
    other, model, compiled = step.other_step("tour_mode")
    ready = other.prepare(model)
    out = {"before": ready.run(compiled).logsum}
    for minutes in (60, 120):
        with step.write_skims() as w:
            for period in ("AM", "IP"):
                w.add("car_time", period, np.full((25, 25), float(minutes)))
        again, new = ready.run(compiled), other.prepare(model).run(compiled)
        out |= {f"again_{minutes}": again.logsum, f"new_{minutes}": new.logsum}
        step.attach("tours", ready.columns(["mins"]).rename({"mins": f"mins_{minutes}"}))
    step.attach("tours", pl.DataFrame({"tour_id": again.keys, **out}))
"""


def test_a_prepared_handle_run_again_reads_the_skims_written_since(tmp_path):
    step = "  - python: steps.settle\n    reads: [tours]\n    writes: [skims.car_time, tours]\n"
    proj = add_step(copy_city(tmp_path / "proj"), step, REPEAT)
    spec = proj / "packages" / "travel" / "models" / "tour_mode.yaml"
    mins = "prepare:\n  derived:\n    mins: skim('car_time', 'AM', home_zone, dest_zone)\n\nkeys:\n"
    spec.write_text(spec.read_text().replace("keys:\n", mins, 1))
    cg = choicegraph.open(proj, run_dir=tmp_path / "run", options={"households": 100})
    cg.run_until("tour_mode")
    tours = cg.view("tours")
    assert tours["again_60"].equals(tours["new_60"], check_names=False)  # as a handle made after the write
    assert tours["again_120"].equals(tours["new_120"], check_names=False)
    assert tours["before"].mean() > tours["again_60"].mean() > tours["again_120"].mean()
    assert (tours["mins_60"] == 60).all() and (tours["mins_120"] == 120).all()  # and the prepare: formulas agree


def test_a_table_that_reads_no_skim_opens_no_skim_store(tmp_path, monkeypatch):
    cg = choicegraph.open(project(tmp_path), run_dir=tmp_path / "run", options={"households": 50})
    pkg = cg.declarations.packages["travel"]
    monkeypatch.setattr(SkimCatalog, "current", lambda catalog: pytest.fail("the skims were opened"))
    assert StepContext(cg, pkg, pkg.steps[0], "micro", whole=True).table("zones").height == 25


def test_a_skim_not_under_writes_is_refused(tmp_path):
    cg = choicegraph.open(project(tmp_path, name="bus_ivt"), run_dir=tmp_path / "run", options={"households": 50})
    with pytest.raises(SpecError, match="add skims.bus_ivt under writes"):
        cg.run_package("travel")


def test_lint_names_a_badly_written_skim(tmp_path):
    problems = describe(project(tmp_path, writes="[skims.car.time]")).problems
    assert any("a skim is written as skims.NAME" in p for p in problems)


def test_lint_finds_a_written_skim_the_step_does_not_name(tmp_path):
    problems = describe(project(tmp_path, name="bus_ivt")).problems
    assert any("writes skim bus_ivt (skims.bus_ivt)" in p for p in problems)


def test_versions_reopened_from_a_saved_run_are_never_deleted_by_the_catalog_that_reopened_them(base, tmp_path):
    first = SkimCatalog()
    first.add(SkimSource(store=base.folder))
    held = write(tmp_path / "iter_1", {("CAR_TIME", "AM"): 101})
    first.add_version(held)
    again = SkimCatalog()
    again.add(SkimSource(store=base.folder))
    assert again.reopen(first.version_records()) == []
    for i in (2, 3, 4):  # more than it keeps
        again.add_version(write(tmp_path / f"new_{i}", {("CAR_TIME", "AM"): 100 + i}))
    assert [v.iteration for v in again.versions()] == [3, 4]
    assert held.exists()  # the saved run's folder, which a later resume needs again
    assert not (tmp_path / "new_2").exists()  # one this catalog wrote itself
