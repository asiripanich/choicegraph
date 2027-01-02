"""Targets worked out from a survey: the summary a target is for, on the tables of the survey project that
calibration.yaml names under survey:, as an estimation does.

    # calibrations/modes/calibration.yaml
    survey: ../../../survey                  # from this file's folder; or {project: ..., weights: {tours: person.weight}}
    targets:
      school_modes: {summary: {from: tours, where: tour_type == 'school', share_of: tour_mode}, tolerance: 0.01}

A target with tolerance: and no file: is one of these. The survey project `extends:` this one, so the tables have the
same columns and one summary fits both. The CSV of each target is written to calibrations/<name>/survey/<target>.csv,
with `n`, the observations behind each row (of a share, also `count`, those of the row itself), and is then read as any
target's is (core.tables.targets).

With weights, `n` is the number of observations that would say as much if all had one weight, (Σw)² / Σw²: a survey
whose weights differ a lot knows less than its number of rows.

Of the survey project only the steps run that make a column the summaries read, as in an estimation; nothing is
drawn for the models of ours, whose choices are what was observed.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

import polars as pl

from ...errors import DataError, SpecError
from ...yaml_lines import shown
from ..check import surveys
from ..check.graph import describe
from ..check.missing_files import missing_inputs
from ..packages import step_dependencies
from ..packages.declarations import HOUSEHOLDS
from ..project import Project
from ..reporting.colour import mark, show
from ..settings import calibration
from ..settings.calibration import Calibration, Goal
from ..settings.project_settings import ProjectDecl
from ..tables import summaries, table_formulas as cexpr
from ..tables.summaries import Summary
from ..tables.targets import COUNT, EXTRA, Target, one_target
from ..world import homes_kept_aside
from ..world.links import link_path

if TYPE_CHECKING:
    from ..packages.declarations import PackageDecl

SURVEY = (
    "survey"  # calibrations/<name>/survey/<target>.csv; of a try, calibrations/<name>/tries/<try>.survey/<target>.csv
)
COUNTS = ("n", "count")  # columns of a Python summary's table that are no group of it


@dataclass(frozen=True)
class _Asked:
    """A target to work out."""

    goal: Goal
    package: "PackageDecl"
    summary: Summary
    target: Target  # its file: the one to write


def made_in(root: Path, cal: Calibration) -> Path:
    """The folder of the CSVs that the survey gives a calibration."""
    home = root / calibration.FOLDER / cal.home
    return home / SURVEY if cal.attempt is None else home / calibration.TRIES / f"{cal.attempt}.{SURVEY}"


def worked_out(project: ProjectDecl, cal: Calibration, say: Callable[[str], None] = show) -> Calibration:
    """The calibration with the CSV of every target of its survey: written, and named as the target's file:."""
    goals = [g for g in cal.targets if g.surveyed]
    if not goals:
        return cal
    assert cal.survey is not None
    folder = made_in(project.root, cal)
    made = of_survey(project, goals, cal.survey, folder, cal.label, cal.name, say)
    return replace(cal, targets=tuple(made.get(g.name, g) for g in cal.targets))


def of_survey(
    project: ProjectDecl,
    goals: list[Goal],
    asked_of: calibration.Survey,
    folder: Path,
    label: str,
    run_id: str,
    say: Callable[[str], None] = show,
    part: str = homes_kept_aside.REST,
) -> dict[str, Goal]:
    """Each of these goals with the CSV that the survey gives its target: written to `folder`, and named as its file:.
    label: the file that asks, for messages. run_id: what the survey's steps are called as they run. part: which homes,
    of a survey that keeps some aside."""
    csvs: dict[Path, bytes] = {}
    with opened(project, goals, asked_of, folder, label, run_id, part) as (survey, asked):
        made = {}
        for a in asked:
            try:
                made[a.goal.name], csvs[a.target.file] = _made(survey, a, asked_of, say)
            except (SpecError, DataError) as exc:
                said = str(exc)
                raise type(exc)(said if said.startswith(label) else f"{a.goal.where}: {said}") from None
    # The app asks again when a file of the project changes. If one were written while another cannot be made, or
    # again as it was, it would work them out without end.
    for file, csv in csvs.items():
        if not file.is_file() or file.read_bytes() != csv:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(csv)
    return made


@contextmanager
def opened(
    project: ProjectDecl,
    goals: list[Goal],
    asked_of: calibration.Survey,
    folder: Path,
    label: str,
    run_id: str,
    part: str = homes_kept_aside.REST,
) -> Iterator[tuple[Project, list[_Asked]]]:
    """The survey project with its tables read, and the steps run that make a column the goals' summaries read."""
    where = f"{label}: survey"
    decl = read_survey(project, asked_of, where)
    if decl.keep_aside is not None:
        decl = replace(decl, survey_part=part)
    graph = describe(decl.root, decl=decl)
    used = surveys.inputs_used(decl, surveys.own_layers(decl, project), graph)
    lacking = set(decl.inputs) - set(used)
    decl = replace(decl, inputs=used)
    unread = Project(decl, build=False, graph=graph)  # what the files say is checked before a table is read
    asked = [_asked(unread.declarations.packages, g, folder) for g in goals]
    steps = _steps_needed(unread, asked, asked_of.weights, lacking)
    with TemporaryDirectory(prefix="choicegraph-", ignore_cleanup_errors=True) as scratch:
        survey = Project(decl, run_id=run_id, run_dir=scratch, graph=graph)
        for k in range(steps):
            survey._walk(survey.plan, k, k + 1, survey._mode, loops=False)
        yield survey, asked


def as_last(project: ProjectDecl, cal: Calibration) -> Calibration | None:
    """The calibration with the targets its survey gave the last time; no data is read. None: a CSV of theirs is not there,
    or is of a summary with other columns than the one asked for now."""
    goals = [g for g in cal.targets if g.surveyed]
    if not goals:
        return cal
    folder = made_in(project.root, cal)
    packages = project.declarations().packages
    if not all(_fits(_asked(packages, g, folder)) for g in goals):
        return None
    given = (replace(g, file=str(folder / f"{g.name}.csv")) if g.surveyed else g for g in cal.targets)
    return replace(cal, targets=tuple(given))


def _fits(a: _Asked) -> bool:
    """Whether the target's CSV of the last time is there, with the columns that _made gives it now."""
    try:
        columns = pl.read_csv(a.target.file, comment_prefix="#", n_rows=0).columns
    except (pl.exceptions.PolarsError, OSError):
        return False
    if a.summary.kind == "python":  # its table says which columns are its groups
        return True
    groups = a.target.groups(a.summary, columns)
    counted = [COUNT] if a.target.column(a.summary) == "share" and COUNT not in groups else []
    return set(columns) == {*groups, "target", *counted, "n"}


def read_survey(project: ProjectDecl, survey: calibration.Survey, where: str) -> ProjectDecl:
    """The survey project, without what only our runs need."""
    if not (survey.project / "project.yaml").is_file():
        raise SpecError(
            f"{where}: there is no project.yaml in {shown(survey.project)}: name the folder of the survey's project, from "
            f"this file's folder (docs/calibration.md shows one)"
        )
    decl = ProjectDecl.load(survey.project)
    if project.root.resolve() not in (layer.folder.resolve() for layer in decl.chain):
        raise SpecError(
            f"{where}: {shown(survey.project)} does not extend this project, so its tables may not be this project's; "
            f"give its project.yaml extends: with the way to {project.root}"
        )
    return surveys.as_survey(decl, surveys.own_layers(decl, project))


def _asked(packages: dict[str, "PackageDecl"], goal: Goal, folder: Path) -> _Asked:
    """The target's summary as the project of these packages reads it: the one written with the target, or the one of that
    name in summaries.yaml."""
    if goal.summary is not None:
        s = summaries._parse(goal.name, goal.summary, f"{goal.where}.summary")
        if s.kind == "python":
            raise SpecError(
                f"{goal.where}.summary: a Python summary goes in models/summaries.yaml, beside its code; name it here"
            )
        home = next(iter(packages.values()))
    else:
        homes = [p for p in packages.values() if goal.name in p.summaries]
        if not homes:
            raise SpecError(
                f"{goal.where}: no package has a summary of that name; write it here too, under summary:, such as "
                f"summary: {{from: tours, share_of: tour_mode}}"
            )
        home, s = homes[-1], homes[-1].summaries[goal.name]
    body = {k: getattr(goal, k) for k in calibration.OF_FILE}
    target = one_target(goal.name, body, folder / f"{goal.name}.csv", goal.where)
    target.column(s)
    return _Asked(goal, home, s, target)


def _reads(survey: Project, a: _Asked, weights: dict[str, str | float]) -> dict[str, set[str] | None]:
    """The tables a target's summary reads, with the columns of each (None: all of them)."""
    decl = survey.declarations
    wanted: dict[str, set[str] | None] = {}

    def add(name: str, path: tuple[str, ...] = ()) -> None:
        s = a.summary if name == a.summary.name else a.package.summaries[name]
        for table in s.tables() if s.kind == "python" else [str(s.table)]:
            if table not in decl.entities:
                raise SpecError(f"{a.goal.where}: {table!r} is not a table of the project")
            columns = s.wanted(table) if s.kind == "python" else set(s.columns())
            have = wanted.setdefault(table, set())
            wanted[table] = None if columns is None or have is None else have | columns
        for other in s.summaries:
            if other not in path and other in a.package.summaries:
                add(other, (*path, name))

    add(a.summary.name)
    for table, columns in wanted.items():
        if columns is not None and isinstance(given := weights.get(table), str):
            columns |= _names(given)
    return step_dependencies.to_load(decl, wanted)


def _names(expression: str) -> set[str]:
    tree = cexpr.parse(expression)
    return cexpr.names(tree) | cexpr.paths(tree)


def _steps_needed(survey: Project, asked: list[_Asked], weights: dict[str, str | float], lacking: set[str]) -> int:
    """How many of its steps the survey runs: as far as the last that makes a column the summaries read. Refuses a
    survey that has no such column. lacking: the tables of inputs: it has no file of."""
    decl, declared = survey.decl, survey.declarations
    writes = {} if survey._graph is None else {t.step: t.writes for t in survey._graph.touched}
    made = [writes.get(f"s:{package}:{i}", set()) for package, i in survey.plan.steps]
    by_step = set().union(*made)
    read: set[tuple[str, str]] = set()
    for a in asked:
        for table, columns in _reads(survey, a, weights).items():
            entity = declared.entities[table]
            read |= {(table, c) for c in columns or ()}
            if table in lacking or (
                table in decl.inputs and missing_inputs({table: decl.inputs[table]}, decl.root, decl.options)
            ):
                raise SpecError(
                    f"{a.goal.where}: the survey has no file of {table}, which this summary reads: give {table} one under "
                    f"inputs: in {shown(decl.root / 'project.yaml')}"
                )
            if table not in decl.inputs:  # a package's own table, or one that a step makes
                continue
            have = surveys.columns(decl, table)
            for column in sorted(columns or ()):
                if have is None or column in entity.derived or column == entity.key or (table, column) in by_step:
                    continue
                if not {column, f"{column}_id"} & have:
                    raise SpecError(
                        f"{a.goal.where}: the survey's {table} have no {column}, which this summary reads: have "
                        f"their file hold it, or say under rename: of inputs: what the file calls it "
                        f"({shown(decl.root / 'project.yaml')})"
                    )
    return max((k + 1 for k, does in enumerate(made) if does & read), default=0)


def _made(survey: Project, a: _Asked, asked: calibration.Survey, say: Callable[[str], None]) -> tuple[Goal, bytes]:
    """Work out a target's rows. Returns the Goal with its CSV as its file and where it is from, and what the CSV holds."""
    s, value = a.summary, a.target.column(a.summary)
    skims, constants = survey.world.current_skims(), survey.declarations.constants
    left: list[str] = []

    def table(reads: Summary, name: str) -> pl.DataFrame:
        df = weighted(survey, reads, name, asked.weights.get(name), a.goal.where)
        if reads.where is not None:
            df = df.filter(cexpr.condition(cexpr.parse(reads.where), skims, df.schema, constants))
        for column in dict.fromkeys(c for c in (reads.share_of, *reads.by) if c is not None and c in df.columns):
            # a tour nobody told the mode of is no tour by an unknown mode
            df = kept(df, pl.col(column).is_not_null(), column)
        return kept(df, pl.col("weight") > 0, "weight")

    def kept(df: pl.DataFrame, has: pl.Expr, what: str) -> pl.DataFrame:
        out = df.filter(has)
        if out.height < df.height:
            left.append(f"{df.height - out.height:,} with no {what}")
        return out

    if s.kind == "python":
        out = summaries.compute_all(a.package, table, skims, None, constants, only=(s.name,))[s.name]
        if value not in out.columns:
            raise SpecError(f"{a.goal.where}: value: the summary's table has no column {value!r}")
        rows = _of_python(out, value)
        seen = out.height
    else:
        given = table(s, str(s.table))
        out = summaries.compute(s, a.package, lambda *_: given, skims, None, constants)
        counted = summaries.counted_rows(s, given, skims, a.goal.where, constants)[0]
        if value in ("count", "sum") and str(s.table) not in asked.weights and (counted["weight"] == 1).all():
            raise SpecError(
                f"{a.goal.where}: a {value} is of everyone, and the survey's {s.table} have no weights: say how many "
                f"each stands for under survey:, as {{project: ..., weights: {{{s.table}: {s.table}_weight}}}} with a "
                f"column of theirs, or a number for all of them"
            )
        rows = _with_n(out, counted, value, a.target, s)
        groups = a.target.groups(s, out.columns)
        if value == "share" and COUNT not in groups:  # each observation as one, whatever its weight
            ones = given.with_columns(weight=pl.lit(1.0))
            own = summaries.compute(s, a.package, lambda *_: ones, skims, None, constants)
            rows = rows.join(
                own.select(*groups, pl.col(COUNT).cast(pl.Int64)), on=groups, how="left", maintain_order="left"
            )
            rows = rows.select(*groups, "target", COUNT, "n")
        seen = counted.height
    if not rows.height or not seen:
        raise DataError(f"{a.goal.where}: the survey has no rows that this summary counts, so it gives no target")
    what = "" if s.kind == "python" else f"{seen:,} {s.table} of "
    source = f"{what}the survey project {asked.project.name}"
    decl = survey.decl
    if decl.survey_part == homes_kept_aside.ASIDE:
        source = f"{what}homes kept aside ({_said_share(decl.keep_aside)}) in the survey project {asked.project.name}"
    elif decl.survey_part == homes_kept_aside.REST:
        source += f", without the homes it keeps aside ({_said_share(decl.keep_aside)})"
    tables = s.tables() if s.kind == "python" else [str(s.table)]
    if survey.world.homes_in_part != 1.0 and value in ("count", "sum"):  # those of every home of the survey
        if any(t == HOUSEHOLDS or link_path(survey.declarations, t, HOUSEHOLDS) is not None for t in tables):
            rows = rows.with_columns(target=pl.col("target") * survey.world.homes_in_part)
    weight = None if s.kind == "python" else asked.weights.get(str(s.table))
    if weight is not None:
        source += f", weighted by {weight}"
    text = f"# written by choicegraph from {source}\n"
    if COUNT in rows.columns:
        whole = f" in {', '.join(s.by)}" if s.by else ""
        worth = ", as many as they are worth with their weights" if weight is not None else ""
        text += f"# count: the {s.table} of the row; n: all the {s.table}{whole} its share is of{worth}\n"
    text += f"# to change it, copy it beside {calibration.FILE} and name the copy with file:\n"
    say(
        f"{mark('strong', a.goal.name)}: its target is from {source}"
        + (f"; left out {', '.join(left)}" if left else "")
    )
    goal = replace(a.goal, file=str(a.target.file), source=a.goal.source or source)
    return goal, (text + rows.write_csv()).encode()


def _said_share(part: float | None) -> str:
    assert part is not None
    simple = Fraction(part).limit_denominator(20)
    return f"{simple.numerator}/{simple.denominator}" if abs(float(simple) - part) < 1e-9 else f"{part:.0%}"


def weighted(survey: Project, s: Summary, name: str, weight: str | float | None, where: str) -> pl.DataFrame:
    """The table as the summary reads it, with the weights the calibration gives it as its column weight."""
    if weight is None:
        return survey._summary_table(s, name).with_columns(pl.col("weight").cast(pl.Float64).fill_null(0.0))
    if not isinstance(weight, str):
        return survey._summary_table(s, name).with_columns(weight=pl.lit(float(weight)))
    given = survey._following(name, _names(weight))
    try:
        values = given.select(
            cexpr.to_polars(
                cexpr.parse(weight), survey.world.current_skims(), given.schema, survey.declarations.constants
            )
            .cast(pl.Float64)
            .fill_nan(None)
            .fill_null(0.0)
            .alias("weight")
        )["weight"]
    except (pl.exceptions.PolarsError, SpecError) as exc:
        raise SpecError(f"{where}: survey: weights: {name}: {weight}: {str(exc).splitlines()[0]}") from None
    return survey._summary_table(s, name).with_columns(values)


def _with_n(out: pl.DataFrame, counted: pl.DataFrame, value: str, target: Target, s: Summary) -> pl.DataFrame:
    """The summary's table as a target CSV: its groups, `target`, and `n`, the observations behind each: of a share,
    those of all the shares it adds up to 1 with; of a count, those counted."""
    w = pl.col("__w")
    groups = target.groups(s, out.columns)
    by = groups if value == "count" and s.kind == "share_of" else list(s.by)
    n = (w.sum() ** 2 / (w**2).sum()).alias("n")
    rows = out.with_columns(target=pl.col(value).cast(pl.Float64))
    behind = counted.group_by(by).agg(n) if by else counted.select(n)
    rows = rows.join(behind, on=by, how="left", maintain_order="left") if by else rows.join(behind, how="cross")
    if value == "count" and s.kind == "bins":  # the bin's part of them
        rows = rows.with_columns(n=pl.when(pl.col("share") > 0).then(pl.col("n") * pl.col("share")))
    rows = rows.select(*groups, "target", pl.col("n").round(1)).drop_nulls("target")
    whole = (rows["n"] == rows["n"].round()).all()
    return rows.with_columns(pl.col("n").cast(pl.Int64)) if whole else rows


def _of_python(out: pl.DataFrame, value: str) -> pl.DataFrame:
    """A Python summary's table as a target CSV: its columns of text and whole numbers are the groups; its own column n,
    if it has one, the observations."""
    groups = [
        c
        for c, t in out.schema.items()
        if c not in (value, "target", *COUNTS, *EXTRA) and (t.is_integer() or t in (pl.String, pl.Boolean))
    ]
    n = ["n"] if "n" in out.columns and value != "n" else []
    return out.select(*groups, pl.col(value).cast(pl.Float64).alias("target"), *n).drop_nulls("target")
