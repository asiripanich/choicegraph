"""Each round of a model's shadow pricing goes to the run log (log.shadow_rounds, shadow_rounds.parquet), so a modeller
sees whether it settled or ran out of rounds."""

import polars as pl
import pytest

import choicegraph
from choicegraph.cli import main

from test_core_shadow_expected import core
from test_ext_activitysim_shadow import make


@pytest.mark.parametrize("method", ["expected", "ctramp", "daysim", "simulation"])
def test_every_round_is_in_the_log_and_the_saved_run(tmp_path, method):
    proj = (
        core(tmp_path / "p")
        if method == "expected"
        else make(tmp_path / "p", f"{{shadow_pricing: {{method: {method}}}}}")
    )
    assert main(["run", str(proj), "-q", "--no-compile"]) == 0
    saved = choicegraph.load(proj / "runs" / "base")
    rounds = saved.log.shadow_rounds
    prices = pl.read_parquet(proj / "runs" / "base" / "state" / "shadow_prices" / "workplace_location.parquet")
    assert set(rounds["model"]) == {"workplace_location"} and set(rounds["method"]) == {method}
    assert rounds["round"].to_list() == list(range(1, prices["iterations"][0] + 1))
    assert rounds["iteration"].to_list() == [0] * rounds.height  # outside a loop
    assert rounds["converged"][-1] == prices["converged"][0]
    assert not rounds["converged"][:-1].any()  # it stops at the first round that fits
    if rounds.height > 1:
        assert rounds["worst_gap"][0] > rounds["worst_gap"][-1] and rounds["zones_off"][0] >= rounds["zones_off"][-1]


def test_a_run_with_no_shadow_prices_keeps_no_rounds(tmp_path):
    proj = core(tmp_path / "p", with_=None)
    assert main(["run", str(proj), "-q", "--no-compile"]) == 0
    assert choicegraph.load(proj / "runs" / "base").log.shadow_rounds.height == 0
    assert not (proj / "runs" / "base" / "state" / "log" / "shadow_rounds.parquet").exists()
