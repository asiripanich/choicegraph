"""`choicegraph.Calibration` and `choicegraph.Estimation`: the two ways to have a model agree with what was observed, step by step.

Each is a folder of the project, and five steps that are the same in both:

1. choose the model and its targets, or the model and the survey
2. `look` at what was observed beside the saved base run, and see where the model `misses`
3. agree on what may move and how far (`moves`, `coefficients`, `ideas`)
4. try it in several ways, each with a name, and `compare` them
5. read the `warnings` of a result, and keep one with `accept`

Nothing runs before the fourth, and nothing of the project changes before `accept`.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import warnings
from collections.abc import Collection, Mapping, Sequence
from contextlib import suppress
from csv import reader as csv_reader, writer as csv_writer
from pathlib import Path
from typing import Any

import polars as pl

from ._near import near
from ._yaml import load_yaml, to_yaml
from .core import calibrating, estimating, status
from .core.calibration import observed
from .core.estimation import estimation as estimations, overview, specifications
from .core.exploring import agreeing, comparing, looking
from .core.launch import NotRun
from .core.project import Project
from .core.saved import runs
from .core.settings import calibration as calibrations, coefficient_rows
from .core.settings.project_decl import ProjectDecl
from .core.steps.steps import ModelStep
from .errors import SpecError

ITSELF = comparing.ITSELF
ORDER = ("description", "survey", "run", "targets", "parameters", "watch", "passes", "method")  # of calibration.yaml


def _it_has(names: Collection[str]) -> str:
    return f"; it has {', '.join(names) or 'none'}"


class _Fitting:
    """What the two have in common: a folder of a project, and a survey beside its saved runs."""

    def __init__(self, project: str | Path, name: str) -> None:
        self.root, self.name = Path(project).absolute(), name
        self.decl = ProjectDecl.load(self.root)

    def __repr__(self) -> str:
        return f"{type(self).__name__}({str(self.root)!r}, {self.name!r})"

    def _project(self) -> Project:
        return Project(self.decl, build=False)

    def _look(
        self, of: looking.Of, by: str | None, run: str | None, together: Mapping | None, alone: bool
    ) -> pl.DataFrame:
        with looking.looking(self.decl, of, run, alone) as at:
            self._say_old(at.run)
            return at.at(by, together).table

    def _misses(self, of: looking.Of, run: str | None, alone: bool) -> pl.DataFrame:
        with looking.looking(self.decl, of, run, alone) as at:
            self._say_old(at.run)
            return at.misses()

    def _say_old(self, run: str | None) -> None:
        """Warn that a saved run is not the model as it is now."""
        if said := status.outdated(self.root, run):
            warnings.warn(said, UserWarning, stacklevel=4)


# ---------------------------------------------------------------------------- calibration
class Calibration(_Fitting):
    """A calibration of a project: `calibrations/NAME/calibration.yaml`, and its tries beside it.

    `Calibration("demo", "work_modes")` opens one. With what its file holds (`targets=`, `parameters=`, `survey=`, ...) it is
    written first, and refused where the project has one of that name. A target's `file` may be a table."""

    def __init__(self, project: str | Path, name: str, **setup: Any) -> None:
        super().__init__(project, name)
        if setup:
            self._write_new(setup)
        its = calibrations.read(self.decl.chain, name)
        if its.attempt is not None:
            raise SpecError(
                f"{name} is a try of {its.home}: open {its.home}, and give {its.attempt} to what you ask of it"
            )
        self.file: Path = its.file
        """The file that it is read from."""

    def _write_new(self, setup: dict[str, Any]) -> None:
        home = self.root / calibrations.FOLDER / self.name
        if calibrations.extends.find(self.decl.chain, f"{calibrations.FOLDER}/{self.name}/{calibrations.FILE}"):
            raise SpecError(
                f"the project has a calibration {self.name}: give this one another name, or make a try of that one"
            )
        texts = self._texts(setup, home, home / calibrations.FILE, calibrations.KEYS)
        with _all_or_nothing(texts):
            self._plan(self.name)

    def _texts(self, setup: Mapping[str, Any], home: Path, file: Path, keys: Collection[str]) -> dict[Path, str]:
        """The file with these keys, and the CSV of each target that is a table."""
        for key in setup:
            if key not in keys:
                raise SpecError(f"{key}: no key of a calibration{near(key, keys, _it_has(keys))}")
        body, texts = {k: setup[k] for k in keys if k in setup}, {}
        if isinstance(body.get("targets"), Mapping):
            body["targets"] = {}
            for name, target in setup["targets"].items():
                target = dict(target) if isinstance(target, Mapping) else target
                if isinstance(target, dict) and isinstance(target.get("file"), pl.DataFrame):
                    csv = (
                        f"{name}.csv"
                        if file.name == calibrations.FILE
                        else f"{calibrations.TRIES}/{file.stem}.{name}.csv"
                    )
                    texts[home / csv] = target["file"].write_csv()
                    target["file"] = csv
                body["targets"][name] = target
        if "survey" in body:
            body["survey"] = _survey_from(self.root, home, body["survey"])
        return {file: _written({k: body[k] for k in ORDER if k in body}), **texts}

    @property
    def tries(self) -> list[str]:
        """The names of its tries."""
        return calibrations.tries(self.decl.chain, self.name)

    def _full(self, attempt: str | None) -> str:
        return self.name if attempt in (None, ITSELF) else f"{self.name}.{attempt}"

    def _plan(self, full: str) -> tuple[Project, Any]:
        cal = calibrations.read(self.decl.chain, full)
        decl = ProjectDecl.load(self.root, flow=cal.flow)
        project = Project(decl, build=False)
        return project, agreeing.planned(project, observed.worked_out(decl, cal, say=lambda _: None))

    # ------------------------------------------------------------------------ look
    def targets(self, attempt: str | None = None, run: str = looking.BASE) -> pl.DataFrame:
        """Each row of each target beside a saved run: what to `aim` at, its `tolerance`, its sampling `error` as a share of it, how
        many `people` are behind it, what the `model` has, the `gap`, and how many tolerances that is (`off`). A `tolerance` is that of
        the file, or twice the sampling error of the row where that is more. `objective` is False for a row that is only reported."""
        if runs.run_folder(self.root, run).is_dir():
            self._say_old(run)
        return agreeing.targets(*self._plan(self._full(attempt)), run)

    def look(
        self,
        by: str | None = None,
        *,
        target: str | None = None,
        run: str | None = None,
        together: Mapping[str, Sequence[str]] | None = None,
    ) -> pl.DataFrame:
        """What the survey's people chose beside what a saved run has them choose, for everyone or `by` a column: one of the table, one
        through its links (`person.household.income`), or `distance`. `target`: of which target, the first one of shares when it
        is not said. `together`: choices to count as one, `{"shared": ["SHARED2", "SHARED3"]}`.

        For each `group` and `choice`: the `people` of it in the survey and how many `chose` it, the share `observed` and its
        sampling `error`, the `model`'s, the `gap`, and whether it is `clear`, more than chance would give. `noise` is the error of the
        model's own share, as its run draws each choice. `run`: the base run when it is not said, or another saved one, such as that
        of a try (`work_modes.by_cars`). A run from before the project changed gives a warning."""
        return self._look(self._of(target), by, run, together, False)

    def misses(self, *, target: str | None = None, run: str | None = None) -> pl.DataFrame:
        """By which columns the model is furthest from the survey, the worst first. `misfit` is how far, over all the groups and
        beyond chance; the rest of a row is the clearest gap by that column."""
        return self._misses(self._of(target), run, False)

    def _of(self, target: str | None) -> looking.Of:
        cal = calibrations.read(self.decl.chain, self.name)
        names = [g.name for g in cal.targets]
        if target is not None and target not in names:
            raise SpecError(f"{self.name} has no target {target}{near(target, names, _it_has(names))}")
        if cal.survey is None:
            raise SpecError(f"{cal.label}: it has no survey:, so there is no one to look at beside the model")
        packages = self.decl.declarations().packages.values()
        for goal in cal.targets:
            its = goal.summary or next(
                (_as_written(p.summaries[goal.name]) for p in packages if goal.name in p.summaries), {}
            )
            if target in (None, goal.name) and its.get("share_of") and its.get("from"):
                return looking.Of(its["from"], its["share_of"], cal.survey, its.get("where"), cal.label)
        raise SpecError(
            f"{cal.label}: {target or 'no target'} is {'not ' if target else ''}one of shares, which can be looked at"
        )

    # ------------------------------------------------------------------------ agree
    def moves(self, attempt: str | None = None) -> pl.DataFrame:
        """What may move: for each shift its `kind`, how many `values` it holds and where they are now, how far it may go `down` and
        `up`, how many `minutes` of travel that is worth, and the `targets` that answer it."""
        return agreeing.moves(*self._plan(self._full(attempt)))

    def coefficients(self, *models: str) -> pl.DataFrame:
        """The coefficients of a model, to choose from what may move: the `kind` of each, its values, and what they are worth in
        minutes of riding. The models of its `parameters:` when none is named."""
        return agreeing.coefficients(self._project(), models or self._models())

    def ideas(self, *models: str) -> pl.DataFrame:
        """What documents and other published models say of numbers like these, each with its source."""
        return agreeing.ideas(self._project(), models or self._models(), False)

    def _models(self) -> list[str]:
        return calibrations.read(self.decl.chain, self.name).models

    # ------------------------------------------------------------------------ try
    def write(self, attempt: str, **differs: Any) -> Path:
        """Write a try: this calibration with these keys of its file in place of its own (`parameters=`, `targets=`, ...). Of `targets`,
        what is given is put over what there is, and None leaves one out. Nothing runs. Returns its file."""
        if not calibrations.TRY.match(attempt) or attempt in ("", ITSELF):
            raise SpecError(f"{attempt!r}: a try is called by letters, digits, '-' and '_'")
        if attempt in self.tries:
            raise SpecError(f"{self.name} has a try {attempt} already: give this one another name")
        if not differs:
            raise SpecError(f"{attempt}: say what differs from {self.name}, such as parameters=[...]")
        home = self.root / calibrations.FOLDER / self.name
        if self.file.parent.resolve() != home.resolve():
            raise SpecError(f"{self.name} is of a project that this one extends: make a try of it there")
        file = home / calibrations.TRIES / f"{attempt}.yaml"
        full = f"{self.name}.{attempt}"
        seen = observed.made_in(self.root, calibrations.Calibration(full, file, None, (), (), attempt=attempt))
        with _all_or_nothing(self._texts(differs, home, file, calibrations.KEYS), also=seen):
            self._plan(f"{self.name}.{attempt}")
        return file

    def calibrate(
        self,
        attempt: str | None = None,
        *,
        most_passes: int | None = None,
        resume: bool = False,
        sample: int | str | Path | list[int] | None = None,
        options: dict[str, Any] | None = None,
        **differs: Any,
    ) -> calibrating.CalibrationResult:
        """Move the coefficients until the targets are met, as `choicegraph calibrate NAME` does, or `NAME.TRY` with the name of a try.
        With what differs, the try is written first. The values that it finds wait in a scenario."""
        if differs:
            if attempt is None:
                raise SpecError("name the try that differs so: calibrate('apart', parameters=[...])")
            self.write(attempt, **differs)
        return calibrating.calibrate(
            self.root, self._full(attempt), passes=most_passes, resume=resume, sample=sample, options=options
        )

    def result(self, attempt: str | None = None) -> calibrating.CalibrationResult:
        """What its last run found, or that of a try."""
        return calibrating.load_calibration(runs.run_folder(self.root, self._full(attempt)))

    def compare(self, first: str | None = None, second: str | None = None) -> pl.DataFrame:
        """Every try beside the others, and the calibration itself, which is called `as set up`.

        `shifts`: how many numbers it moved, and the `largest_shift`. `rows`: how many target rows it aims at, and how many of them were
        `met` as the probabilities of the model give them, and `met_in_the_run` that it saved, where each choice is drawn. `furthest`:
        how many tolerances its worst row is away, the `furthest_row`. `at_limit`: shifts at the end of their range. `barely_held`:
        shifts that the targets say little of, as quite another value would meet them as well. `warnings`: how many it has.

        With two named, each target row of both, the one that they differ in most first, and how many tolerances each is `off`."""
        listed = comparing.listing(self.root, self.name)
        if first is None and second is None:
            return comparing.table(listed)
        pair = [first or ITSELF, second or ITSELF]
        return comparing.beside(*(comparing.of(listed, name) for name in pair))


def _as_written(s: Any) -> dict[str, Any]:
    """A summary of summaries.yaml, as a calibration would write it."""
    return {"from": s.table, "share_of": s.share_of, "where": s.where}


def _survey_from(root: Path, home: Path, survey: Any) -> Any:
    """survey: with a way to its folder from the file's. It is looked for from there, from here, in the project and beside it."""
    if isinstance(survey, Mapping):
        return {**survey, "project": _survey_from(root, home, survey.get("project"))}
    if not isinstance(survey, (str, Path)):
        return survey
    given = Path(survey).expanduser()
    if given.is_absolute() and not (given / "project.yaml").is_file():
        raise SpecError(f"survey: {given} is no project folder, as it has no project.yaml")
    if not given.is_absolute() and (home / given / "project.yaml").is_file():
        return given.as_posix()
    for place in (Path(), root, root.parent):
        if (at := place / given) and (at / "project.yaml").is_file():
            with suppress(ValueError):  # another drive
                return Path(os.path.relpath(at.resolve(), home.resolve())).as_posix()
            return at.resolve().as_posix()
    raise SpecError(
        f"survey: there is no project folder {given.as_posix()}, seen from here, from the project or from the folder that the project "
        "is in. A survey is a choicegraph project of its own, which holds what people were observed to do"
    )


class _all_or_nothing:
    """Write some new files, and take them away when what is done with them fails."""

    def __init__(self, texts: Mapping[Path, str], also: Path | None = None) -> None:
        self.texts, self.also = texts, also  # also: a folder that what is done makes
        self.made: list[Path] = []

    def __enter__(self) -> None:
        for path, text in self.texts.items():
            for folder in reversed(path.parents):
                if not folder.exists():
                    folder.mkdir()
                    self.made.append(folder)
            path.write_text(text, encoding="utf-8")
            self.made.append(path)

    def __exit__(self, kind: type[BaseException] | None, *_: object) -> None:
        if kind is None:
            return
        if self.also is not None:
            shutil.rmtree(self.also, ignore_errors=True)
        for path in reversed(self.made):
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)  # with what was worked out from the survey on the way
            else:
                path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------- estimation
def what_it_chooses(
    its: estimations.Listed, survey: calibrations.Survey, label: str, where: str | None = None
) -> tuple[looking.Of, bool]:
    """The choice of a model as what is looked at, and whether no run has a column of it."""
    if len(its.observed) != 1 or its.members is not None:
        raise SpecError(f"{its.model} makes a choice that is not in one column, so it can't be looked at so")
    written = its.step.options.get("as") or its.step.options.get("link")
    if isinstance(written, Mapping):
        written = next(iter(written))
    seen = its.observed[0]
    column = str(written) if written else seen
    other = seen if seen != column else None
    return looking.Of(its.choosers, column, survey, where, label, observed=other), not written


class Estimation(_Fitting):
    """An estimation of a project: `estimations/NAME/estimation.yaml`, and its specifications beside it.

    `Estimation("demo", "modes")` opens one. With what its file holds (`survey=`, `models=`, `parameters=`, ...) it is written first,
    and refused where the project has one of that name."""

    def __init__(self, project: str | Path, name: str, **setup: Any) -> None:
        super().__init__(project, name)
        if setup:
            self._write_new(setup)
        self.file: Path = estimations.read(self.decl.chain, name).file
        """The file that it is read from."""

    def _write_new(self, setup: dict[str, Any]) -> None:
        home = self.root / estimations.FOLDER / self.name
        if self.name in estimations.names(self.decl.chain):
            raise SpecError(
                f"the project has an estimation {self.name}: give this one another name, or make a specification of that one"
            )
        for key in setup:
            if key not in estimations.KEYS:
                raise SpecError(f"{key}: no key of an estimation{near(key, estimations.KEYS, '')}")
        body = {k: setup[k] for k in estimations.KEYS if k in setup}
        if isinstance(body.get("models"), (list, tuple)):
            body["models"] = dict.fromkeys(body["models"])
        elif isinstance(body.get("models"), str):
            body["models"] = {body["models"]: None}
        body["survey"] = _survey_from(self.root, home, body.get("survey"))
        with _all_or_nothing({home / estimations.FILE: _written(body)}):
            self._survey()

    def _survey(self, specification: str | None = None) -> estimations.Survey:
        """Its survey project, checked."""
        found = estimations.survey(self.root, self.name, specification)
        if found.problems:
            raise NotRun("check found problems:", [str(p) for p in found.problems])
        return found

    @property
    def specifications(self) -> list[str]:
        """The names of its specifications, besides the project's own model."""
        return specifications.names(estimations.read(self.decl.chain, self.name))

    # ------------------------------------------------------------------------ look
    def look(
        self,
        by: str | None = None,
        *,
        model: str | None = None,
        run: str | None = None,
        together: Mapping[str, Sequence[str]] | None = None,
    ) -> pl.DataFrame:
        """What the survey's people chose beside what a saved run has them choose, for everyone or `by` a column, as `Calibration.look`.
        `model`: the one that makes the choice, the first of the estimation when it is not said. Of a choice of zones, how far
        they are is counted. `run`: the base run when it is not said, or that of a scenario, such as the one that holds what a
        fit found."""
        of, alone = self._of(model)
        return self._look(of, by, run, together, alone)

    def misses(self, *, model: str | None = None, run: str | None = None) -> pl.DataFrame:
        """By which columns the model is furthest from the survey, the worst first: where a term has something to explain."""
        of, alone = self._of(model)
        return self._misses(of, run, alone)

    def _of(self, model: str | None) -> tuple[looking.Of, bool]:
        """What a model chooses, and whether no run has a column of it."""
        found = self._survey()
        names = [m.model for m in found.models]
        its = next((m for m in found.models if model in (None, m.model, f"{m.package}.{m.model}")), None)
        if its is None:
            raise SpecError(f"{self.name} has no model {model}{near(str(model), names, _it_has(names))}")
        survey = calibrations.Survey(found.estimation.survey, {its.choosers: its.weight} if its.weight else {})
        return what_it_chooses(its, survey, found.estimation.label)

    # ------------------------------------------------------------------------ agree
    def coefficients(self, *models: str, specification: str | None = None) -> pl.DataFrame:
        """The coefficients of its models, or of those named: the `kind` of each, its values, what they are worth in minutes of riding,
        what it is multiplied by, and the range that documents give for such a number."""
        found = self._survey(specification)
        names = models or [f"{m.package}.{m.model}" for m in found.models]
        return agreeing.coefficients(Project(found.project, build=False), names)

    def ideas(self, *models: str) -> pl.DataFrame:
        """What to try, from documents and other published models: each with its source."""
        return agreeing.ideas(self._project(), models or [m.model for m in self._survey().models], True)

    def fitted(self, specification: str | None = None) -> pl.DataFrame:
        """What would be fitted: each number, its `model`, and how many `values` of the coefficients file it takes the place of: they all
        get the one number."""
        plan = self._survey(specification).plan
        rows = (
            [] if plan is None else [(g.name, g.cells[0].model, len(g.cells)) for _, gs in plan.together() for g in gs]
        )
        return pl.DataFrame(
            rows, schema={"coefficient": pl.String, "model": pl.String, "values": pl.Int64}, orient="row"
        )

    # ------------------------------------------------------------------------ try
    def write(
        self,
        specification: str,
        *,
        like: str | None = None,
        add: Sequence[str] | Mapping[str, Sequence[str]] = (),
        drop: Sequence[str] = (),
        attributes: Mapping[str, str] | None = None,
        nests: Mapping[str, Any] | None = None,
        start: Mapping[str, float] | None = None,
        parameters: Sequence[Mapping] | None = None,
        fixed: Mapping[str, Any] | None = None,
        description: str = "",
    ) -> Path:
        """Write a specification: the model another way, for the same survey. Nothing is fitted. Returns its folder.

        It starts as the project's model is, or as the specification `like` is. `add`: terms of the utilities, as the spec writes
        them (`"p.b_rain[alt] * rains"`); with several models, a list for each. `attributes`: names that the new terms read and the
        spec lacks, of the one who chooses or of the way to the alternative: `{"rains": "chooser.weather == 'rain'"}`,
        `{"near": "od.DIST < 1"}`. `drop`: coefficients, whose terms go.
        `nests`: the `nests:` of the spec, `{}` for none. `start`: where new coefficients start, `{"b_rain[bus]": 0}`. `parameters`
        and `fixed`: what is fitted, in place of what the estimation says."""
        est = estimations.read(self.decl.chain, self.name)
        its = [w.model for w in est.models]
        more = dict(add) if isinstance(add, Mapping) else {its[0]: list(add)} if add else {}
        for model in more:
            if model not in its:
                raise SpecError(f"{self.name} has no model {model}{near(model, its, _it_has(its))}")
        texts = specifications.started(
            self.root, est, specification, like, [*dict.fromkeys([its[0], *more])] if not like else ()
        )
        folder = specifications.folder_of(est) / specification
        changes = _SpecChanges(folder, texts, self._where_spec_is(its))
        for model in more or its[:1]:
            changes.name(model, attributes or {})
        for model, terms in more.items():
            changes.add(model, terms)
        changes.drop(drop)
        if nests is not None:
            changes.nest(its[0], nests)
        changes.start(start or {})
        said = {"description": " ".join(description.split()) or None, "parameters": parameters, "fixed": fixed}
        if like and folder / specifications.FILE in texts:
            had = load_yaml(texts[folder / specifications.FILE]) or {}
            said = {**had, **{k: v for k, v in said.items() if v is not None}}
        if said := {k: v for k, v in said.items() if v is not None}:
            texts[folder / specifications.FILE] = _written(said)
        with _all_or_nothing(texts):
            self._survey(specification)
        return folder

    def _where_spec_is(self, models: Sequence[str]) -> dict[str, str]:
        """model -> the path of its spec in a specification's folder."""
        project, out = self._project(), {}
        for model in models:
            package, step = project._step(model)
            assert isinstance(step, ModelStep)  # the steps that _step looks among
            out[model] = f"{package.name}/{package.relative(step.target).as_posix()}"
        return out

    def estimate(self, specification: str | None = None, **how: Any) -> estimating.EstimationResult:
        """Fit the coefficients to what the survey's people chose, as `choicegraph estimate NAME` does, or `--specification` with the
        name of one. With what `write` takes, it is written first. The values that it finds wait beside its results."""
        if how:
            if specification is None:
                raise SpecError("name the specification that is written so: estimate('one_time', parameters=[...])")
            self.write(specification, **how)
        return estimating.estimate(self.root, self.name, specification=specification)

    def result(self, specification: str | None = None) -> estimating.EstimationResult:
        """What the last fit found, of the project's model or of a specification."""
        return estimating.load_estimation(estimations.results(self.root, self.name, specification))

    def compare(self, first: str | None = None, second: str | None = None) -> pl.DataFrame:
        """The specifications beside the project's own model, which is called `project`, as `choicegraph.compare_specifications` lists
        them: how many coefficients each `fitted`, its `log_likelihood` and that `before` the fit, its `bic` (a lower one is better),
        `rho_squared`, and its `warnings`. With two named, which says better what people chose, and how sure the survey is."""
        if first is None and second is None:
            return estimating.compare_specifications(self.root, self.name)
        listed = overview.listing(self.root, self.name)
        pair = [overview.of(listed, name or specifications.PROJECT) for name in (first, second)]
        rows = [
            {
                "models": ", ".join(c.models),
                "choices": c.choices,
                "better": {"first": pair[0].name, "second": pair[1].name}.get(c.better or ""),
                "chance": c.chance,
                "says": c.said(pair[0].name, pair[1].name),
            }
            for c in overview.apart(overview.beside(*pair))
        ]
        kinds = {"models": pl.String, "choices": pl.Int64, "better": pl.String, "chance": pl.Float64, "says": pl.String}
        return pl.DataFrame(rows, schema=kinds)


def _written(body: Mapping[str, Any]) -> str:
    """A file of settings, with short lists and mappings on one line each."""
    return to_yaml(_plain(body), default_flow_style=None)


def _plain(value: Any) -> Any:
    """Lists and mappings of any sort as YAML has them."""
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value.as_posix() if isinstance(value, Path) else value


class _SpecChanges:
    """The texts of a new specification, changed term by term. Every other line of its files stays as it is."""

    def __init__(self, folder: Path, texts: dict[Path, str], specs: Mapping[str, str]) -> None:
        self.folder, self.texts, self.specs = folder, texts, specs

    def _spec(self, model: str) -> Path:
        path = self.folder / self.specs[model]
        if path not in self.texts:
            raise SpecError(f"the specification has no copy of {model}, so it can't change it")
        return path

    def _csv(self, spec: Path) -> Path | None:
        name = (load_yaml(self.texts[spec]) or {}).get("coefficients")
        path = spec.parent / str(name) if name else spec.with_suffix(".csv")
        return path if path in self.texts else None

    def add(self, model: str, terms: Sequence[str]) -> None:
        from .ui.edits import edit_terms

        spec = self._spec(model)
        for term in terms:
            self.texts[spec] = edit_terms(self.texts[spec], "add_term", None, term, None)

    def name(self, model: str, attributes: Mapping[str, str]) -> None:
        from .ui.step_edits import set_value

        for name, formula in attributes.items():
            spec = self._spec(model)
            if name in ((load_yaml(self.texts[spec]) or {}).get("attributes") or {}):
                raise SpecError(f"attributes: {model} has {name} already: give this one another name")
            self.texts[spec] = set_value(self.texts[spec], ("attributes", name), formula)

    def drop(self, names: Sequence[str]) -> None:
        from .spec_tree import one_line
        from .ui.edits import _terms_of, edit_terms

        for name in names:
            hit = False
            for spec in [self.folder / rel for rel in self.specs.values() if self.folder / rel in self.texts]:
                was = self.texts[spec]
                for at, term in reversed(list(enumerate(_terms_of(was)[1]))):
                    if _reads(one_line(term), name):
                        self.texts[spec] = edit_terms(self.texts[spec], "delete_term", at, None, one_line(term))
                        hit = True
                self._let_rows_go(spec, was)
            if not hit:
                raise SpecError(f"drop: no term of the utilities reads {name}")

    def nest(self, model: str, nests: Mapping[str, Any]) -> None:
        from .ui.step_edits import set_value

        spec = self._spec(model)
        was = self.texts[spec]
        text = set_value(was, ("nests",), _plain(nests) or None)
        kind = (load_yaml(text) or {}).get("type")
        if kind in ("mnl", "nested_logit"):
            text = set_value(text, ("type",), "nested_logit" if nests else "mnl")
        self.texts[spec] = text
        self._let_rows_go(
            spec, was, {str(n) for n in (load_yaml(was) or {}).get("nests") or {}} - {str(n) for n in nests}
        )

    def _let_rows_go(self, spec: Path, was: str, nests: Collection[str] = ()) -> None:
        """Take out the rows of the coefficients that the spec read and reads no more. nests: those that are gone, whose scales are
        the rows of their names."""
        csv = self._csv(spec)
        if csv is None:
            return
        now = self.texts[spec]
        self.texts[csv] = "".join(
            line
            for line, name, index in _rows(self.texts[csv])
            if not (_reads(was, name) and not _reads(now, name)) and not (name == SCALE and index in nests)
        )

    def start(self, values: Mapping[str, float]) -> None:
        """The values that coefficients start from: those given, and 0 for a new one that has one value alone."""
        left = dict(values)
        for spec in [self.folder / rel for rel in self.specs.values() if self.folder / rel in self.texts]:
            csv = self._csv(spec)
            if csv is None:
                continue
            text = self.texts[spec]
            have = {(name, index) for _, name, index in _rows(self.texts[csv]) if name}
            columns = next(line for line, name, _ in _rows(self.texts[csv]) if name is None and line.startswith("name"))
            change, new = {}, []
            wide: dict[tuple[str, str], dict[str, float]] = {}
            for what in [w for w in left if _reads(text, w.partition("[")[0]) or w.startswith(f"{SCALE}[")]:
                name, keys = coefficient_rows.split(what, f"start: {what}")
                keys, value = keys or "", float(left.pop(what))
                index, _, alt = keys.rpartition("/")
                if (name, keys) in have and not (not keys and (name, "") not in have):
                    change[coefficient_rows.row(name, keys), "value"] = value
                elif (name, index) in have and alt in [c.strip() for c in columns.split(",")]:
                    change[coefficient_rows.row(name, index), alt] = value
                elif re.search(
                    rf"\bp\.{re.escape(name)}\[(?:[^\]]*,)?\s*alt\s*\]", text
                ):  # a column for each alternative
                    wide.setdefault((name, index), {})[alt] = value
                else:
                    new.append((name, keys, value))
            there = {name for name, _ in [*have, *wide]} | {name for name, _, _ in new}
            for name in dict.fromkeys(re.findall(r"\bp\.(\w+)", _without_comments(text))):
                if name in there:
                    continue
                if re.search(rf"\bp\.{name}\[", text):
                    raise SpecError(
                        f"start: {name} has a value for each of its keys: say where they start, such as start={{'{name}[bus]': 0}}"
                    )
                new.append((name, "", 0.0))
            text = coefficient_rows.edited(self.texts[csv], change, new)
            self.texts[csv] = text + "".join(_line(text, {"name": n, "index": i, **v}) for (n, i), v in wide.items())
        if left:
            raise SpecError(f"start: no utility reads {', '.join(left)}")


SCALE = "mu"  # the coefficient that holds the scale of each nest


def _rows(text: str) -> list[tuple[str, str | None, str]]:
    """The lines of a CSV of coefficients, each with the name and the index of its row; None for the head and a comment."""
    out: list[tuple[str, str | None, str]] = []
    at: list[str] | None = None
    for line in coefficient_rows.csv_lines(text):
        cells = [c.strip() for c in next(csv_reader([line]), [])]
        if not cells or line.lstrip().startswith("#"):
            out.append((line, None, ""))
        elif at is None:
            at = cells
            out.append((line, None, ""))
        else:
            row = dict(zip(at, cells))
            out.append((line, row.get("name", ""), row.get("index", "")))
    return out


def _line(text: str, row: Mapping[str, Any]) -> str:
    """A row for the end of a CSV of coefficients, in its columns."""
    head = next(
        line for line, name, _ in _rows(text) if name is None and not line.lstrip().startswith("#") and line.strip()
    )
    columns = [c.strip() for c in next(csv_reader([head]))]
    if lacks := [c for c, v in row.items() if c not in columns and v != ""]:
        raise SpecError(f"start: {row['name']}: the file of coefficients has no alternative {lacks[0]}")
    out = io.StringIO()
    csv_writer(out, lineterminator="\r\n" if "\r\n" in text else "\n").writerow([row.get(c, "") for c in columns])
    return out.getvalue()


def _without_comments(text: str) -> str:
    return "\n".join(line.partition(" #")[0] for line in text.splitlines() if not line.lstrip().startswith("#"))


def _reads(text: str, name: str | None) -> bool:
    return bool(name) and re.search(rf"\bp\.{re.escape(str(name))}\b", _without_comments(text)) is not None
