"""The runs of a study, before any is made: the study file read in its project, every number drawn, and the scenario file
of each run. `Plan.of` stops at what can't be drawn, `Plan.check` at what can't run; neither writes to the study's folder.

    scenario      draw 0                     draw 1       draw 2       ...
    the project   base_000, the first run    base_001     base_002
    free_transit  free_transit_000           ..._001      ..._002

Every run but the first starts from the road times and the shadow prices that base_000 ended on. When the project has any,
its results with nothing drawn are those of `base_again`: the project as it is once more, started there like the others.
Without it, how far a loop had still to go would look like the effect of a scenario or of the draws.
"""

from __future__ import annotations

import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path

import numpy as np

from ..errors import SpecError
from ..skimstore import is_store
from .check.graph import describe
from .reporting.colour import mark
from .reporting.text_format import note
from .result_tables.results_only_runs import checked
from .saved import runs, study_runs
from .saved.results import Results
from .saved.resume import sha256_of, summaries_digest
from .saved.study_ranges import runs_needed
from .saved.study_runs import AGAIN, FIRST
from .settings import options, segments, studies
from .settings.project_settings import ProjectDecl
from .settings.segments import Segment
from .settings.studies import BASE, ESTIMATED, Study
from .settings.study_draws import Changes, Draws
from .settings.uncertain_numbers import uniforms
from .start_run import NotRun, refuse_unready, starts_warm
from .tables import constants
from .world.skim_catalog import SKIMS_OPTION, SkimCatalog, build_catalog, held_skims, store_folders

# options that the results do not depend on (the skims have a digest of their own)
_NO_MATTER = (
    options.KERNELS_OPTION,
    options.REASONS_OPTION,
    options.STATE_OPTION,
    options.MARGIN_OPTION,
    SKIMS_OPTION,
)


@dataclass(frozen=True)
class Planned:
    """One run of a study."""

    name: str
    scenario: str  # BASE: the project without one
    draw: int  # 0: nothing is drawn
    files: dict[str, str]  # the scenario file with the CSVs and specs beside it, by name; none for base_000
    digest: str  # of what they say

    def write(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in self.files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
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
    segments: dict[
        str, Segment
    ]  # whose tables every drawn run works out as it ends (core.result_tables.results_only_runs)
    tables: dict[Path, str]  # the coefficient files that the draws change rows of, and their digests
    extends: dict[str, list[str]]  # scenario -> those that it starts from, the nearest first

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
        changes, digests, below = {}, {}, {}
        for scenario in (BASE, *study.scenarios):
            of = decl if scenario == BASE else ProjectDecl.load(project, flow=flow, scenario=scenario)
            if of.scenario is not None:
                below[scenario] = of.scenario.below
            names, digests[scenario] = _skims(of, given, make_skims)
            changes[scenario] = Changes.of(study, of, names)
        u = uniforms(study.runs, len(study.inputs), decl.seed)
        columns = [r.drawn(u[:, j]) for j, r in enumerate(study.inputs.values())]
        estimated = [{ESTIMATED: k} if study.estimations else {} for k in range(1, study.runs + 1)]
        draws = [{**{i: c[k] for i, c in zip(study.inputs, columns)}, **of} for k, of in enumerate(estimated)]
        files = [decl.load_package(package).find(file) for package, file in set(changes[BASE].places.values())]
        tables = {f: sha256_of(f) for f in files if f is not None}
        kept = segments.read(decl.chain)
        return cls(study, decl, given, folder_of(decl, name), changes, draws, digests, kept, tables, below)

    @cached_property
    def runs(self) -> list[Planned]:
        """Every run, in the order they are made: a run that has its pair beside it says more than one that has not."""
        out = [Planned(FIRST, BASE, 0, {}, "")]
        if starts_warm(self.decl):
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
    def varies(self) -> dict[str, str]:
        """How all that varies does, in words."""
        together = {ESTIMATED: "drawn together, by the errors of their fit"} if self.study.estimations else {}
        return {i: r.said for i, r in self.study.inputs.items()} | together

    @property
    def settings(self) -> dict:
        """What study.json says of the study: with the runs' digests, all that decides its results but the project."""
        base = self.changes[BASE]
        given = {**self.decl.options, **self.given}
        return {
            "description": self.study.description,
            "wanted": [run.name for run in self.runs],
            "scenarios": list(self.study.scenarios),
            "starts_from": self.extends,
            "vary": {i: f"{base.said(i)}, {how}" for i, how in self.varies.items()},
            "keep": self.study.keep,
            "seed": self.decl.seed,
            "flow": self.decl.flow,
            "options": {k: str(v) for k, v in given.items() if k not in _NO_MATTER},
            "skims": self.skims,
            "summaries": summaries_digest(self.decl.load_package(name) for name in self.decl.packages),
        }

    def edited(self, first: Results) -> list[str]:
        """What the study's first run read that is not what the draws were made from: the project was edited between."""
        out = [f.name for f, digest in self.tables.items() if not f.is_file() or sha256_of(f) != digest]
        read, said = first.meta["state"], self.settings
        if constants.read(first.folder / runs.CONFIG) != self.decl.constants.values:
            out.append(constants.FILE)
        if first.meta["seed"] != said["seed"]:
            out.append("seed")
        return [*out, *(["the summaries"] if read["summaries"] != said["summaries"] else [])]

    def check(self) -> list[str]:
        """Refuse the study when check finds a problem in the project, in its segments, or in a scenario with the first
        draw. Returns what its author may not have meant: the entries that nothing in the run reads."""
        notes: list[str] = []
        try:
            checked(self.decl, self.decl.declarations(None))
        except SpecError as exc:
            raise NotRun(str(exc)) from None
        with tempfile.TemporaryDirectory(prefix="choicegraph-study-") as scratch:
            for run in [self.runs[0], *(r for r in self.runs if r.draw == 1)]:
                run.write(Path(scratch))
                scenario = Path(scratch) / f"{run.name}.yaml" if run.files else None
                graph = describe(self.decl.root, None, self.given or None, flow=self.decl.flow, scenario=scenario)
                if graph.problems:
                    which = f"{run.scenario} with the first draw" if run.draw else "the project"
                    problems = [p.replace(f"{scratch}/", "") for p in graph.problems]
                    raise NotRun(f"check found problems in {which}, so nothing was run:", problems)
                refuse_unready(graph)
                if not run.draw:
                    notes = self.changes[BASE].against(graph)
        return notes

    def lines(self) -> list[str]:
        """The study in words."""
        study, base = self.study, self.changes[BASE]
        rows = [("varies", "in the project", "drawn")]
        rows += [(name, base.said(name), how) for name, how in self.varies.items()]
        width = [max(len(row[i]) for row in rows) for i in range(2)]
        with_ = f", for the project and for {', '.join(study.scenarios)}" if study.scenarios else ""
        draws = f"{study.runs} draw{'s' if study.runs > 1 else ''}"
        return [
            f"{mark('strong', f'study {study.name}')}{f': {study.description}' if study.description else ''}",
            mark("quiet", "  ".join(["", *(x.ljust(w) for x, w in zip(rows[0], [*width, 0]))])),
            *(f"  {mark('strong', a.ljust(width[0]))}  {b.ljust(width[1])}  {c}" for a, b, c in rows[1:]),
            f"{draws}{with_}: {len(self.runs)} runs, saved to {self.folder}",
            *map(note, self.notes()),
        ]

    def notes(self) -> list[str]:
        """What its author may want to know before it runs."""
        notes = [n for of in self.changes.values() for n in of.notes(self.draws)]
        need = runs_needed({i: np.asarray([draw[i] for draw in self.draws]) for i in self.study.movers})
        if self.study.runs < need:
            notes.append(f"it takes {need} draws or more to say which input moves a result most")
        for name, below in self.extends.items():
            if below and below[0] not in self.changes:
                notes.append(
                    f"{name} starts from {below[0]}, which the study does not run, so its change holds that of {below[0]} "
                    f"too: name {below[0]} under scenarios: to see what {name} itself does"
                )
        return notes


def folder_of(decl: ProjectDecl, study: str) -> Path:
    """runs/NAME; runs/NAME.FLOW for a flow that is not the project's default."""
    return runs.run_folder(decl.root, study if runs.default_name(decl) == runs.DEFAULT_NAME else f"{study}.{decl.flow}")


def held(decl: ProjectDecl) -> set[str] | None:
    """The names of the skims that a run of the project reads; None when their store is not made yet."""
    return _skims(decl, {}, make=False)[0]


def _skims(decl: ProjectDecl, given: dict, make: bool) -> tuple[set[str] | None, str | None]:
    """The names of the skims that the runs read, and the digest of their store; None for a store that is not made."""
    given = {**decl.options, **given}
    catalog: SkimCatalog = build_catalog(decl.skims, decl.root, given)
    if make:
        catalog.build_stores()
    folders = store_folders(decl.skims, decl.root, given)
    if not folders or not all(map(is_store, folders)):
        return None, None
    return held_skims(folders), catalog.digest()
