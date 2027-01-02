"""The test city and a survey of what its people chose, for the tests of an estimation."""

from pathlib import Path

import polars as pl

import choicegraph as cg
from choicegraph.core.estimation import estimate, estimation_file
from choicegraph.core.estimation.estimation_data import Bundle
from choicegraph.core.project import Project
from choicegraph.core.settings.project_settings import ProjectDecl
from citydata import copy_city

# an estimation of the mode choice of the city, whose survey has the modes that people said
SPEC = "packages/travel/models/tour_mode.yaml"
CSV = "packages/travel/models/tour_mode.csv"
HEAD = "survey: ../../../survey\nmodels:\n  tour_mode: {observed: tours.said}\n"
BODY = (
    HEAD
    + """parameters:
  - {rows: {tour_mode: asc}, group: each, name: asc}
  - {rows: {tour_mode: b_cost}, keep_sign: true}
  - {rows: {tour_mode: ["wtp_ivt", "wtp_wait"]}, name: wtp_time}
  - {rows: {tour_mode: [wtp_xfer, b_pass, lambda_walk, mu]}, group: each}
fixed: {tour_mode: "asc[*/ferry]"}
"""
)

LINKS = {
    "persons": {"household": "household"},
    "trips": {"origin": "origin", "destination": "destination"},
    "tours": {"person": "person", "tour_household": "tour_household", "parent_tour": "parent_tour"},
    "vehicles": {"household": "household"},
    "joint_tour_participants": {"tour": "tour", "person": "person"},
}


def make_city(at: Path, households: int = 300) -> Path:
    """The city's travel package, a few hundred households, the mode a column of tours."""
    city = copy_city(at)
    project, package = city / "project.yaml", city / "packages/travel/package.yaml"
    assert "households: 3000" in project.read_text() and "tour_mode.yaml\n" in package.read_text()
    project.write_text(project.read_text().replace("households: 3000", f"households: {households}"))
    package.write_text(package.read_text().replace("tour_mode.yaml\n", "tour_mode.yaml\n    as: tour_mode\n"))
    return city


def make_survey(at: Path, project: cg.Project, tours: pl.DataFrame, attrs: str = "") -> Path:
    """A survey project beside the city, whose tours are these, with more columns declared (attrs: ", name")."""
    travel = at / "packages" / "travel"
    travel.mkdir(parents=True)
    (at / "inputs").mkdir()
    tours.write_parquet(at / "inputs" / "tours.parquet")
    (at / "project.yaml").write_text(
        "name: survey\nextends: ../city\ninputs:\n  tours: {file: tours.parquet, links: {person: person}}\n"
    )
    (travel / "package.yaml").write_text("package: travel\ndescription: the survey's tours, as they were made\n")
    declared = (project.decl.root / "packages/travel/entities.yaml").read_text()
    assert "attrs: [purpose, period]" in declared
    (travel / "entities.yaml").write_text(
        declared.replace("attrs: [purpose, period]", f"attrs: [purpose, period{attrs}]")
    )
    return at


def ask(city: Path, body: str, name: str = "modes") -> Path:
    """Write an estimation of the city."""
    folder = city / "estimations" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "estimation.yaml").write_text(body)
    return folder / "estimation.yaml"


# ---------------------------------------------------------------- a tiny project and a survey of what its run chose
def survey_of(root: Path, tables: dict[str, pl.DataFrame]) -> Path:
    """A survey project in the project's folder, whose files hold these tables."""
    at = root / "survey"
    (at / "inputs").mkdir(parents=True)
    lines = ["name: survey", "extends: ..", "data: null", "inputs:"]
    for name, df in tables.items():
        df.write_parquet(at / "inputs" / f"{name}.parquet")
        links = ", ".join(f"{k}: {v}" for k, v in LINKS.get(name, {}).items() if v in df.columns)
        lines.append(f"  {name}: {{file: {name}.parquet" + (f", links: {{{links}}}}}" if links else "}"))
    (at / "project.yaml").write_text("\n".join(lines) + "\n")
    package = at / "packages" / "travel"
    package.mkdir(parents=True)
    (package / "package.yaml").write_text("package: travel\ndescription: what people did\n")
    return at


def ran(root: Path) -> Project:
    project = Project(ProjectDecl.load(root))
    project.run_package("travel")
    return project


def tables_of(project: Project, *names: str) -> dict[str, pl.DataFrame]:
    return {n: project.view(n, derived=set()) for n in names}


def bundle_of(root: Path, name: str, model: str) -> tuple[Bundle, estimation_file.estimation_data.Written]:
    found = estimation_file.survey(root, name)
    assert not found.problems
    out, done = estimation_file.write_bundles(found, root, say=str)
    return Bundle(out / model), next(w for w in done if w.model == model)


def fit_of(root: Path, name: str = "modes") -> estimate.Lot:
    found = estimation_file.survey(root, name)
    assert not found.problems
    return estimation_file.run(found, root, say=str).lots[0]


def within(root: Path, model: str, truth: dict[str, float], most: float = 3.5) -> None:
    """Each fitted value is within `most` standard errors of the one the people chose with."""
    fitted = pl.read_csv(root / "runs/modes/estimation/estimates.csv")
    at = next(c for c in fitted.columns if fitted[c].dtype == pl.String and set(truth) <= set(fitted[c]))
    for name, value in truth.items():
        row = fitted.filter(pl.col(at) == name).row(0, named=True)
        assert row["standard_error"] and abs(row["value"] - value) < most * row["standard_error"], (model, name, row)
