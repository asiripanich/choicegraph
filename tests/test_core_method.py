"""project.yaml method: how model steps draw their micro choices."""

from pathlib import Path

import polars as pl
import pytest

import choicegraph
from choicegraph.errors import SpecError
from citydata import copy_city


def project(tmp_path, method: str | None, name: str = "proj"):
    """The city's travel package, with method: in project.yaml."""
    proj = tmp_path / name
    copy_city(proj)
    y = (proj / "project.yaml").read_text()
    (proj / "project.yaml").write_text(y + (f"\nmethod: {method}\n" if method else ""))
    return proj


def modes(proj, households=300, kind=None, margin=True):
    cg = choicegraph.open(proj, options={"households": households, "save.margin": margin})
    cg.run_package("travel", **({"mode": kind} if kind else {}))
    return cg.log.frame.filter(pl.col("model") == "tour_mode").sort("key")


def test_eet_draws_model_steps_with_error_terms_and_logs_the_margin(tmp_path):
    eet = modes(project(tmp_path, "eet"))
    assert eet.height and eet["margin"].null_count() == 0 and (eet["margin"] > 0).all()
    assert eet.equals(modes(project(tmp_path, "eet", "again")))  # the same run, the same choices
    without = modes(project(tmp_path, "eet", "without"), margin=False)  # as a run is unless it asks for them
    assert without["margin"].null_count() == eet.height and without.drop("margin").equals(eet.drop("margin"))
    mc = modes(project(tmp_path, "monte_carlo", "mc"))
    assert mc["margin"].null_count() == mc.height  # Monte Carlo has no margin
    assert mc["key"].equals(eet["key"]) and not mc["option"].equals(eet["option"])
    # both follow the same probabilities: a chosen option's mean probability is alike
    assert abs(eet["prob"].mean() - mc["prob"].mean()) < 0.05
    for option in eet["option"].unique():  # each mode's count against the sum of its probabilities
        n = (eet["option"] == option).sum()
        assert abs(n - (mc["option"] == option).sum()) < 5 * (n**0.5 + 1), option


def test_error_terms_are_the_default():
    from choicegraph.core.settings.project_settings import ProjectDecl

    assert ProjectDecl("p", Path("."), [], 0, None).method == "eet"


def test_a_fractional_run_has_no_draws_so_no_margin(tmp_path):
    frac = modes(project(tmp_path, "eet"), kind="fractional")
    assert frac.height and frac["margin"].null_count() == frac.height


def test_method_must_be_one_of_the_two(tmp_path):
    with pytest.raises(SpecError, match="method: is monte_carlo or eet, got 'gumbel'"):
        choicegraph.open(project(tmp_path, "gumbel"), options={"households": 10})
