"""ActivitySim's write_trip_matrices: od_matrices written as one OMX file a period."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from choicegraph.core.matrices import Cells, OdMatrices
from choicegraph.data import DataError
from choicegraph.spec import SpecError
from choicegraph.extensions.activitysim.matrices import options as checked
from choicegraph.extensions.activitysim.matrices import write_trip_matrices

h5py = pytest.importorskip("h5py")


def step(tmp_path: Path, files: dict | None = None, **more) -> SimpleNamespace:
    od = OdMatrices("trips", np.array([10, 20]), {("car", "AM"): Cells(np.array([1]), np.array([2.0]))})
    od_step = SimpleNamespace(kind="od_matrices", target="trips", options={"classes": {"car": {}, "walk": {}}})
    project = SimpleNamespace(
        run_dir=tmp_path,
        declarations=SimpleNamespace(packages={"p": SimpleNamespace(steps=[od_step])}),
    )
    given = {"matrices": "trips", **({"files": files} if files is not None else {}), **more}
    options = {"with": checked(given, lambda rel: None, "p.steps[1]")}  # as the package's use: step is read
    return SimpleNamespace(
        step=SimpleNamespace(options=options, label="write_trip_matrices"),
        project=project,
        package=SimpleNamespace(name="p"),
        matrices=lambda name: od,
    )


def test_each_period_gets_a_file_holding_every_class(tmp_path):
    write_trip_matrices(step(tmp_path, {"AM": "am.omx", "PM": "pm.omx"}))
    with h5py.File(tmp_path / "outputs" / "p" / "am.omx") as f:
        assert list(f["lookup/zone_number"]) == [10, 20]
        assert f["data/car_AM"][0, 1] == 2 and f["data/walk_AM"][:].sum() == 0
    with h5py.File(tmp_path / "outputs" / "p" / "pm.omx") as f:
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
    with h5py.File(tmp_path / "outputs" / "p" / "cars_AM_low.omx") as f:
        assert list(f["data"]) == ["SOV_AM"] and f["data/SOV_AM"][0, 1] == 2
    with h5py.File(tmp_path / "outputs" / "p" / "cars_PM_low.omx") as f:
        assert f["data/SOV_PM"][:].sum() == 0  # no trips in the period: zeros
    with h5py.File(tmp_path / "outputs" / "p" / "walk_PM.omx") as f:
        assert sorted(f["data"]) == ["FOOT_PM", "WALK_PM"]


def test_a_file_can_spell_the_period_its_own_way_and_leave_it_out_of_the_matrix_names(tmp_path):
    more = {"periods": {"AM": "am", "PM": "pm"}, "tables": {"auto_{period}.omx": {"SOV": "car"}}, "named": "{table}"}
    write_trip_matrices(step(tmp_path, **more))
    with h5py.File(tmp_path / "outputs" / "p" / "auto_am.omx") as f:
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
