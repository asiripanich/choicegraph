"""Shadow prices start warm: a scenario's run from the prices its base run saved, each zone only where its target
is the same in the scenario (core.saved.warm_start.find, shadow_prices.same_targets); a choice among entities in a loop from
the prices of its iteration before."""

import json
import shutil
import warnings

import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

import choicegraph
from choicegraph.cli import main
from choicegraph.core.choices.shadow_targets import ShadowTargets
from choicegraph.core.saved.compare_two_runs import told_differently
from choicegraph.core.saved.results import Results
from choicegraph.core.steps.step_context import StepContext
from choicegraph.shadow_prices import same_targets
from citydata import PACKAGES, copy_city
from shadow_project import core, make

QUIET = ["-q", "--no-compile"]


def with_jobs_option(proj):
    """The tiny project's zone 3 gets its segment 1 jobs from the option z3_jobs (200 as before)."""
    data = proj / "data.py"
    text = data.read_text().replace("def build(world, **_):", "def build(world, z3_jobs=200.0, **_):")
    data.write_text(text.replace("[100.0, 150.0, 200.0, 50.0, 100.0]", "[100.0, 150.0, float(z3_jobs), 50.0, 100.0]"))
    return proj


def scenario(proj, name, body):
    (proj / "scenarios").mkdir(exist_ok=True)
    (proj / "scenarios" / f"{name}.yaml").write_text(body)


def pull(proj, value=1.6):
    """The scenario `pull`, with another coefficient (1.5 in the base)."""
    scenario(proj, "pull", "coefficients:\n  workplace_location: pull.csv\n")
    (proj / "scenarios" / "pull.csv").write_text(f"name,index,value\npull,,{value}\n")


def starts(monkeypatch):
    """The prices each model starts from, (segments, zones) and nan where a zone starts afresh, as the runs ask."""
    started, real = [], ShadowTargets.saved_prices

    def spy(self, **kw):
        started.append(real(self, **kw))
        return started[-1]

    monkeypatch.setattr(ShadowTargets, "saved_prices", spy)
    return started


def saved(proj, run):
    return pl.read_parquet(proj / "runs" / run / "state" / "shadow_prices" / "workplace_location.parquet")


def test_same_targets_keeps_the_zones_whose_target_is_the_same():
    table = pl.DataFrame(
        {"segment": ["a"] * 4, "zone": [1, 2, 3, 4], "target": [10.0, 20.0, 30.0, 0.0], "value": [0.1, 0.2, 0.3, 0]}
    )
    # the saved targets were scaled to that run's choosers (x10): the same shares keep every zone
    assert same_targets(table, ("a",), [1, 2, 3, 4], np.array([[1.0, 2.0, 3.0, 0.0]])).height == 4
    # zone 3 changed: it alone starts afresh, though every zone's share moved
    moved = same_targets(table, ("a",), [1, 2, 3, 4], np.array([[1.0, 2.0, 4.0, 0.0]]))
    assert moved["zone"].to_list() == [1, 2, 4]
    # as given (a ceiling): the targets themselves are compared
    given = same_targets(table, ("a",), [1, 2, 3, 4], np.array([[10.0, 20.0, 30.0, 5.0]]), scaled=False)
    assert given["zone"].to_list() == [1, 2, 3]
    assert same_targets(table, ("b",), [1, 2, 3, 4], np.ones((1, 4))).height == 0  # a segment the run has not


def test_a_scenario_starts_from_the_base_runs_prices(tmp_path, capsys, monkeypatch):
    proj = core(tmp_path / "p")
    pull(proj)
    assert main(["run", str(proj), "--scenario", "pull", "--name", "early", *QUIET]) == 0  # no base yet: afresh
    assert main(["run", str(proj), *QUIET]) == 0
    started = starts(monkeypatch)
    capsys.readouterr()
    assert main(["run", str(proj), "--scenario", "pull", *QUIET]) == 0
    assert "shadow prices: start from those of runs/base; --cold starts afresh" in capsys.readouterr().out
    assert len(started) == 1 and np.isfinite(started[0]).sum() == 10  # every zone of both segments
    base, warm, cold = (saved(proj, run) for run in ("base", "pull", "early"))
    assert warm["iterations"][0] < cold["iterations"][0]
    assert json.loads((proj / "runs" / "pull" / "run.json").read_text())["warm_prices"].endswith("shadow_prices")
    # the same prices, nearly: the scenario's row reaches the model's sample too, as an edit of the CSV would, and
    # the two runs then stop a constant apart for each segment, which moves no choice
    apart = warm.with_columns(apart=pl.col("value") - cold["value"]).group_by("segment").agg("apart")
    assert all(np.ptp(d) < 0.01 for d in apart["apart"].to_list())
    assert np.allclose(warm["value"].to_numpy(), cold["value"].to_numpy(), atol=0.1)
    assert main(["run", str(proj), "--scenario", "pull", "--base", "base", "--name", "given", *QUIET]) == 0
    assert "shadow prices: start from those of runs/base;" in capsys.readouterr().out
    assert saved(proj, "given").equals(warm)
    assert main(["run", str(proj), "--scenario", "pull", "--cold", "--name", "c", *QUIET]) == 0
    assert "shadow prices: start afresh (--cold)" in capsys.readouterr().out
    assert json.loads((proj / "runs" / "c" / "run.json").read_text())["warm_prices"] is None
    assert base.height == 10


def test_a_scenario_carried_on_says_when_the_prices_it_started_from_are_of_another_run(tmp_path):
    proj, base = core(tmp_path / "p"), tmp_path / "p" / "runs" / "base" / "run.json"
    pull(proj)
    assert main(["run", str(proj), *QUIET]) == 0
    ck = ["--scenario", "pull", "--until", "workplace_location", "--out", str(tmp_path / "ck")]
    assert main(["run", str(proj), *ck, *QUIET]) == 0
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        started = choicegraph.resume(tmp_path / "ck").warm.prices
    assert started is not None
    base.write_text(json.dumps({**json.loads(base.read_text()), "started": "2999-01-01T00:00:00+00:00"}))
    with pytest.warns(UserWarning, match="was run again since.*\n.*shadow prices: start from those of runs/base"):
        assert choicegraph.resume(tmp_path / "ck").warm.prices == started
    shutil.rmtree(base.parent)
    with pytest.warns(UserWarning, match="shadow prices: start afresh: there is no base run at runs/base"):
        assert choicegraph.resume(tmp_path / "ck").warm.prices is None


def test_a_run_read_back_and_saved_elsewhere_takes_its_prices_along(tmp_path):
    proj = core(tmp_path / "p")
    assert main(["run", str(proj), *QUIET]) == 0
    choicegraph.load(proj / "runs" / "base").save(proj / "runs" / "copy")
    assert_frame_equal(saved(proj, "copy"), saved(proj, "base"))


def test_a_run_without_prices_leaves_none_of_the_run_it_is_saved_over(tmp_path):
    """A later scenario would start from them."""
    proj, prices = core(tmp_path / "p"), tmp_path / "run" / "state" / "shadow_prices"
    for more, there in (("", True), ("steps: {work.workplace_location: {shadow_pricing: null}}\n", False)):
        with (proj / "project.yaml").open("a") as f:
            f.write(more)
        cg = choicegraph.open(proj, run_dir=tmp_path / "run")
        cg.simulate()
        cg.save()
        assert prices.exists() == there


def test_a_scenario_that_moves_jobs_starts_those_zones_afresh(tmp_path, monkeypatch):
    proj = with_jobs_option(core(tmp_path / "p"))
    scenario(proj, "more", "options:\n  z3_jobs: 400\n")
    assert main(["run", str(proj), *QUIET]) == 0
    started = starts(monkeypatch)
    assert main(["run", str(proj), "--scenario", "more", *QUIET]) == 0
    assert np.argwhere(np.isnan(started[0])).tolist() == [[0, 2]]  # segment 1's zone 3 alone starts afresh


def test_the_location_kind_starts_ctramp_from_the_base_and_simulation_afresh(tmp_path, capsys):
    ctramp = make(tmp_path / "c", "method: ctramp, max_iterations: 20")
    # a small pull (1.5 in the base): the row reaches the model's sample too, and a larger one takes as many rounds
    pull(ctramp, 1.55)
    assert main(["run", str(ctramp), *QUIET]) == 0
    assert main(["run", str(ctramp), "--scenario", "pull", *QUIET]) == 0
    assert "shadow prices: start from those of runs/base" in capsys.readouterr().out
    assert saved(ctramp, "pull")["iterations"][0] < saved(ctramp, "base")["iterations"][0]
    sim = make(tmp_path / "s", "method: simulation, max_iterations: 10")
    pull(sim)
    assert main(["run", str(sim), *QUIET]) == 0
    assert main(["run", str(sim), "--scenario", "pull", "--name", "warm", *QUIET]) == 0
    assert main(["run", str(sim), "--scenario", "pull", "--cold", "--name", "cold", *QUIET]) == 0
    assert saved(sim, "warm").equals(saved(sim, "cold"))  # simulation always starts afresh


def test_a_choice_among_entities_in_a_loop_starts_from_the_iteration_before(tmp_path, monkeypatch):
    city = copy_city(tmp_path / "city", *PACKAGES)
    spec = city / "packages" / "housing" / "models" / "residential_location.yaml"
    spec.write_text(spec.read_text().replace("balance: ceiling", "balance: match"))  # a fit that takes rounds
    first = choicegraph.open(city, options={"households": 200, "firms": 100})
    first.simulate()
    before = first.results["residential_location"]
    cold = before.capacity.iterations
    assert cold >= 1
    monkeypatch.setattr(StepContext, "iteration_before", lambda self, model: first.results.get(model))
    again = choicegraph.open(city, options={"households": 200, "firms": 100})
    again.simulate()
    warm = again.results["residential_location"].capacity
    assert warm.converged and warm.iterations < cold, (warm.iterations, cold)
    assert np.allclose(warm.constants, before.capacity.constants, atol=0.05)


def test_a_scenario_that_leaves_the_model_alone_makes_the_base_runs_choices(tmp_path):
    """The base's prices are the ones its final run chose with: a scenario that changes nothing the model reads fits
    in the first round and chooses as the base did, so a warm start changes no choice a scenario did not move."""
    import choicegraph

    for proj in (core(tmp_path / "e"), make(tmp_path / "c", "method: ctramp, max_iterations: 20")):
        scenario(proj, "same", "coefficients:\n  workplace_location: same.csv\n")
        (proj / "scenarios" / "same.csv").write_text("name,index,value\npull,,1.5\n")  # the base's value
        assert main(["run", str(proj), *QUIET]) == 0
        assert main(["run", str(proj), "--scenario", "same", *QUIET]) == 0
        base, same = (saved(proj, run) for run in ("base", "same"))
        assert same["iterations"][0] == 1 and same["value"].equals(base["value"])
        a, b = (
            choicegraph.load(proj / "runs" / r).log.frame.drop("run").sort("model", "key") for r in ("base", "same")
        )
        assert a.equals(b)


KEEP = ["--option", "keep_shadow_prices=true"]


@pytest.mark.parametrize("found_by", ["expected", "ctramp"])
def test_a_scenario_that_keeps_the_prices_moves_none_of_them(tmp_path, capsys, found_by):
    proj = (
        core(tmp_path / "p") if found_by == "expected" else make(tmp_path / "p", "method: ctramp, max_iterations: 20")
    )
    pull(proj, 3.0)  # far enough that a round would move every price
    assert main(["run", str(proj), *QUIET]) == 0
    capsys.readouterr()
    assert main(["run", str(proj), "--scenario", "pull", *KEEP, *QUIET]) == 0
    assert "shadow prices: those of runs/base, kept as they are" in capsys.readouterr().out
    base, kept = saved(proj, "base"), saved(proj, "pull")
    assert kept["value"].equals(base["value"]) and kept["iterations"].to_list() == [1] * 10
    assert not kept["modelled"].equals(base["modelled"]) and not kept["converged"].any()
    assert json.loads((proj / "runs" / "pull" / "run.json").read_text())["kept_prices"] is True
    runs = [Results.of(proj / "runs" / name, "compare") for name in ("base", "pull")]
    assert told_differently(*runs) == []  # the base has no prices to keep, so this is no warning


def test_a_scenario_keeps_the_prices_of_the_scenario_that_it_starts_from(tmp_path):
    proj = core(tmp_path / "p")
    pull(proj, 3.0)
    (proj / "scenarios" / "more.yaml").write_text("extends: pull\ndescription: the same, once more\n", encoding="utf-8")
    assert main(["run", str(proj), "--scenario", "pull", *QUIET]) == 0
    assert main(["run", str(proj), "--scenario", "more", *KEEP, *QUIET]) == 0
    assert saved(proj, "more")["value"].equals(saved(proj, "pull")["value"])
    assert told_differently(*(Results.of(proj / "runs" / name, "compare") for name in ("pull", "more"))) == []


def test_prices_that_cannot_be_kept_stop_the_run(tmp_path, capsys):
    proj = core(tmp_path / "p")
    pull(proj)
    keep = ["run", str(proj), "--scenario", "pull", *KEEP, *QUIET]
    assert main(keep) == 1
    assert "no shadow prices of the base run to keep: there is no base run at runs/base" in capsys.readouterr().err
    sim = make(tmp_path / "s", "method: simulation, max_iterations: 10")
    pull(sim)
    assert main(["run", str(sim), *QUIET]) == 0
    assert main(["run", str(sim), "--scenario", "pull", *KEEP, *QUIET]) == 1
    assert "with method: simulation, which closes full zones and leaves no price to keep" in capsys.readouterr().err
