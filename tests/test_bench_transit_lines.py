"""benchmarks/aequilibrae/transit.py reads MTC's Cube line files: which stops let riders on and off, and what lines and links are called."""

import importlib.util
import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

FOLDER = Path(__file__).resolve().parents[1] / "benchmarks" / "aequilibrae"
spec = importlib.util.spec_from_file_location("bench_transit", FOLDER / "transit.py")
transit = importlib.util.module_from_spec(spec)
sys.path.insert(0, str(FOLDER))  # it reads network.py beside it
try:
    spec.loader.exec_module(transit)
    network = sys.modules["network"]
finally:
    sys.path.remove(str(FOLDER))


def test_access_sets_one_stop_and_access_c_every_stop_after_it():
    text = """LINE NAME="87_X", MODE=87, ONEWAY=T, N=1, ACCESS_C=1,
        N=-2, 3, 4, ACCESS=0, N=5, ACCESS_C=0, N=6, 7, ACCESS=2 ; a comment, ACCESS_C=1
    LINE NAME="80_Y", MODE=80, N=8, 9"""
    found = transit.records(text)
    assert found[0]["N"] == [[1, 1], [-2, 1], [3, 1], [4, 0], [5, 0], [6, 0], [7, 2]]
    assert found[1]["N"] == [[8, 0], [9, 0]]  # each line starts with riders on and off everywhere


@pytest.mark.parametrize(
    ("line", "mode", "said"),
    [
        ("30_1AC back", 30, "AC Transit 1 back"),
        ("111_901LRT", 111, "VTA 901"),
        ("120_YELLOWW", 120, "BART Yellow W"),
        ("120_RED back", 120, "BART Red back"),
        ("44_385WB", 44, "44_385WB"),  # of an operator that has no name here
    ],
)
def test_a_line_has_a_name_that_people_know(line, mode, said):
    assert transit.line_name(line, mode) == said


def test_a_link_is_called_by_its_route_or_its_kind_and_its_city():
    raw = pl.DataFrame(
        [(80, "E", 2, "Oakland "), (101, "N", 2, "S.C. County"), (0, "", 4, "Unincorporated"), (0, "", 6, "Oakland")],
        schema=["ROUTENUM", "ROUTEDIR", "FT", "CITYNAME"],
        orient="row",
    )
    names = raw.select(network.link_names()).to_series().to_list()
    assert names == ["I-80 east, Oakland", "US-101 north, Santa Clara County", "Local street", None]


def test_metres_of_utm_become_degrees():
    lon, lat = network.degrees(np.array([551000.0, 480000.0]), np.array([4180000.0, 4300000.0]))
    assert (*lon, *lat) == pytest.approx(
        [-122.420955042, -123.230478344, 37.765904598, 38.848590868], abs=1e-8
    )  # as PROJ has them
