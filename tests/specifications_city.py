"""The test city with an estimation of its mode choice in several specifications, all fitted to one survey."""

import shutil
from pathlib import Path

import polars as pl

import choicegraph as cg
from choicegraph.core.estimation import estimation_file, specifications
from choicegraph.core.settings.project_settings import ProjectDecl
from surveydata import BODY, CSV, ask, make_city, make_survey

HOUSEHOLDS = 1200
HOME = "estimations/modes/specifications"
FILES = "travel/models/tour_mode"
# what each changes: in the spec, then in its CSV
NO_NEST = (
    [("type: nested_logit", "type: mnl"), ("nests:\n  auto: auto\n  pt: pt\n", "")],
    [("mu,auto,0.7,,,,,,,,nest scale\nmu,pt,0.6,,,,,,,,nest scale\n", "")],
)
RICH = (
    [("  - p.b_pass * transit_pass\n", "  - p.b_pass * transit_pass\n  - p.b_rich[alt] * (hh.income_k > 100)\n")],
    [("b_pass,,0.8,,,,,,,,\n", "b_pass,,0.8,,,,,,,,\nb_rich,,,,0,0,0,0,0,0,\n")],
)
OTHER = (
    [("boxcox(od.dist, p.lambda_walk)", "od.dist"), ("* transit_pass", "* transit_pass * (hh.cars == 0)")],
    [("lambda_walk,,0.5,,,,,,,,Box-Cox\n", "")],
)


def specify(city: Path, name: str, spec: list, csv: list) -> None:
    folder = specifications.new(city, estimation_file.read(ProjectDecl.load(city).chain, "modes"), name)
    for suffix, changes in ((".yaml", spec), (".csv", csv)):
        file = folder / f"{FILES}{suffix}"
        text = file.read_text()
        for old, new in changes:
            assert text.count(old) == 1, old
            text = text.replace(old, new)
        file.write_text(text)


def make(at: Path) -> Path:
    """The city, whose cost is not the one that people chose by, its survey, and an estimation with three specifications
    beside the project's own model, all fitted."""
    project = cg.Project(ProjectDecl.load(make_city(at / "truth", HOUSEHOLDS)))
    project.run_package("travel")
    tours = project.view("tours").select("tour_id", "person", "purpose", "period", pl.col("tour_mode").alias("said"))
    city = make_city(at / "city", HOUSEHOLDS)
    (city / CSV).write_text((city / CSV).read_text().replace("b_cost,,-0.35", "b_cost,,-0.15"))
    make_survey(at / "survey", project, tours, ", said")
    ask(city, BODY)
    for name, changes in {"no_nest": NO_NEST, "rich": RICH, "other": OTHER}.items():
        specify(city, name, *changes)
    for name in (None, "no_nest", "rich", "other"):
        found = estimation_file.survey(city, "modes", name)
        assert not found.problems
        estimation_file.run(found, city, say=str)
    return at


def copy(made: Path, to: Path) -> Path:
    """The city of `make`, with its survey beside it."""
    shutil.copytree(made, to, ignore=shutil.ignore_patterns("truth"))
    return to / "city"


def coefficients(decl: ProjectDecl) -> dict:
    project = cg.Project(decl, build=False)
    table = project._compiled(project._step("tour_mode")[1])[1].coefficients
    return {(n, i or "", a or ""): v for n, i, a, v in table.select("name", "index", "alt", "value").iter_rows()}
