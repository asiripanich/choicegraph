"""The checkpoints of a run in blocks (core.parallel.blocks): making them as it goes, and carrying on from one.

A checkpoint of a run in one process is what that process holds (core.saved.checkpoints). In blocks no process holds
every household, and nothing is put together to make one: each process saves its own share, and the folder keeps the
shares as they are.

    state/checkpoints/<n>_<package>_<step>/
        run.json, checkpoint.json, steps.csv, skipped_households.parquet, outputs/, state/skims/    the run so far
        saves/0/<process>/      the shared phase: the choices it made
        saves/1/<block>/        the part in blocks after it, and so on
        saves/<last>/<block>/   the phase that the checkpoint is in: the tables of its households as they stand too

A run carries on from it in blocks of any number, as a part of a run starts from what the one before saved, whatever
their number (core.world.block_rows). One process loads every share (`Project.resume`). What stands in a folder is a hard link
to what the phases saved, so that making a checkpoint and starting from one copy no table.

    before the first step   the hub says after which steps there is one (`Places.of`), and in which phase it falls
    a phase                 its processes save their shares in <run>/places/<position>/<process> (checkpoints.Writer.share)
    after the phase         the hub makes the folder of each (`Places.close`), which is there only once it is whole

There is none in or after a loop, nor once a step has left something for the end of the run: trips to add up into
matrices, a file that the blocks write parts of, a step that waits for them all (`Plan.left_from`).
"""

from __future__ import annotations

import contextlib
import json
import shutil
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl

from ...compact_columns import WEIGHT
from ...machine.files import insist
from ..choices.skip_households import skipped_share
from ..packages.declarations import HOUSEHOLDS
from ..reporting.progress import saved_steps, taken_steps
from ..saved import checkpoints, run_state, runs
from ..settings.save import Checkpoint
from ..steps.block_processes import Carried
from ..tables.join_parquet import link_file
from ..world.choice_log import ChoiceLog
from ..world.run_folder_layout import SAVES, SKIMS, Layout, phases_of
from .join_block_saves import read_skipped, read_steps

if TYPE_CHECKING:
    from .block_plan import Plan

LOGGED = ("log", "steps.csv", "skipped_households.parquet")  # what a phase leaves that later ones do not hold
HELD = (*LOGGED, "world", "state", "shadow_prices")  # and what its households are loaded from


def _link(save: Path, to: Path, root: Path, held: bool, called: Path) -> None:
    """The save at another place, its files the same ones. held: the tables too, and not the keys of its households alone.
    called: where the folder will be, for what run.json says of the project's."""
    to.mkdir(parents=True)
    for name in HELD if held else LOGGED:
        if (save / name).is_dir():
            shutil.copytree(save / name, to / name, copy_function=link_file)
        elif (save / name).exists():
            link_file(save / name, to / name)
    households = f"world/entity/{HOUSEHOLDS}.parquet"
    if not held:  # which says whose choices it has
        (to / households).parent.mkdir(parents=True)
        link_file(save / households, to / households)
    runs.put(to / "run.json", {**runs.read(save), "project": runs.project_ref(root, called)})


def _link_all(phases: Sequence[Sequence[Path]], to: Path, root: Path, called: Path) -> list[list[Path]]:
    """The saves of every phase, of which the last holds the households, in `to`."""
    for k, saves in enumerate(phases):
        for rank, save in enumerate(saves):
            _link(save, to / str(k) / str(rank), root, k == len(phases) - 1, called / str(k) / str(rank))
    return [[to / str(k) / str(rank) for rank in range(len(saves))] for k, saves in enumerate(phases)]


# --------------------------------------------------------------------------- making them
def wanted(spec: Checkpoint, plan: Plan) -> list[int]:
    """The positions after which a checkpoint is asked for, of those that the plan can have one at."""
    if not spec.on:
        return []
    ends = plan.graph.plan.stage_ends() if spec.steps == "stages" else range(len(plan.steps))
    named = lambda step: not spec.names or bool({step.label, str(step)}.intersection(spec.names))
    return [p for p in plan.places() if p - 1 in ends and named(plan.steps[p - 1])]


@dataclass
class Places:
    """The checkpoints that a run in blocks makes."""

    root: Path  # the project
    run: Path  # its folder
    name: str  # in run.json
    spec: Checkpoint
    at: Mapping[int, tuple[str, str]]  # the position of the step after each -> (package, label) of the one it is after
    folders: Mapping[int, Path]
    made: list[Path] = field(default_factory=list)
    reuse: checkpoints.Reuse = field(default_factory=checkpoints.Reuse)  # the outputs of the one before

    @classmethod
    def of(cls, root: Path, run: Path, name: str, plan: Plan, spec: Checkpoint, wanted: Iterable[int]) -> Places:
        """wanted: the positions that `spec` names, of those the plan can have one at (`Plan.places`)."""
        at = {p: (plan.steps[p - 1].package, plan.steps[p - 1].label) for p in sorted(wanted)}
        where = Layout(run).checkpoints
        folders = {p: where / f"{k:03d}_{pkg}_{label}" for k, (p, (pkg, label)) in enumerate(at.items(), 1)}
        return cls(root, run, name, spec, at, folders)

    def within(self, first: int, stop: int) -> tuple[int, ...]:
        """Those in a phase of the steps from position first up to stop. With keep: latest only its last: one is whole when
        every block has saved its share, and then the last of them is too."""
        here = tuple(p for p in self.at if first < p <= stop)
        return here[-1:] if self.spec.keep == "latest" else here

    def close(
        self,
        places: Iterable[int],
        stop: int,
        before: Sequence[Sequence[Path]],
        saves: Sequence[Path],
        skipped: Mapping[int, Mapping[int, float]],
        carried: Carried,
    ) -> None:
        """Make the folders of the checkpoints at `places`, whose phase, up to position stop, has ended. before: the saves
        of the phases before it; saves: its own, which are the shares of the checkpoint at its end. skipped: the households
        that were skipped by each. carried: what the phase leaves the next."""
        for p in places:
            where, folder = self.run / "places" / str(p), self.folders[p]
            whole = where / "whole"  # what one process that held every household left in it (checkpoints.Writer.share)
            if not whole.is_dir():
                whole.mkdir(parents=True)
                checkpoints.copy_outputs(self.run, whole, self.reuse)
                run_state.link_skims(carried.versions, whole)
            shares = list(saves) if p == stop else [where / str(rank) for rank in range(len(saves))]
            self._put_together(p, whole, [*before, shares], skipped.get(p, carried.skipped), carried.skip_total)
            old = self.made if self.spec.keep == "latest" else []
            if not self.made:
                old = checkpoints.folders_in(folder.parent)  # of the run that was here
            folder.parent.mkdir(parents=True, exist_ok=True)
            for gone in old:
                with contextlib.suppress(OSError):  # a file in use must not stop the run
                    runs.clear(gone)
            insist(partial(whole.rename, folder), whole)
            shutil.rmtree(where, ignore_errors=True)
            self.reuse = self.reuse.next(folder)
            self.made = [*(() if self.spec.keep == "latest" else self.made), folder]

    def _put_together(
        self, p: int, whole: Path, phases: Sequence[Sequence[Path]], skipped: Mapping[int, float], total: float
    ) -> None:
        """Fill the folder with the shares of the households, and what it says of them together."""
        folder, where = self.folders[p], Layout(whole, flat=True)
        saves = _link_all(phases, whole / SAVES, self.root, folder / SAVES)[-1]
        metas = [runs.read(save) for save in saves]
        homes = [pl.scan_parquet(s / f"world/entity/{HOUSEHOLDS}.parquet").select(pl.len()) for s in saves]
        if gone := read_skipped([save for phase in phases for save in phase]):
            pl.concat(gone).write_parquet(where.skipped)
        if (prices := Layout(saves[0], flat=True).shadow).is_dir():
            shutil.copytree(prices, where.shadow, copy_function=link_file)
        steps = pl.concat([read_steps(list(phase)) for phase in phases])
        if steps.height:
            steps.write_csv(where.steps)
        first = metas[0]["state"]
        versions = [{**v, "folder": f"{SKIMS}/{Path(v['folder']).name}"} for v in first["skim_versions"]]
        meta = {
            **metas[0],
            "name": self.name,
            "status": "checkpoint",
            "saved_run": True,
            "views": run_state.views(metas),
            "skipped": skipped_share(skipped, total),
            "households": sum(df.item() for df in pl.collect_all(homes)) + len(skipped),
            "project": runs.project_ref(self.root, folder),
            "state": {**first, "skim_versions": versions},
        }
        runs.put(whole / "run.json", meta)
        package, label = self.at[p]
        said = {"seq": list(self.at).index(p) + 1, "package": package, "step": label}
        said["phases"] = [len(phase) for phase in phases]  # how many processes each ran on
        (whole / "checkpoint.json").write_text(json.dumps(said, indent=1), encoding="utf-8")


# --------------------------------------------------------------------------- carrying on from one
@dataclass(frozen=True)
class Before:
    """What a run in blocks takes over from the checkpoint that it carries on from."""

    checkpoint: Path
    position: int  # in the plan, of the step that it starts at
    phases: list[list[Path]]  # the saves of the phases that are over, in the run's own folder
    carried: Carried
    rows: int  # the choices that are made


def carry_on(checkpoint: Path, run: Path, root: Path, divided: Collection[str]) -> Before:
    """Take a checkpoint over into the folder of the run that starts from it, which stays as it is. It is one that a run in
    blocks made, or one process, whose save is then the only one of the only phase. divided: the tables that blocks divide;
    every process has the choices of the others."""
    meta, here = runs.read(checkpoint), Layout.of(checkpoint)
    said = meta["state"]
    phases = _link_all(phases_of(checkpoint) or [[checkpoint]], run / "carried", root, run / "carried")
    checkpoints.copy_outputs(checkpoint, run)
    versions = [{**v, "folder": str(runs.absolute(v["folder"], checkpoint))} for v in said["skim_versions"]]
    total, skipped = meta["skipped"].get("total"), {}
    if total is None:
        total = sum(_weight(save) for save in phases[-1])
    if here.skipped.exists():  # as Skipper.read has them
        gone = pl.read_parquet(here.skipped)["household"].unique().to_list()
        skipped = dict.fromkeys(gone, meta["skipped"]["share"] * total / len(gone))
    for save in (save for saves in phases for save in saves):  # an own file: the one there is the checkpoint's too
        steps = taken_steps(saved_steps(Layout.of(save).steps), checkpoints.origin(checkpoint)["run"])
        Layout.of(save).steps.unlink(missing_ok=True)
        steps.write_csv(Layout.of(save).steps)
    logs = [(ChoiceLog.load(Layout.of(save).log), rank) for saves in phases for rank, save in enumerate(saves)]
    rows = sum(log._own_rows(divided if rank else None) for log, rank in logs)
    return Before(
        checkpoint, said["upto"][0], phases, Carried(total, skipped, run_state.link_skims(versions, run)), rows
    )


def _weight(save: Path) -> float:
    """What the households of a save weigh (`Skipper.total`)."""
    table = pl.scan_parquet(save / f"world/entity/{HOUSEHOLDS}.parquet")
    weighs = pl.col(WEIGHT).sum() if WEIGHT in table.collect_schema() else pl.len()
    return float(table.select(weighs).collect().item())
