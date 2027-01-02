"""`choicegraph.Estimation.estimate`: `choicegraph estimate` from Python, and what a fit found as tables (core.estimation)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path
from typing import Any

import polars as pl

from ..errors import SpecError
from ..machine import cores
from .estimation import (
    estimate as fits,
    estimation_data,
    estimation_file as bundles,
    overview,
    save_to_project,
    specifications,
)
from .fit_checks import doubtful_values
from .project import Project
from .reporting.colour import mark, show
from .saved import runs
from .settings.project_settings import ProjectDecl
from .start_run import NotRun, say_local


@dataclass(frozen=True)
class EstimationResult:
    """What an estimation found, read from its folder. The tables are those that `choicegraph estimate` writes there."""

    folder: Path
    """`runs/NAME/estimation/`, or `runs/NAME/specifications/SPECIFICATION/`."""
    seconds: float | None = None
    """How long it took; None for one that was loaded."""
    _about: dict = field(default_factory=dict, repr=False)

    @property
    def name(self) -> str:
        """The estimation, of `estimations/`."""
        return self._about["estimation"]

    @property
    def specification(self) -> str | None:
        """The specification that was fitted; None for the project's own model."""
        return self.folder.name if self.folder.parent.name == specifications.FOLDER else None

    @property
    def settled(self) -> bool:
        """Whether every fit settled. One that did not gives no new values."""
        return self._about["settled"]

    @property
    def scenario(self) -> str | Path | None:
        """What `choicegraph.run(project, scenario=...)` takes to run the project with the new values: the name of the scenario
        that holds them, or for a specification its file, beside its results. None when there are no new values."""
        if self.specification is None:
            return self._about["scenario"]
        file = self.folder / f"{self.name}_{self.specification}.yaml"
        return file if file.is_file() else None

    @cached_property
    def coefficients(self) -> pl.DataFrame:
        """Each coefficient: its value `before`, its `value` now, its `standard_error` and `t`, and whether it was fitted or
        held (`status`), and `why`."""
        whole = dict.fromkeys(("before", "before_lowest", "before_highest", "value", "standard_error", "t"), pl.Float64)
        text = dict.fromkeys(("coefficient", "model", "status", "why"), pl.String)
        return pl.read_csv(self.folder / "estimates.csv", schema_overrides={**whole, **text})

    @cached_property
    def fits(self) -> pl.DataFrame:
        """Each fit, of the models that share coefficients: its `choosers`, its `log_likelihood` `_equal_shares`, `_now` and
        `_fitted`, and whether it `settled`."""
        rows = [
            {
                "models": f["models"],
                "choosers": f["choosers"],
                "fitted": f["fitted"],
                "held": f["held"],
                **{f"log_likelihood_{k}": v for k, v in f["log_likelihood"].items()},
                "settled": f["settled"],
                "not_fitted": f["not_fitted"],
                "warnings": f["warnings"],
            }
            for f in self._about["fits"]
        ]
        lists: dict[str, Any] = {"models": pl.List(pl.String), "warnings": pl.List(pl.String), "not_fitted": pl.String}
        return pl.DataFrame(rows, schema_overrides=lists)

    @cached_property
    def shares(self) -> pl.DataFrame | None:
        """The share of each alternative that was observed, and that the model gives `now` and `fitted`. None when every
        model chooses among zones."""
        path = self.folder / "shares.csv"
        text = {"model": pl.String, "alternative": pl.String}
        return pl.read_csv(path, schema_overrides=text, infer_schema_length=None) if path.is_file() else None

    @cached_property
    def warnings(self) -> pl.DataFrame:
        """What to doubt before it is kept, a line each: the `rule`, the `coefficients` and what it `says`. They stop nothing."""
        return doubtful_values.read(self.folder)

    def accept(self) -> list[str]:
        """Make the new values the project's own, as `choicegraph estimate NAME --accept` does. It changes the project's files.
        Returns what was done, a line each."""
        root = _project_of(self.folder, self.name, self.specification)
        if self.specification is None:
            return fits.accept(ProjectDecl.load(root), self.name, self.folder)
        return save_to_project.replacing(root, save_to_project.fit_of(root, self.name, self.specification)).write()


def _project_of(folder: Path, name: str, specification: str | None) -> Path:
    """The project that has this folder of a fit in its runs/. They may be elsewhere (local.yaml), where its files name it."""
    near = runs.find_project(folder)
    if near is not None and bundles.results(near, name, specification).resolve() == folder.resolve():
        return near
    wrote = next(folder.glob(f"*/{estimation_data.FILE}"), None)
    if wrote is None:
        raise SpecError(f"{folder} says of no project that it is its")
    return Path(json.loads(wrote.read_text(encoding="utf-8"))["project"])


def load_estimation(folder: str | Path) -> EstimationResult:
    """Open what an estimation found: `load_estimation("demo/runs/modes")`. Of a specification, give the folder of its
    results, `runs/NAME/specifications/SPECIFICATION`."""
    folder = Path(folder).absolute()
    if not (folder / fits.FIT).is_file():
        folder = folder / bundles.OUT
    if not (folder / fits.FIT).is_file():
        raise SpecError(f"{folder} holds no fit of an estimation")
    return EstimationResult(folder, None, json.loads((folder / fits.FIT).read_text(encoding="utf-8")))


def say_sense(found: bundles.Survey, folder: Path, say: Callable[[str], None] = show) -> None:
    """Say what to doubt in what a fit found, and keep it beside the rest."""
    if not (folder / "cells.csv").is_file():  # nothing was fitted
        return
    doubts = doubtful_values.after_estimation(
        Project(found.project, build=False), folder, {m.model: m.package for m in found.models}
    )
    doubtful_values.write(folder, doubts)
    its = [d for d in doubts if d.rule != doubtful_values.FIT]  # the fit has said the others already
    for line in doubtful_values.lines(its) if its or not doubts else ():
        say(mark("care", line) if doubts else line)


def estimate(project: str | Path, estimation: str, *, specification: str | None = None) -> EstimationResult:
    """Fit coefficients to what a survey's people chose, as `choicegraph estimate` does. `estimate("demo", "modes")` reads
    `estimations/modes/estimation.yaml`. specification: fit this one of its specifications, not the project's own model.

    Returns an EstimationResult, also when a fit did not settle: `settled` says so. The new values wait in a scenario, and the
    project stays as it is until `accept()`. Raises what stopped it, or NotRun when it was refused before it started."""
    root, began = Path(project).absolute(), time.perf_counter()
    if said := cores.apply(ProjectDecl.load(root).cores, None)[1]:
        print(said, flush=True)
    say_local(root)
    found = bundles.survey(root, estimation, specification)
    if found.problems:
        raise NotRun("check found problems, so nothing was fitted:", [str(p) for p in found.problems])
    fits.need_parameters(found)
    if specification is None:
        fits.scenario(root, estimation).free()
    for line in found.lines():
        show(line)
    done = bundles.run(found, root, show)
    say_sense(found, done.folder)
    return replace(load_estimation(done.folder), seconds=time.perf_counter() - began)


def compare_specifications(project: str | Path, estimation: str) -> pl.DataFrame:
    """The specifications of an estimation beside the project's own model, as `choicegraph estimate NAME --compare` lists them.
    Nothing is fitted.

    One row for each `specification`, where `project` is the project's own model: its `state`, how many coefficients were `fitted`,
    the `log_likelihood` of its fit and that `before` it, with the values that it started from (nearer 0 is better), its `bic`, which
    counts the coefficients against the fit (lower is better), its `rho_squared`, and how many `warnings` it has. `in_project`: the
    project's model is this one, with the values that its fit found. `same_choices`: it was fitted to the same choices as the first
    one that has a fit, without which their numbers can't be compared."""
    rows = [
        {
            "specification": x.name,
            "state": x.state,
            "fitted": x.side.fitted if x.side else None,
            "log_likelihood": x.side.log_likelihood if x.side else None,
            "before": x.before,
            "bic": x.side.bic if x.side else None,
            "rho_squared": x.side.rho if x.side else None,
            "warnings": doubtful_values.read(x.folder).height if x.side else None,
            "in_project": x.in_project,
            "same_choices": x.same_choices,
        }
        for x in overview.listing(Path(project).absolute(), estimation)
    ]
    numbers = {
        "fitted": pl.Int64,
        "log_likelihood": pl.Float64,
        "before": pl.Float64,
        "bic": pl.Float64,
        "rho_squared": pl.Float64,
        "warnings": pl.Int64,
    }
    return pl.DataFrame(rows, schema_overrides={"specification": pl.String, **numbers})
