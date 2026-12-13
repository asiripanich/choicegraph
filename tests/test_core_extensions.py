"""Packages found in installed extensions, and project files over an extension's."""

import shutil
from pathlib import Path

import polars as pl
import pytest

import choicegraph
from choicegraph.core import extensions
from choicegraph.core.graph import describe
from choicegraph.spec import SpecError

URBAN = Path(__file__).resolve().parents[1] / "examples" / "urban"


@pytest.fixture
def ext_project(tmp_path, monkeypatch):
    """The urban travel package installed as an extension, and a project that
    uses it without a packages/ folder of its own."""
    ext = tmp_path / "site" / "travel"
    shutil.copytree(URBAN / "packages" / "travel", ext)
    monkeypatch.setattr(extensions, "_BUILTIN", tmp_path / "site")
    proj = tmp_path / "proj"
    proj.mkdir()
    for f in ("data.py",):
        shutil.copy(URBAN / f, proj / f)
    text = (URBAN / "project.yaml").read_text().replace("packages: [demography, landuse, travel]", "packages: [travel]")
    text = text.replace("each_year: [demography, landuse, travel]", "each_year: [travel]")
    (proj / "project.yaml").write_text(text)
    return proj, ext


def test_package_found_in_an_extension(ext_project):
    proj, ext = ext_project
    assert extensions.installed()["travel"] == ext
    assert extensions.package_roots(proj, "travel") == [ext]
    cg = choicegraph.open(proj, households=300)
    cg.run("travel", 2025)
    assert cg.log.frame.filter(pl.col("model") == "tour_mode").height > 0


def test_project_file_replaces_the_extensions_file(ext_project):
    proj, ext = ext_project
    base = choicegraph.open(proj, households=300)
    base.run("travel", 2025)
    # the project replaces only the coefficients: bike becomes much less attractive
    local = proj / "packages" / "travel" / "models"
    local.mkdir(parents=True)
    coef = pl.read_csv(ext / "models" / "tour_mode.csv")
    col = "value" if "value" in coef.columns else coef.columns[-1]
    name = coef.columns[0]
    coef = coef.with_columns(
        pl.when((pl.col(name) == "asc") & pl.col("index").str.ends_with("/bike"))
        .then(pl.col(col) - 5.0)
        .otherwise(pl.col(col))
        .alias(col)
    )
    coef.write_csv(local / "tour_mode.csv")
    over = choicegraph.open(proj, households=300)
    assert extensions.package_roots(proj, "travel") == [proj / "packages" / "travel", ext]
    over.run("travel", 2025)
    share = lambda cg: cg.log.where(model="tour_mode").shares().filter(pl.col("label") == "bike")["share"][0]
    assert share(over) < share(base)


def test_unknown_package_is_an_error(ext_project):
    proj, _ = ext_project
    with pytest.raises(SpecError, match="no installed extension"):
        extensions.package_roots(proj, "nope")


def test_graph_draws_an_extension(ext_project):
    proj, _ = ext_project
    g = describe(proj)
    assert not g.problems
    assert any(n.kind == "model" for n in g.nodes.values())


def _use_tour_mode(proj, ext, models_yaml, step_extra=""):
    (ext / "models.yaml").write_text(models_yaml)
    local = proj / "packages" / "travel"
    (local / "models").mkdir(parents=True)
    for f in ("tour_mode.yaml", "tour_mode.csv"):  # the project owns spec and coefficients
        shutil.copy(ext / "models" / f, local / "models" / f)
    text = (
        (ext / "package.yaml")
        .read_text()
        .replace(
            "  - model: models/tour_mode.yaml\n",
            "  - use: travel.tour_mode\n    spec: models/tour_mode.yaml\n" + step_extra,
        )
    )
    (local / "package.yaml").write_text(text)


def test_use_step_runs_the_extensions_model_with_the_projects_spec(ext_project):
    proj, ext = ext_project
    _use_tour_mode(proj, ext, "models:\n  tour_mode: {choosers: tours, as: mode, description: Tour mode.}\n")
    d = describe(proj)
    assert not d.problems, d.problems
    node = next(n for n in d.nodes.values() if n.kind == "model")
    assert "use: travel.tour_mode" in node.detail and "as: mode" in node.detail
    cg = choicegraph.open(proj, households=300)
    cg.run("travel", 2025)
    assert cg.log.frame.filter(pl.col("model") == "tour_mode").height > 0


def test_use_step_checks_the_choosers_and_the_projects_keys(ext_project):
    proj, ext = ext_project
    _use_tour_mode(proj, ext, "models:\n  tour_mode: {choosers: persons}\n")
    assert any("is chosen by persons, but the spec has tours choosing" in p for p in describe(proj).problems)
    _use_tour_mode_again = lambda extra: (
        shutil.rmtree(proj / "packages"),
        _use_tour_mode(proj, ext, "models:\n  tour_mode: {choosers: tours}\n", extra),
    )
    for extra, says in (
        ("    as: mode\n", "the extension's model says the rest"),
        ("    with: {sample: 3}\n", "has no kind"),
    ):
        _use_tour_mode_again(extra)
        try:
            problems = describe(proj).problems
        except SpecError as exc:
            problems = [str(exc)]
        assert any(says in p for p in problems), problems


def test_use_step_names_a_model_the_extension_has(ext_project):
    proj, ext = ext_project
    (ext / "models.yaml").write_text("models:\n  tour_mode: {choosers: tours}\n")
    with pytest.raises(SpecError, match="has no model 'mode_choice'"):
        extensions.extension_model("travel.mode_choice")
    with pytest.raises(SpecError, match="write <extension>.<model>"):
        extensions.extension_model("tour_mode")
    (ext / "models.yaml").write_text("models:\n  tour_mode: {choosers: tours, kind: travel.location}\n")
    with pytest.raises(SpecError, match="without travel."):
        extensions.extension_model("travel.tour_mode")


def test_an_extension_model_filters_its_choosers(ext_project):
    """filter: in models.yaml joins the spec's filter, so two models can share one spec;
    each is logged under its own name."""
    proj, ext = ext_project
    _use_tour_mode(
        proj,
        ext,
        "models:\n  tour_mode: {choosers: tours, filter: \"chooser.period == 'AM'\"}\n"
        "  ip_mode: {choosers: tours, filter: \"chooser.period == 'IP'\", as: ip_mode}\n",
        "  - use: travel.ip_mode\n    spec: models/tour_mode.yaml\n",
    )
    assert not describe(proj).problems
    cg = choicegraph.open(proj, households=300)
    cg.run("travel", 2025)
    periods = dict(cg.view("tours", 2025).select("tour_id", "period").iter_rows())
    for model, period in (("tour_mode", "AM"), ("ip_mode", "IP")):
        chosen = cg.log.frame.filter(pl.col("model") == model)["key"]
        assert len(chosen) and {periods[t] for t in chosen} == {period}
    shutil.rmtree(proj / "packages")
    _use_tour_mode(proj, ext, "models:\n  tour_mode: {choosers: tours, filter: chooser.no_such_column > 0}\n")
    assert any("no_such_column" in p for p in describe(proj).problems)
    (ext / "models.yaml").write_text("models:\n  tour_mode: {choosers: tours, filter: [1]}\n")
    with pytest.raises(SpecError, match="filter: is an expression"):
        extensions.extension_model("travel.tour_mode")
