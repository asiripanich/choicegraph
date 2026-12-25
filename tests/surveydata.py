"""The test city and a survey of what its people chose, for the tests of an estimation."""

from pathlib import Path

import polars as pl

import choicegraph as cg
from citydata import copy_city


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
