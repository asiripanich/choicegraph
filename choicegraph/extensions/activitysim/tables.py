"""ActivitySim's write_tables as a step: `use: activitysim.write_tables`, in the stage that ends a run.

    - use: activitysim.write_tables

The run writes ActivitySim's final tables (final_households.parquet and the rest) to outputs/<package>, only when
its `run:` includes this step. The package's models/write_tables.yaml says which tables and columns, in ActivitySim's
names and order (core.outputs describes it). `with:` is only for what differs: `tables:` another file or the same
mapping inline, `format: csv` (default parquet) and `chunk_mb:`. In a run in blocks each block
runs the step on its own households and the combine phase puts the blocks' files one after another.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from choicegraph._yaml import load_yaml
from choicegraph.core import outputs
from choicegraph.core.extensions import ExtensionStep
from choicegraph.core.layout import Layout
from choicegraph.spec import SpecError


TABLES = "models/write_tables.yaml"  # the step's file, as a model's spec is models/<model>.yaml


def _options(given: dict, find: Callable[[str], Path | None], where: str) -> dict[str, Any]:
    unknown = sorted(set(given) - {"tables", "format", "chunk_mb"})
    if unknown:
        raise SpecError(f"{where}: write_tables takes tables:, format: and chunk_mb:, not {', '.join(unknown)}")
    raw = given.get("tables")
    if raw is None:
        raw = TABLES
        if find(raw) is None:
            raise SpecError(f"{where}: write_tables needs {TABLES} in the package, or tables: under with:")
    if isinstance(raw, str):
        path = find(raw)
        if path is None:
            raise SpecError(f"{where}: tables: {raw!r} is not a file of the package")
        raw = load_yaml(path.read_text())
    form = given.get("format", outputs.FORMATS[0])
    if form not in outputs.FORMATS:
        raise SpecError(f"{where}: format: is {' or '.join(outputs.FORMATS)}, not {form!r}")
    chunk = given.get("chunk_mb")
    if chunk is not None and (isinstance(chunk, bool) or not isinstance(chunk, (int, float)) or chunk <= 0):
        raise SpecError(f"{where}: chunk_mb: is a number of megabytes above 0, not {chunk!r}")
    return {"tables": outputs.parse_tables(raw, where), "format": form, "chunk_mb": chunk}


def _folder(project, package: str) -> Path:
    """Where this process writes: the package's folder in the run's outputs, or a block's own save of it."""
    team = project.team
    where = Layout(project.run_dir) if team.alone else Layout(team.save_dir, flat=True)
    return where.of_package(package)


def _run(step) -> None:
    options = step.step.options["with"]
    project = step.project
    outputs.write_tables(
        project,
        options["tables"],
        _folder(project, step.package.name),
        format=options["format"],
        chunk_mb=options["chunk_mb"],
        joined=project.team.alone,
    )


def _join(options: dict[str, Any], saves: list[Path], folder: Path, partitioned: frozenset[str], package: str) -> None:
    outputs.join_tables(
        options["tables"], saves, Layout(folder).of_package(package), partitioned, options["format"], package
    )


STEPS = {
    "write_tables": ExtensionStep(
        _run,
        _options,
        lambda options: outputs.reads_of(options["tables"]),
        lambda options: [],
        "write ActivitySim's final tables (households, persons, tours, trips, ...) to the package's folder in the run's outputs",
        join=_join,
        check=lambda options, decl, known, models: outputs.problems_of(options["tables"], decl, known, models),
    )
}
