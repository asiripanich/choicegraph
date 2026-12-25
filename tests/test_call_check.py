"""m.check(): the shares a model's probabilities give against the shares of the choices the run logged."""

from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.errors import DataError
from citydata import copy_with_destination

CITY = Path(__file__).resolve().parent / "data" / "city"


@pytest.fixture(scope="module")
def ran():
    cg = choicegraph.open(CITY, packages=["travel"], options={"households": 1500})
    cg.run_package("travel")
    return cg


def test_a_micro_run_lies_within_chance_of_its_probabilities(ran):
    got = ran.model("tour_mode").check()
    assert got.columns == ["alternative", "analytic", "simulated", "z"]
    assert got["analytic"].sum() == pytest.approx(1.0) and got["simulated"].sum() == pytest.approx(1.0)
    assert got["z"].abs().max() < 4
    by = ran.model("tour_mode").check(by=["period"])
    assert by.columns[:2] == ["period", "alternative"] and by.height > got.height
    assert by["z"].abs().max() < 4.5 and 0.5 < by["z"].std() < 1.5  # a spread of about one, not zero or wild
    assert np.allclose(by.group_by("period").agg(pl.col("analytic").sum())["analytic"], 1.0)


def test_a_fractional_run_is_its_probabilities_exactly():
    cg = choicegraph.open(CITY, packages=["travel"], options={"households": 150})
    cg.run_package("travel", mode="fractional")
    got = cg.model("tour_mode").check()
    assert np.allclose(got["analytic"], got["simulated"], rtol=0, atol=1e-12)
    assert got["z"].abs().max() < 1e-9


def test_other_coefficients_show_how_far_the_logged_choices_are(ran):
    m = ran.model("tour_mode")
    far = m.with_coefficients({"asc[*/walk]": 3.0, "asc[*/train]": -3.0}).check()
    assert far["z"].abs().max() > 8 > m.check()["z"].abs().max()


def test_an_alternative_nobody_took_still_has_a_row():
    cg = choicegraph.open(CITY, packages=["travel"], options={"households": 12})
    cg.run_package("travel")
    got = cg.model("tour_mode").check()
    assert got.height == 7 and (got["simulated"] == 0).any()  # seven modes, a dozen households
    assert got["analytic"].sum() == pytest.approx(1.0) and got["simulated"].sum() == pytest.approx(1.0)


def test_a_destination_model_streams_through_check(tmp_path):
    cg = choicegraph.open(copy_with_destination(tmp_path / "proj", b_cbd=0.3), options={"households": 1500})
    cg.run_package("travel")
    got = cg.model("tour_destination").check(by="period")
    assert got["alternative"].dtype == pl.Int64 and got["z"].abs().max() < 5


def test_without_the_runs_choices_it_says_so():
    cg = choicegraph.open(CITY, packages=["travel"], options={"households": 100})
    cg.run_until("tour_mode")
    with pytest.raises(DataError, match="this project has none"):
        cg.model("tour_mode").check()


def test_explain_shares_analytic(tmp_path, capsys):
    from choicegraph.cli import main as cli

    out = tmp_path / "run"
    args = [
        "run",
        str(CITY),
        "--packages",
        "travel",
        "--option",
        "households=600",
        "--out",
        str(out),
    ]
    assert cli([*args, "-q"]) == 0
    capsys.readouterr()
    assert cli(["explain", str(out), "tour_mode", "--shares", "--analytic", "--by", "period"]) == 0
    printed = capsys.readouterr().out
    assert all(said in printed for said in ("period", "option", "expected", "took it", "walk", "Beyond 3 either way: "))
    for bad, says in [
        (["--analytic"], "go with --shares"),
        (["--shares", "--analytic", "--where", "weight=2"], "group them with --by"),
        (["--shares", "--analytic", "--by", "nosuch"], "cannot compare: tour_mode: by ['nosuch'] are not columns"),
    ]:
        assert cli(["explain", str(out), "tour_mode", *bad]) == 2
        assert says in capsys.readouterr().err
