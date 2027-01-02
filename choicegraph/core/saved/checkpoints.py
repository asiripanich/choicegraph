"""Checkpoints written while a run goes, to carry on from later (Project.resume).

    choicegraph run examples/mtc/loop --out runs/base --checkpoint all
    choicegraph run --from runs/base --resume-after tour_mode --out runs/what_if

After each wanted step the run saves itself to `<run>/state/checkpoints/<n>_<package>_<step>/`,
the folder a run_until(save=) makes, which resume reads. A table the step did not replace is
not written again: its file is a hard link to the same file of the checkpoint before (a copy
where the disk cannot link), so a checkpoint costs the disk of what the step changed, and
deleting an older checkpoint never harms a newer one. The choice log's partitions are linked
the same way. What is written afresh each time: the small tables, the time windows and chains
of scheduling models, the matrices of od_matrices steps, the columns python steps attached, and any table a step
replaced (a table is one file, so a step that adds a column to persons writes persons again).

What the steps wrote under outputs/ is copied into the checkpoint; a file that is as it was at the checkpoint before
is a link to the copy there.

A checkpoint is not made inside a loop, nor after the last step of the run (that is the finished run).
checkpoint.json in each folder says what the step wrote and what it linked.

A run in blocks makes them too: each process saves its share after the wanted steps (`Writer.share`), and the hub puts the
shares in one folder (core.parallel.block_checkpoints).

project.yaml:   save: {checkpoints: all}          # or stages (after each stage), none, or [tour_mode, travel.accessibility]
                save: {checkpoints: {steps: all, keep: latest}}
"""

from __future__ import annotations

import contextlib
import filecmp
import json
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..._closest_name import near
from ...errors import SpecError
from ..settings.save import Checkpoint
from ..tables.join_parquet import link_file
from ..world.run_folder_layout import OUTPUTS, Layout
from . import run_state, runs

if TYPE_CHECKING:
    from ..project import Project


@dataclass(frozen=True)
class Under:
    """What a run that carries on from a checkpoint of another run is, where it is not the rest of that run: a pass of a
    calibration, whose rows change only files that steps after the checkpoint read (core.calibration.calibrate), or a run of
    its own that takes the steps before the checkpoint from there (core.reused_steps), which has options."""

    scenario: str | None
    options: dict[str, Any] | None = None  # those it was given; None: as that run's
    base: str | Path | None = None  # the run that --base gave

    @property
    def own(self) -> Under | None:
        """It, when it is a run of its own."""
        return None if self.options is None else self


class Reuse:
    """The files of the checkpoint before, so a save links the ones that did not change."""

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

    def file(self, path: Path, relative: Path, target: Path) -> None:
        """Copy a file a step wrote to target, or link the copy of the checkpoint before when it holds the same bytes.
        The file itself is never linked: a step that writes it again would change the checkpoint."""
        old = None if self.folder is None else self.folder / relative
        filecmp.clear_cache()  # it knows files by size and time, which those that two steps copy there may share
        if old is not None and old.exists() and filecmp.cmp(old, path, shallow=False):
            link_file(old, target)
        else:
            shutil.copy2(path, target)


def copy_outputs(run: Path, folder: Path, reuse: Reuse | None = None) -> None:
    """Copy what a run's steps wrote under outputs/ so far to the same place in `folder`."""
    kept = reuse or Reuse()

    def copy(src: str, dst: str) -> None:
        kept.file(Path(src), Path(src).relative_to(run), Path(dst))

    here = folder.resolve()

    def itself(parent: str, names: list[str]) -> list[str]:  # `folder` may be among the outputs
        return [n for n in names if Path(parent, n).resolve() == here]

    if (run / OUTPUTS).is_dir() and run.resolve() != here:
        shutil.copytree(run / OUTPUTS, folder / OUTPUTS, ignore=itself, copy_function=copy, dirs_exist_ok=True)


class Writer:
    """Saves the checkpoints of one project, where and after the steps that `to` says."""

    def __init__(self, project: Project) -> None:
        self.project, self.root, self.spec = project, Path(), Checkpoint()
        self.steps: set[tuple[str, int]] = set()  # (package, index); none: every step
        self.reuse = Reuse()
        self.made: list[Path] = []  # the checkpoints this run made and keeps
        self.seq = 0
        # of a process of a run in blocks: where it saves its share before a step, by the step's position in the plan
        self.shares: Mapping[int, Path] = {}
        self.whole = False  # and whether what it writes under its run_dir is the run's
        self.skipped: dict[int, dict[int, float]] = {}  # the households skipped so far, with their weights, at each

    def share(self, places: Mapping[int, Path], whole: bool) -> None:
        """Save this process's share of the run before the steps at these positions of the plan, each in its folder. whole:
        it is the process that writes the run's own files, which it leaves beside its share as they are then."""
        self.shares, self.whole = places, whole

    def to(self, root: Path, spec: Checkpoint) -> None:
        """Save into `root` from here on, after the steps of `spec`. What an earlier run left there goes when the first of
        this one's is written."""
        project = self.project
        if not spec.on:
            self.spec, self.reuse = spec, Reuse()  # which holds the tables of the last one
            return
        if not project._save_state:
            raise SpecError("checkpoints need the tables and the choices, so not save: {state: false}")
        if project._saved_run is not None and project._saved_run.resolve() in folders_in(root.resolve()):
            raise SpecError(
                f"{root} holds the checkpoint that this run carries on from, which its own would replace: save them "
                "to another folder"
            )
        self.steps = {project._in_run(name, "checkpoint") for name in spec.names}
        if spec.steps == "stages":
            self.steps = {project.plan.steps[k] for k in project.plan.stage_ends()}
        self.root, self.spec = root.resolve(), spec

    def after(self, plan, done: int) -> Path | None:
        """Called when the first `done` steps of `plan` have run: the run's, or a package's own, the steps of
        which stand where the run puts them."""
        if (share := self.shares.get(done)) is not None:
            self.skipped[done] = self.project._skip.households
            reuse = self.reuse
            self.project._save_share(share, done, reuse)
            if self.whole:
                copy_outputs(self.project.run_dir, share.parent / "whole", reuse)
                run_state.link_skims(self.project.world.skim_catalog.version_records(), share.parent / "whole")
                (share.parent / "whole").mkdir(exist_ok=True)
            self.reuse = reuse.next(share)
        if not self.spec.on:
            return None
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
        self.seq += 1
        folder = self.root / f"{self.seq:03d}_{pkg}_{label}"
        reuse = self.reuse
        project._save_stopped(folder, done, reuse)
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
            ),
            encoding="utf-8",
        )
        self.reuse = reuse.next(folder)
        self.made = [*(self.made if self.spec.keep == "all" else ()), folder]
        for old in folders_in(self.root):
            if old not in self.made:
                with contextlib.suppress(OSError):  # a file in use must not stop the run
                    runs.clear(old)  # what newer folders share is theirs too (hard links)
        return folder


def folders_in(root: Path) -> list[Path]:
    """The checkpoints that are in `root`, in the order they were made."""
    return [m.parent for m in sorted(root.glob("*/checkpoint.json"))]


def checkpoints_of(folder: Path) -> list[tuple[Path, dict]]:
    """(folder, checkpoint.json) of each checkpoint of a run, in the order they were made."""
    return [(f, json.loads((f / "checkpoint.json").read_bytes())) for f in folders_in(Layout(folder).checkpoints)]


def origin(checkpoint: str | Path) -> dict:
    """What the run.json of a run that goes on from this checkpoint says of it: {run: whose it is (NAME, or NAME/seed_K), after: the
    last step that it holds, as package.step}."""
    meta, folder = runs.read(checkpoint), Path(checkpoint).absolute()
    saved = meta.get("state") or {}
    steps, upto = (saved.get("plan") or {}).get("steps") or [], saved.get("upto")
    of = next(
        (f for f in folder.parents if Layout(f).checkpoints == folder.parent), None
    )  # none: a checkpoint of --until
    return {
        "run": meta.get("name") if of is None else runs.called(of),
        "after": steps[upto[0] - 1] if upto and 0 < upto[0] <= len(steps) else None,
    }


def find(folder: str | Path, step: str | None = None) -> Path:
    """The checkpoint to resume from: `folder` when it is one; else, in a run's folder, the one made
    after `step`, or the latest when no step is named."""
    folder = Path(folder)
    made = Layout(folder).checkpoints
    if runs.is_run(folder) and not made.exists():  # a checkpoint (or a run with none: resume says so)
        if step is not None:
            if runs.read(folder).get("status") == "checkpoint":
                raise SpecError(f"{folder} is a checkpoint itself; --resume-after chooses among a run's checkpoints")
            raise SpecError(
                f"{folder} has no checkpoints, so there is none after {step!r}: run the project with --checkpoint all, "
                "and a later run can start from any of them"
            )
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
