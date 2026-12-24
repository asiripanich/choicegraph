"""Checkpoints written while a run goes, to carry on from later (Project.resume).

    choicegraph run examples/mtc_small --out runs/base --checkpoint all
    choicegraph run --from runs/base --resume-after tour_mode --out runs/what_if

After each wanted step the run saves itself to `<run>/state/checkpoints/<n>_<package>_<step>/`,
the folder a run_until(save=) makes, which resume reads. A table the step did not replace is
not written again: its file is a hard link to the same file of the checkpoint before (a copy
where the disk cannot link), so a checkpoint costs the disk of what the step changed, and
deleting an older checkpoint never harms a newer one. The choice log's partitions are linked
the same way. What is written afresh each time: the small tables, the time windows and chains
of scheduling models, the columns python steps attached, and any table a step replaced (a
table is one file, so a step that adds a column to persons writes persons again).

A checkpoint is not made inside a loop, nor once a loop has averaged matrices
(they are not saved, so a run could not carry on from there), nor after the last step of the
run (that is the finished run). checkpoint.json in each folder says what the step wrote and
what it linked.

project.yaml:   save: {checkpoints: all}          # or none, or [tour_mode, travel.accessibility]
                save: {checkpoints: {steps: all, keep: latest}}
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .._near import near
from ..errors import SpecError
from .layout import Layout

if TYPE_CHECKING:
    from .project import Project

KEEP = ("all", "latest")


@dataclass(frozen=True)
class Checkpoint:
    """What a run checkpoints: the steps (none, all, or their names) and how many folders are kept."""

    steps: str | tuple[str, ...] = "none"
    keep: str = "all"

    @property
    def on(self) -> bool:
        return self.steps != "none"

    @property
    def names(self) -> tuple[str, ...]:
        """The steps it names, as they were written; all and none name no step."""
        return self.steps if isinstance(self.steps, tuple) else ()


def parse(raw: object, where: str) -> Checkpoint:
    """checkpoints: of save: in project.yaml, or --checkpoint: all, none, a list of steps, or {steps:, keep:}."""
    if raw is None:
        return Checkpoint()
    keep = "all"
    if isinstance(raw, dict):
        if set(raw) - {"steps", "keep"}:
            raise SpecError(f"{where} takes steps: and keep:")
        keep = str(raw.get("keep", "all"))
        raw = raw.get("steps", "none")
    if keep not in KEEP:
        raise SpecError(f"{where} keep: is {' or '.join(KEEP)}, got {keep!r}")
    if isinstance(raw, str):
        if raw in ("all", "none"):
            return Checkpoint(raw, keep)
        raw = [s.strip() for s in raw.split(",") if s.strip()]  # the command line's a,b
    if isinstance(raw, list) and raw and all(isinstance(s, str) for s in raw):
        return Checkpoint(tuple(raw), keep)
    raise SpecError(f"{where} is all, none or a list of step names, got {raw!r}")


def link_file(src: str | Path, dst: str | Path) -> None:
    """dst as the same file as src (a hard link), or a copy where the disk cannot link."""
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


class Reuse:
    """The tables of the checkpoint before, so a save links the ones that were not replaced."""

    def __init__(self, folder: Path | None = None, frames: dict[tuple[str, str], Any] | None = None) -> None:
        self.folder = folder
        self.before = frames or {}
        self.frames: dict[tuple[str, str], Any] = {}
        self.wrote: list[str] = []
        self.linked: list[str] = []

    def next(self, folder: Path) -> "Reuse":
        """What the checkpoint after this one reuses: the tables this one saved, in `folder`."""
        return Reuse(folder, self.frames)

    def table(self, kind: str, name: str, df: Any, path: Path, relative: str) -> None:
        """Write df to path, or link the file of the checkpoint before when df is the very frame it wrote."""
        self.frames[kind, name] = df
        old = None if self.folder is None else self.folder / "world" / relative
        if old is not None and self.before.get((kind, name)) is df and old.exists():
            link_file(old, path)
            self.linked.append(f"{kind}/{name}")
        else:
            df.write_parquet(path)
            self.wrote.append(f"{kind}/{name}")


class Writer:
    """Saves checkpoints for one project, in `root`."""

    def __init__(self, project: Project, root: Path, spec: Checkpoint) -> None:
        if not project._save_state:
            raise SpecError("checkpoints need the tables and the choices, so not save: {state: false}")
        self.project, self.root, self.spec = project, Path(root), spec
        self.steps = {project._in_run(name, "checkpoint") for name in spec.names}  # (package, index); none: every step
        self.reuse = Reuse()
        self.made: list[Path] = []
        self.seq = 0

    def after(self, plan, done: int) -> Path | None:
        """Called when the first `done` steps of `plan` have run: the run's, or a package's own, the steps of
        which stand where the run puts them."""
        project = self.project
        pkg, index = plan.steps[done - 1]
        at = project.plan.position(pkg, index)
        if at is None:
            return None  # a package the run does not run
        done = at + 1
        plan = project.plan
        label = project.declarations.packages[pkg].steps[index].label
        if self.steps and (pkg, index) not in self.steps:
            return None
        if done == len(plan):
            return None  # the run is over: that is the finished run, saved as the run is
        if project._matrices:
            return None  # the loop's averaged matrices are not saved, so a run could not go on from here
        self.seq += 1
        folder = self.root / f"{self.seq:03d}_{pkg}_{label}"
        was, project._upto = project._upto, (done, False)
        reuse = self.reuse
        try:
            project.save(folder, reuse=reuse)
        finally:
            project._upto = was
        (folder / "checkpoint.json").write_text(
            json.dumps(
                {
                    "seq": self.seq,
                    "package": pkg,
                    "step": label,
                    "wrote": reuse.wrote,
                    "linked": reuse.linked,
                },
                indent=1,
            )
        )
        self.reuse = reuse.next(folder)
        if self.spec.keep == "latest":
            for old in self.made:
                shutil.rmtree(old, ignore_errors=True)  # what newer folders share is theirs too (hard links)
            self.made = []
        self.made.append(folder)
        return folder


def checkpoints_of(folder: Path) -> list[tuple[Path, dict]]:
    """(folder, checkpoint.json) of each checkpoint of a run, in the order they were made."""
    return [(m.parent, json.loads(m.read_text())) for m in sorted(Layout(folder).checkpoints.glob("*/checkpoint.json"))]


def find(folder: str | Path, step: str | None = None) -> Path:
    """The checkpoint to resume from: `folder` when it is one; else, in a run's folder, the one made
    after `step`, or the latest when no step is named."""
    folder = Path(folder)
    made = Layout(folder).checkpoints
    if (folder / "run.json").exists() and not made.exists():  # a checkpoint (or a run with none: resume says so)
        if step is not None:
            raise SpecError(f"{folder} is a checkpoint itself; --resume-after chooses among a run's checkpoints")
        return folder
    found = checkpoints_of(folder)
    if not found:
        raise SpecError(f"{folder} has no checkpoints; run with --checkpoint, or save one with --until")
    if step is None:
        return found[-1][0]
    hits = [(f, m) for f, m in found if step in (m["step"], f"{m['package']}.{m['step']}")]
    if not hits:
        have = list(dict.fromkeys(m["step"] for _, m in found))
        raise SpecError(f"{folder} has no checkpoint after {step!r}{near(step, have)}; it has {', '.join(have)}")
    return hits[-1][0]
