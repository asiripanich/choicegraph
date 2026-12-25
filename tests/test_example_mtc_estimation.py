"""examples/mtc_estimation: the adapters that make ActivitySim's survey files what the models read. The download and the
fit are never part of a test (the example's README has the commands)."""

import math
from pathlib import Path

import polars as pl
import pytest
import yaml

from choicegraph.core.world.inputs import adapter

SURVEY = Path(__file__).resolve().parents[1] / "examples" / "mtc_estimation" / "survey"


def _adapter(name: str):
    return adapter([SURVEY], f"adapters.py:{name}")


def test_the_draw_behind_the_value_of_time_is_the_one_activitysim_makes() -> None:
    df = _adapter("households")(
        None, pl.DataFrame({"household_id": [125886, 841891, 990869], "auto_ownership": [0, 1, 2]})
    )
    made = [
        m * 0.684 * math.exp(0.85 * z) for m, z in zip((6.01, 8.81, 8.81), df["hh_value_of_time_draw"], strict=True)
    ]
    assert made == pytest.approx([4.852066, 9.008306, 14.893171], abs=1e-6)  # hh_value_of_time of an ActivitySim run
    assert df["auto_ownership_input"].to_list() == [0, 1, 2]


def test_no_school_is_a_blank_zone() -> None:
    df = _adapter("persons")(None, pl.DataFrame({"school_zone_id": [-1, 12], "workplace_zone_id": [7, -1]}))
    assert df.rows() == [(None, 7), (12, None)]


def test_tours_have_their_length_and_their_party(tmp_path) -> None:
    pl.DataFrame({"tour_id": [2, 2, 2], "person_id": [1, 2, 3]}).write_csv(tmp_path / "joint_tour_participants.csv")
    df = _adapter("tours")(None, pl.DataFrame({"tour_id": [1, 2], "start": [8, 10], "end": [17, 10]}), tmp_path)
    assert df.select("duration", "number_of_participants").rows() == [(9, 1), (0, 3)]


def test_trips_are_counted_for_each_direction_of_a_tour() -> None:
    df = _adapter("trips")(None, pl.DataFrame({"tour_id": [1, 1, 1, 2], "outbound": [True, False, False, True]}))
    assert df["trip_count"].to_list() == [1, 2, 2, 1]


def test_the_survey_names_every_adapter_it_has() -> None:
    inputs = yaml.safe_load((SURVEY / "project.yaml").read_text())["inputs"]
    named = {entry["python"] for entry in inputs.values() if "python" in entry}
    assert named == {f"adapters.py:{name}" for name in ("households", "persons", "tours", "trips")}
