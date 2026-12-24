"""The combine phase of a run in blocks (core.blocks): the whole region, from the blocks' saves.

    merge         the tables, the log and the state of the blocks' saves stacked file by file (core.merge)
    sums          what each block added up for its own households: the trip matrices, added in block order
    once          the python steps that change nothing in the world, put off until now
    tables        the files the steps that write tables left in each block, one block after another
    results       the summaries: those each block added up for its households (`write_sums`) put together, the others
                  from the columns they read

No household table is held whole: the saved run is read with only the tables and columns that the steps put off and
the summaries that the blocks could not add up read (`needed`).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Sequence

import polars as pl

from . import resume, runs
from .blocks import BLOCKS, COMBINE, Plan, block_folder, shared_folders
from .decl import Declarations, StepDecl
from .layout import Layout
from .options import STATE_OPTION
from .merge import merge, merge_skipped, merge_steps, read_steps
from .reasons import partitioned_entities
from .store import World
from .summaries import Summary, merged, partial, whole_region
from .progress import Tell
from .team import LOG, Job

if TYPE_CHECKING:
    from .project import Project


def blockwise(s: Summary, decl: Declarations, partitioned: frozenset[str]) -> bool:
    """Whether each block adds up its share of summary `s` (`write_sums`), for the combine phase to put together."""
    return s.kind != "python" and s.table in partitioned and whole_region(s, decl, partitioned) is None


def write_sums(project: Project, folder: Path) -> None:
    """A block's share of every summary blocks add up, of the packages it ran: sums/summaries/<package>/<name>.parquet
    in its save `folder`, from its own households' rows."""
    decl = project.declarations
    partitioned = partitioned_entities(decl)
    skims = project.world.current_skims()
    for name in project._ran:
        pkg = decl.packages[name]
        for s in pkg.summaries.values():
            if blockwise(s, decl, partitioned) and s.table is not None:
                out = _sums_file(folder, name, s.name)
                out.parent.mkdir(parents=True, exist_ok=True)
                rows = project._summary_table(s, s.table)
                partial(s, rows, skims, f"{name}.summaries.{s.name}", decl.constants).write_parquet(out)


def read_sums(decl: Declarations, packages: list[str], saves: list[Path]) -> dict[str, dict[str, pl.DataFrame]]:
    """package -> name -> the summary, put together from what every block added up. A summary a block did not add up
    (its package ran in no block) is left out, for the combine phase to work out from the columns it reads."""
    partitioned = partitioned_entities(decl)
    out: dict[str, dict[str, pl.DataFrame]] = {}
    for name in packages:
        for s in decl.packages[name].summaries.values():
            files = [_sums_file(p, name, s.name) for p in saves]
            if saves and blockwise(s, decl, partitioned) and all(f.exists() for f in files):
                out.setdefault(name, {})[s.name] = merged(s, [pl.read_parquet(f) for f in files])
    return out


def _sums_file(save: Path, package: str, name: str) -> Path:
    return Path(save) / "sums" / "summaries" / package / f"{name}.parquet"


def needed(
    decl: Declarations,
    packages: list[str],
    done: dict[str, dict[str, pl.DataFrame]] | None = None,
    steps: Sequence[StepDecl] = (),
) -> dict[str, set[str] | None]:
    """The tables and columns the combine phase reads. A summary names the columns it reads (and, of a derived column, the
    columns that is worked out from); a python summary that names a table alone reads it whole, with the columns every
    derived column of it is worked out from. done: the summaries the blocks added up
    (`read_sums`), which read nothing here. steps: those put off to this phase, which read each of their tables whole."""
    world = World(decl)
    want: dict[str, set[str] | None] = {}

    def reads(entity: str, c: str) -> None:
        """What derived column `c` of `entity` is worked out from."""
        for r in world._derived_reads(entity, c):
            if r.startswith("rows:"):
                add(r[5:], set())
            elif r.startswith("link:"):
                add(r[5:].partition(".")[0], set())  # the table that holds the link: its links come with it
            else:
                ent, _, col = r.partition(".")
                add(ent, {col})

    def add(entity: str, columns: set[str] | None) -> None:
        if columns is None:
            if entity in want and want[entity] is None:
                return
            want[entity] = None
            for c in decl.entities[entity].derived:  # a whole table: every derived column too, and what it reads
                reads(entity, c)
            return
        have = want.setdefault(entity, set())
        if have is None:
            return
        for c in columns:
            if c in decl.entities[entity].derived:
                reads(entity, c)
            else:
                have.add(c)

    for step in steps:
        for t in step.contract(decl)[0].reads:
            if t in decl.entities:
                add(t, None)
    for name in packages:
        for s in decl.packages[name].summaries.values():
            if s.name in (done or {}).get(name, {}):
                continue
            if s.kind == "python":
                for t in s.tables():
                    add(t, s.wanted(t))
            elif s.table in decl.entities:
                add(s.table, set(s.columns()))
    return want


def finish(
    folder: Path,
    job: Job,
    plan: Plan,
    first: dict,
    results: list[dict],
    saving: bool,
    *,
    before: list[Path] | None = None,
    saves: list[Path] | None = None,
    looped=None,
    tell: Tell | None = None,
) -> dict:
    """Put the saves together in `folder` (the saved run when --out gave one), then do what blocks left for
    the whole. Returns the memory this process held at its peak.
    before, saves: the saves whose choices were made before the blocks began, and the blocks' own saves; a run
    in blocks has the shared phase's save and the blocks' saves. looped: what a loop that ran in passes left (core.passes).
    tell: called with the steps run here as they go (core.board)."""
    from .runlog import phase

    with phase("combine phase", job.extra.get(LOG), tell):
        return _finish(folder, job, plan, first, results, saving, before=before, saves=saves, looped=looped)


def _finish(
    folder: Path,
    job: Job,
    plan: Plan,
    first: dict,
    results: list[dict],
    saving: bool,
    *,
    before: list[Path] | None,
    saves: list[Path] | None,
    looped,
) -> dict:
    from .progress import memory
    from .project import Project
    from .project_decl import ProjectDecl

    decl = ProjectDecl.load(job.project, flow=job.flow, scenario=job.scenario, seed=job.seed)
    declarations = decl.declarations(job.packages)
    save_state = decl.save.keeps_state(job.extra["options"].get(STATE_OPTION))  # as the user set it, not as blocks ran
    firsts = shared_folders(folder, int(job.extra.get("shared_procs", 1)))  # the shared phase's saves: one, or one each
    shared = firsts[0]
    if saves is None:
        saves = [block_folder(folder, r) / "save" for r in range(len(results))]
    before = firsts if before is None else before
    run_dir = folder if saving else None
    if saving:
        meta = merge(saves, folder, declarations, partitioned_entities(declarations), before=before)
        if looped is None:
            merge_skipped([*firsts, *saves], folder)
            _steps(firsts, saves, folder)
            skipped = first["skipped"]["households"] + sum(r["skipped"]["households"] for r in results)
        else:
            _looped_files(looped, meta, folder)
            skipped = len(looped.skipped_ids)
        meta["skipped"] = {
            "households": skipped,
            "share": skipped / first["skip_total"] if first["skip_total"] else 0.0,
        }
        meta["project"] = runs.project_ref(decl.root, folder)  # the first block's was written for its own folder
        if not (folder / runs.CONFIG).exists():
            runs.write_config(decl, folder)
        meta["name"] = job.extra.get("name", job.run_id)
        warm = job.extra.get("warm")
        meta["warm_start"] = None if warm is None else warm.record()  # where a scenario's loop started (core.warm)
        meta["status"] = "checkpoint"  # the caller marks it finished once the run is whole
        meta["saved_run"] = True  # until the project is loaded to work out its summaries
        (folder / "run.json").write_text(json.dumps(meta, indent=1, default=str))
        base = folder
        sums = read_sums(declarations, job.packages or decl.packages, saves)
        later = [declarations.packages[p.package].steps[p.index] for p in plan.in_phase(COMBINE)]
        only = needed(declarations, job.packages or decl.packages, sums, later)
    else:
        base, only, sums = shared, {}, {}
    project = Project._load(base, only=only, run_dir=run_dir)
    project._save_state = save_state
    if not saving:  # the shared phase's save was a checkpoint: it has run nothing of what is left
        project._upto = None
    loaded = project.declarations  # the steps of the project that runs them (a step is found by identity)
    if looped is not None:
        assert plan.loop is not None  # `looped` is what a loop in passes leaves
        # no block ran the once-steps: the packages and steps as a run on one process has them
        tables_only = [name for name in project.packages if not loaded.packages[name].steps]
        project._ran = list(dict.fromkeys([*tables_only, *(name for name, _ in project.plan.steps)]))
        project._made.update(looped.made)
        project._matrices.update(looped.averages)  # what the loop's last pass left for the steps that read it
        for row in looped.rows:
            project.log._record_loop(run=project.run_id, loop=plan.loop.name, **row)
        for average in looped.averages.values():
            project.log._record_demand(project.run_id, average)
    for planned in plan.in_phase(BLOCKS):
        if plan.loop is not None and plan.loop.holds(planned.position):
            continue  # the loop's sums were added up, pass by pass, by the process that ran its once-steps
        loaded.packages[planned.package].steps[planned.index].sum_blocks(project, saves)
    for planned in plan.in_phase(COMBINE):
        pkg = loaded.packages[planned.package]
        with project.progress.step(pkg, planned.index):
            project._run_once(pkg, pkg.steps[planned.index], job.mode)
    if saving:
        for planned in plan.in_phase(BLOCKS):
            step = loaded.packages[planned.package].steps[planned.index]
            step.join_blocks(saves, folder, partitioned_entities(declarations))
        project._write_results(folder, sums)
        if looped is not None:
            told = resume.record(project)
            meta["state"].update(ran=project._ran, **{k: told[k] for k in ("reads", "settings", "constants")})
        meta["saved_run"] = save_state
        (folder / "run.json").write_text(json.dumps(meta, indent=1, default=str))
    peak = memory().peak
    del project
    if saving:
        for name in ("blocks", "shared", "passes", "tail"):
            shutil.rmtree(folder / name, ignore_errors=True)
        if not save_state:  # as a run on one process leaves it: the small tables only
            here = Layout(folder)
            shutil.rmtree(here.world, ignore_errors=True)
            for kind in ("choices", "reasons"):
                shutil.rmtree(here.log / kind, ignore_errors=True)
            (here.log / "models.json").unlink(missing_ok=True)
    return {"peak": peak}


def _looped_files(looped, meta: dict, folder: Path) -> None:
    """What the passes of a loop kept for the saved run: the households skipped, the rows of every step, and the skim
    versions the last pass left (in the run's own folder, named from it)."""
    if looped.skipped:
        Layout(folder).outputs.mkdir(parents=True, exist_ok=True)
        pl.concat(looped.skipped).write_parquet(Layout(folder).outputs / "skipped_households.parquet")
    if looped.steps:
        pl.concat(looped.steps, how="diagonal_relaxed").write_csv(folder / "steps.csv")
    meta["state"]["upto"] = None  # the blocks stopped before the steps after the loop; the run did not
    inside = folder.resolve()
    meta["state"]["skim_versions"] = [
        {
            **v,
            "folder": runs.relative_to(Path(v["folder"]), folder)
            if Path(v["folder"]).resolve() == inside or inside in Path(v["folder"]).resolve().parents
            else v["folder"],
        }
        for v in looped.versions
    ]


def _steps(firsts: list[Path], saves: list[Path], out: Path) -> None:
    """steps.csv: the rows of the shared phase (as the slowest of its processes took each step), then a row for each
    step of the blocks as the slowest block took it."""
    merge_steps(saves, out)
    if len(firsts) > 1:
        merge_steps(firsts, firsts[0])  # the shared phase's rows, in the first save
    first, rest = firsts[0] / "steps.csv", out / "steps.csv"
    if first.exists() and rest.exists():
        pl.concat([read_steps(first), read_steps(rest)], how="diagonal_relaxed").write_csv(rest)
    elif first.exists():
        shutil.copy2(first, rest)
