"""Skim versions: skims a step writes during a run, laid over the year's store."""

import shutil
from pathlib import Path

import numpy as np
import pytest

import choicegraph
from choicegraph.core.catalog import SkimCatalog, SkimSource
from choicegraph.core.graph import describe
from choicegraph.data import DataError, Skims
from choicegraph.skimstore import SkimStack, SkimStore, SkimStoreWriter, store_digest
from choicegraph.spec import SpecError

URBAN = Path(__file__).resolve().parents[1] / "examples" / "urban"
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
    get = lambda name, period: stack.lookup(name, [1], [2], period)[0]  # noqa: E731
    assert (get("CAR_TIME", "AM"), get("CAR_TIME", "PM"), get("WALK", "AM")) == (99, 20, 30)
    assert stack.names() == {"CAR_TIME", "WALK"} and stack.periods() == ["AM", "PM"]
    # each layer prefetches only the matrices it serves
    stack.warm({"CAR_TIME", "WALK"}, ["AM", "PM"])
    assert stack.version._warm == {("CAR_TIME", "AM")}
    assert base._warm == {("CAR_TIME", "PM"), ("WALK", "ALL")}


def test_a_version_on_other_zones_is_refused(base, tmp_path):
    other = SkimStore(write(tmp_path / "v1", {("CAR_TIME", "AM"): 1}, zones=[1, 2, 4]))
    with pytest.raises(DataError, match="other zone ids"):
        SkimStack(base, other)


def test_the_catalog_keeps_the_newest_two_versions(base, tmp_path):
    cat = SkimCatalog()
    cat.add(2026, SkimSource(store=base.folder))
    folders = [write(tmp_path / f"iter_{i}", {("CAR_TIME", "AM"): 100 + i}) for i in (1, 2, 3)]
    for f in folders:
        cat.add_version(2026, f)
    assert [v.iteration for v in cat.versions(2026)] == [2, 3]
    assert not folders[0].exists() and folders[1].exists()
    assert cat.for_year(2026).lookup("CAR_TIME", [1], [1], "AM")[0] == 103
    assert cat.for_year(2026) is cat.for_year(2026)  # one stack per version, so stores warm once
    assert cat.for_year(2027).lookup("CAR_TIME", [1], [1], "AM")[0] == 10  # versions belong to their year
    rec = cat.record(2026)
    assert rec["iteration"] == 3 and rec["version_digest"] == store_digest(folders[2])
    assert rec["digest"] == store_digest(base.folder) and cat.record(2027)["version"] is None


def test_keep_none_keeps_every_version(tmp_path):
    cat = SkimCatalog()
    cat.add(None, SkimSource(skims=Skims(ZONES, {("CAR_TIME", "AM"): np.zeros((3, 3))})))
    for i in (1, 2, 3):
        cat.add_version(2026, write(tmp_path / f"iter_{i}", {("CAR_TIME", "AM"): i}), keep=None)
    assert len(cat.versions(2026)) == 3 and cat.next_iteration(2026) == 4


STEP = """

def congest(step):
    t = step.table("tours")
    with step.write_skims() as w:
        for period in ("AM", "IP"):
            w.add("{name}", period, np.full((25, 25), 500.0))
"""


def project(tmp_path, writes="[skims.car_time]", name="car_time"):
    proj = tmp_path / "proj"
    shutil.copytree(URBAN, proj, ignore=shutil.ignore_patterns("demography", "landuse", "__pycache__"))
    pkg = proj / "packages" / "travel"
    code = (pkg / "steps.py").read_text()
    code = code if "import numpy as np" in code else "import numpy as np\n" + code
    (pkg / "steps.py").write_text(code + STEP.replace("{name}", name))
    step = f"  - python: steps.congest\n    reads: [tours]\n    writes: {writes}\n"
    text = (pkg / "package.yaml").read_text()
    (pkg / "package.yaml").write_text(
        text.replace("  - model: models/tour_mode.yaml", step + "  - model: models/tour_mode.yaml")
    )
    y = (proj / "project.yaml").read_text().replace("[demography, landuse, travel]", "[travel]")
    (proj / "project.yaml").write_text(y)
    return proj


def test_a_step_writes_a_version_the_next_model_reads(tmp_path):
    proj = project(tmp_path)
    assert not describe(proj).problems
    assert any(e.kind == "writes" and e.label == "car_time" for e in describe(proj).edges)
    cg = choicegraph.open(proj, households=100, run_dir=tmp_path / "run")
    cg.run("travel", 2025)
    car = cg.log.view("tour_mode", 2025)["tour_mode"].is_in(["drive_alone", "shared_ride"]).mean()
    assert car < 0.05  # 500 minutes by car, written by the step before the model
    assert cg.world.skims_for(2025).lookup("car_time", [401], [402], "AM")[0] == 500
    assert cg.world.skims_for(2025).lookup("car_cost", [401], [402], "AM")[0] < 500  # from data.py's skims
    used = cg.log.skims.filter(model="tour_mode")
    assert used["iteration"].to_list() == [1] and used["store"].to_list() == ["in memory"]
    assert used["version"].to_list() == [str(tmp_path / "run" / "skims" / "2025" / "iter_01")]
    cg.run("travel", 2025)  # a second pass writes the next version
    assert cg.log.skims.filter(model="tour_mode")["iteration"].to_list() == [2]


def test_a_skim_not_under_writes_is_refused(tmp_path):
    cg = choicegraph.open(project(tmp_path, name="bus_ivt"), households=50, run_dir=tmp_path / "run")
    with pytest.raises(SpecError, match="add skims.bus_ivt under writes"):
        cg.run("travel", 2025)


def test_lint_names_a_badly_written_skim(tmp_path):
    problems = describe(project(tmp_path, writes="[skims.car.time]")).problems
    assert any("a skim is written as skims.NAME" in p for p in problems)


def test_lint_finds_a_written_skim_the_step_does_not_name(tmp_path):
    problems = describe(project(tmp_path, name="bus_ivt")).problems
    assert any("writes skim bus_ivt (skims.bus_ivt)" in p for p in problems)


def test_versions_reopened_from_a_saved_run_are_never_deleted_by_the_catalog_that_reopened_them(base, tmp_path):
    first = SkimCatalog()
    first.add(2026, SkimSource(store=base.folder))
    held = write(tmp_path / "iter_1", {("CAR_TIME", "AM"): 101})
    first.add_version(2026, held)
    again = SkimCatalog()
    again.add(2026, SkimSource(store=base.folder))
    assert again.reopen(first.version_records()) == []
    for i in (2, 3, 4):  # more than it keeps
        again.add_version(2026, write(tmp_path / f"new_{i}", {("CAR_TIME", "AM"): 100 + i}))
    assert [v.iteration for v in again.versions(2026)] == [3, 4]
    assert held.exists()  # the saved run's folder, which a later resume needs again
    assert not (tmp_path / "new_2").exists()  # one this catalog wrote itself
