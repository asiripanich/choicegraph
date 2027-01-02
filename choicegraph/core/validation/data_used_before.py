"""Whether the data of a validation measure were used to calibrate or estimate the model.

Read from every calibrations/*/calibration.yaml and estimations/*/estimation.yaml of the project and of the projects it
extends, whether or not it was ever run, and whether or not what it found was accepted. A measure is `used` when

    - its CSV is the target file of a calibrated target (the same file, or the same rows),
    - its survey project is one that a calibration works a calibrated target out from, or that an estimation fits to,
      and it keeps no homes aside; or one of them ran before the homes that it keeps aside now were kept aside, or
    - a count of it is on a link and period that is also a calibrated count.

A target with `objective: false` is only reported, so it uses nothing. What this cannot see is the same data in another
file with other rows, or a model that was fitted outside choicegraph: `used: true` on the measure says so.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import polars as pl

from ..._yaml import read_yaml
from ...errors import DataError, SpecError
from ...yaml_lines import at_file
from ..settings import calibration, local
from ..settings.project_settings import ProjectDecl
from ..tables import road_counts, targets

ESTIMATIONS = "estimations"
ESTIMATION_FILE = "estimation.yaml"
CALIBRATED = ("*/calibration/about.json",)  # in the runs folder, what says how a calibration ran
ESTIMATED = ("*/estimation/fit.json", "*/specifications/*/fit.json")
DAY = "day"
UNREAD = (SpecError, DataError, OSError, UnicodeDecodeError)


@dataclass
class Uses:
    """What calibrations and estimations used: each entry is (what, the files that used it)."""

    files: dict[Path, set[str]] = field(default_factory=lambda: defaultdict(set))
    rows: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))  # `digest` of a CSV's rows
    surveys: dict[Path, set[str]] = field(default_factory=lambda: defaultdict(set))
    saw_all: dict[Path, set[str]] = field(default_factory=lambda: defaultdict(set))  # ran before homes were kept aside
    counts: list[tuple[int, str, str]] = field(default_factory=list)  # link, period ("day": all of it), file
    unread: list[str] = field(default_factory=list)  # files that could not be read, and why

    def target_file(self, path: Path, by: str, kept: bool = False) -> None:
        """kept: a copy that is there only once the calibration has run."""
        if not path.is_file():
            if not kept:
                self.unread.append(
                    f"{by}: its target file {path.name} is not there, so data that it used is not marked"
                )
            return
        self.files[path.resolve()].add(by)
        if found := digest(path):
            self.rows[found].add(by)


def digest(path: Path) -> str | None:
    """The data of a CSV, however it was saved: apart from the order of rows and columns, comments, quotes, spaces, how a
    number is written and, of a target's file, the columns that are not data (tolerance, use and the like). None: the
    file cannot be read as a table."""
    try:
        table = pl.read_csv(path, comment_prefix="#", infer_schema=False, encoding="utf8-lossy")
        table = table.rename({c: c.strip() for c in table.columns})
        if "target" in table.columns:
            table = table.drop([c for c in (*targets.EXTRA, *targets.MADE, targets.COUNT) if c in table.columns])
    except (pl.exceptions.PolarsError, OSError):
        return None
    columns = sorted(table.columns)
    rows = sorted(tuple(_cell(v) for v in row) for row in table.select(columns).iter_rows())
    body = repr((columns, [row for row in rows if any(row)]))
    return hashlib.sha256(body.encode()).hexdigest()


def _cell(value: str | None) -> str:
    text = (value or "").strip()
    try:
        return repr(float(text))
    except ValueError:
        return text


def find(decl: ProjectDecl) -> Uses:
    """Everything that the project's calibrations and estimations, and its parents', used."""
    out = Uses()
    for layer in decl.chain:
        homes = _homes(decl, layer.folder)
        for path in sorted((layer.folder / calibration.FOLDER).glob(f"*/{calibration.FILE}")):
            label = f"{calibration.FOLDER}/{path.parent.name}"
            try:
                with at_file(path):
                    cal = calibration.parse(read_yaml(path, kind="calibration"), path.parent.name, path)
            except UNREAD as exc:
                out.unread.append(f"{label} could not be read, so data that it used is not marked: {exc}")
                continue
            if cal.survey is not None and any(g.surveyed and g.objective for g in cal.targets):
                _of_survey(out, decl, cal.survey.project, label, CALIBRATED, "name", path.parent.name)
            for goal in cal.targets:  # one at a time, so that one that cannot be read leaves the others
                if not goal.objective:
                    continue
                try:
                    _of_target(out, decl, homes, path, cal.name, goal, label)
                except UNREAD as exc:
                    out.unread.append(f"{label}: {goal.name} could not be read, so its data are not marked: {exc}")
        for path in sorted((layer.folder / ESTIMATIONS).glob(f"*/{ESTIMATION_FILE}")):
            label = f"{ESTIMATIONS}/{path.parent.name}"
            try:
                with at_file(path):
                    raw = read_yaml(path, kind="estimation")
                survey = raw.get("survey") if isinstance(raw, dict) else None
                if isinstance(survey, str):  # as core.estimation reads it
                    there = (path.parent / Path(survey).expanduser()).resolve()
                    _of_survey(out, decl, there, label, ESTIMATED, "estimation", path.parent.name)
            except UNREAD as exc:
                out.unread.append(f"{label} could not be read, so data that it used is not marked: {exc}")
    return out


def _of_survey(
    out: Uses, decl: ProjectDecl, survey: Path, label: str, results: tuple[str, ...], key: str, name: str
) -> None:
    """A calibration or estimation that reads a survey project. Without homes kept aside, it used all of it. With them,
    it used none of those, unless a result of it shows that it ran when they were not kept aside."""
    part = kept_by(survey)
    if part is None:
        out.surveys[survey].add(label)
    elif any(_saw_all(file, key, name, part) for at in results for file in local.runs_folder(decl.root).glob(at)):
        out.saw_all[survey].add(label)


def kept_by(survey: Path) -> float | None:
    """The share of its homes that the survey project keeps aside; None for none, or where it does not read."""
    try:
        return ProjectDecl.load(survey).keep_aside
    except (SpecError, DataError, OSError):
        return None


def _saw_all(file: Path, key: str, name: str, part: float) -> bool:
    """Whether a result is one of `name` that ran without these homes kept aside."""
    try:
        says = json.loads(file.read_text(encoding="utf-8"))
        who = str(says[key])
        kept = says.get("kept_aside")
    except (OSError, UnicodeDecodeError, ValueError, KeyError, TypeError):
        return False
    return (who == name or who.startswith(f"{name}.")) and (kept is None or abs(kept - part) > 1e-9)


def _homes(decl: ProjectDecl, folder: Path) -> list[ProjectDecl]:
    """The projects that a calibration of `folder` may have run in: this one, and the parent that holds it."""
    if folder.resolve() == decl.root.resolve():
        return [decl]
    try:
        return [decl, ProjectDecl.load(folder)]
    except (SpecError, DataError):
        return [decl]


def _of_target(
    out: Uses, decl: ProjectDecl, homes: list[ProjectDecl], path: Path, name: str, goal: calibration.Goal, label: str
) -> None:
    if goal.counts is not None:
        file = path.parent / goal.counts
        out.target_file(file, label)
        if not file.is_file():
            return
        counts = road_counts.read(file, goal.where).filter("use")
        out.counts += [
            (link, period or DAY, label)
            for link, period in counts.select(road_counts.LINK, road_counts.PERIOD).iter_rows()
        ]
    elif goal.file is not None:
        out.target_file(path.parent / goal.file, label)
    elif goal.surveyed:
        # what the survey gave last time: a validation may name a copy of it
        for folder in dict.fromkeys((decl.root, *(layer.folder for layer in decl.chain))):
            out.target_file(folder / calibration.FOLDER / name / "survey" / f"{goal.name}.csv", label, kept=True)
    else:  # a summary that has its target in summaries.yaml
        found: dict[Path, None] = {}
        for home in homes:
            for package in home.declarations().packages.values():
                if (target := package.targets.get(goal.name)) is not None:
                    found[target.file] = None
        if not found:
            out.unread.append(f"{label}: {goal.name} has no target that could be found, so its data are not marked")
        for file in found:
            out.target_file(file, label)


def why(uses: Uses, file: Path | None, survey: Path | None, counts: pl.DataFrame | None, forced: bool) -> list[str]:
    """Why a measure's data count as used, a sentence each; [] when nothing says so.
    file: its CSV. survey: its survey project. counts: its used counts, with link_id and period."""
    out = ["the file says used: true"] if forced else []
    if file is not None and file.is_file():
        same = uses.files.get(file.resolve())
        if same:
            out.append(f"its file is a target file of {_names(same)}")
        elif (found := digest(file)) and (other := uses.rows.get(found)):
            out.append(f"its file holds the same rows as a target file of {_names(other)}")
    if survey is not None and (same := uses.surveys.get(survey.resolve())):
        out.append(f"{_names(same)} used the survey project {survey.name}")
    if survey is not None and (old := uses.saw_all.get(survey.resolve())):
        them = "it" if len(old) == 1 else "them"
        out.append(f"{_names(old)} last ran before these homes of {survey.name} were kept aside: run {them} again")
    if counts is not None and uses.counts:
        out += _overlap(uses, counts)
    return out


def _overlap(uses: Uses, counts: pl.DataFrame) -> list[str]:
    """The counts of a measure on a link and period that a calibration counted too. A count of a whole day is on every
    period of its link."""
    theirs = pl.DataFrame(
        uses.counts, schema={road_counts.LINK: pl.Int64, "theirs": pl.String, "by": pl.String}, orient="row"
    )
    ours = counts.select(
        pl.col(road_counts.LINK).cast(pl.Int64), ours=pl.col(road_counts.PERIOD).fill_null(DAY)
    ).with_row_index("at")
    found = ours.join(theirs, on=road_counts.LINK).filter(
        (pl.col("ours") == pl.col("theirs")) | (pl.col("ours") == DAY) | (pl.col("theirs") == DAY)
    )
    if found.is_empty():
        return []
    n = found["at"].n_unique()
    return [
        f"{n} of its {ours.height} counts {'is' if n == 1 else 'are'} on a link and period that "
        f"{_names(set(found['by']))} also counted"
    ]


def _names(labels: set[str]) -> str:
    said = sorted(labels)
    return said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}"
