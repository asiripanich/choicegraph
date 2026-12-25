"""Reasons worked out from a saved run that kept none (core.saved.why)."""

import polars as pl
import pytest

import choicegraph
from choicegraph.cli import main
from choicegraph.core.saved import why
from citydata import copy_city

OPT = ["--option", "households=60", "-q", "--no-compile"]


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """The test city run twice alike: one keeps its reasons, the other keeps none."""
    proj = copy_city(tmp_path_factory.mktemp("why") / "city")
    assert main(["run", str(proj), "--name", "kept", "--option", "save.reasons=all", *OPT]) == 0
    assert main(["run", str(proj), "--name", "plain", "--option", "save.reasons=none", *OPT]) == 0
    return proj / "runs"


def by_term(told) -> dict[str, float]:
    return dict(told.terms.iter_rows())


def test_the_reasons_worked_out_are_those_a_run_keeps(runs):
    kept, plain = (choicegraph.load(runs / name) for name in ("kept", "plain"))
    checked = 0
    for model, info in kept.log.models.items():
        if not info.reasons:
            continue
        with_reasons, now = kept.explain(model), plain.explain(model)
        assert "worked out now" not in with_reasons.text
        if any("steps after it wrote" in line for line in now.text.splitlines()):
            continue  # the saved tables are not what the model saw, and the answer says so
        assert by_term(now) == pytest.approx(by_term(with_reasons), abs=1e-9), model
        checked += 1
    assert checked


def test_explain_answers_for_one_chooser_of_a_run_that_kept_no_reasons(runs, capsys):
    project = choicegraph.load(runs / "plain")
    key = project.log.choices("tour_mode")["key"][0]
    capsys.readouterr()
    assert main(["explain", str(runs / "plain"), "tour_mode", "--where", f"key={key}"]) == 0
    out = capsys.readouterr().out
    assert "top reasons:" in out and "rerun with" not in out
    assert "note: reasons worked out now, from the run's saved tables" in out
    call = project.model("tour_mode")
    call.only = pl.Series([key])
    assert call.choosers.height == 1  # only the choosers asked about are read


def test_many_choices_are_sampled_and_a_model_that_cannot_be_called_says_so(runs, monkeypatch):
    project = choicegraph.load(runs / "plain")
    n = project.log.choices("tour_mode").height
    monkeypatch.setattr(why, "MOST", 10)
    text = project.explain("tour_mode").text
    assert f"of {n:,} choices)" in text

    def refuse(*args, **kw):
        raise choicegraph.SpecError("travel.tour_mode: a step of x cannot be called on its own yet")

    monkeypatch.setattr(project, "model", refuse)
    text = project.explain("tour_mode").text
    assert "rerun with --option save.reasons=all" in text and "cannot be worked out from the saved run" in text
