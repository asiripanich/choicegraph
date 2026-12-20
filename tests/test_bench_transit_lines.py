"""benchmarks/aequilibrae/transit.py reads MTC's Cube line files: which stops let riders on and off."""

import importlib.util
import sys
from pathlib import Path

FOLDER = Path(__file__).resolve().parents[1] / "benchmarks" / "aequilibrae"
spec = importlib.util.spec_from_file_location("bench_transit", FOLDER / "transit.py")
transit = importlib.util.module_from_spec(spec)
sys.path.insert(0, str(FOLDER))  # it reads network.py beside it
try:
    spec.loader.exec_module(transit)
finally:
    sys.path.remove(str(FOLDER))


def test_access_sets_one_stop_and_access_c_every_stop_after_it():
    text = """LINE NAME="87_X", MODE=87, ONEWAY=T, N=1, ACCESS_C=1,
        N=-2, 3, 4, ACCESS=0, N=5, ACCESS_C=0, N=6, 7, ACCESS=2 ; a comment, ACCESS_C=1
    LINE NAME="80_Y", MODE=80, N=8, 9"""
    found = transit.records(text)
    assert found[0]["N"] == [[1, 1], [-2, 1], [3, 1], [4, 0], [5, 0], [6, 0], [7, 2]]
    assert found[1]["N"] == [[8, 0], [9, 0]]  # each line starts with riders on and off everywhere
