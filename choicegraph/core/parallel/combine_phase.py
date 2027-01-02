"""The combine phase of a run in blocks (core.parallel.blocks): the whole region, from the blocks' saves.

    merge         the tables, the log and the state of the blocks' saves stacked file by file (core.parallel.join_block_saves)
    sums          what each block added up for its own households: the trip matrices, added in block order
    once          the python steps that change nothing in the world, put off until now
    tables        the files the steps that write tables left in each block, one block after another
    results       the summaries: those each block added up for its households (`write_sums`) put together, the others
                  from the columns they read

No household table is held whole: the saved run is read with only the tables and columns that the steps put off and
the summaries that the blocks could not add up read (`needed`).
"""

from __future__ import annotations

import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl

from ..choices.skip_households import skipped_share
from ..packages.block_phases import BLOCKS, COMBINE
from ..packages.declarations import HOUSEHOLDS, Declarations, StepDecl
from ..packages.step_dependencies import read_by, stored
from ..project import Project
from ..reporting import run_log
from ..reporting.progress import SCHEMA, Tell
from ..result_tables import results_only_runs
from ..saved import resume, run_state, runs
from ..settings.options import STATE_OPTION
from ..tables import table_formulas as cexpr
from ..tables.summaries import Summary, merged, partial, whole_region
from ..world.links import partitioned_entities
from ..world.run_folder_layout import WORKING, Layout
from .block_plan import Planned
from .join_block_saves import merge, read_skipped, read_steps, write_skipped
from .processes import Job

if TYPE_CHECKING:
    from .loop_passes import Looped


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
    more: Sequence[tuple[str, set[str]]] = (),
) -> dict[str, set[str] | None]:
    """The tables and columns the combine phase reads (`only` of World.load). A summary names the columns it reads (and, of a
    derived column, the columns that is worked out from; of a link path, those on its way); a python summary that names a
    table alone reads it whole, with the columns every derived column of it is worked out from. done: the summaries the
    blocks added up (`read_sums`), which read nothing here. steps: those put off to this phase, which read each of their
    tables whole. more: (table, columns) that the dashboard's tables read (core.result_tables.results_only_runs.reads)."""
    want: dict[str, set[str] | None] = {}

    def add(entity: str, columns: set[str] | None) -> None:
        """columns: None for a whole table, every derived column too."""
        if columns is None:
            want[entity] = None
            columns = set(decl.entities[entity].derived)
        want.setdefault(entity, set())
        read = [read_by(decl, entity, cexpr.parse(c)) if "." in c else {(entity, c)} for c in columns]
        for table, name in stored(decl, set().union(*read)):  # and what the derived ones are worked out from
            if table in decl.entities:  # not a skim
                have = want.setdefault(table, set())
                if have is not None and name not in decl.entities[table].derived:
                    have.add(name)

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
    for table, columns in more:
        add(table, columns)
    return want


# the steps of each part after the shared phase (core.parallel.block_plan.Part), with the saves it left
Parts = Sequence[tuple[Sequence[Planned], list[Path]]]


def finish(job: Job, before: list[list[Path]], parts: Parts, tell: Tell, looped: Looped | None = None) -> None:
    """Put the saves together in the run's folder, unless the run is not saved, then do what blocks left for the whole.
    before: the saves of each phase before the parts (the shared one's), whose choices are in none of theirs. The last part
    has the households' tables as the run leaves them; with no part, what is before it has. tell: called
    with the steps run here as they go (core.reporting.run_status). looped: what a loop that ran in passes left
    (core.parallel.loop_passes)."""
    with run_log.phase("combine phase", job.log, tell):
        _finish(job, before, parts, looped)


def _finish(job: Job, before: list[list[Path]], parts: Parts, looped: Looped | None) -> None:
    plan, folder, saving, carried = job.plan, job.folder, job.out is not None, job.carried
    assert carried is not None  # the phases before this one ran
    later = plan.in_phase(COMBINE)
    if not saving and not later:
        return  # nobody reads what the blocks left
    ours = runs.claim(folder, job.key) if saving and job.key is not None else lambda: None
    ours()
    decl = job.request.decl()
    declarations = decl.declarations(job.request.packages)
    save_state = decl.save.keeps_state(job.request.options.get(STATE_OPTION))
    *others, saves = [*before, *(left for _, left in parts)]
    earlier = [save for phase in others for save in phase]
    meta = merge(saves, folder, declarations, partitioned_entities(declarations), earlier, decl.data)
    if looped is None:
        skipped, steps = read_skipped([*earlier, *saves]), [read_steps(phase) for phase in [*others, saves]]
    else:  # the passes before the last are gone, and no block saw the last skim version
        skipped, steps = looped.skipped, looped.steps
        meta["state"]["upto"] = None  # the blocks stopped before the steps after the loop; the run did not
        meta["state"]["skim_versions"] = run_state.rebase(carried.versions, folder, folder)
    write_skipped(skipped, folder)
    meta["skipped"] = skipped_share(carried.skipped, carried.skip_total)
    homes = pl.scan_parquet(Layout(folder).world / "entity" / f"{HOUSEHOLDS}.parquet")
    meta["households"] = homes.select(pl.len()).collect().item() + len(carried.skipped)
    meta["project"] = runs.project_ref(decl.root, folder)  # the first block's was written for its own folder
    if not (folder / runs.CONFIG).exists():
        runs.write_config(decl, folder)
    meta["name"] = job.name
    meta.update(job.warm.record())
    if job.carried_on is not None:
        meta["carried_on"] = job.carried_on
    # merge reads a block's times: the run began before its blocks, and has no end yet
    began = runs.read(folder) if runs.is_run(folder) else {}
    meta["git"] = began["git"] if "git" in began else runs.git_state(decl.root)
    if began:
        meta.update(started=began.get("started"), ended=None, seconds=None)
    # read by the project loaded below, which works out the summaries
    joins = [p for p in plan.in_phase(BLOCKS) if declarations.packages[p.package].steps[p.index].joins()]
    unrun = {run_state.NOT_RUN: [str(planned) for planned in [*later, *joins]]} if later or joins else {}
    runs.write(folder, {**meta, **unrun, "status": "running", "saved_run": True})
    packages = job.request.packages or decl.packages
    sums = read_sums(declarations, packages, saves)
    put_off = [declarations.packages[p.package].steps[p.index] for p in later]
    shares = {} if job.segments is None else results_only_runs.read_parts(saves)
    more = [] if job.segments is None else results_only_runs.reads(declarations, list(packages), job.segments, shares)
    only = needed(declarations, packages, sums, put_off, more)
    project = Project._load(folder, only=only, run_dir=folder)
    loaded = project.declarations  # the steps of the project that runs them (a step is found by identity)
    if looped is not None:
        assert plan.loop is not None  # `looped` is what a loop in passes leaves
        project._take_loop(plan.loop.name, looped.rows, looped.averages, looped.made, looped.shadow_rounds)
    for steps_of, left in parts:
        for planned in steps_of:
            if plan.loop is not None and plan.loop.holds(planned.position):
                continue  # the loop's sums were added up, pass by pass, by the process that ran its once-steps
            if planned.phase == BLOCKS:
                loaded.packages[planned.package].steps[planned.index].sum_blocks(project, left)
    try:
        for planned in later:
            project._run_once(planned.package, planned.index)
    finally:  # of a run that stops here too
        ours()
        rows = pl.concat([*steps, pl.DataFrame(project.progress.rows, schema=SCHEMA)])
        if rows.height:
            rows.write_csv(Layout(folder).steps)
    if saving:
        for steps_of, left in parts:
            for planned in steps_of:
                step = loaded.packages[planned.package].steps[planned.index]
                step.join_blocks(left, folder, partitioned_entities(declarations))
        if looped is not None or later:  # what no block ran
            told = resume.record(project)
            of_steps = ("reads", "settings", "constants", "tables", "writes")
            meta["state"].update(ran=project._ran, **{k: told[k] for k in of_steps})
        # everything but the summaries is there: when one of them stops the run, it can be read back
        runs.write(folder, {**meta, "status": "running", "saved_run": save_state})
        summaries = project._write_results(folder, sums)
        if job.segments is not None:
            results_only_runs.write(project, job.segments, folder, shares, summaries)
    del project
    if saving:
        for name in WORKING:
            shutil.rmtree(folder / name, ignore_errors=True)
        if not save_state:  # as a run on one process leaves it
            run_state.drop(folder)
            meta["state"].update(run_state.NOTHING)
        # last, when every file is there; the caller marks it finished
        runs.write(folder, {**meta, "status": "checkpoint", "saved_run": save_state})
