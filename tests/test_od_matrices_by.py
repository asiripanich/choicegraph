"""Trip matrices split by who makes the trips: `by:` of an od_matrices step. What the assignments make of them is in
test_ext_aequilibrae."""

import numpy as np
import polars as pl
import pytest

from choicegraph.core.check.graph import describe
from choicegraph.core.tables.matrices import Msa, OdMatrices, added_up, each_trip, sum_trips
from choicegraph.errors import DataError
from citydata import copy_city

STEP = """\
  - od_matrices:
      name: who
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: {{car: {{modes: [drive_alone]}}}}
      by: {by}
"""
OPTIONS = {
    "from": "trips",
    "mode": None,
    "mode_column": "mode",
    "weight": None,
    "legs": [("a", "b", "period")],
    "classes": {"car": {"modes": ["drive", "share"], "occupancy": {"share": 2.0}}},
    "by": {"income": "income"},
}


def matrices(incomes: list, modes: str = "drive share drive walk", **options) -> OdMatrices:
    rows = pl.DataFrame(
        {"id": [1, 2, 3, 4], "a": [10, 10, 10, 20], "b": [20, 20, 10, 10], "period": ["AM", "AM", "PM", "AM"]}
    ).with_columns(pl.Series("mode", modes.split()), pl.Series("income", incomes))
    return sum_trips("p.trips", "trips", rows, "id", {**OPTIONS, **options}, None, np.array([20, 10]))


def full(m: OdMatrices, period: str) -> dict:
    return {v: m.full(cells).tolist() for v, cells in m.split("car", period).get("income", {}).items()}


def test_a_class_has_a_matrix_for_each_value_and_they_add_up_to_its_own():
    m = matrices([1, 2, 2, 1])
    assert full(m, "AM") == {
        "1": [[0, 0], [1, 0]],
        "2": [[0, 0], [0.5, 0]],
    }  # two people share a car: half a vehicle each
    assert full(m, "PM") == {"2": [[0, 0], [0, 1]]}
    assert m.dense(("car", "AM")).tolist() == [[0, 0], [1.5, 0]] and m.rows == {("car", "AM"): 2, ("car", "PM"): 1}
    plain = matrices([1, 2, 2, 1], by={})
    assert plain.split("car", "AM") == {} and plain.groups is None
    assert plain.keys() == m.keys() and np.array_equal(plain.dense(("car", "AM")), m.dense(("car", "AM")))


def test_the_split_is_added_scaled_averaged_and_saved_as_the_matrices_are(tmp_path):
    one, other = matrices([1, 2, 2, 1]), matrices([1, 1, 3, 1])
    both = one.added([other])
    assert full(both, "AM") == {"1": [[0, 0], [2.5, 0]], "2": [[0, 0], [0.5, 0]]} and both.rows["car", "AM"] == 4
    twice = both.scaled(2.0)  # the rows of the run are as many as before
    assert full(twice, "AM")["1"] == [[0, 0], [5, 0]] and twice.rows == both.rows
    msa = Msa()
    for raw in (other, one, other):  # the first pass leaves the mean at the second
        msa.add(raw)
    assert msa.average is not None
    assert full(msa.average, "AM") == {"1": [[0, 0], [1.25, 0]], "2": [[0, 0], [0.25, 0]]}
    assert msa.average.rows["car", "AM"] == 2
    msa.average.save(tmp_path / "m.npz")
    back = OdMatrices.load(tmp_path / "m.npz")
    assert full(back, "AM") == full(msa.average, "AM") and back.rows == msa.average.rows
    one.groups = None
    one.save(tmp_path / "m.npz")
    assert OdMatrices.load(tmp_path / "m.npz").groups is None


def test_a_row_without_a_value_is_refused():
    with pytest.raises(DataError, match="by: 1 rows of trips have no income"):
        matrices([1, None, 2, 1])


@pytest.mark.parametrize(
    "by, says",
    [
        ("[income]", "od_matrices.by: expected a mapping, got a list"),
        ("{cars: household.cars}", "by: link path 'household.cars' does not resolve"),
        ("{cars: cars}", "reads tours.cars, which tours does not declare"),
    ],
)
def test_a_split_by_nothing_there_is_reported(tmp_path, by, says):
    proj = copy_city(tmp_path / "proj")
    package = proj / "packages" / "travel" / "package.yaml"
    package.write_text(package.read_text() + STEP.format(by=by))
    assert says in "\n".join(str(p) for p in describe(proj).problems)


def test_the_trips_one_by_one_add_up_to_the_matrix():
    rows = pl.DataFrame(
        {"id": [1, 2, 3, 4], "a": [10, 10, 10, 20], "b": [20, 20, 10, 10], "period": ["AM", "AM", "PM", "AM"]}
    ).with_columns(mode=pl.Series(["drive", "share", "drive", "walk"]), income=1, home=pl.Series([7, 8, 9, 7]))
    zones = np.array([20, 10])
    each = each_trip("p.trips", rows, "id", OPTIONS, None, zones, None, "AM", ["home"])["car"]
    assert each.sort("home").select("home", "trips").rows() == [(7, 1.0), (8, 0.5)]
    cells = added_up(each["cell"].to_numpy(), each["trips"].to_numpy(), 2)
    m = sum_trips("p.trips", "trips", rows, "id", OPTIONS, None, zones)
    assert m.full(cells).tolist() == m.dense(("car", "AM")).tolist() == [[0, 0], [1.5, 0]]
