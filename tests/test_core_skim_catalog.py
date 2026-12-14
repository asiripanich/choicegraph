"""The skims catalog: each year reads the store of the latest year at or before it."""

import shutil
from pathlib import Path

import numpy as np
import pytest

import choicegraph
from choicegraph.core.catalog import EVERY_YEAR, MissingSkims, SkimCatalog, SkimSource, build_catalog, parse_catalog
from choicegraph.core.log import ChoiceLog
from choicegraph.data import DataError, Skims
from choicegraph.skimstore import SkimStoreWriter, store_digest
from choicegraph.spec import SpecError

URBAN = Path(__file__).resolve().parents[1] / "examples" / "urban"


def store(folder, zones, scale=1.0):
    """A small store: dist grows with the distance between zone numbers."""
    zones = np.asarray(zones)
    dist = np.abs(zones[:, None] - zones[None, :]).astype(float) * scale
    with SkimStoreWriter(folder, zones) as w:
        w.add("dist", "AM", dist)
    return Path(folder)


def test_parse_takes_one_store_or_years():
    assert parse_catalog(None, "p") == {}
    assert parse_catalog("skims/base", "p") == {EVERY_YEAR: ("skims/base", [], None)}
    got = parse_catalog({2026: "a", 2036: {"store": "b", "omx": "b.omx"}}, "p")
    assert got == {2026: ("a", [], None), 2036: ("b", ["b.omx"], None)}


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ({"2026": "a"}, "not a year"),
        ({2026: {"store": "a", "files": "x"}}, "unknown keys"),
        ({2026: {"omx": "a.omx"}}, "store: names"),
        ({2026: 3}, "give a store folder"),
        ([], "mapping of years"),
    ],
)
def test_parse_names_the_problem(raw, message):
    with pytest.raises(SpecError, match=message):
        parse_catalog(raw, "p")


def test_a_year_reads_the_latest_store_at_or_before_it(tmp_path):
    zones = [1, 2, 3]
    cat = build_catalog({2026: ("a", [], None), 2036: ("b", [], None)}, tmp_path, {})
    store(tmp_path / "a", zones)
    store(tmp_path / "b", zones, scale=2.0)
    assert cat.for_year(2031).lookup("dist", [1], [3], "AM")[0] == 2.0
    assert cat.for_year(2036).lookup("dist", [1], [3], "AM")[0] == 4.0
    rec = cat.record(2040)
    assert (rec["skims_year"], rec["store"], rec["digest"]) == (2036, str(tmp_path / "b"), store_digest(tmp_path / "b"))
    assert rec["version"] is None
    early = cat.for_year(2020)
    assert isinstance(early, MissingSkims)
    with pytest.raises(DataError, match="no store at or before 2020; skims: starts in 2026"):
        early.names()
    assert cat.record(2020) is None


def test_every_year_entry_fills_years_without_their_own():
    cat = SkimCatalog()
    base = Skims([1, 2], {("dist", "AM"): np.ones((2, 2))})
    cat.add(EVERY_YEAR, SkimSource(skims=base))
    cat.add(2030, SkimSource(skims=Skims([1, 2], {("dist", "AM"): np.zeros((2, 2))})))
    assert cat.for_year(2020) is base
    assert cat.for_year(2031) is not base
    rec = cat.record(2020)
    assert (rec["skims_year"], rec["store"], rec["digest"], rec["iteration"]) == (None, "in memory", None, None)
    assert SkimCatalog().for_year(2020) is None


def test_options_fill_paths_and_omx_converts_on_first_use(tmp_path, monkeypatch):
    made = []

    def fake_convert(paths, folder):
        made.append((paths, folder))
        store(folder, [1, 2])

    monkeypatch.setattr("choicegraph.skimstore.convert_omx", fake_convert)
    cat = build_catalog({2026: ("{out}", ["{data}/skims.omx"], None)}, tmp_path, {"out": "store", "data": "in"})
    assert not made  # nothing opens until a year needs it
    assert cat.for_year(2026).lookup("dist", [1], [2], "AM")[0] == 1.0
    cat.for_year(2027)
    assert made == [([str(tmp_path / "in" / "skims.omx")], tmp_path / "store")]


def test_unknown_option_and_missing_store_are_errors(tmp_path):
    with pytest.raises(SpecError, match=r"names options \['data'\]"):
        build_catalog({2026: ("{data}/s", [], None)}, tmp_path, {})
    cat = build_catalog({2026: ("nowhere", [], None)}, tmp_path, {})
    with pytest.raises(DataError, match="not a skim store"):
        cat.for_year(2026)


def project(tmp_path):
    proj = tmp_path / "proj"
    shutil.copytree(URBAN, proj, ignore=shutil.ignore_patterns("demography", "landuse", "__pycache__"))
    text = (proj / "project.yaml").read_text().replace("[demography, landuse, travel]", "[travel]")
    text += "skims:\n  2030: skims/2030\n"
    (proj / "project.yaml").write_text(text)
    return proj


def test_the_choice_log_records_the_skims_each_model_read(tmp_path):
    proj = project(tmp_path)
    cg = choicegraph.open(proj, households=100)
    # the 2030 store has the urban skims with longer distances; years before it keep
    # the skims data.py adds for every year
    base = cg.world.skims_for(2025)
    with SkimStoreWriter(proj / "skims" / "2030", base.zone_ids) as w:
        for name in sorted(base.names()):
            for period in base.periods():
                w.add(name, period, base.matrix(name, period) * (2.0 if name == "dist" else 1.0))
    cg.run("travel", 2025)
    cg.run("travel", 2031)
    used = cg.log.skims
    early = used.filter(year=2025)
    late = used.filter(year=2031)
    assert early.height and set(early["store"]) == {"in memory"}
    assert set(late["skims_year"]) == {2030} and set(late["digest"]) == {store_digest(proj / "skims" / "2030")}
    assert set(late["model"]) == set(cg.log.frame.filter(year=2031)["model"])
    cg.log.save(tmp_path / "out")
    assert ChoiceLog.load(tmp_path / "out").skims.equals(used)


def test_activitysim_starters_name_their_store_through_options():
    from choicegraph.core.project import ProjectDecl

    root = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "mtc"
    decl = ProjectDecl.load(root)
    cat = build_catalog(decl.skims, decl.root, {**decl.options, "data_dir": "/data"})
    source = cat.entry(2025)[1]
    assert source.store == root / "skims" and source.omx == [Path("/data/skims.omx")]
