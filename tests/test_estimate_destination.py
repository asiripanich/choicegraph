"""Destinations over every zone (core.fit_zones) and models fitted one after the other, each logsum with the values of the
fit before (estimation.run)."""

import json
import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph as cg
from choicegraph import engine
from choicegraph.cli import main
from choicegraph.core import bundle, estimate, estimation, fit, fit_zones, parameters
from choicegraph.core.bundle import Bundle
from choicegraph.core.project_decl import ProjectDecl
from choicegraph.data import DataError
from test_estimate import COEFFICIENTS, CSV, ask
from test_estimation import make_city, make_survey

# ---------------------------------------------------------------- the likelihood, from files
FORMULAS = {"dist[g]": "p.dist[g]", "far[g]": "p.far[g]", "cost": "p.cost * p.vot", "logsum": "p.logsum"}
VALUES = np.array([-0.8, -0.5, -0.2, -0.1, -0.3, 0.6, 0.7])  # dist by group, far by group, cost, vot, logsum
TAKES = np.array([0, 1, 0, 2, 3, 4, -1])  # far of the first group has the value of its dist; the logsum's is held
AT = np.array([-0.6, -0.3, -0.15, -0.4, 0.9])
ZONES = 40


def write(folder: Path, n: int = 150, parts: int = 4, seed: int = 0) -> Bundle:
    """A destination model's bundle on disk: two groups of choosers, some of the zones for each."""
    rng = np.random.default_rng(seed)
    group = rng.integers(0, 2, n)
    r, c = np.nonzero(rng.random((n, ZONES)) < 0.8)
    x = {name: rng.uniform(0, 5, len(r)) for name in FORMULAS}
    x["far[g]"] = np.maximum(x["dist[g]"] - 3, 0)
    fixed = rng.normal(size=len(r))
    beta = np.stack([VALUES[group], VALUES[2 + group], np.full(n, VALUES[4] * VALUES[5]), np.full(n, VALUES[6])], 1)
    G = fixed + sum(x[name] * beta[r, k] for k, name in enumerate(FORMULAS)) + rng.gumbel(size=len(r))
    best = np.full(n, -np.inf)
    np.maximum.at(best, r, G)
    key = 1000 - np.arange(n)  # not sorted, as a table's keys need not be
    rows = pl.DataFrame({"id": key[r], "alternative": c + 1, "chosen": G == best[r], "fixed": fixed, **x})
    (folder / "utilities").mkdir(parents=True)
    for k, some in enumerate([*np.array_split(np.arange(n), parts), np.empty(0, int)]):  # the last one has nobody
        rows.filter(np.isin(r, some)).write_parquet(folder / "utilities" / f"{k:05d}.parquet")
    pl.DataFrame({"id": key, "weight": rng.uniform(0.5, 2, n), "household": np.arange(n) // 7}).write_parquet(
        folder / "choosers.parquet"
    )
    reads = {"p.dist[g]": group, "p.far[g]": 2 + group}
    pl.DataFrame({"id": key, **reads, **{f"p.{v}": np.full(n, 4 + i) for i, v in enumerate(("cost", "vot", "logsum"))}}).write_parquet(folder / "parameters.parquet")  # fmt: skip
    pl.DataFrame({"index": [""] * 7, "alt": [""] * 7, "value": VALUES}).write_csv(folder / "coefficients.csv")
    about = {"key": "id", "coefficients": FORMULAS, "alternatives": {"table": "zones", "count": ZONES}, "nests": []}
    (folder / bundle.FILE).write_text(json.dumps(about))
    return Bundle(folder)


@pytest.mark.parametrize("block", [fit_zones.BLOCK, 100])
def test_the_files_give_the_numbers_of_the_fit_in_memory(tmp_path, monkeypatch, block):
    monkeypatch.setattr(fit_zones, "BLOCK", block)
    b = write(tmp_path / "b")
    files, whole = fit_zones.open_data(b, TAKES, 5), fit.Data(b, TAKES, 5)
    assert isinstance(files, fit_zones.Zones) and len(files.files) == 4
    a, z = files.evaluate(AT, second=True), whole.evaluate(AT, second=True)
    assert a.value == pytest.approx(z.value, rel=1e-13)
    for name in ("gradient", "information", "curvature"):
        np.testing.assert_allclose(getattr(a, name), getattr(z, name), rtol=1e-10, atol=1e-10, err_msg=name)
    np.testing.assert_allclose(a.grouped()[0], z.grouped()[0], rtol=1e-10)  # a household is in two files
    assert a.grouped()[1] == z.grouped()[1]
    assert files.equal_shares() == pytest.approx(whole.equal_shares())
    mine, theirs = files.support(AT), whole.support(AT)
    for name in ("up", "down", "reached"):
        assert getattr(mine, name).tolist() == getattr(theirs, name).tolist(), name
    np.testing.assert_allclose(mine.spread, theirs.spread)


def test_the_curvature_is_the_second_derivative(tmp_path):
    """Two values that multiply each other bend the utilities."""
    data = fit_zones.Zones(write(tmp_path / "b"), TAKES, 5)
    H = [(data.evaluate(AT + h).gradient - data.evaluate(AT - h).gradient) / 2e-5 for h in 1e-5 * np.eye(5)]
    curvature = data.evaluate(AT, second=True).curvature
    assert curvature is not None
    np.testing.assert_allclose(curvature, -np.stack(H), rtol=1e-6, atol=1e-5)
    assert not np.allclose(curvature, data.evaluate(AT).information)


def test_the_number_of_threads_changes_nothing(tmp_path, monkeypatch):
    b = write(tmp_path / "b")
    monkeypatch.setattr(fit_zones._cores, "available", lambda: 3)
    many, one = fit_zones.open_data(b, TAKES, 5), fit_zones.open_data(b, TAKES, 5, budget_gb=1e-9)
    assert isinstance(many, fit_zones.Zones) and isinstance(one, fit_zones.Zones)
    assert (many.threads, one.threads) == (3, 1)
    a, z = many.evaluate(AT, second=True), one.evaluate(AT, second=True)
    assert a.value == z.value and (a.gradient == z.gradient).all() and (a.information == z.information).all()


def test_files_that_do_not_fit_together_are_refused(tmp_path):
    b = write(tmp_path / "b")
    file = b.files()[1]
    rows = pl.read_parquet(file)
    rows.with_columns(chosen=False).write_parquet(file)
    with pytest.raises(DataError, match="each with one choice"):
        fit_zones.open_data(b, TAKES, 5)
    file.unlink()
    with pytest.raises(DataError, match="its choosers are not those"):
        fit_zones.open_data(b, TAKES, 5)
    for file in b.files()[1:]:
        file.unlink()
    with pytest.raises(DataError, match="utilities/ holds 38 choosers"):
        fit_zones.open_data(b, TAKES, 5)


# ---------------------------------------------------------------- the order of the models
def the_plan(models: list[str], reads: dict[str, set], *entries: dict) -> estimate.Plan:
    parsed = parameters.parse(list(entries), "here", move=estimate.NO_LIMIT)
    groups = parameters.groups(parsed, {m: COEFFICIENTS for m in models})[0]
    return estimate.Plan(groups, {m: m for m in models}, {}, logsums=reads)


def each(*models: str) -> list[dict]:
    return [{"rows": {m: "a"}, "name": f"of_{m}"} for m in models]


def test_a_model_comes_after_those_whose_logsum_it_reads():
    reads = {"dest": {("mode", "a")}, "often": {("dest", "a"), ("mode", "a")}}
    right = the_plan(["mode", "dest", "often"], reads, *each("mode", "dest", "often"))
    assert right.wrong() is None and right.needs("often") == ["mode", "dest"] and right.needs("mode") == []
    said = the_plan(["often", "dest", "mode"], reads, *each("mode", "dest", "often")).wrong()
    assert said is not None and "often reads the logsum of dest" in said and "list them as mode, dest, often" in said
    # a value of the logsum that is not fitted asks for no order
    assert the_plan(["dest", "mode"], {"dest": {("mode", "b")}}, *each("mode", "dest")).wrong() is None


def test_models_that_cannot_be_fitted_one_after_the_other():
    said = the_plan(["m", "n"], {"m": {("n", "a")}, "n": {("m", "a")}}, *each("m", "n")).wrong()
    assert said is not None and "m, n read each other's logsums" in said
    tied = {"rows": {"m": "a", "n": "a"}}
    said = the_plan(["m", "n"], {"n": {("m", "a")}}, tied).wrong()
    assert said is not None and "fitted in the same step as its own" in said


# ---------------------------------------------------------------- the whole of it, on the city
DEST = """model: tour_destination
unit: tours
alternatives: [zone]
alternatives_from: zones
logsums: {tour_mode: tour_mode.yaml}
utilities:
  - p.b_ls * logsum.tour_mode
  - p.b_cbd * dest.is_cbd
coefficients: tour_destination.csv
"""
MODELS = {"tour_mode": "tours.said", "tour_destination": "tours.went"}
PARAMETERS = """parameters:
  - {rows: {tour_mode: b_cost}}
  - {rows: {tour_destination: [b_ls, b_cbd]}, group: name}
"""


def body(*models: str) -> str:
    listed = "".join(f"  {m}: {{observed: {MODELS[m]}}}\n" for m in models)
    return "survey: ../../../survey\nmodels:\n" + listed + PARAMETERS


def make(at: Path) -> Path:
    city = make_city(at, 800)
    models = city / "packages/travel/models"
    (models / "tour_destination.yaml").write_text(DEST)
    (models / "tour_destination.csv").write_text("name,index,value\nb_ls,,1.0\nb_cbd,,0.3\n")
    package = city / "packages/travel/package.yaml"
    before = "  - model: models/tour_mode.yaml\n"
    assert before in package.read_text()
    package.write_text(package.read_text().replace(before, "  - model: models/tour_destination.yaml\n" + before))
    return city


@pytest.fixture(scope="module")
def people(request, tmp_path_factory) -> tuple[cg.Project, pl.DataFrame]:
    """The tours of a city whose people chose a mode for their tour, and named a zone they would go to."""
    # no kernel is compiled, as in every quick test: conftest's fixture for that comes after those of a module
    patch = pytest.MonkeyPatch()
    request.addfinalizer(patch.undo)
    patch.setattr(engine, "KERNEL_MIN_PAIRS", sys.maxsize)
    project = cg.Project(ProjectDecl.load(make(tmp_path_factory.mktemp("people") / "city")))
    project.run_until("tour_destination")
    rng = np.random.default_rng(3)
    tours = project.view("tours").select("tour_id", "person", "purpose", "period")
    for model, column in (("tour_mode", "said"), ("tour_destination", "went")):
        p = project.model(model).probabilities().filter(pl.col("prob") > 0)
        p = p.with_columns(g=pl.col("prob").log() + rng.gumbel(size=p.height)).sort("g").group_by("key").last()
        tours = tours.join(p.select(tour_id="key", **{column: "alternative"}), on="tour_id", maintain_order="left")
    return project, tours.with_columns(pl.col("went").cast(pl.Int64))


@pytest.fixture
def city(people, tmp_path) -> Path:
    """The city, with a cost coefficient that is not the one people chose by, and its survey beside it."""
    out = make(tmp_path / "city")
    text = (out / CSV).read_text()
    (out / CSV).write_text(text.replace("b_cost,,-0.35", "b_cost,,-0.15"))
    make_survey(tmp_path / "survey", people[0], people[1], ", said, went")
    return out


def logsum(city: Path) -> tuple[np.ndarray, dict]:
    b = Bundle(city / "runs/modes/estimation/tour_destination")
    return pl.concat(b.parts())["b_ls"].to_numpy(), b.about


def test_a_destination_reads_the_logsum_of_the_mode_fitted_before_it(city, capsys):
    ask(city, body("tour_mode", "tour_destination"))
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0
    old, about = logsum(city)
    assert about["logsums_with_fitted"] == []
    assert main(["estimate", "modes", str(city)]) == 0, capsys.readouterr()
    new, about = logsum(city)
    assert about["logsums_with_fitted"] == ["tour_mode"] and about["logsums_of"] == ["tour_mode"]
    assert not np.allclose(old, new)
    got = {r["coefficient"]: r for r in pl.read_csv(city / "runs/modes/estimation/estimates.csv").iter_rows(named=True)}
    for name, truth in {"b_cost": -0.35, "b_ls": 1.0, "b_cbd": 0.3}.items():
        assert abs(got[name]["value"] - truth) < 3 * got[name]["standard_error"], got[name]
    report = (city / "runs/modes/estimation/report.md").read_text()
    assert "The logsum it reads has the new values of tour_mode" in report
    fits = json.loads((city / "runs/modes/estimation/fit.json").read_text())["fits"]
    assert [f["logsums_with_fitted"] for f in fits] == [[], ["tour_mode"]]


def test_the_logsum_is_that_of_the_project_with_the_new_values(city):
    """To the last bit, once they are accepted."""
    ask(city, body("tour_mode", "tour_destination"))
    assert main(["estimate", "modes", str(city)]) == 0
    new, _ = logsum(city)
    assert main(["estimate", "modes", str(city), "--accept"]) == 0
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0
    np.testing.assert_array_equal(logsum(city)[0], new)


def test_the_order_is_the_files_and_a_wrong_one_is_refused(city, capsys):
    ask(city, body("tour_destination", "tour_mode"))
    assert main(["lint", str(city), "--estimation", "modes"]) == 1
    assert "list them as tour_mode, tour_destination" in capsys.readouterr().out
    assert main(["estimate", "modes", str(city)]) == 2
    said = capsys.readouterr().err
    assert "estimations/modes/estimation.yaml:2: tour_destination reads the logsum of tour_mode" in said
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0  # nothing is fitted, so any order will do


def test_a_fit_that_did_not_settle_stops_those_that_read_it(city, monkeypatch, capsys):
    ask(city, body("tour_mode", "tour_destination"))
    real = estimate.fit
    monkeypatch.setattr(estimate, "fit", lambda *a, **kw: real(*a, **{**kw, "max_steps": 1}))
    assert main(["estimate", "modes", str(city)]) == 1
    out = capsys.readouterr().out
    assert "tour_destination: not fitted: it reads the logsum of tour_mode, whose fit did not" in out
    folder = city / "runs/modes/estimation"
    assert "| tour_destination | | 0 | 2 |" in (folder / "report.md").read_text()
    says = json.loads((folder / "fit.json").read_text())
    assert not says["settled"] and says["fits"][1]["not_fitted"].startswith("it reads the logsum")
    assert not (folder / "tour_destination").exists() and not (city / "scenarios").exists()


def test_a_step_that_runs_first_keeps_the_old_values(city):
    """Such as disaggregate accessibility, which averages the logsums of the steps its settings name."""
    ask(city, body("tour_mode", "tour_destination"))
    found = estimation.survey(city, "modes")
    project = cg.Project(found.decl, build=False)
    package = project.declarations.packages["travel"]
    step = next(s for s in found.project.load_package("travel").steps if s.label == "make_tours")
    step.options["with"] = {"columns": {"access": {"step": "tour_destination"}}}
    assert found.plan is not None and package.models
    said = estimate.read_early(found.plan, found, project, [step])
    assert said and said[0].startswith("make_tours runs before the fits")
    assert "the project's values of tour_destination, tour_mode and" in said[0]
    del step.options["with"]
    assert estimate.read_early(found.plan, found, project, [step]) == []
