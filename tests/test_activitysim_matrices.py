"""ActivitySim's write_trip_matrices: od_matrices written as one OMX file a period."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from choicegraph.core.matrices import Cells, OdMatrices
from choicegraph.data import DataError
from choicegraph.extensions.activitysim.matrices import write_trip_matrices

h5py = pytest.importorskip("h5py")


def step(tmp_path: Path, files: dict) -> SimpleNamespace:
    od = OdMatrices("trips", np.array([10, 20]), {("car", "AM"): Cells(np.array([1]), np.array([2.0]))})
    od_step = SimpleNamespace(kind="od_matrices", target="trips", options={"classes": {"car": {}, "walk": {}}})
    project = SimpleNamespace(
        run_dir=tmp_path,
        declarations=SimpleNamespace(packages={"p": SimpleNamespace(steps=[od_step])}),
    )
    options = {"with": {"matrices": "trips", "files": files}}
    return SimpleNamespace(step=SimpleNamespace(options=options), project=project, matrices=lambda name: od)


def test_each_period_gets_a_file_holding_every_class(tmp_path):
    write_trip_matrices(step(tmp_path, {"AM": "am.omx", "PM": "pm.omx"}))
    with h5py.File(tmp_path / "matrices" / "am.omx") as f:
        assert list(f["lookup/zone_number"]) == [10, 20]
        assert f["data/car_AM"][0, 1] == 2 and f["data/walk_AM"][:].sum() == 0
    with h5py.File(tmp_path / "matrices" / "pm.omx") as f:
        assert sorted(f["data"]) == ["car_PM", "walk_PM"]


def test_a_period_without_a_file_is_refused(tmp_path):
    with pytest.raises(DataError, match=r"periods \['AM'\] that files: gives no file for"):
        write_trip_matrices(step(tmp_path, {"PM": "pm.omx"}))
