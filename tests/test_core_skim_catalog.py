"""The skims catalog: the stores named by project.yaml's skims:, and the versions written over them."""

import os
import warnings
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.project import Project
from choicegraph.core.steps.team import BlockTeam
from choicegraph.core.world.catalog import SkimCatalog, SkimSource, build_catalog, parse_catalog
from choicegraph.core.world.log import ChoiceLog
from choicegraph.data import DataContext, Skims
from choicegraph.errors import DataError, SpecError
from choicegraph.omx import export_omx
from choicegraph.skimstore import SkimStoreWriter, store_digest
from choicegraph.spec_tree import Ref
from citydata import copy_city


def store(folder, zones, scale=1.0):
    """A small store: dist grows with the distance between zone numbers."""
    zones = np.asarray(zones)
    dist = np.abs(zones[:, None] - zones[None, :]).astype(float) * scale
    with SkimStoreWriter(folder, zones) as w:
        w.add("dist", "AM", dist)
    return Path(folder)


def test_parse_takes_a_store_or_a_list_of_them():
    assert parse_catalog(None, "p") == []
    assert parse_catalog("skims/base", "p") == [("skims/base", [], None)]
    assert parse_catalog("skims.omx", "p") == [("skims", ["skims.omx"], None)]  # its store is the folder of that name
    assert parse_catalog({"store": "b", "omx": "b.omx"}, "p") == [("b", ["b.omx"], None)]
    assert parse_catalog({"store": "b", "small_zones": "s"}, "p") == [("b", [], "s")]
    assert parse_catalog(["b", "trucks.omx"], "p") == [("b", [], None), ("trucks", ["trucks.omx"], None)]


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({2026: "a", 2036: "b"}, "a run is one year"),
        ({"store": "a", "files": "x"}, "unknown keys"),
        ({"omx": "a.omx"}, "store: names"),
        (3, "give an OMX file"),
        ([], "give an OMX file"),
        (["a", 3], "give an OMX file"),
        (["a", {"store": "b", "small_zones": "s"}], "small_zones: goes with the first store"),
        (["a.omx", {"store": "a", "omx": "b.omx"}], "lists the store a twice"),
        ({"store": "a.omx"}, "store: names a folder, and a.omx is an OMX file; write omx: a.omx, and store: a"),
    ],
)
def test_parse_names_the_problem(raw, message):
    with pytest.raises(SpecError, match=message):
        parse_catalog(raw, "p")


def test_the_catalog_reads_its_store_and_records_it(tmp_path):
    cat = build_catalog([("a", [], None)], tmp_path, {})
    store(tmp_path / "inputs" / "a", [1, 2, 3])
    assert cat.current().lookup("dist", [1], [3], "AM")[0] == 2.0
    rec = cat.record()
    assert (rec["store"], rec["digest"]) == (str(tmp_path / "inputs" / "a"), store_digest(tmp_path / "inputs" / "a"))
    assert rec["version"] is None
    assert SkimCatalog().current() is None and SkimCatalog().record() is None


def test_a_list_lays_each_store_over_the_ones_before_it(tmp_path):
    inputs = tmp_path / "inputs"
    store(inputs / "a", [1, 2, 3])
    with SkimStoreWriter(inputs / "trucks", [1, 2, 3]) as w:
        w.add("TRUCKS", "AM", np.full((3, 3), 5.0))
        w.add("TOLL", "", np.full((3, 3), 1.0))
    with SkimStoreWriter(inputs / "closed", [1, 2, 3]) as w:
        w.add("dist", "AM", np.full((3, 3), 9.0))
    cat = build_catalog(parse_catalog(["a", "trucks"], "p"), tmp_path, {})
    skims = cat.current()
    assert skims.names() == {"dist", "TRUCKS", "TOLL"} and cat.copy().current() is skims
    assert (skims.matrix("dist", "AM")[0, 2], skims.matrix("TRUCKS", "AM")[0, 2]) == (2.0, 5.0)
    assert cat.digest() == f"{store_digest(inputs / 'a')}+{store_digest(inputs / 'trucks')}" == cat.record()["digest"]
    # the last store that holds a matrix gives it, and a version written in a run lies over them all
    cat = build_catalog(parse_catalog(["a", "trucks", "closed"], "p"), tmp_path, {})
    assert cat.current().matrix("dist", "AM")[0, 2] == 9.0
    with SkimStoreWriter(tmp_path / "v1", [1, 2, 3]) as w:
        w.add("dist", "AM", np.full((3, 3), 7.0))
    cat.add_version(tmp_path / "v1")
    assert (cat.current().matrix("dist", "AM")[0, 2], cat.current().matrix("TRUCKS", "AM")[0, 2]) == (7.0, 5.0)
    assert cat.current().warm(["dist", "TRUCKS"]) > 0 == cat.current().warm(["dist", "TRUCKS"])  # each read once
    with pytest.raises(DataError, match="no such skim"):
        cat.current().matrix("nothing", "AM")
    with pytest.raises(DataError, match="'TRUCKS' has no period 'PM'"):  # said by the store that has the skim
        cat.current().matrix("TRUCKS", "PM")
    # each skim answers for its own periods, whichever the other stores have
    reads = {Ref("od", "TOLL__PM"), Ref("od", "dist__AM"), Ref("od", "TRUCKS__PM")}
    problems = DataContext({}, {}, skims=cat.current()).check(pl.DataFrame(), reads)
    assert problems == ["od.TRUCKS__PM: skim 'TRUCKS' has no period 'PM' (it has ['AM'])"]
    store(inputs / "other", [1, 2])
    with pytest.raises(DataError, match="other zone ids"):
        build_catalog(parse_catalog(["a", "other"], "p"), tmp_path, {}).current()


def test_skims_held_in_memory_are_the_entry():
    cat = SkimCatalog()
    base = Skims([1, 2], {("dist", "AM"): np.ones((2, 2))})
    cat.add(SkimSource(skims=base))
    assert cat.current() is base
    rec = cat.record()
    assert (rec["store"], rec["digest"], rec["iteration"]) == ("in memory", None, None)


def test_stores_and_files_are_in_the_folders_a_run_names_and_omx_converts_on_first_use(tmp_path, monkeypatch):
    made = []

    def fake_convert(paths, folder, **_):
        made.append((paths, folder))
        store(folder, [1, 2])

    monkeypatch.setattr("choicegraph.omx.convert_omx", fake_convert)
    entry = parse_catalog("skims.omx", "p")
    cat = build_catalog(entry, tmp_path, {"skims_dir": "fast", "inputs_dir": "in"})
    assert not made  # nothing opens until a model needs it
    assert cat.current().lookup("dist", [1], [2], "AM")[0] == 1.0
    cat.current()
    assert made == [([tmp_path / "in" / "skims.omx"], tmp_path / "fast" / "skims")]
    assert build_catalog(entry, tmp_path, {"inputs_dir": "in"}).stores() == [tmp_path / "in" / "skims"]
    assert build_catalog(entry, tmp_path, {}).stores() == [tmp_path / "inputs" / "skims"]


def test_build_stores_converts_the_omx_ahead_of_the_first_model(tmp_path, monkeypatch):
    made = []

    def fake_convert(paths, folder, **_):
        made.append(folder)
        store(folder, [1, 2])

    monkeypatch.setattr("choicegraph.omx.convert_omx", fake_convert)
    cat = build_catalog([("store", ["skims.omx"], None)], tmp_path, {})
    cat.build_stores()
    cat.build_stores()  # built: opened already
    assert made == [tmp_path / "inputs" / "store"]
    build_catalog([("nowhere", [], None)], tmp_path, {}).build_stores()  # nothing to convert: left for the run to say


def test_a_missing_store_is_an_error(tmp_path):
    cat = build_catalog([("nowhere", [], None)], tmp_path, {})
    with pytest.raises(DataError, match="not a skim store"):
        cat.current()


def project(tmp_path):
    proj = tmp_path / "proj"
    copy_city(proj)
    return proj


def test_the_choice_log_records_the_skims_each_model_read(tmp_path):
    proj = project(tmp_path)
    cg = choicegraph.open(proj, options={"households": 100})
    cg.run_package("travel")
    early = cg.log.skims
    assert early.height and set(early["store"]) == {"in memory"}  # the skims data.py adds
    # a store with longer distances, named by project.yaml
    base = cg.world.current_skims()
    with SkimStoreWriter(proj / "inputs" / "skims" / "city", base.zone_ids) as w:
        for name in sorted(base.names()):
            for period in base.periods():
                w.add(name, period, base.matrix(name, period) * (2.0 if name == "dist" else 1.0))
    (proj / "project.yaml").write_text((proj / "project.yaml").read_text() + "skims: skims/city\n")
    cg = choicegraph.open(proj, options={"households": 100})
    cg.run_package("travel")
    used = cg.log.skims
    assert used.height and set(used["digest"]) == {store_digest(proj / "inputs" / "skims" / "city")}
    assert set(used["model"]) == set(cg.log.frame["model"])
    cg.log._save(tmp_path / "out")
    assert ChoiceLog.load(tmp_path / "out").skims.equals(used)


def test_the_mtc_starter_makes_its_store_beside_the_omx_file():
    from choicegraph.core.settings.project_decl import ProjectDecl

    root = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"
    decl = ProjectDecl.load(root)
    cat = build_catalog(decl.skims, decl.root, {"inputs_dir": "/data"})
    (source,) = cat._sources
    data = Path("/data").absolute()  # with a drive on Windows
    assert source.store == data / "skims" and source.omx == [data / "skims.omx"]


def omx_project(tmp_path):
    """The city with its skims in inputs/skims.omx, and a function that writes the file with slower or faster trains."""
    proj = project(tmp_path)
    built = choicegraph.open(proj, options={"households": 10}).world.current_skims()
    (proj / "inputs").mkdir()
    with (proj / "project.yaml").open("a") as f:
        f.write("skims: skims.omx\n")

    def write(train: float, age: int):
        with SkimStoreWriter(tmp_path / f"made{train}", built.zone_ids) as w:
            for (name, period), m in built._m.items():
                w.add(name, period, np.asarray(m) * (train if name == "train_ivt" else 1))
        out = proj / "inputs" / "skims.omx"
        export_omx(tmp_path / f"made{train}", out)
        os.utime(out, (out.stat().st_atime, out.stat().st_mtime + age))

    return proj, write


def trains(run):
    return run.log.where(model="tour_mode").shares().filter(pl.col("label") == "train")["share"].sum()


def test_a_run_reads_the_omx_file_that_is_there_when_it_starts(tmp_path):
    pytest.importorskip("h5py")
    proj, write = omx_project(tmp_path)
    write(1.0, 0)
    result = choicegraph.run(proj, name="before", compile=False, quiet=True, options={"households": 300})
    before = trains(result.load())
    write(10.0, 5)
    assert trains(choicegraph.load(proj / "runs" / "before")) == before  # reading a saved run converts nothing
    assert (digest := store_digest(proj / "inputs" / "skims"))
    with pytest.warns(UserWarning, match="skims.omx changed after the skim store"):
        result = choicegraph.run(proj, name="after", compile=False, quiet=True, options={"households": 300})
    assert store_digest(proj / "inputs" / "skims") != digest
    assert trains(result.load()) < before / 2


def test_a_block_refuses_a_store_made_again_since_its_run_started(tmp_path):
    pytest.importorskip("h5py")
    proj, write = omx_project(tmp_path)
    write(1.0, 0)
    start = choicegraph.open(proj, options={"households": 100})
    start.world.skim_catalog.build_stores()
    start.run_until("tour_mode", save=tmp_path / "shared")
    team = BlockTeam(0, 2, tmp_path / "sums", None)
    Project._resume(tmp_path / "shared", tmp_path / "same", team=team)
    write(2.0, 5)
    with pytest.warns(UserWarning, match="converted again"):
        choicegraph.open(proj, options={"households": 10})  # another run of the project starts
    with pytest.raises(DataError, match="skim store changed while the run was going"):
        Project._resume(tmp_path / "shared", tmp_path / "other", team=team)


def test_a_resume_says_that_the_skim_store_is_not_the_checkpoints(tmp_path):
    pytest.importorskip("h5py")
    proj, write = omx_project(tmp_path)
    write(1.0, 0)
    choicegraph.open(proj, options={"households": 30}).run_until("accessibility", save=tmp_path / "ck")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        choicegraph.resume(tmp_path / "ck")
    write(2.0, 5)
    with pytest.warns(UserWarning, match="converted again"):
        choicegraph.open(proj, options={"households": 10})
    with pytest.warns(UserWarning, match="ck: the skim store is not the one that the steps before the checkpoint read"):
        choicegraph.resume(tmp_path / "ck")
