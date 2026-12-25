"""The runs of a study, before any is made: the study file read in its project, every number drawn, and the scenario file
of each run. `Plan.of` stops at what can't be drawn, `Plan.lint` at what can't run; neither writes to the study's folder.

    scenario      draw 0                     draw 1       draw 2       ...
    the project   base_000, the first run    base_001     base_002
    free_transit  free_transit_000           ..._001      ..._002

Every run but the first starts from the road times and the shadow prices that base_000 ended on. When the project has any,
its results with nothing drawn are those of `base_again`: the project as it is once more, started there like the others.
Without it, how far a loop had still to go would look like the effect of a scenario or of the draws.
"""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path

import numpy as np

from ..errors import SpecError
from .launch import NotRun, has_loop
from .lint.graph import describe
from .saved import runs, study_runs
from .saved.resume import sha256_of
from .settings import options, studies
from .settings.drawn import Changes, Draws
from .settings.project_decl import ProjectDecl
from .settings.ranges import uniforms
from .settings.studies import BASE, Study
from .steps.steps import ModelStep
from .study_results import runs_needed
from .world.catalog import SKIMS_OPTION, SkimCatalog, build_catalog, held_skims, store_folders

FIRST = study_runs.run_name(BASE, 0)
AGAIN = f"{BASE}_again"
# options that the results do not depend on (the skims have a digest of their own)
_NO_MATTER = (options.KERNELS_OPTION, options.REASONS_OPTION, options.STATE_OPTION, SKIMS_OPTION)


@dataclass(frozen=True)
class Planned:
    """One run of a study."""

    name: str
    scenario: str  # BASE: the project without one
    draw: int  # 0: nothing is drawn
    files: dict[str, str]  # the scenario file and the CSVs beside it, by name; none for base_000
    digest: str  # of what they say

    def write(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in self.files.items():
            (folder / name).write_text(text, encoding="utf-8")


@dataclass
class Plan:
    """A study in its project: what varies, what is drawn, and the runs."""

    study: Study
    decl: ProjectDecl
    given: dict  # --option
    folder: Path
    changes: dict[str, Changes]  # of each scenario, BASE first
    draws: Sequence[Draws]
    skims: dict[str, str | None]  # scenario -> the digest of its skim store
    tables: dict[Path, str]  # the coefficient files that the draws change rows of, and their digests

    @classmethod
    def of(cls, project: str, name: str, flow: str | None, given: dict, runs_: int | None, make_skims: bool) -> Plan:
        """The study `name` of a project. runs_: --runs, instead of the file's. make_skims: convert the project's matrices
        into its skim store first when that is still to do; without it such skims are not checked."""
        decl = ProjectDecl.load(project, flow=flow)
        study = studies.read(decl.chain, name)
        if runs_ is not None:
            study = replace(study, runs=studies.whole(runs_, "--runs"))
        options.check(given, decl, "--option")
        for entry in study.varied:
            if entry.heading == studies.OPTIONS and entry.what in given:
                raise SpecError(f"--option {entry.what}: the study draws it for every run ({entry.where})")
        changes, digests = {}, {}
        for scenario in (BASE, *study.scenarios):
            of = decl if scenario == BASE else ProjectDecl.load(project, flow=flow, scenario=scenario)
            names, digests[scenario] = _skims(of, given, make_skims)
            changes[scenario] = Changes.of(study, of, names)
        u = uniforms(study.runs, len(study.inputs), decl.seed)
        columns = [r.drawn(u[:, j]) for j, r in enumerate(study.inputs.values())]
        draws = [dict(zip(study.inputs, row)) for row in zip(*columns)]
        files = [decl.load_package(package).find(file) for package, file in set(changes[BASE].places.values())]
        tables = {f: sha256_of(f) for f in files if f is not None}
        return cls(study, decl, given, folder_of(decl, name), changes, draws, digests, tables)

    @cached_property
    def runs(self) -> list[Planned]:
        """Every run, in the order they are made: a run that has its pair beside it says more than one that has not."""
        out = [Planned(FIRST, BASE, 0, {}, "")]
        if _starts_warm(self.decl):
            said = f"the project as it is, from where {FIRST} ended"
            out.append(Planned(AGAIN, BASE, 0, *self.changes[BASE].files(None, AGAIN, said)))
        for draw in range(self.study.runs + 1):
            for scenario, of in self.changes.items():
                if (scenario, draw) == (BASE, 0):
                    continue
                drawn = f"draw {draw} of the study {self.study.name}" if draw else "nothing drawn"
                said = drawn if scenario == BASE else f"{scenario}, {drawn}"
                name = study_runs.run_name(scenario, draw)
                files, digest = of.files(self.draws[draw - 1] if draw else None, name, said)
                out.append(Planned(name, scenario, draw, files, digest))
        return out

    @property
    def settings(self) -> dict:
        """What study.json says of the study: with the runs' digests, all that decides its results but the project."""
        base = self.changes[BASE]
        given = {**self.decl.options, **self.given}
        return {
            "description": self.study.description,
            "wanted": [run.name for run in self.runs],
            "scenarios": list(self.study.scenarios),
            "vary": {i: f"{base.said(i)}, {r.said}" for i, r in self.study.inputs.items()},
            "keep": self.study.keep,
            "seed": self.decl.seed,
            "flow": self.decl.flow,
            "options": {k: str(v) for k, v in given.items() if k not in _NO_MATTER},
            "skims": self.skims,
            "summaries": _summaries_digest(self.decl),
        }

    def edited(self) -> list[str]:
        """The files of `tables` that were edited since. A drawn run says that its rows of them are others anyway, so its
        record can't tell."""
        return [f.name for f, digest in self.tables.items() if not f.is_file() or sha256_of(f) != digest]

    def lint(self) -> list[str]:
        """Refuse the study when lint finds a problem in the project, or in a scenario with the first draw. Returns what
        its author may not have meant: the entries that nothing in the run reads."""
        notes: list[str] = []
        with tempfile.TemporaryDirectory(prefix="choicegraph-study-") as scratch:
            for run in [self.runs[0], *(r for r in self.runs if r.draw == 1)]:
                run.write(Path(scratch))
                scenario = Path(scratch) / f"{run.name}.yaml" if run.files else None
                graph = describe(self.decl.root, None, self.given or None, flow=self.decl.flow, scenario=scenario)
                if graph.problems:
                    which = f"{run.scenario} with the first draw" if run.draw else "the project"
                    problems = [p.replace(f"{scratch}/", "") for p in graph.problems]
                    raise NotRun(f"lint found problems in {which}, so nothing was run:", problems)
                if not run.draw:
                    notes = self.changes[BASE].against(graph)
        return notes

    def lines(self) -> list[str]:
        """The study in words."""
        study, base = self.study, self.changes[BASE]
        rows = [("varies", "in the project", "drawn")]
        rows += [(name, base.said(name), range_.said) for name, range_ in study.inputs.items()]
        width = [max(len(row[i]) for row in rows) for i in range(2)]
        with_ = f", for the project and for {', '.join(study.scenarios)}" if study.scenarios else ""
        draws = f"{study.runs} draw{'s' if study.runs > 1 else ''}"
        notes = [note for of in self.changes.values() for note in of.notes(self.draws)]
        need = runs_needed({i: np.asarray([draw[i] for draw in self.draws]) for i in study.inputs})
        if study.runs < need:
            notes.append(f"it takes {need} draws or more to say which input moves a result most")
        return [
            f"study {study.name}{f': {study.description}' if study.description else ''}",
            *(f"  {a.ljust(width[0])}  {b.ljust(width[1])}  {c}" for a, b, c in rows),
            f"{draws}{with_}: {len(self.runs)} runs, saved to {self.folder}",
            *(f"note: {note}" for note in notes),
        ]


def folder_of(decl: ProjectDecl, study: str) -> Path:
    """runs/NAME; runs/NAME.FLOW for a flow that is not the project's default."""
    return runs.run_folder(decl.root, study if runs.default_name(decl) == runs.DEFAULT_NAME else f"{study}.{decl.flow}")


def _starts_warm(decl: ProjectDecl) -> bool:
    """Whether a run starts from what the first one ended on: the road times of a loop, or shadow prices."""
    steps = (step for name in decl.packages for step in decl.load_package(name).steps)
    return has_loop(decl) or any(
        isinstance(step, ModelStep) and getattr(step.load(), "shadow_pricing", None) is not None for step in steps
    )


def _skims(decl: ProjectDecl, given: dict, make: bool) -> tuple[set[str] | None, str | None]:
    """The names of the skims that the runs read, and the digest of their store; None for a store that is not made."""
    given = {**decl.options, **given}
    catalog: SkimCatalog = build_catalog(decl.skims, decl.root, given)
    if make:
        catalog.build_stores()
    folders = store_folders(decl.skims, decl.root, given)
    if not folders or not all((f / "manifest.json").is_file() for f in folders):
        return None, None
    return held_skims(folders), catalog.digest()


def _summaries_digest(decl: ProjectDecl) -> str:
    """What the summaries of the project say, and the Python files of those that are functions: `choicegraph status` tells
    what changes a choice, and a summary changes none."""
    said = hashlib.sha256()
    for name in decl.packages:
        pkg = decl.load_package(name)
        for summary in pkg.summaries.values():
            said.update(repr(summary).encode())
            if summary.function is not None:
                file = pkg.find(f"{summary.function.rpartition('.')[0]}.py")
                said.update(b"" if file is None else file.read_bytes())
    return said.hexdigest()[:12]
