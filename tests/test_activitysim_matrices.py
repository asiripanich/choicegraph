"""ActivitySim's write_trip_matrices: od_matrices written as one OMX file a period."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import choicegraph
from choicegraph.core.packages.decl import Declarations
from choicegraph.core.tables.matrices import Cells, OdMatrices
from choicegraph.errors import DataError, SpecError
from choicegraph.extensions.activitysim.matrices import ends_options, options as checked, write_trip_matrices
from projects import write_project

h5py = pytest.importorskip("h5py")


def step(tmp_path: Path, files: dict | None = None, **more) -> SimpleNamespace:
    od = OdMatrices("trips", np.array([10, 20]), {("car", "AM"): Cells(np.array([1]), np.array([2.0]))})
    od_step = SimpleNamespace(label="od_matrices.trips", options={"classes": {"car": {}, "walk": {}}})
    given = {"matrices": "trips", **({"files": files} if files is not None else {}), **more}
    options = checked(given, lambda rel: None, "p.steps[1]")  # as the package's use: step is read
    return SimpleNamespace(
        step=SimpleNamespace(label="write_trip_matrices"),
        options=options,
        declarations=Declarations(packages={"p": SimpleNamespace(steps=[od_step])}),
        outputs=tmp_path,
        package=SimpleNamespace(name="p"),
        matrices=lambda name: od,
    )


def test_each_period_gets_a_file_holding_every_class(tmp_path):
    write_trip_matrices(step(tmp_path, {"AM": "am.omx", "PM": "pm.omx"}))
    with h5py.File(tmp_path / "am.omx") as f:
        assert list(f["lookup/zone_number"]) == [10, 20]
        assert f["data/car_AM"][0, 1] == 2 and f["data/walk_AM"][:].sum() == 0
    with h5py.File(tmp_path / "pm.omx") as f:
        assert sorted(f["data"]) == ["car_PM", "walk_PM"]


def test_a_period_without_a_file_is_refused(tmp_path):
    with pytest.raises(DataError, match=r"periods \['AM'\] that the files: or periods: leave out"):
        write_trip_matrices(step(tmp_path, {"PM": "pm.omx"}))


def test_tables_group_matrices_by_file_and_name_them_apart_from_their_class(tmp_path):
    write_trip_matrices(
        step(
            tmp_path,
            periods=["AM", "PM"],
            tables={"cars_{period}_low.omx": {"SOV": "car"}, "walk_{period}.omx": {"WALK": "walk", "FOOT": "walk"}},
        )
    )
    with h5py.File(tmp_path / "cars_AM_low.omx") as f:
        assert list(f["data"]) == ["SOV_AM"] and f["data/SOV_AM"][0, 1] == 2
    with h5py.File(tmp_path / "cars_PM_low.omx") as f:
        assert f["data/SOV_PM"][:].sum() == 0  # no trips in the period: zeros
    with h5py.File(tmp_path / "walk_PM.omx") as f:
        assert sorted(f["data"]) == ["FOOT_PM", "WALK_PM"]


def test_a_file_can_spell_the_period_its_own_way_and_leave_it_out_of_the_matrix_names(tmp_path):
    more = {"periods": {"AM": "am", "PM": "pm"}, "tables": {"auto_{period}.omx": {"SOV": "car"}}, "named": "{table}"}
    write_trip_matrices(step(tmp_path, **more))
    with h5py.File(tmp_path / "auto_am.omx") as f:
        assert list(f["data"]) == ["SOV"] and f["data/SOV"][0, 1] == 2


@pytest.mark.parametrize(
    ("more", "message"),
    [
        ({"periods": ["AM"], "tables": {"cars.omx": {"SOV": "car"}}}, "needs {period} in the file name"),
        (
            {"periods": ["AM"], "tables": {"cars_{period}.omx": {"SOV": "bus"}}},
            r"classes the od_matrices step lacks: \['bus'\]",
        ),
        ({"tables": {"cars_{period}.omx": {"SOV": "car"}}}, "either files: .* or tables:"),
        (
            {"files": {"AM": "trips.omx", "PM": "trips.omx"}},
            "periods AM, PM all go to trips.omx, so it would hold only",
        ),
        (
            {"periods": {"AM": "peak", "PM": "peak"}, "tables": {"cars_{period}.omx": {"SOV": "car"}}},
            "periods AM, PM all go to cars_peak.omx",
        ),
        ({"files": {"AM": "am.omx"}, "named": "{class}"}, "named: is a matrix's name"),
        (
            {"periods": ["PM"], "tables": {"cars_{period}.omx": {"SOV": "car"}}},
            r"periods \['AM'\] that the files: or periods: leave out",
        ),
    ],
)
def test_tables_are_checked(tmp_path, more, message):
    with pytest.raises((SpecError, DataError), match=message):
        write_trip_matrices(step(tmp_path, **more))


ENTITIES = """
entities:
  zones: {key: zone_id}
  tours: {key: tour_id}
  trips:
    key: trip_id
    attrs: [outbound, trip_num, trip_mode]
    links: {tour: {to: tours}, origin: {to: zones}, destination: {to: zones}, parking_zone: {to: zones, missing: ok}}
"""
DATA = """
import numpy as np
import polars as pl
from choicegraph.data import Skims

def build(world, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3, 4]}))
    world.use_skims(Skims([1, 2, 3, 4], {("DIST", "AM"): np.zeros((4, 4))}), "zones")
    world.add("tours", pl.DataFrame({"tour_id": [1, 2, 3]}))
    # tour, on the way out, number, mode, from, to, parks at
    trips = TRIPS
    keys = list(range(1, len(trips) + 1))
    tour, out, num, mode, origin, destination, parks = zip(*trips)
    world.add("trips", pl.DataFrame({"trip_id": keys, "outbound": out, "trip_num": num, "trip_mode": mode}))
    world.link("trips.tour", keys, list(tour))
    world.link("trips.origin", keys, list(origin))
    world.link("trips.destination", keys, list(destination))
    parked = [(k, p) for k, p in zip(keys, parks) if p]
    world.link("trips.parking_zone", [k for k, _ in parked], [p for _, p in parked])
"""
STEPS = """
  - {use: activitysim.parked_trip_ends, with: {modes: [DRIVE, SHARED]}}
  - od_matrices:
      from: trips
      mode_column: trip_mode
      origin: matrix_origin
      destination: matrix_destination
      classes: {car: {modes: [DRIVE, SHARED]}, walk: {modes: [WALK]}}
"""


@pytest.mark.parametrize(
    ("trips", "ends"),
    [
        # the way back is listed first: the car that was left in zone 3 is fetched there. The walk to lunch and back starts
        # and ends where the person is, and the next tour starts at home
        (
            [
                (1, False, 1, "DRIVE", 2, 1, None),
                (1, True, 1, "DRIVE", 1, 4, None),
                (1, True, 2, "SHARED", 4, 2, 3),
                (2, True, 1, "WALK", 2, 4, None),
                (2, False, 1, "WALK", 4, 2, None),
                (3, True, 1, "DRIVE", 1, 2, 3),
                (3, False, 1, "WALK", 2, 1, None),
            ],
            [(3, 1), (1, 4), (4, 3), (2, 4), (4, 2), (1, 3), (2, 1)],
        ),
        ([(1, True, 1, "DRIVE", 1, 2, None), (1, False, 1, "DRIVE", 2, 1, None)], [(1, 2), (2, 1)]),  # nobody parks
    ],
)
def test_a_trip_that_parks_ends_at_its_parking_zone_and_the_next_drive_starts_there(tmp_path, trips, ends):
    cg = choicegraph.open(write_project(tmp_path, DATA.replace("TRIPS", repr(trips)), ENTITIES, STEPS))
    cg.simulate()
    got = cg.view("trips").sort("trip_id").select("matrix_origin", "matrix_destination").rows()
    assert got == ends


def test_the_drive_modes_of_parked_trips_are_asked_for():
    with pytest.raises(SpecError, match="takes modes:, a list of the drive modes"):
        ends_options({"modes": "DRIVE"}, lambda rel: None, "p.steps[1]")
