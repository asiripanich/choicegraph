"""`choicegraph validate`: the saved base run beside data that the calibration never used, and one report of it.

    runs/base/validation/
      report.html    how many independent measures are inside their limits, and each measure's rows
      measures.csv   a row for each measure: its group (independent or used), how far from its limit, and whether inside
      rows.csv       every row of every measure: model, observed, gap, limit, sampling error, drawing noise
      about.json     which run, which file, what to know of it

No model runs and no coefficient moves. The file is validation/validation.yaml (core.settings.validation); whether a
measure's data were used in a calibration or an estimation is core.validation.data_used_before's, and how a measure is compared with
the run is core.validation.measure's. Only a base run is validated: a scenario is a forecast that no data describe.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path

import polars as pl

from .. import __version__
from ..errors import DataError, SpecError
from .calibration import survey_targets
from .check.graph import describe
from .compare_results.results_screen import Board
from .packages.declarations import Declarations
from .project import Project
from .reporting.colour import mark, show
from .saved import odd_results, runs, seeds, study_runs
from .saved.results import Results
from .settings import calibration, validation
from .settings.project_settings import ProjectDecl
from .settings.validation import Measure, Validation
from .status import status
from .steps.step_checks import known
from .tables import road_counts, summaries
from .tables.targets import one_target
from .validation import data_used_before, report
from .validation.measure import Compared, Saved, compare
from .world import homes_kept_aside

OUT = "validation"  # runs/<name>/validation/
SURVEY = "survey"  # validation/survey/<measure>.csv


@dataclass
class Validated:
    """What a validation found, as its report and files say it."""

    run: str
    folder: Path  # where the report is
    description: str | None
    compared: list[Compared]
    cannot: list[tuple[str, str]]  # (measure, why) of those that could not be compared
    warnings: list[str] = field(default_factory=list)
    seeds: int = 1

    @property
    def independent(self) -> list[Compared]:
        """Those of data that no calibration or estimation used, the homes kept aside among them."""
        return [c for c in self.compared if c.group != "used"]

    @property
    def headline(self) -> str:
        """One line: how many independent measures are inside their limits. No grade and no pass."""
        own = self.independent
        if not own:
            return "no independent measure: every one compared here is of data that a calibration or estimation used"
        inside = sum(c.inside for c in own)
        return f"{inside} of {len(own)} independent measure{'' if len(own) == 1 else 's'} inside their limits"


def validate(root: str | Path, say: Callable[[str], None] = show) -> Validated:
    """Compare the saved base run of the project at `root` with its validation file, and write the report in it."""
    decl = ProjectDecl.load(root)
    val = validation.read(decl.chain)
    folder = runs.run_folder(decl.root, val.run)
    saved = _saved(decl, val, folder)
    warnings = _warnings(decl, saved[0])
    uses = data_used_before.find(decl)
    warnings += uses.unread
    declarations = decl.declarations()
    board = Board(decl.root, models=False)
    measures, cannot, others = _surveyed(decl, val, say)
    compared = []
    for m in measures:
        try:
            file = val.file.parent / str(m.goal.counts or m.goal.file)
            source = m.goal.source
            one = compare(m, file, declarations, board, saved, source, m.name in others, others.get(m.name))
            keys = None
            if m.goal.counts is not None:  # every count once, also a link of two screenlines
                by = list(road_counts.groups(file, m.goal.by, m.where))
                keys = road_counts.used_rows(file, by, m.where).filter("use")
                keys = keys.unique([road_counts.LINK, *({road_counts.PERIOD} & set(keys.columns))], maintain_order=True)
            why = data_used_before.why(uses, file, None if m.survey is None else m.survey.project, keys, m.used)
            one.why_used = tuple(why)
            compared.append(one)
        except (SpecError, DataError, pl.exceptions.PolarsError) as exc:
            cannot.append((m.name, str(exc).splitlines()[0]))
    order = {m.name: i for i, m in enumerate(val.measures)}
    cannot.sort(key=lambda c: order[c[0]])
    out = Validated(val.run, folder / OUT, val.description, compared, cannot, warnings, len(saved))
    _write(out, val, saved[0])
    return out


def _saved(decl: ProjectDecl, val: Validation, folder: Path) -> list[Saved]:
    """The finished run that is validated, or each of its seeds."""
    if not folder.is_dir():
        raise SpecError(
            f"there is no saved run {val.run} ({folder}): run the base first (`choicegraph run`), then validate"
        )
    if study_runs.is_study(folder):
        each = [(val.run, study_runs.run_folder(folder, study_runs.FIRST))]
    elif seeds.is_seeds(folder):
        each = [(f"{val.run}/{f.name}", f) for _, f in sorted(seeds.finished(folder).items())]
        if not each:
            raise SpecError(f"no seed of {val.run} has finished yet")
    else:
        each = [(val.run, folder)]
    out = []
    for name, where in each:
        meta = runs.read(where)
        if meta.get("status") != "finished":
            raise SpecError(f"{where}: the run is {runs.status(meta) or 'not finished'}; validate reads finished runs")
        _of_the_base(decl, val, meta)
        out.append(Saved(name, where, Results(where, meta)))
    return out


def _of_the_base(decl: ProjectDecl, val: Validation, meta: dict) -> None:
    """Refuse a scenario's run. The one exception: the run that the file names under run:, which is how `promote` has
    the base year read once another year is the project."""
    scenario = meta.get("scenario")
    if not scenario or scenario == val.run:
        return
    calibrated = decl.root / "scenarios" / f"{scenario}.yaml"
    if calibrated.is_file() and calibrated.read_text(encoding="utf-8").startswith(calibration.MARK):
        do = (
            f"It holds what the calibration {scenario} found: accept it "
            f"(`choicegraph calibrate {scenario} --accept`), run the base, then validate."
        )
    else:
        do = "Run the project itself (`choicegraph run`), then validate."
    raise SpecError(
        f"runs/{val.run} is a run of the scenario {scenario}, and only the base model is validated: a scenario is a "
        f"forecast that no observed data describe. {do}"
    )


def _warnings(decl: ProjectDecl, run: Saved) -> list[str]:
    """What to know of the run before its numbers: that it is out of date, or that something looks wrong in it."""
    out = []
    try:
        found = status(run.folder, decl.root)
        if found.stale or found.gone:
            n = len(found.stale) + len(found.gone)
            out.append(
                f"the run is out of date: {n} step{'' if n == 1 else 's'} changed since it ran "
                f"(`choicegraph status {run.name}` says which)"
            )
    except (SpecError, DataError, OSError, KeyError, ValueError) as exc:
        out.append(f"could not tell whether the run is up to date: {str(exc).splitlines()[0]}")
    out += [finding.says for finding in odd_results.findings(run.folder)]
    return out


def _surveyed(
    decl: ProjectDecl, val: Validation, say: Callable[[str], None]
) -> tuple[list[Measure], list[tuple[str, str]], dict[str, Path | None]]:
    """The measures, those of a survey with the CSV that it gives them now (written beside the file). Of a survey that
    keeps homes aside that is the CSV of those homes, and the last value has, by measure, the CSV of the others (None
    where they give nothing)."""
    folder = decl.root / validation.FOLDER / SURVEY
    groups: dict[tuple, list[Measure]] = {}
    for m in val.measures:
        if m.survey is not None:
            key = (m.survey.project, tuple(sorted(m.survey.weights.items())))
            groups.setdefault(key, []).append(m)
    made: dict[str, Measure] = {}
    cannot: list[tuple[str, str]] = []
    others: dict[str, Path | None] = {}
    for group in groups.values():
        survey = group[0].survey
        assert survey is not None
        try:
            keeps = survey_targets.read_survey(decl, survey, f"{group[0].where}: survey").keep_aside is not None
        except (SpecError, DataError):
            keeps = False  # what is wrong with it is said for each measure, below
        ask = partial(
            survey_targets.of_survey,
            decl,
            asked_of=survey,
            folder=folder,
            label=validation.REL,
            run_id=OUT,
            say=say,
            part=homes_kept_aside.ASIDE,
        )
        try:
            given = ask([m.goal for m in group])
        except (SpecError, DataError, pl.exceptions.PolarsError):
            given = {}
            for m in group:  # one at a time, so that one that cannot be made leaves the others
                try:
                    given |= ask([m.goal])
                except (SpecError, DataError, pl.exceptions.PolarsError) as exc:
                    cannot.append((m.name, str(exc).splitlines()[0]))
        made |= {m.name: replace(m, goal=given[m.name]) for m in group if m.name in given}
        if keeps and given:
            try:
                rest = survey_targets.of_survey(
                    decl,
                    [m.goal for m in group if m.name in given],
                    survey,
                    folder / homes_kept_aside.REST,
                    validation.REL,
                    OUT,
                    say=lambda _: None,
                    part=homes_kept_aside.REST,
                )
            except (SpecError, DataError, pl.exceptions.PolarsError):
                rest = {}  # then nothing says how far apart the two parts are
            others |= {name: folder / homes_kept_aside.REST / f"{name}.csv" if name in rest else None for name in given}
    lost = {name for name, _ in cannot}
    return [made.get(m.name, m) for m in val.measures if m.name not in lost], cannot, others


def _write(out: Validated, val: Validation, run: Saved) -> None:
    out.folder.mkdir(parents=True, exist_ok=True)
    measures = pl.DataFrame(
        [
            {
                "measure": c.measure.name,
                "group": c.group,
                "inside": c.inside,
                "gap_in_limits": c.ratio,
                "apart_in_limits": c.apart,
                "rows": c.rows_used,
                "rows_inside": c.rows_inside,
                "limit": c.limit,
                "source": c.source,
                "used_because": "; ".join(c.why_used) or None,
            }
            for c in out.compared
        ],
        schema={
            "measure": pl.String,
            "group": pl.String,
            "inside": pl.Boolean,
            "gap_in_limits": pl.Float64,
            "apart_in_limits": pl.Float64,
            "rows": pl.Int64,
            "rows_inside": pl.Int64,
            "limit": pl.String,
            "source": pl.String,
            "used_because": pl.String,
        },
    )
    columns = ["row", "model", "observed", "gap", "tolerance", "geh", "ratio", "inside", "noise", "n", "error", "rest"]
    each = [
        c.rows.select(pl.lit(c.measure.name).alias("measure"), *columns, "use", "note", key=_keys(c))
        for c in out.compared
    ]
    rows = pl.concat(each, how="vertical_relaxed") if each else pl.DataFrame(schema={"measure": pl.String})
    measures.write_csv(out.folder / "measures.csv")
    rows.write_csv(out.folder / "rows.csv")
    pairs = [
        c.pairs.select(pl.lit(c.measure.name).alias("measure"), *c.pairs.columns)
        for c in out.compared
        if c.pairs is not None
    ]
    if pairs:
        pl.concat(pairs, how="vertical_relaxed").write_csv(out.folder / "pairs.csv")
    else:
        (out.folder / "pairs.csv").unlink(missing_ok=True)
    (out.folder / "report.html").write_text(report.page(out), encoding="utf-8")
    about = {
        "run": out.run,
        "seeds": out.seeds,
        "scenario": run.meta.get("scenario"),
        "choicegraph": __version__,
        "validated": runs.now(),
        "file": validation.REL,
        "data_sha256": data_sha256(val),
        "headline": out.headline,
        "warnings": out.warnings,
        "could_not_compare": [{"measure": name, "why": why} for name, why in out.cannot],
        "measures": [_said(c) for c in out.compared],
    }
    (out.folder / "about.json").write_text(json.dumps(about, indent=1), encoding="utf-8")


def _keys(c: Compared) -> pl.Series:
    """The values of each row's group columns, as a JSON list."""
    named = c.rows.select(pl.col(k).cast(pl.String).fill_null("") for k in c.keys).iter_rows() if c.keys else ()
    return pl.Series([json.dumps(list(r)) for r in named] or ["[]"] * c.rows.height, dtype=pl.String)


def _finite(x: float | None) -> float | None:
    """JSON has no infinity: a row that the run has no value for."""
    return x if x is not None and math.isfinite(x) else None


def _said(c: Compared) -> dict:
    """A measure in about.json: what the app's Results page reads beside rows.csv."""
    m = c.measure
    return {
        "name": m.name,
        "group": c.group,
        "inside": c.inside,
        "gap_in_limits": _finite(c.ratio),
        "apart_in_limits": _finite(c.apart),
        "limit": c.limit,
        "tolerance": m.goal.tolerance,
        "at_least": m.at_least,
        "rmse": _finite(c.rmse),
        "rmse_limit": m.rmse,
        "geh": m.geh,
        "source": c.source,
        "used_because": list(c.why_used),
        "rows": c.rows_used,
        "rows_inside": c.rows_inside,
        "kind": c.kind,
        "table": c.table,
        "keys": c.keys,
    }


def data_sha256(val: Validation) -> str:
    """What the comparison was made from: the file, and the CSVs that it names."""
    made = hashlib.sha256(val.file.read_bytes())
    for m in val.measures:
        named = m.goal.counts or m.goal.file
        if named is not None and (file := val.file.parent / str(named)).is_file():
            made.update(f"\0{named}\0".encode() + file.read_bytes())
    for survey in sorted({m.survey.project for m in val.measures if m.survey is not None}):
        if (part := data_used_before.kept_by(survey)) is not None:  # other homes, other numbers
            made.update(f"\0{survey.name} {part!r}\0".encode())
    return made.hexdigest()


def lines(out: Validated) -> list[str]:
    """What `choicegraph validate` prints, with marks."""
    head = [f"{mark('care', 'warning')}: {w}" for w in out.warnings]
    own = out.independent
    good = "good" if own and all(c.inside for c in own) else "care"
    head.append(f"{mark('strong', 'validation:')} {mark(good, out.headline)}")
    width = max((len(c.measure.name) for c in out.compared), default=0)
    for group, title in (
        ("independent", None),
        ("kept aside", "homes of the survey kept aside, counted above:"),
        ("used", "used in calibration or estimation, not counted above:"),
    ):
        these = [c for c in out.compared if c.group == group]
        if these and title:
            head.append(mark("quiet", title))
        for c in these:
            where = mark("good", "inside ") if c.inside else mark("care", "outside")
            far = "no value" if c.ratio == float("inf") else f"{c.ratio:.2f} of its limit"
            if c.apart is not None and c.apart != float("inf"):
                far += f"  (the two parts of the survey: {c.apart:.2f})"
            head.append(f"  {where}  {c.measure.name:<{width}}  {far}")
    for name, why in out.cannot:
        head.append(f"{mark('bad', 'could not compare')} {name}: {why}")
    head.append(f"report: {mark('next', str(out.folder / 'report.html'))}")
    return head


def problems(decl: ProjectDecl) -> tuple[list[str], list[str]]:
    """`check --validation`: what would stop a validation, from the files alone: (problems, what it would compare)."""
    try:
        val = validation.read(decl.chain)
        declarations = decl.declarations()
        graph = describe(decl.root, decl=decl)
        light = Project(decl, build=False, graph=graph)
    except (SpecError, DataError) as exc:
        return [str(exc)], []
    out, said = [], []
    for m in val.measures:
        try:
            said.append(f"{m.name}: {_check(m, val, decl, declarations, graph, light)}")
        except (SpecError, DataError) as exc:
            out.append(str(exc))
    return out, said


def _through_a_link(declarations: Declarations, table: str, column: str, graph) -> bool:
    """Whether a column is one of the table that a link of `table` leads to, which the run has."""
    link, dot, rest = column.partition(".")
    target = next((each.target for each in declarations.one_links(table) if each.name == link), None)
    if not dot or target is None:
        return False
    return _through_a_link(declarations, target, rest, graph) or rest in known(declarations, graph.made, target)


def _check(m: Measure, val: Validation, decl: ProjectDecl, declarations: Declarations, graph, light: Project) -> str:
    """One measure from the files alone; what it compares, in words."""
    goal = m.goal
    if goal.counts is not None:
        file = val.file.parent / goal.counts
        if not file.is_file():
            raise SpecError(f"{goal.where}: no file {goal.counts} beside {validation.FILE}: counts: is a CSV")
        roads = light._road_volumes()
        if roads is None:
            raise SpecError(
                f"{goal.where}: no step of the run puts traffic on roads, so nothing stands beside the counts"
            )
        package, i = light.plan.steps[roads[0]]
        periods = (declarations.packages[package].steps[i].options.get("with") or {}).get("periods") or {}
        road_counts.check(road_counts.read(file, goal.where), None, periods, file, goal.where)
        rows = road_counts.used_rows(file, list(road_counts.groups(file, goal.by, goal.where)), goal.where)
        if m.geh is not None and rows.filter("use")[road_counts.PERIOD].null_count():
            raise SpecError(f"{goal.where}: tolerance: geh needs a period on every count of {goal.counts}")
        return f"{rows.height} traffic counts of {goal.counts}"
    if goal.summary is not None:
        s = summaries._parse(m.name, goal.summary, f"{goal.where}.summary")
        if s.kind == "python":
            raise SpecError(
                f"{goal.where}.summary: a Python summary goes in models/summaries.yaml, beside its code; name it here"
            )
        if s.table not in declarations.entities:
            raise SpecError(f"{goal.where}.summary: from: {s.table!r} is not a table of the project")
        have = known(declarations, graph.made, str(s.table))
        # a column through a link, such as home_zone.sa4, is of the link's table: a comparison reaches it
        if gone := [c for c in s.columns() if c not in have and not _through_a_link(declarations, s.table, c, graph)]:
            said = f"which {s.table} does not declare and no step makes"
            raise SpecError("; ".join(f"{goal.where}.summary: reads {s.table}.{c}, {said}" for c in gone))
    else:
        homes = [p for p in declarations.packages.values() if m.name in p.summaries]
        if not homes:
            raise SpecError(f"{goal.where}: no package has a summary of that name; write it here too, under summary:")
        s = homes[-1].summaries[m.name]
    if m.survey is not None:
        survey_targets.read_survey(decl, m.survey, f"{goal.where}: survey")
        return f"worked out from the survey project {m.survey.project.name}"
    file = val.file.parent / str(goal.file)
    if not file.is_file():
        raise SpecError(f"{goal.where}: no file {goal.file} beside {validation.FILE}: file: is the CSV to compare with")
    body = {k: getattr(goal, k) for k in ("tolerance", "value", "source", "widen", "warn")}
    return f"{one_target(m.name, body, file, goal.where).rows(s).height} rows of {goal.file}"
