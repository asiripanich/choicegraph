"""Part 3 of a run in blocks (core.blocks): the whole region, from the parts the blocks saved.

    merge         the tables, the log and the state of the parts stacked file by file (core.merge)
    sums          what each block added up for its own households: the trip matrices, added in block order
    once          the python steps that change nothing in the world, put off until now
    results       the summaries and the tables outputs: names, from the columns they read

No household table is held whole: the saved run is read with only the tables and columns that the
summaries, the tables and the steps put off name (`needed`), and a table that outputs: keeps with all its
columns is copied from the saved files in chunks.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import polars as pl

from . import runs
from .blocks import BLOCKS, PUT_OFF, Plan, block_folder, part1_folders
from .decl import Declarations, OD_MATRICES
from .layout import Layout
from .matrices import OdMatrices
from .merge import merge, merge_skipped, merge_steps
from .outputs import Outputs
from .reasons import partitioned_entities
from .store import World
from .team import Job


def needed(
    decl: Declarations, packages: list[str], outputs: Outputs
) -> tuple[dict[str, set[str] | None], frozenset[str]]:
    """The tables and columns part 3 reads, and the tables it only copies. A summary names the columns it
    reads (and, of a derived column, the columns that is worked out from); a python summary reads its tables
    whole; outputs: names columns, or all (copied from the saved files, so those are only the other readers')."""
    world = World(decl)
    want: dict[str, set[str] | None] = {}

    def add(entity: str, columns: set[str] | None) -> None:
        if entity not in want:
            want[entity] = set() if columns is not None else None
        if want[entity] is None:
            return
        if columns is None:
            want[entity] = None
            return
        for c in columns:
            e = decl.entities[entity]
            if c in e.derived:
                for r in world.derived_reads(entity, c):
                    if r.startswith("rows:"):
                        add(r[5:], set())
                    elif r.startswith("link:"):
                        add(r[5:].partition(".")[0], set())  # the table that holds the link: its links come with it
                    else:
                        ent, _, col = r.partition(".")
                        add(ent, {col})
            else:
                want[entity].add(c)  # type: ignore[union-attr]

    for name in packages:
        for s in decl.packages[name].summaries.values():
            if s.kind == "python":
                for t in s.tables():
                    add(t, s.wanted(t))
            elif s.table in decl.entities:
                add(s.table, set(s.columns()))
    copied = []
    for name, columns in outputs.tables.items():
        if name not in decl.entities:
            continue
        if columns is None:
            copied.append(name)
        else:
            add(name, set(columns))
    return want, frozenset(copied)


def finish(
    folder: Path,
    job: Job,
    plan: Plan,
    first: dict,
    results: list[dict],
    saving: bool,
    *,
    before: list[Path] | None = None,
    parts: list[Path] | None = None,
    looped=None,
) -> dict:
    """Put the parts together in `folder` (the saved run when --out gave one), then do what blocks left for
    the whole. Returns the memory this process held at its peak.
    before, parts: the saves whose choices were made before the parts began, and the parts (blocks) themselves; a run
    in blocks has part 1's save and the blocks' saves. looped: what a loop that ran in passes left (core.passes)."""
    from .progress import memory
    from .project import Project, ProjectDecl

    decl = ProjectDecl.load(job.project, flow=job.flow)
    declarations = decl.declarations(job.packages)
    user = job.extra["options"]
    outputs = Project(decl, job.packages, build=False, **user).outputs  # as the user set them, not as the parts ran
    firsts = part1_folders(folder, int(job.extra.get("part1", 1)))  # part 1's saves: one, or one for each process
    stage1 = firsts[0]
    if parts is None:
        parts = [block_folder(folder, r) / "save" for r in range(len(results))]
    before = firsts if before is None else before
    run_dir = folder if saving else None
    if saving:
        meta = merge(parts, folder, declarations, partitioned_entities(declarations), before=before)
        if looped is None:
            merge_skipped([*firsts, *parts], folder)
            _steps(firsts, parts, folder)
            skipped = first["skipped"]["households"] + sum(r["skipped"]["households"] for r in results)
        else:
            _looped_files(looped, meta, folder)
            skipped = len(looped.skipped_ids)
        meta["skipped"] = {
            "households": skipped,
            "share": skipped / first["skip_total"] if first["skip_total"] else 0.0,
        }
        meta["project"] = runs.project_ref(decl.root, folder)  # the first part's was written for its own folder
        if not (folder / runs.CONFIG).exists():
            runs.write_config(decl, folder)
        meta["name"] = job.extra.get("name", job.run_id)
        meta["status"] = "checkpoint"  # the caller marks it finished once the run is whole
        meta["saved_run"] = True  # until the project is loaded to work out its summaries
        (folder / "run.json").write_text(json.dumps(meta, indent=1, default=str))
        base = folder
        only, copied = needed(declarations, job.packages or decl.packages, outputs)
    else:
        base, only, copied = stage1, {}, frozenset()
    project = Project.load(base, only=only, run_dir=run_dir)
    project.outputs = outputs
    if not saving:  # the first stage's save was a checkpoint: it has run nothing of what is left
        project._upto = None
    loaded = project.declarations  # the steps of the project that runs them (a step is found by identity)
    if looped is not None:
        assert plan.loop is not None  # `looped` is what a loop in passes leaves
        project._matrices.update(looped.averages)  # what the loop's last pass left for the steps that read it
        for row in looped.rows:
            project.log.record_loop(run=project.run_id, loop=plan.loop.name, **row)
        for average in looped.averages.values():
            project.log.record_demand(project.run_id, average)
    for planned in plan.in_stage(BLOCKS):
        if plan.loop is not None and plan.loop.holds(planned.position):
            continue  # the loop's sums were added up, pass by pass, by the process that ran its once-steps
        step = loaded.packages[planned.package].steps[planned.index]
        if step.kind == OD_MATRICES:
            shares = [OdMatrices.load(p / "sums" / f"{step.target}.npz") for p in parts]
            project.keep_matrices(step, shares[0].added(shares[1:]))
    for planned in plan.in_stage(PUT_OFF):
        pkg = loaded.packages[planned.package]
        project.run_once(pkg, pkg.steps[planned.index], job.mode)
    if saving:
        project.write_results(folder, copied)
        meta["saved_run"] = outputs.saved_run
        (folder / "run.json").write_text(json.dumps(meta, indent=1, default=str))
    peak = memory().peak
    del project
    if saving:
        for name in ("blocks", "stage1", "passes", "tail"):
            shutil.rmtree(folder / name, ignore_errors=True)
        if not outputs.saved_run:  # as a run on one process leaves it: the small tables only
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
        Layout(folder).results.mkdir(parents=True, exist_ok=True)
        pl.concat(looped.skipped).write_parquet(Layout(folder).results / "skipped_households.parquet")
    if looped.steps:
        pl.concat(looped.steps, how="diagonal_relaxed").write_csv(folder / "steps.csv")
    meta["state"]["upto"] = None  # the parts stopped before the steps after the loop; the run did not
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


def _steps(firsts: list[Path], parts: list[Path], out: Path) -> None:
    """steps.csv: the rows of part 1 (as the slowest of its processes took each step), then a row for each step of the
    blocks as the slowest block took it."""
    merge_steps(parts, out)
    if len(firsts) > 1:
        merge_steps(firsts, firsts[0])  # part 1's rows, in the first save
    first, rest = firsts[0] / "steps.csv", out / "steps.csv"
    if first.exists() and rest.exists():
        pl.concat(
            [pl.read_csv(first, try_parse_dates=True), pl.read_csv(rest, try_parse_dates=True)], how="diagonal_relaxed"
        ).write_csv(rest)
    elif first.exists():
        shutil.copy2(first, rest)
