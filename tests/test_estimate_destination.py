"""Destinations over every zone (core.estimation.fit_zones) and models fitted one after the other, each logsum with the values of the
fit before (estimation.run)."""

import json
import shutil
import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph as cg
from choicegraph import engine
from choicegraph.cli import main
from choicegraph.core.estimation import bundle, estimate, estimation, fit, fit_zones
from choicegraph.core.estimation.bundle import Bundle
from choicegraph.core.settings import parameters
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.engine import _normalise_coefs
from choicegraph.errors import DataError
from choicegraph.spec import parse_spec
from projects import rewrite
from surveydata import ask, make_city, make_survey

# ---------------------------------------------------------------- the likelihood, from files
FORMULAS = {"dist[g]": "p.dist[g]", "far[g]": "p.far[g]", "cost": "p.cost * p.vot", "logsum": "p.logsum"}
VALUES = np.array([-0.8, -0.5, -0.2, -0.1, -0.3, 0.6, 0.7])  # dist by group, far by group, cost, vot, logsum
TAKES = np.array([0, 1, 0, 2, 3, 4, -1])  # far of the first group has the value of its dist; the logsum's is held
AT = np.array([-0.6, -0.3, -0.15, -0.4, 0.9])
ZONES = 40
# with sizes: b_size * log(1 + w_jobs[g] * jobs + w_shops * shops) + log(w_homes * homes + w_parks * parks), whose
# weights and b_size are the rows after those above
SIZES = {"b_size": "p.b_size", "w_jobs[g]": "p.w_jobs[g]", "w_shops": "p.w_shops"}
SIZES |= {"w_homes": "p.w_homes", "w_parks": "p.w_parks"}
SIZE_VALUES = np.array([0.8, 0.3, 0.6, 1.0, 0.5, 2.0])  # b_size, w_jobs by group, w_shops, w_homes, w_parks


def write(folder: Path, n: int = 150, parts: int = 4, seed: int = 0, sizes: bool = False) -> Bundle:
    """A destination model's bundle on disk: two groups of choosers, some of the zones for each."""
    rng = np.random.default_rng(seed)
    group = rng.integers(0, 2, n)
    r, c = np.nonzero(rng.random((n, ZONES)) < 0.8)
    x = {name: rng.uniform(0, 5, len(r)) for name in FORMULAS}
    x["far[g]"] = np.maximum(x["dist[g]"] - 3, 0)
    fixed = rng.normal(size=len(r))
    beta = np.stack([VALUES[group], VALUES[2 + group], np.full(n, VALUES[4] * VALUES[5]), np.full(n, VALUES[6])], 1)
    G = fixed + sum(x[name] * beta[r, k] for k, name in enumerate(FORMULAS)) + rng.gumbel(size=len(r))
    has = {name: np.round(rng.gamma(0.7, 40, ZONES)) + 1 for name in ("jobs", "shops", "homes", "parks")}
    if sizes:
        b_size, jobs, other, shops, homes, parks = SIZE_VALUES
        G += b_size * np.log(1 + np.where(group, other, jobs)[r] * has["jobs"][c] + shops * has["shops"][c])
        G += np.log(homes * has["homes"] + parks * has["parks"])[c]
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
    values = np.concatenate([VALUES, SIZE_VALUES]) if sizes else VALUES
    names = [
        "dist",
        "dist",
        "far",
        "far",
        "cost",
        "vot",
        "logsum",
        "b_size",
        "w_jobs",
        "w_jobs",
        "w_shops",
        "w_homes",
        "w_parks",
    ]
    rows = {"name": names[: len(values)], "index": [""] * len(values), "alt": [""] * len(values), "value": values}
    pl.DataFrame({**rows, "constant": [False] * len(values)}).write_csv(folder / "coefficients.csv")
    about = {"key": "id", "coefficients": FORMULAS, "alternatives": {"table": "zones", "count": ZONES}, "nests": []}
    about |= {"held": [], "weight": None, "logsums_of": []}
    if sizes:
        more = {"p.b_size": np.full(n, 7), "p.w_jobs[g]": 8 + group}
        more |= {f"p.w_{name}": np.full(n, 10 + i) for i, name in enumerate(("shops", "homes", "parks"))}
        pl.read_parquet(folder / "parameters.parquet").with_columns(
            **{k: pl.Series(v) for k, v in more.items()}
        ).write_parquet(folder / "parameters.parquet")
        zones = {
            "alternative": np.arange(ZONES) + 1,
            "base": 1.0,
            "base (2)": 0.0,
            "w_jobs[g]": has["jobs"],
            "w_shops": has["shops"],
        }
        zones |= {"w_homes (2)": has["homes"], "w_parks (2)": has["parks"]}
        pl.DataFrame(zones).sample(fraction=1, shuffle=True, seed=1).write_parquet(folder / "alternatives.parquet")
        about["coefficients"] = FORMULAS | SIZES
        about["sizes"] = [
            {"coefficient": "b_size", "base": "base", "weights": {n: n for n in ("w_jobs[g]", "w_shops")}},
            {"coefficient": None, "base": "base (2)", "weights": {n: f"{n} (2)" for n in ("w_homes", "w_parks")}},
        ]
        # what a term of b_size has beside the log
        for file in sorted((folder / "utilities").glob("*.parquet")):
            rewrite(file, lambda df: df.with_columns(b_size=pl.lit(0.0)))
    (folder / bundle.FILE).write_text(json.dumps(about))
    return Bundle(folder)


@pytest.mark.parametrize("block", [fit_zones.BLOCK, 100])
@pytest.mark.parametrize("few", [fit_zones.MANY, 1])  # with more coefficients than that, every two of them at once
def test_the_files_give_the_numbers_of_the_fit_in_memory(tmp_path, monkeypatch, block, few):
    monkeypatch.setattr(fit_zones, "BLOCK", block)
    b = write(tmp_path / "b")
    files, whole = fit_zones.open_data(b, TAKES, 5), fit.Data(b, TAKES, 5)
    assert isinstance(files, fit_zones.Zones) and len(files.files) == 4
    monkeypatch.setattr(fit_zones, "MANY", few)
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


def test_a_few_far_zones_do_not_make_a_coefficient_unknown(tmp_path):
    b = write(tmp_path / "b", n=1500)
    file = b.files()[0]
    rows = pl.read_parquet(file.read_bytes())
    far = pl.int_range(pl.len()).is_in(rows.with_row_index().filter(~pl.col("chosen"))["index"][:3].implode())
    rows.with_columns(far=pl.when(far).then(1e4).otherwise(pl.col("far[g]"))).rename(
        {"far[g]": "old", "far": "far[g]"}
    ).drop("old").select(rows.columns).write_parquet(file)
    takes = np.array([0, 1, 2, 3, -1, -1, -1])
    free, wide = np.ones(4, bool), np.full(4, np.inf)
    found = fit.fit([fit_zones.Zones(b, takes, 4)], VALUES[:4], -wide, wide, free)
    assert found.converged and found.loose == []


def test_the_number_of_threads_changes_nothing(tmp_path, monkeypatch):
    b = write(tmp_path / "b")
    monkeypatch.setattr(fit_zones.cores, "available", lambda: 3)
    many, one = fit_zones.open_data(b, TAKES, 5), fit_zones.open_data(b, TAKES, 5, budget_gb=1e-9)
    assert isinstance(many, fit_zones.Zones) and isinstance(one, fit_zones.Zones)
    assert (many.threads, one.threads) == (3, 1)
    a, z = many.evaluate(AT, second=True), one.evaluate(AT, second=True)
    assert a.value == z.value and (a.gradient == z.gradient).all() and (a.information == z.information).all()


def test_files_that_do_not_fit_together_are_refused(tmp_path):
    b = write(tmp_path / "b")
    file = b.files()[1]
    rewrite(file, lambda df: df.with_columns(chosen=False))
    with pytest.raises(DataError, match="each with one choice"):
        fit_zones.open_data(b, TAKES, 5)
    file.unlink()
    with pytest.raises(DataError, match="its choosers are not those"):
        fit_zones.open_data(b, TAKES, 5)
    for file in b.files()[1:]:
        file.unlink()
    with pytest.raises(DataError, match="utilities/ holds 38 choosers"):
        fit_zones.open_data(b, TAKES, 5)


# ---------------------------------------------------------------- the size of a zone
ALL_TAKES = np.array([*TAKES[:-1], 5, 6, 7, 8, 9, 10, 11])  # as TAKES, the logsum and what the sizes read
HERE = np.array([*AT, 0.9, 0.7, 0.4, 0.5, 1.3, 0.8, 1.5])


def by_the_rows(b: Bundle, x: np.ndarray) -> float:
    """The log-likelihood from the bundle's own utilities."""
    values = np.asarray(x)[ALL_TAKES]
    u = b.utilities(values).with_columns(all=pl.col("utility").exp().sum().over("id").log()).filter("chosen")
    u = u.join(b.choosers, on="id")
    return float((u["weight"] * (u["utility"] - u["all"])).sum())


@pytest.mark.parametrize("block", [fit_zones.BLOCK, 500])
def test_the_likelihood_with_sizes_and_its_derivatives(tmp_path, monkeypatch, block):
    monkeypatch.setattr(fit_zones, "BLOCK", block)
    b = write(tmp_path / "b", sizes=True)
    data = fit_zones.open_data(b, ALL_TAKES, len(HERE))
    at = data.evaluate(HERE, second=True)
    assert at.value == pytest.approx(by_the_rows(b, HERE), rel=1e-12)
    steps = 1e-5 * np.eye(len(HERE))
    slopes = [(by_the_rows(b, HERE + h) - by_the_rows(b, HERE - h)) / 2e-5 for h in steps]
    np.testing.assert_allclose(at.gradient, slopes, rtol=1e-5, atol=1e-5)
    second = np.stack([(data.evaluate(HERE + h).gradient - data.evaluate(HERE - h).gradient) / 2e-5 for h in steps])
    np.testing.assert_allclose(at.curvature, -second, rtol=1e-5, atol=1e-4)
    monkeypatch.setattr(fit_zones, "MANY", 1)
    np.testing.assert_allclose(data.evaluate(HERE).information, at.information, rtol=1e-10, atol=1e-10)
    # the units: those that make up most of the size of the zones chosen, one for both groups' sizes, which share w_shops,
    # and one for the other
    of = [[(7, 0.3), (9, 1.0)], [(8, 0.6), (9, 1.0)], [(10, 0.5), (11, 2.0)]]
    assert data.size_weights() == of
    part = np.array([0] * 7 + [5, 1, 3, 2, 2])
    held: list = [None] * len(HERE)
    estimate._units([data], part, held)
    assert [g for g, why in enumerate(held) if why == estimate.UNIT] == [7, 10]  # of two alike the first
    held = [None] * 9 + [estimate.UNIT, None, None]  # shops: in both of the first two
    estimate._units([data], part, held)
    assert [g for g, why in enumerate(held) if why] == [9, 10]
    data.take(np.where(ALL_TAKES >= 9, -1, ALL_TAKES))  # those that keep their values are the units
    held = [None] * len(HERE)
    estimate._units([data], part, held)
    assert not any(held)


def test_weights_of_a_size_are_found(tmp_path):
    """By their logs, w_shops and w_homes held as the units."""
    b = write(tmp_path / "b", n=6000, sizes=True)
    truth = np.concatenate([VALUES, SIZE_VALUES])
    weights = np.arange(len(truth)) >= 8
    free = ~np.isin(np.arange(len(truth)), [5, 10, 11])  # of the cost and its value only the product counts
    start = np.where(free, np.where(weights, 1.0, 0.5 * truth), truth)
    data = fit_zones.open_data(b, np.arange(len(truth)), len(truth))
    lo = np.where(weights, 1e-3, -np.inf)
    found = fit.fit([data], start, lo, np.full(len(truth), np.inf), free, weights)
    assert found.converged and not found.at_limit.any() and found.x[[10, 11]].tolist() == [1.0, 0.5]
    z = np.where(weights, found.x * np.log(found.x / truth), found.x - truth)[free] / found.se[free]
    assert np.abs(z).max() < 3 and (found.se / found.x)[weights & free].max() < 0.2


def test_sizes_that_share_a_weight_have_one_unit(tmp_path, monkeypatch):
    """w_shops is in the sizes of both groups, whose w_jobs are ten times apart: holding both would keep them alike."""
    truth = np.concatenate([VALUES, [0.8, 3.0, 0.3, 0.2, 0.5, 2.0]])
    monkeypatch.setattr(sys.modules[__name__], "SIZE_VALUES", truth[7:])
    b = write(tmp_path / "b", n=3000, sizes=True)
    weights = np.arange(len(truth)) >= 8
    start = np.where(weights, 1.0, truth)
    start[10] = 0.2  # a small part of the size, so w_jobs is the unit
    data = fit_zones.open_data(b, np.arange(len(truth)), len(truth))
    why: list = [None] * 5 + ["held"] + [None] * (len(truth) - 6)
    estimate._units([data], data.support(start).chosen * start, why)
    free = np.array([w is None for w in why])
    assert why[8:11].count(estimate.UNIT) == 1 and why[11:].count(estimate.UNIT) == 1
    lo = np.where(weights, 1e-3, -np.inf)
    found = fit.fit([data], start, lo, np.full(len(truth), np.inf), free, weights & free)
    assert found.converged and 4 < found.x[8] / found.x[9] < 25


def test_a_weight_that_grows_out_of_its_start_is_told(city, capsys):
    """Those of a high income chose by jobs alone, and homes start as the unit: against them jobs only grow."""
    models = city / "packages/travel/models"
    dest, path = models / "tour_destination.yaml", models / "tour_destination.csv"
    dest.write_text(dest.read_text().replace("log(1 + p.size_jobs", "log(p.size_jobs"))
    text = path.read_text().replace("size_homes,high,0.0", "size_homes,high,1.0")
    path.write_text(text.replace("size_jobs,high,1.0", "size_jobs,high,0.00001"))
    listed = body("tour_destination").removesuffix(PARAMETERS)
    ask(city, listed + "parameters: [{rows: {tour_destination: 'size_*[high]'}, group: each}]\n")
    assert main(["estimate", "modes", str(city)]) == 0, capsys.readouterr()
    rows = pl.read_csv(city / "runs/modes/estimation/estimates.csv").rows_by_key("coefficient", named=True, unique=True)
    assert rows["size_homes[high]"]["why"] == estimate.UNIT
    jobs = rows["size_jobs[high]"]
    assert jobs["why"] == estimate.TOO_LARGE and jobs["value"] == pytest.approx(0.01) and jobs["standard_error"] is None
    assert "note: size_jobs[high]: a thousand times where it started" in capsys.readouterr().out


@pytest.mark.parametrize("start", [1e-8, 0.001, 0.01, 1e4])
def test_weights_that_start_far_away_come_back(tmp_path, start):
    """A whole step of their logs would go where they count for nothing, or for all, and look like the top there."""
    b = write(tmp_path / "b", n=600, sizes=True)
    truth = np.concatenate([VALUES, SIZE_VALUES])
    weights = np.arange(len(truth)) >= 8
    free = ~np.isin(np.arange(len(truth)), [5, 10, 11])
    data = fit_zones.open_data(b, np.arange(len(truth)), len(truth))
    lo, hi = np.where(weights, 0.0, -np.inf), np.full(len(truth), np.inf)
    near, far = (fit.fit([data], np.where(free & weights, w, truth), lo, hi, free, weights) for w in (1.0, start))
    assert far.converged and far.value == pytest.approx(near.value, abs=1e-6)


# ---------------------------------------------------------------- the order of the models
COEFFICIENTS = _normalise_coefs(
    pl.DataFrame({"name": ["a", "a", "b", "c"], "index": ["x", "y", "", ""], "value": [1.0, 3.0, -2.0, 0.0]})
)


def the_plan(models: list[str], reads: dict[str, set], *entries: dict) -> estimate.Plan:
    parsed = parameters.parse(list(entries), "here", move=estimate.NO_LIMIT)
    groups = parameters.groups(parsed, dict.fromkeys(models, COEFFICIENTS))[0]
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
keys: {income_group: chooser.income_group}
logsums: {tour_mode: tour_mode.yaml}
utilities:
  - p.b_ls * logsum.tour_mode
  - p.b_cbd * dest.is_cbd
  - log(1 + p.size_jobs[income_group] * dest.jobs + p.size_homes[income_group] * dest.dwellings + p.size_cbd * dest.is_cbd)
coefficients: tour_destination.csv
"""
SIZE_ROWS = {("size_jobs", "low"): 0.5, ("size_jobs", "mid"): 0.2, ("size_jobs", "high"): 1.0}
SIZE_ROWS |= {
    ("size_homes", "low"): 1.0,
    ("size_homes", "mid"): 1.0,
    ("size_homes", "high"): 0.0,
    ("size_cbd", ""): 0.0,
}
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
    (models / "tour_destination.csv").write_text(
        "name,index,value\nb_ls,,1.0\nb_cbd,,0.3\n" + "".join(f"{n},{i},{v}\n" for (n, i), v in SIZE_ROWS.items())
    )
    entities = city / "packages/travel/entities.yaml"
    assert "attrs: [parking_cost, is_cbd]" in entities.read_text()
    entities.write_text(
        entities.read_text().replace("[parking_cost, is_cbd]", "[parking_cost, is_cbd, jobs, dwellings]")
    )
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
    modes = out / "packages/travel/models/tour_mode.csv"
    modes.write_text(modes.read_text().replace("b_cost,,-0.35", "b_cost,,-0.15"))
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


@pytest.mark.parametrize(
    "kernel", [False, pytest.param(True, marks=pytest.mark.slow)]
)  # True compiles the Numba kernel
@pytest.mark.parametrize(
    "old, new",
    [("p.b_pass * transit_pass", "p.b_pass * transit_pass * chooser.x"), ("walk: od.dist <= 3", "walk: od.dist <= chooser.x")],
    ids=["term", "availability"],
)  # fmt: skip
def test_who_has_no_logsum_is_left_out(people, city, monkeypatch, capsys, kernel, old, new):
    """By the destination, for the same missing value as by the mode itself."""
    if kernel:
        monkeypatch.setattr(engine, "KERNEL_MIN_PAIRS", 1)
    spec = city / "packages/travel/models/tour_mode.yaml"
    assert old in spec.read_text()
    spec.write_text(spec.read_text().replace(old, new))
    x = [None if i % 40 == 5 else 3.0 for i in range(people[1].height)]
    shutil.rmtree(city.parent / "survey")
    make_survey(city.parent / "survey", people[0], people[1].with_columns(x=pl.Series(x)), ", said, went, x")
    ask(city, body("tour_mode", "tour_destination"))
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0, capsys.readouterr()
    missing = people[1].filter(pl.Series(x).is_null())["tour_id"].to_list()
    for model in MODELS:
        left = pl.read_parquet(city / f"runs/modes/estimation/{model}/left_out.parquet")
        assert left["tour_id"].to_list() == missing and set(left["reason"]) == {bundle.BLANK}


def test_the_logsum_is_that_of_the_project_with_the_new_values(city):
    """To the last bit, once they are accepted."""
    ask(city, body("tour_mode", "tour_destination"))
    assert main(["estimate", "modes", str(city)]) == 0
    new, _ = logsum(city)
    assert main(["estimate", "modes", str(city), "--accept"]) == 0
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0
    np.testing.assert_array_equal(logsum(city)[0], new)


def test_the_projects_rows_reach_a_logsum_whose_model_is_not_listed(city, capsys):
    """tour_mode is in no package.yaml of the survey and not in the estimation."""
    dest = body("tour_destination").replace("  - {rows: {tour_mode: b_cost}}\n", "")
    ask(city, dest)
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0
    old, _ = logsum(city)
    (city / "rows.csv").write_text("name,value\nb_cost,-0.35\n")
    whole = (city / "project.yaml").read_text()
    (city / "project.yaml").write_text(whole + "coefficients: {tour_mode: rows.csv}\n")
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0
    alone, _ = logsum(city)
    ask(city, body("tour_mode", "tour_destination"))
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0
    np.testing.assert_array_equal(alone, logsum(city)[0])
    assert not np.allclose(alone, old)
    capsys.readouterr()
    ask(city, dest)
    (city / "project.yaml").write_text(whole + "coefficients: {tour_mod: rows.csv}\n")
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 1
    assert "the project has no model tour_mod; closest: tour_mode" in "".join(capsys.readouterr())


def test_values_are_not_accepted_into_another_model_than_was_fitted(city, capsys):
    """Whatever they hang on: a coefficient that was not fitted, the spec, a constant, a coefficient inside the logsum."""
    ask(city, body("tour_destination").replace("  - {rows: {tour_mode: b_cost}}\n", ""))
    spec = city / "packages/travel/models/tour_destination.yaml"
    spec.write_text(spec.read_text().replace("p.b_cbd * dest.is_cbd", "p.b_cbd * c.k * dest.is_cbd"))
    (city / "constants.yaml").write_text("k: 1.0\n")
    assert main(["estimate", "modes", str(city)]) == 0
    models = city / "packages/travel/models"
    for file, old, new, says in [
        ("tour_destination.csv", "size_jobs,mid,0.2", "size_jobs,mid,0.4", "its coefficient size_jobs"),
        ("tour_destination.yaml", "p.b_cbd * c.k", "p.b_cbd * 10 * c.k", "its spec"),
        ("../../../constants.yaml", "k: 1.0", "k: 2.0", "c.k"),
        ("tour_mode.csv", "b_pass,,0.8", "b_pass,,0.1", "the logsum of tour_mode"),
        ("tour_mode.yaml", "p.b_pass * ", "p.b_pass * 2 * ", "the logsum of tour_mode"),
    ]:
        text = (models / file).read_text()
        assert old in text
        (models / file).write_text(text.replace(old, new))
        capsys.readouterr()
        assert main(["estimate", "modes", str(city), "--accept"]) == 2
        assert f"tour_destination has changed since the fit: {says}; fit again" in capsys.readouterr().err
        (models / file).write_text(text + "# a comment changes nothing\n")
    assert not (city / "coefficients").exists() and (city / "scenarios/modes_estimated.yaml").exists()
    assert main(["estimate", "modes", str(city), "--accept"]) == 0, capsys.readouterr()


@pytest.mark.parametrize(
    "fitted, rows",
    [(["b_cost", "b_pass"], None), (["b_cost"], "name,value\n# ours\nlogsum.tour_mode.b_cost,-0.2\n")],
)
def test_a_destination_fitted_by_itself_after_its_modes_were_accepted(city, capsys, fitted, rows):
    """The same as with the modes listed and held, after a second accept too, and wherever the project's rows are."""
    if rows is not None:  # the coefficient of the modes stands under the destination
        (city / "mine.csv").write_text(rows)
        with (city / "project.yaml").open("a") as f:
            f.write("coefficients: {tour_destination: mine.csv}\n")

    def fit(text: str) -> pl.DataFrame:
        ask(city, text)
        assert main(["estimate", "modes", str(city)]) == 0, capsys.readouterr()
        return pl.read_csv(city / "runs/modes/estimation/estimates.csv")

    def accept() -> None:
        assert main(["estimate", "modes", str(city), "--accept"]) == 0, capsys.readouterr()

    modes = body("tour_mode").replace("  - {rows: {tour_destination: [b_ls, b_cbd]}, group: name}\n", "")
    alone = body("tour_destination").replace("  - {rows: {tour_mode: b_cost}}\n", "")
    logsums = []
    for name in fitted:
        fit(modes.replace("b_cost", name))
        accept()
        got = fit(alone)
        logsums.append(logsum(city)[0])
        accept()  # and its own values, which the next fit of the destination starts from
    held = fit(body("tour_mode", "tour_destination") + "fixed: {tour_mode: b_cost}\n")
    np.testing.assert_array_equal(logsum(city)[0], logsums[-1])
    assert len(logsums) == 1 or not np.allclose(*logsums)
    np.testing.assert_allclose(held["value"], got["value"], rtol=1e-6)
    for r in got.iter_rows(named=True):
        assert abs(r["value"] - {"b_ls": 1.0, "b_cbd": 0.3}[r["coefficient"]]) < 3 * r["standard_error"]
    if rows is not None:
        assert "# ours\nlogsum.tour_mode.b_cost,-0.3" in (city / "mine.csv").read_text()


def test_the_weights_of_a_size_from_the_file_to_the_project(people, city, capsys):
    """Those the people chose by, asked back from a project where the weight of homes is another."""
    path = city / "packages/travel/models/tour_destination.csv"
    path.write_text(path.read_text().replace("size_homes,mid,1.0", "size_homes,mid,0.3"))
    sizes = "  - {rows: {tour_destination: [size_jobs, size_homes, size_cbd]}, group: each}\n"
    alone = body("tour_destination").replace("  - {rows: {tour_mode: b_cost}}\n", "")
    ask(city, alone + sizes)
    assert main(["estimate", "modes", str(city)]) == 0, capsys.readouterr()
    folder = city / "runs/modes/estimation"
    b = Bundle(folder / "tour_destination")
    assert b.about["held"] == [] and [s["coefficient"] for s in b.sizes] == [None]
    got = {r["coefficient"]: r for r in pl.read_csv(folder / "estimates.csv").iter_rows(named=True)}
    homes = got["size_homes[mid]"]
    assert homes["before"] == 0.3 and homes["t"] is None
    assert abs(np.log(homes["value"] / 1.0)) < 3 * homes["standard_error"] / homes["value"] < 3
    why = {name: r["why"] for name, r in got.items() if r["status"] == "held"}
    assert why["size_homes[high]"] == why["size_cbd"] == estimate.ZERO
    # one of each income group, and the only one of the high incomes'
    assert why["size_jobs[high]"] == estimate.UNIT and list(why.values()).count(estimate.UNIT) == 3
    report = (folder / "report.md").read_text()
    assert "Held as the unit of a zone's size" in report and "`size_jobs[high]`" in report
    # the utilities are the engine's, with the size put in again
    survey = cg.Project(estimation.survey(city, "modes").decl).model("tour_destination").utilities()
    mine = b.utilities().rename({b.key: "key"})
    both = mine.join(survey, on=["key", "alternative"], how="inner", validate="1:1", suffix="_engine")
    assert both.height == mine.height == survey.filter(pl.col("utility").is_finite()).height
    np.testing.assert_allclose(both["utility"], both["utility_engine"], rtol=0, atol=1e-12)


SAMPLER = (
    DEST.replace("model: tour_destination", "model: tour_destination_sample")
    .replace("logsums: {tour_mode: tour_mode.yaml}\n", "")
    .replace("  - p.b_ls * logsum.tour_mode\n", "")
)


def sampled(city: Path, more: str = "") -> None:
    """Give the destination a sample model, and fit it to a sample of its zones."""
    models = city / "packages/travel/models"
    (models / "tour_destination_sample.yaml").write_text(SAMPLER)
    (models / "tour_destination.yaml").write_text(
        DEST + f"sample: {{size: 2, spec: tour_destination_sample.yaml{more}}}\n"
    )


def test_a_sample_of_zones(city, capsys):
    path = city / "packages/travel/models/tour_destination.csv"
    path.write_text(path.read_text().replace("size_homes,mid,1.0", "size_homes,mid,0.3"))
    alone = body("tour_destination").replace("  - {rows: {tour_mode: b_cost}}\n", "")
    alone += "  - {rows: {tour_destination: [size_jobs, size_homes]}, group: each}\n"
    alone = alone.replace("tours.went}", "tours.went, sample: 6}")
    ask(city, alone)
    assert main(["lint", str(city), "--estimation", "modes"]) == 1
    assert "needs the spec's sample: model to draw from" in capsys.readouterr().out
    sampled(city, ", correction: false")
    assert main(["estimate", "modes", str(city)]) == 0, capsys.readouterr()
    said = capsys.readouterr().out
    assert "a sample of 6 zones each" in said and "a sample of 6 draws each" in said and "correction: false" in said
    folder = city / "runs/modes/estimation"
    b = Bundle(folder / "tour_destination")
    assert b.about["sample"] == {"draws": 6, "model": "tour_destination_sample.yaml"}
    rows = pl.concat(b.parts())
    per = rows.group_by(b.key).agg(n=pl.len(), chosen=pl.col("chosen").sum())
    zones = len(cg.Project(estimation.survey(city, "modes").decl).model("tour_destination").alternatives)
    assert per["chosen"].to_list() == [1] * b.choosers.height and per["n"].max() <= 7 < zones
    # the utilities are those of every zone, and the correction
    survey = cg.Project(estimation.survey(city, "modes").decl).model("tour_destination").utilities()
    mine = b.utilities().rename({b.key: "key"}).with_columns(correction=rows["sample_correction"])
    both = mine.join(survey, on=["key", "alternative"], how="inner", validate="1:1", suffix="_engine")
    assert both.height == mine.height
    np.testing.assert_allclose(both["utility"] - both["correction"], both["utility_engine"], rtol=0, atol=1e-12)
    got = {r["coefficient"]: r for r in pl.read_csv(folder / "estimates.csv").iter_rows(named=True)}
    homes = got["size_homes[mid]"]
    assert abs(np.log(homes["value"] / 1.0)) < 3 * homes["standard_error"] / homes["value"]
    assert abs(got["b_cbd"]["value"] - 0.3) < 3 * got["b_cbd"]["standard_error"]
    lot = json.loads((folder / "fit.json").read_text())["fits"][0]["log_likelihood"]
    assert lot["equal_shares"] < lot["now"] < lot["fitted"] < 0
    assert (
        "tour_destination is fitted to a sample of its zones: 6 draws a chooser" in (folder / "report.md").read_text()
    )


def test_a_sample_as_large_as_the_table_takes_every_zone(city, capsys):
    """Draws with replacement would miss some. log1p(x) is the size log(1 + x)."""
    sampled(city)
    models = city / "packages/travel/models"
    for file in ("tour_destination.yaml", "tour_destination_sample.yaml"):
        text = (models / file).read_text()
        assert "log(1 + " in text
        (models / file).write_text(text.replace("log(1 + ", "log1p("))
    alone = body("tour_destination").replace("  - {rows: {tour_mode: b_cost}}\n", "")
    ask(city, alone.replace("tours.went}", "tours.went, sample: 500}"))
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0, capsys.readouterr()
    call = cg.Project(estimation.survey(city, "modes").decl).model("tour_destination")
    zones = len(call.alternatives)
    assert f"sample: 500 is not under its {zones} zones, so every zone is used" in capsys.readouterr().out
    b = Bundle(city / "runs/modes/estimation/tour_destination")
    assert b.about["sample"] is None and b.sizes and b.utilities().height == zones * b.choosers.height
    survey = call.utilities().rename({"key": b.key})
    both = b.utilities().join(survey, on=[b.key, "alternative"], validate="1:1", suffix="_engine")
    np.testing.assert_allclose(both["utility"], both["utility_engine"], rtol=0, atol=1e-12)


@pytest.mark.parametrize(
    "term, name",
    [
        ("p.fixed * dest.is_cbd", "fixed"),
        ("p.tour_id * dest.is_cbd", "tour_id"),
        ("p.sample_correction * dest.is_cbd", "sample_correction"),
        ("log(1 + p.base * dest.jobs)", "base"),
    ],
)
def test_a_coefficient_with_the_name_of_a_column_of_the_bundle_is_refused(city, capsys, term, name):
    models = city / "packages/travel/models"
    (models / "tour_destination.yaml").write_text(DEST.replace("utilities:\n", f"utilities:\n  - {term}\n"))
    with (models / "tour_destination.csv").open("a") as f:
        f.write(f"{name},,0.5\n")
    ask(city, body("tour_mode", "tour_destination"))
    assert main(["lint", str(city), "--estimation", "modes"]) == 1
    assert f"tour_destination: a bundle has a column {name} of its own" in capsys.readouterr().out


def test_a_zone_the_sample_model_never_draws(city, capsys):
    sampled(city)
    sampler = city / "packages/travel/models/tour_destination_sample.yaml"
    sampler.write_text(SAMPLER + "availability: {zone: dest.is_cbd == 0}\n")
    alone = body("tour_destination").replace("  - {rows: {tour_mode: b_cost}}\n", "")
    ask(city, alone.replace("tours.went}", "tours.went, sample: 6}"))
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0
    b = Bundle(city / "runs/modes/estimation/tour_destination")
    out = pl.read_parquet(b.folder / "left_out.parquet")
    assert out["reason"].unique().to_list() == [bundle.NEVER_DRAWN] and out.height > 10
    assert not pl.concat(b.parts())["alternative"].is_in(out["observed"].cast(pl.Int64).unique().implode()).any()


@pytest.mark.parametrize("why", ["blank", "closed"])
def test_choosers_the_sample_model_cannot_serve_are_left_out(people, city, why, capsys):
    """And the first two of the table, which measure a chunk, may be among them."""
    sampled(city)
    tours = people[1].with_columns(x=pl.when(pl.int_range(0, pl.len()) % 40 > 0).then(1.0))
    tours.write_parquet(city.parent / "survey/inputs/tours.parquet")
    declared = city.parent / "survey/packages/travel/entities.yaml"
    declared.write_text(declared.read_text().replace(", said, went", ", said, went, x"))
    sampler = city / "packages/travel/models/tour_destination_sample.yaml"
    if why == "blank":
        sampler.write_text(SAMPLER.replace("utilities:\n", "utilities:\n  - p.b_cbd * chooser.x * dest.is_cbd\n"))
    else:
        sampler.write_text(SAMPLER + "availability: {zone: isnull(chooser.x) == 0}\n")
    alone = body("tour_destination").replace("  - {rows: {tour_mode: b_cost}}\n", "")
    ask(city, alone.replace("tours.went}", "tours.went, sample: 6}"))
    assert main(["estimate", "modes", str(city), "--bundle-only"]) == 0, capsys.readouterr()
    left = pl.read_parquet(city / "runs/modes/estimation/tour_destination/left_out.parquet")
    assert left["tour_id"].to_list() == tours.filter(pl.col("x").is_null())["tour_id"].to_list()
    assert left["reason"].unique().to_list() == [bundle.BLANK if why == "blank" else bundle.NONE_AVAILABLE]


def test_a_size_whose_unit_is_not_held(city, capsys):
    sizes = "  - {rows: {tour_destination: size_jobs}, group: each}\n"
    alone = body("tour_destination").replace("  - {rows: {tour_mode: b_cost}}\n", "")
    ask(city, alone + sizes + "hold_size_unit: 1\n")
    assert main(["estimate", "modes", str(city)]) == 2
    assert "hold_size_unit: is true or false; got 1" in capsys.readouterr().err
    ask(city, alone + sizes + "hold_size_unit: false\n")
    assert main(["estimate", "modes", str(city)]) == 0
    got = pl.read_csv(city / "runs/modes/estimation/estimates.csv")
    assert estimate.UNIT not in got["why"].to_list()


def test_a_weight_that_goes_to_zero(city, capsys):
    """Of the centre itself, whose constant draws more people already than went there."""
    path = city / "packages/travel/models/tour_destination.csv"
    path.write_text(path.read_text().replace("size_cbd,,0.0", "size_cbd,,0.5").replace("b_cbd,,0.3", "b_cbd,,2.0"))
    models = body("tour_destination").removesuffix(PARAMETERS)
    ask(city, models + "parameters: [{rows: {tour_destination: [b_ls, size_cbd]}, group: name}]\n")
    assert main(["estimate", "modes", str(city)]) == 0, capsys.readouterr()
    got = pl.read_csv(city / "runs/modes/estimation/estimates.csv").row(
        by_predicate=pl.col("coefficient") == "size_cbd", named=True
    )
    assert got["value"] == pytest.approx(0.0005) and got["standard_error"] is None and "goes to zero" in got["why"]


@pytest.mark.parametrize(
    "terms, found",
    [
        (["log(p.a * dest.jobs + p.b[g] * dest.homes + dest.area)"], [["a", "b[chooser.g]"]]),
        (["p.k * log(1 + p.a * dest.jobs)", "log(p.b * dest.homes)"], [["a"], ["b"]]),
        (["log(p.a * dest.jobs)", "p.a * dest.homes"], []),  # its weight is used outside it too
        (["log(p.a * dest.jobs)", "log(p.a * dest.homes)"], []),
        (["log(p.a * dest.jobs + p.b * chooser.income)"], []),  # it is not the same for every chooser
        (["log(p.a ** 2 * dest.jobs)"], []),
        (["log(1 + dest.jobs)"], []),
        (["log1p(p.a * dest.jobs + dest.area)", "p.k * log1p(p.b * dest.homes)"], [["a"], ["b"]]),
    ],
)
def test_the_terms_whose_weights_are_fitted(terms, found):
    raw = {"model": "m", "unit": "persons", "alternatives": ["zone"], "alternatives_from": "zones"}
    spec = parse_spec(raw | {"keys": {"g": "chooser.g"}, "utilities": terms, "coefficients": "m.csv"})
    assert [list(s.weights) for s in bundle.size_terms(spec)] == found


def test_a_size_that_reads_the_choosers_own_destination_is_not_the_alternatives():
    """With `via: alt` the alternatives are the zones on the way, and `dest.` is a zone of the chooser."""
    raw = {"model": "m", "unit": "persons", "alternatives": ["zone"], "alternatives_from": "zones"}
    raw |= {"utilities": ["log(p.a * alt.jobs)", "log(p.b * alt.homes * dest.area)"], "coefficients": "m.csv"}
    spec = parse_spec(raw | {"od": {"orig": "chooser.home", "dest": "chooser.goal", "via": "alt"}})
    assert [list(s.weights) for s in bundle.size_terms(spec)] == [["a"]]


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
