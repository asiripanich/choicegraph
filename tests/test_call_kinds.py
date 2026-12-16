"""cg.model(name) on steps whose kind runs the model: kinds that are a plain choice underneath
(start_end, mode), and the location kind's shadow prices."""

from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.shadow import ShadowPrices
from choicegraph.spec import SpecError
from test_ext_activitysim_pnr_capacity import PNR
from test_ext_activitysim_pnr_capacity import make as make_pnr
from test_ext_activitysim_od import make as make_od
from test_ext_activitysim_shadow import make as make_location

URBAN = Path(__file__).resolve().parents[1] / "examples" / "urban"
WITH = "{shadow_pricing: {method: %s, max_iterations: 8}}"


def worst(call, cg, model, year=2025):
    """The largest gap between the call's probabilities and the logged ones."""
    logged = cg.log.labelled(cg.log.choices(model, year)).with_columns(pl.col("label").cast(pl.String))
    got = call.probabilities().with_columns(pl.col("alternative").cast(pl.String))
    got = got.join(logged, left_on=["key", "alternative"], right_on=["key", "label"])
    assert got.height == logged.height
    return float((got["prob"] - got["prob_right"]).abs().max())


@pytest.mark.parametrize("method", ["ctramp", "daysim"])
def test_a_location_call_computes_with_the_prices_the_run_settled_on(tmp_path, method):
    cg = choicegraph.open(make_location(tmp_path, WITH % method))
    cg.simulate()
    assert worst(cg.model("workplace_location", sample="run"), cg, "workplace_location") < 1e-12
    cg.save(tmp_path / "saved")
    loaded = choicegraph.load(tmp_path / "saved")  # the prices come from the saved run
    assert worst(loaded.model("workplace_location", sample="run"), cg, "workplace_location") < 1e-12


def test_the_prices_can_be_left_out_or_given(tmp_path):
    cg = choicegraph.open(make_location(tmp_path, WITH % "ctramp"))
    cg.simulate()
    priced = cg.model("workplace_location", sample="run")
    bare = cg.model("workplace_location", sample="run", shadow=None)
    assert not priced.shares().equals(bare.shares())
    own = cg.results[(2025, "workplace_location")].shadow
    zeros = ShadowPrices.zeros([1, 2, 3, 4, 5], segments=("1", "2"))
    again = cg.model("workplace_location", sample="run", shadow=zeros)
    assert np.allclose(again.shares()["share"], bare.shares()["share"], rtol=0, atol=1e-12)  # prices of zero are none
    assert own.height == 10  # two segments, five zones
    assert priced.logsums(shadow=False)["logsum"].to_list() != priced.logsums()["logsum"].to_list()


def test_a_step_without_prices_computes_without_them(tmp_path):
    cg = choicegraph.open(make_location(tmp_path))  # no shadow_pricing: in with:
    cg.simulate()
    call = cg.model("workplace_location", sample="run")
    assert worst(call, cg, "workplace_location") < 1e-12 and not call.warnings
    with pytest.raises(SpecError, match="shadow= is 'run', None or shadow prices"):
        cg.model("workplace_location", shadow=3).probabilities()


def test_a_live_project_before_the_step_has_no_prices_and_says_so(tmp_path):
    cg = choicegraph.open(make_location(tmp_path, WITH % "ctramp"))
    cg.run_until("workplace_location")
    call = cg.model("workplace_location", sample="run")
    assert call.probabilities().height > 0
    assert any("has none for 2025 yet" in w for w in call.warnings)


def test_simulation_prices_are_computed_with_a_note(tmp_path):
    cg = choicegraph.open(make_location(tmp_path, WITH % "simulation"))
    cg.simulate()
    with pytest.warns(UserWarning, match="moves some choosers again"):
        cg.model("workplace_location", sample="run").probabilities()


def test_shadow_is_for_a_kind_that_has_prices():
    cg = choicegraph.open(URBAN, households=60, packages=["travel"])
    cg.run_until("tour_mode")
    with pytest.raises(SpecError, match="kind has shadow prices"):
        cg.model("tour_mode", shadow=ShadowPrices.zeros([1])).probabilities()


def test_a_mode_step_with_park_and_ride_computes_the_tours_as_they_stand(tmp_path):
    cg = choicegraph.open(make_pnr(tmp_path, PNR % "latest"))
    cg.simulate()
    call = cg.model("tour_mode_choice")
    assert worst(call, cg, "tour_mode_choice") < 1e-12  # the lots a finished run holds are the last ones
    assert any("park and ride lot capacity" in w for w in call.warnings)


def test_a_start_end_step_is_one_plain_choice(tmp_path):
    cg = choicegraph.open(make_od(tmp_path))
    cg.simulate()
    name = next(m.name for _, s, m in cg.models() if s.options.get("kind") == "activitysim.start_end")
    call = cg.model(name)
    assert worst(call, cg, name) < 1e-12
    assert set(call.alternatives) == set(cg.log.models[name].labels)  # <start>_<end>


def test_results_keep_no_rows_once_they_are_logged(tmp_path):
    """project.results holds the small part of a step's result; the rows are in the log."""
    cg = choicegraph.open(make_location(tmp_path, WITH % "ctramp"))
    cg.simulate()
    assert cg.results
    for (year, model), kept in cg.results.items():
        assert kept.rows == cg.log.choices(model, year).height
        for name in ("keys", "options", "prob", "logsum", "weight", "reasons"):
            assert not hasattr(kept, name)  # a wrong read fails loudly
    assert cg.results[(2025, "workplace_location")].shadow.height == 10
