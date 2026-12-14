"""The activitysim extension's SANDAG ABM3 project: it lints clean without its data, and
its input adapter puts skims between large zones and between pairs of small zones in one store."""

import csv
import importlib.util
import re
from pathlib import Path

import numpy as np
import pytest

import choicegraph
from choicegraph.core.graph import describe
from choicegraph.data import DataError
from choicegraph.skimstore import SkimStore

SANDAG = Path(choicegraph.__file__).parent / "extensions" / "activitysim" / "projects" / "sandag"


@pytest.fixture(scope="module")
def inputs():
    spec = importlib.util.spec_from_file_location("sandag_inputs", SANDAG / "inputs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.slow  # the whole project's specs
def test_project_lints_clean():
    d = describe(SANDAG)
    assert not d.problems, d.problems


@pytest.mark.parametrize(
    ("model", "column"), [("tour_mode_choice", "tour_purpose"), ("trip_mode_choice", "primary_purpose")]
)
def test_value_of_time_uses_the_coefficients_own_ratio(model, column):
    """The specs write coef_ivt / coef_income of each purpose as numbers: they must agree with the file."""
    models = SANDAG / "packages" / "activitysim" / "models"
    rows = list(csv.DictReader((models / f"{model}.csv").open()))
    coefs = {
        (r["name"], purpose): float(r["value"])
        for r in rows
        if r["name"] in ("coef_ivt", "coef_income")
        for purpose in r["index"].split("|")
    }
    line = re.search(r"_ivt_per_cost: (.*)", (models / f"{model}.yaml").read_text()).group(1)

    def where(condition, yes, no):
        return yes if condition else no

    for purpose in {p for _, p in coefs}:
        chooser = type("Chooser", (), {column: purpose})
        ratio = eval(line, {"chooser": chooser, "where": where})
        want = coefs["coef_ivt", purpose] / coefs.get(("coef_income", purpose), coefs.get(("coef_income", "*"), 0))
        assert ratio == pytest.approx(want, rel=1e-6), purpose


@pytest.fixture
def files(tmp_path):
    h5py = pytest.importorskip("h5py")
    with h5py.File(tmp_path / "road.omx", "w") as f:
        f.create_group("lookup").create_dataset("ZONE", data=np.array([7, 3, 5]))
        base = np.arange(9, dtype=np.float32).reshape(3, 3)
        for name, m in {"TIME__AM": base, "BIKE": base + 100, "BIKE__AM": base}.items():
            f.create_dataset(f"data/{name}", data=m)
    (tmp_path / "walk.csv").write_text("i,OMAZ,DMAZ,WALK\n0,40,10,0.5\n1,10,40,0.25\n2,99,10,1\n")
    (tmp_path / "bike.csv").write_text("OMAZ,DMAZ,BIKE\n20,30,-1.5\n")
    return tmp_path


ZONES, LARGE = [10, 40, 20, 30, 50], [3, 7, 3, 5, 5]


def test_store_takes_the_pairs_value_then_the_large_zones_then_zero(inputs, files):
    pairs = {files / "walk.csv": ["WALK"], files / "bike.csv": ["BIKE"]}
    inputs.write_skim_store(files / "store", ZONES, LARGE, [files / "road.omx"], pairs, ignore=["BIKE__*"])
    store = SkimStore(files / "store")
    at = [1, 0, 1, 2, 2]  # each small zone's large zone in road.omx
    large = np.arange(9).reshape(3, 3)[np.ix_(at, at)]
    assert store.zone_ids.tolist() == ZONES
    assert np.array_equal(store.matrix("TIME", "AM"), large)
    bike = large + 100.0
    bike[2, 3] = -1.5
    assert np.array_equal(store.matrix("BIKE", "AM"), bike)  # no AM matrix of its own: ignored
    walk = np.zeros((5, 5))
    walk[1, 0], walk[0, 1] = 0.5, 0.25  # the pair from zone 99, outside the model, is left out
    assert np.array_equal(store.matrix("WALK", "AM"), walk)


def test_a_large_zone_the_skims_lack_is_an_error(inputs, files):
    with pytest.raises(DataError, match=r"road.omx: no zone \[8\]"):
        inputs.write_skim_store(files / "store", ZONES, [3, 7, 3, 5, 8], [files / "road.omx"], {})
