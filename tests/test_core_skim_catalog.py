"""The skims catalog: one store, named by project.yaml's skims:, and the versions written over it."""

from pathlib import Path

import numpy as np
import pytest

import choicegraph
from citydata import copy_city
from choicegraph.core.catalog import SkimCatalog, SkimSource, build_catalog, parse_catalog
from choicegraph.core.log import ChoiceLog
from choicegraph.data import DataError, Skims
from choicegraph.skimstore import SkimStoreWriter, store_digest
from choicegraph.spec import SpecError


def store(folder, zones, scale=1.0):
    """A small store: dist grows with the distance between zone numbers."""
    zones = np.asarray(zones)
    dist = np.abs(zones[:, None] - zones[None, :]).astype(float) * scale
    with SkimStoreWriter(folder, zones) as w:
        w.add("dist", "AM", dist)
    return Path(folder)


def test_parse_takes_one_store():
    assert parse_catalog(None, "p") is None
    assert parse_catalog("skims/base", "p") == ("skims/base", [], None)
    assert parse_catalog("skims.omx", "p") == ("skims", ["skims.omx"], None)  # its store is the folder of that name
    assert parse_catalog({"store": "b", "omx": "b.omx"}, "p") == ("b", ["b.omx"], None)
    assert parse_catalog({"store": "b", "small_zones": "s"}, "p") == ("b", [], "s")


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({2026: "a", 2036: "b"}, "a run is one year"),
        ({"store": "a", "files": "x"}, "unknown keys"),
        ({"omx": "a.omx"}, "store: names"),
        (3, "give an OMX file"),
        ([], "give an OMX file"),
    ],
)
def test_parse_names_the_problem(raw, message):
    with pytest.raises(SpecError, match=message):
        parse_catalog(raw, "p")


def test_the_catalog_reads_its_store_and_records_it(tmp_path):
    cat = build_catalog(("a", [], None), tmp_path, {})
    store(tmp_path / "inputs" / "a", [1, 2, 3])
    assert cat.current().lookup("dist", [1], [3], "AM")[0] == 2.0
    rec = cat.record()
    assert (rec["store"], rec["digest"]) == (str(tmp_path / "inputs" / "a"), store_digest(tmp_path / "inputs" / "a"))
    assert rec["version"] is None
    assert SkimCatalog().current() is None and SkimCatalog().record() is None


def test_skims_held_in_memory_are_the_entry():
    cat = SkimCatalog()
    base = Skims([1, 2], {("dist", "AM"): np.ones((2, 2))})
    cat.add(SkimSource(skims=base))
    assert cat.current() is base
    rec = cat.record()
    assert (rec["store"], rec["digest"], rec["iteration"]) == ("in memory", None, None)


def test_stores_and_files_are_in_the_folders_a_run_names_and_omx_converts_on_first_use(tmp_path, monkeypatch):
    made = []

    def fake_convert(paths, folder):
        made.append((paths, folder))
        store(folder, [1, 2])

    monkeypatch.setattr("choicegraph.skimstore.convert_omx", fake_convert)
    entry = parse_catalog("skims.omx", "p")
    cat = build_catalog(entry, tmp_path, {"skims": "fast", "inputs": "in"})
    assert not made  # nothing opens until a model needs it
    assert cat.current().lookup("dist", [1], [2], "AM")[0] == 1.0
    cat.current()
    assert made == [([str(tmp_path / "in" / "skims.omx")], tmp_path / "fast" / "skims")]
    assert build_catalog(entry, tmp_path, {"inputs": "in"})._source.store == tmp_path / "in" / "skims"
    assert build_catalog(entry, tmp_path, {})._source.store == tmp_path / "inputs" / "skims"


def test_build_stores_converts_the_omx_ahead_of_the_first_model(tmp_path, monkeypatch):
    made = []

    def fake_convert(paths, folder):
        made.append(folder)
        store(folder, [1, 2])

    monkeypatch.setattr("choicegraph.skimstore.convert_omx", fake_convert)
    cat = build_catalog(("store", ["skims.omx"], None), tmp_path, {})
    cat.build_stores()
    cat.build_stores()  # built: opened already
    assert made == [tmp_path / "inputs" / "store"]
    build_catalog(("nowhere", [], None), tmp_path, {}).build_stores()  # nothing to convert: left for the run to say


def test_a_missing_store_is_an_error(tmp_path):
    cat = build_catalog(("nowhere", [], None), tmp_path, {})
    with pytest.raises(DataError, match="not a skim store"):
        cat.current()


def project(tmp_path):
    proj = tmp_path / "proj"
    copy_city(proj)
    return proj


def test_the_choice_log_records_the_skims_each_model_read(tmp_path):
    proj = project(tmp_path)
    cg = choicegraph.open(proj, households=100)
    cg.run("travel")
    early = cg.log.skims
    assert early.height and set(early["store"]) == {"in memory"}  # the skims data.py adds
    # a store with longer distances, named by project.yaml
    base = cg.world.current_skims()
    with SkimStoreWriter(proj / "inputs" / "skims" / "city", base.zone_ids) as w:
        for name in sorted(base.names()):
            for period in base.periods():
                w.add(name, period, base.matrix(name, period) * (2.0 if name == "dist" else 1.0))
    (proj / "project.yaml").write_text((proj / "project.yaml").read_text() + "skims: skims/city\n")
    cg = choicegraph.open(proj, households=100)
    cg.run("travel")
    used = cg.log.skims
    assert used.height and set(used["digest"]) == {store_digest(proj / "inputs" / "skims" / "city")}
    assert set(used["model"]) == set(cg.log.frame["model"])
    cg.log.save(tmp_path / "out")
    assert ChoiceLog.load(tmp_path / "out").skims.equals(used)


def test_the_mtc_starter_makes_its_store_beside_the_omx_file():
    from choicegraph.core.project_decl import ProjectDecl

    root = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"
    decl = ProjectDecl.load(root)
    cat = build_catalog(decl.skims, decl.root, {"inputs": "/data"})
    source = cat._source
    assert source.store == Path("/data/skims") and source.omx == [Path("/data/skims.omx")]
