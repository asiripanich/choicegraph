"""The steps that a scenario's run takes from another run, in place of running them again.

A scenario changes a cost, a coefficient or a formula. Every step before the first one that reads the change would do again
what it did in the run that the scenario starts from (core.saved.warm_start: the project's own run, that of a scenario it extends, or
the one --base gives). So the run carries on from the latest checkpoint of that run before the first such step:

    runs/base        1 2 3 4 | 5 6 7 | 8 9        | a checkpoint; step 6 reads what the scenario changes
    runs/scenario    taken --+ 5 6 7   8 9        its folder holds the taken choices and tables too, as links

`choicegraph status RUN --scenario NAME` says which steps read a change (core.status). Nobody looks at the answer here, so all
else that decides a run must be as it was too: the inputs, the skims, the project's Python and choicegraph itself
(core.saved.fingerprint). Where one is not, or nobody can say, every step runs, and the run's first line says why.

    found = take(decl, graph, ...)      # Found(taken, why)
"""

from __future__ import annotations

import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..errors import DataError, SpecError
from ..spec_files import reuse_loaded_specs
from .project import Project
from .saved import fingerprint, resume, runs, warm_start
from .saved.checkpoints import Under, checkpoints_of
from .status import checkpoint_before_stale, status

if TYPE_CHECKING:
    from .check.graph import SystemGraph
    from .settings.project_settings import ProjectDecl


UNREADABLE = (SpecError, DataError, OSError, KeyError, Warning)  # of a run that is done without


@dataclass(frozen=True)
class Taken:
    """The steps that a run takes from another one."""

    checkpoint: Path  # of that run, which holds them
    run: str  # as run.json names it (runs/base)
    steps: int
    of: int  # the steps of the whole run
    first: str  # the first that this run runs itself
    under: Under

    def line(self) -> str:
        return f"taking {self.steps} of {self.of} steps from {self.run}, starting at {self.first}"


def take(
    decl: ProjectDecl,
    graph: SystemGraph,
    packages: Sequence[str] | None,
    options: Mapping[str, Any],
    mode: str,
    base: str | Path | None,
    into: Path | None,
    beside: Path | None = None,
) -> tuple[Taken | None, str]:
    """What a run of the scenario of `decl` takes from the run it starts from, or None and why it takes nothing. Of several
    runs that it may start from, the one that has most. graph: `describe` of the project with the scenario; base: --base;
    into: the folder that the run is saved to; beside: the run to take steps from, where that is not the one whose shadow prices
    and road times this one starts from (--steps-from)."""
    probe = Project(decl, list(packages) if packages else None, dict(options), build=False, graph=graph)
    probe.world.skim_catalog.refresh()  # as a run does when it starts, before anything is compared
    under = Under(None if decl.scenario is None else decl.scenario.ref, dict(options), base)
    best, whys = None, []
    with reuse_loaded_specs():
        for parent in warm_start.parents(probe, mode, base, into, beside):
            try:
                found, why = _of(probe, graph, parent, under)
            except UNREADABLE as exc:
                found, why = None, str(exc).splitlines()[0]
            if found is None:
                whys.append(why)
            elif best is None or found.steps > best.steps:
                best = found
    return best, "" if best is not None else whys[0]


def _of(probe: Project, graph: SystemGraph, parent: warm_start.Base, under: Under) -> tuple[Taken | None, str]:
    """What the run takes from this one, or why nothing."""
    if parent.why:
        return None, parent.why
    decl, folder, meta = probe.decl, parent.folder, parent.meta
    named = runs.in_project(folder, decl.root)
    made, saved = checkpoints_of(folder), meta.get("state") or {}
    if not made:
        return None, f"{named} has no checkpoints"
    if (was := meta.get("choicegraph")) != runs.version():
        return None, f"{named} was made with choicegraph {was}, and this is {runs.version()}"
    for layer in parent.over:
        if layer.skims is not None or layer.scaling is not None or layer.inputs:
            return None, f"{layer.label} changes the {'inputs' if layer.inputs else 'skims'}"
    if why := fingerprint.changed(saved, decl, probe.options, probe._logs, probe.world.skim_catalog.digest()):
        return None, f"{why} {named} ran" if why.endswith(" since") else f"{named}: {why}"
    now = status(folder, decl.root, decl.flow, under.scenario, graph, of_scenario=True)
    if now.unseen:
        return None, f"{named} kept no record of {now.unseen}"
    checkpoint = checkpoint_before_stale(folder, now) if now.stale else made[-1][0]
    if checkpoint is None:
        first = now.stale[0]
        return None, f"{named} has no checkpoint before {first.step}, the first step that changes ({first.reason})"
    held = runs.read(checkpoint)
    upto = held["state"]["upto"]
    probe._upto = tuple(upto)
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # other skims, which a person who carries on is only told
        resume.check(probe, held["state"], checkpoint)
    at, total = upto[0], len(probe.plan)
    return Taken(checkpoint, named, at, total, probe._label_at(at), under), ""
