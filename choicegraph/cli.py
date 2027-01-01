"""The choicegraph command.

choicegraph graph   examples/mtc/loop                  # Mermaid text to stdout
choicegraph graph   examples/mtc/loop -o loop.html         # an interactive page, with check and Mermaid
choicegraph graph   examples/mtc/loop -o loop.svg          # also .dot, .json, .mmd, .md
choicegraph check    examples/mtc/loop
choicegraph config  examples/mtc/loop                  # what project.yaml resolves to, and which file each value came from
choicegraph compile examples/mtc/loop                  # build the kernels the models need, before the runs
choicegraph run     examples/mtc/loop              # the run order in project.yaml; saved to examples/mtc/loop/runs/base
choicegraph run     examples/mtc/loop --mode fractional
choicegraph new     my_project --from mtc              # a project with all the files of the MTC starter, yours to edit
choicegraph new     my_city --from brisbane            # or of an example: `choicegraph fetch --all --run` brings its data
choicegraph copy    tour_mode_choice                   # one step's files, into the project this folder is in
choicegraph list                                       # the saved runs of the project this folder is in
choicegraph estimate mode_2023                         # fit coefficients to what a survey's people chose
choicegraph compare activitysim asim/output my_project   # every choice beside those of an ActivitySim run
choicegraph trace   tours.tour_mode                    # the steps that write and read a column
choicegraph explain base tour_mode_choice --where household=72220
choicegraph explain runs/base tour_mode_choice --what-if parking=2   # who switches, with the same random draws
choicegraph explain runs/base tour_mode_choice --shares
choicegraph explain runs/base tour_mode_choice --shares --analytic   # against the model's probabilities
choicegraph coefficients examples/mtc/loop/packages/activitysim/models/auto_ownership.yaml coef_asc
choicegraph schema  examples/mtc/loop --vscode         # JSON Schemas for editors, and VS Code's setting
"""

from __future__ import annotations

import argparse
import atexit
import gc
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import textwrap
import time
from pathlib import Path
from typing import Any, NoReturn

import polars as pl

from . import __version__, schema
from ._near import near
from .core import agent_skills, examples, new, own_files, prune, status, validate
from .core.calibration import calibrate, observed
from .core.calibration.progress import GOES_ON, Progress
from .core.calibration.solve import reason_text
from .core.check import render, tables_page, trace
from .core.check.graph import describe
from .core.check.problems import Problem
from .core.choices.models import overlay_coefficients, overlay_constants
from .core.data_check import REPORT, check_data
from .core.estimation import estimate, estimation
from .core.launch import (
    NotRun,
    RunRequest,
    Saved,
    execute,
    option_pairs,
    package_list,
    refuse_unready,
    say_extends,
    say_local,
)
from .core.packages.columns import to_markdown
from .core.packages.extensions import package_roots
from .core.packages.phases import BLOCKS, PHASES
from .core.parallel import budget
from .core.parallel.block_plan import make_plan
from .core.project import Project
from .core.reporting.colour import mark, show
from .core.reporting.progress import FILE as EVENTS, working
from .core.reporting.words import few, note, problem, said, signed, ticked, warnings_as_notes
from .core.saved import passes, review, runs, seeds, study_runs, why, why_words
from .core.saved.against import nearest, read_against
from .core.settings import calibration, extends, scenarios
from .core.settings.options import check as check_options
from .core.settings.project_decl import ProjectDecl
from .core.side_by_side import listed, run_each
from .core.tables import targets
from .core.world.catalog import INPUTS_OPTION, SKIMS_OPTION
from .engine import compile_model
from .errors import ChoicegraphError, DataError, SpecError
from .kernels import cache, worth
from .machine import cores, files, interrupt, limits
from .machine.memory import memory
from .spec_files import load_spec

CORES_HELP = (
    "the cores the run may use in all: every thread pool (Numba, BLAS, OpenMP, Polars) and every process "
    "(--workers, blocks at once, the shared phase, kernel compiling) is held to N; --cores 1 is one process on one "
    "thread, on macOS too. --workers above N is cut to N, and each of W workers gets N//W threads. The command "
    "starts itself again once with the pools sized, a second or two. Default: cores: in local.yaml, else every core"
)


COMPARE_ACTIVITYSIM = "compare activitysim"  # a command of two words (main)


def _data_flags(parser: argparse.ArgumentParser) -> None:
    """--sample, --inputs-dir and --skims-dir: local.yaml's keys, for one command (options, core.settings.options)."""

    def sample(text: str) -> str:
        ids = text.endswith((".csv", ".parquet"))
        return f"sample={Path(text).expanduser().absolute() if ids else text}"

    parser.add_argument(
        "--sample",
        metavar="N|PERCENT|IDS",
        dest="option",
        action="append",
        type=sample,
        help="the households to use: a number or a share of them at random (1000, 10%%), ids ('[12, 15]'), a CSV or "
        "parquet file of ids, or all (over sample: in project.yaml and local.yaml)",
    )
    _folder_flags(parser)


def _folder_flags(parser: argparse.ArgumentParser) -> None:
    def folder(name: str):
        return lambda text: f"{name}={Path(text).expanduser().absolute()}"

    parser.add_argument(
        "--inputs-dir",
        metavar="FOLDER",
        dest="option",
        action="append",
        type=folder(INPUTS_OPTION),
        help="the folder of the input files (default: inputs/ in the project; inputs_dir: in local.yaml keeps another)",
    )
    parser.add_argument(
        "--skims-dir",
        metavar="FOLDER",
        dest="option",
        action="append",
        type=folder(SKIMS_OPTION),
        help="the folder of the skim stores (default: the inputs folder; skims_dir: in local.yaml keeps another)",
    )


def add_graph(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser("graph", help="draw the model system: entities, links, models, inputs and run order")
    p.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    p.add_argument(
        "-o",
        "--out",
        help="file to write; the format follows the extension "
        "(.html .svg .dot .json .mmd .md). Without it, Mermaid goes to stdout",
    )
    p.add_argument("--format", choices=["mermaid", "dot", "json", "svg", "html"])
    p.add_argument("--packages", help="comma-separated subset of packages")
    p.add_argument("--flow", help="the flow of run: to draw, by name (default: the first one in project.yaml)")
    p.add_argument(
        "--io",
        action="store_true",
        help="in .svg, also draw a line from each step to the entities it chooses, chooses from and writes",
    )
    p.set_defaults(fn=cmd_graph)


def cmd_graph(args) -> int:
    g = describe(args.project, package_list(args.packages), flow=args.flow)
    fmt = args.format or (render.SUFFIX.get(Path(args.out).suffix.lower()) if args.out else "mermaid")
    if fmt is None:
        raise SpecError(f"cannot tell the format from {args.out!r}; pass --format ({', '.join(render.FORMATS)})")
    text = render.to_svg(g, io=True) if args.io and fmt == "svg" else render.FORMATS[fmt](g)
    if args.out and Path(args.out).suffix.lower() == ".md":
        text = f"```mermaid\n{text}```\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(
            f"wrote {args.out} ({fmt}): {sum(n.kind == 'model' for n in g.nodes.values())} models, "
            f"{sum(n.kind == 'entity' for n in g.nodes.values())} entities",
            file=sys.stderr,
        )
    else:
        sys.stdout.write(text)
    if g.problems:
        many = mark("bad", f"{len(g.problems)} problem{'' if len(g.problems) == 1 else 's'}")
        show(f"{many}; run {mark('next', f'choicegraph check {args.project}')}", sys.stderr)
    return 0


def add_compare(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "compare", help="scenarios' runs beside their base run: summaries, trips, roads, time and memory"
    )
    p.add_argument(
        "run",
        metavar="run[,run...]",
        help="the scenario's run: its folder or its name, such as dearer_driving; several are printed in one table, a "
        "column each, beside a column of the run that they are compared with",
    )
    p.add_argument("project", nargs="?", help="the project folder (default: the one this folder is in)")
    p.add_argument(
        "--base",
        metavar="RUN",
        help="the run to compare it with, or all of several (default: each one with the run that run --base gave, else with "
        "that of the scenario that it starts from, else with that of its flow without a scenario, base)",
    )
    p.add_argument(
        "--segment",
        metavar="NAME",
        help="compare a part of the population: a segment of the project's segments.yaml, such as low_income; the "
        "tables have every model's choices too, and go to runs/NAME/compare/SEGMENT",
    )
    p.add_argument(
        "--models",
        action="store_true",
        help="of one run, what every model chose too, as for several: the shares of its alternatives, or of its bins of "
        "distance and time",
    )
    p.add_argument(
        "--anyway",
        action="store_true",
        help="compare runs of different households or seeds too; much of the change is then the sample or the random draws",
    )
    p.add_argument(
        "--benefits",
        action="store_true",
        help="who gains and who loses, in money and minutes a day: for everyone and for each group of --by. The runs need "
        "method: eet, and the project a model that says what a dollar is worth (benefits: in its spec)",
    )
    p.add_argument(
        "--by",
        metavar="TABLE.COLUMN",
        help="with --benefits, what the groups are of, such as persons.age, or groups for those that the scenario changes something "
        "for alone (default: these where it has some, else the income of the households)",
    )
    p.add_argument(
        "--parts",
        action="store_true",
        help="of one scenario that changes several things: how much of its change each of them did. This runs the scenario "
        "with some of its changes and without the others, as often as it takes to tell them apart (4 runs of 2 changes, 8 of "
        "3, 2 more for each one after that; the scenario and its base run are two of them), and keeps the runs in "
        "runs/NAME-parts for the next time. `parts:` in the scenario's file names the changes, and puts together those that "
        "belong together",
    )
    p.add_argument("--again", action="store_true", help="with --parts, make its runs again, also those that are there")
    p.add_argument("--at-once", type=int, metavar="N", help="with --parts, how many runs go at the same time")
    p.add_argument("--memory", metavar="GB|PERCENT", help="with --parts, the memory that its runs may use together")
    p.add_argument("--cores", metavar="N", help="with --parts, the processor cores that its runs may use together")
    p.set_defaults(fn=cmd_compare)


def cmd_compare(args) -> int:
    if args.parts:
        return _what_did_what(args)
    if used := [f for f in ("again", "at_once", "memory", "cores") if getattr(args, f)]:
        raise SpecError(f"--{used[0].replace('_', '-')} goes with --parts: compare reads runs that are there")
    if args.project and not args.base and not (Path(args.project) / "project.yaml").exists():
        root = runs.find_project()  # compare A B: B is a run, not a project
        places = [Path(args.project), *([] if root is None else [root / runs.RUNS / args.project])]
        if any(runs.is_run(p) or seeds.is_seeds(p) for p in places):
            raise SpecError(
                f"to compare two runs, use choicegraph compare {args.run} --base {args.project}; for two beside their "
                f"base, choicegraph compare {args.run},{args.project}"
            )
    if args.by and not args.benefits:
        raise SpecError("--by says what the groups of --benefits are of: give both")
    from .core.compare_many import compare_many, write
    from .core.compare_table import lines
    from .core.dashboard.board import Board

    folders: dict[Path, str] = {}
    for text in [args.run] if Path(args.run).exists() else filter(None, (t.strip() for t in args.run.split(","))):
        folders.setdefault(runs.resolve_run(text, args.project).resolve(), text)
    if not folders:
        raise SpecError("name the runs to compare, such as dearer_driving,fast_transit")
    if args.base:
        base = runs.resolve_run(args.base, args.project).resolve()
        of = dict.fromkeys(folders, base)
    else:
        of = _own_bases(folders)
        base = next((b for b in of.values() if b not in folders), next(iter(of.values())))
    if base in folders:
        raise SpecError(f"{base} is the run itself; give --base another run, or leave {folders[base]} out")
    names = {folder: runs.called(folder) for folder in (base, *folders, *of.values())}
    if len(set(names.values())) < len(names):  # runs of two projects may have one name
        names = {folder: str(folder) for folder in names}
    first = next(iter(seeds.finished(base).values()), base) if seeds.is_seeds(base) else base
    root = args.project or runs.project_of(first, runs.read(first))
    models = args.models or args.segment is not None or len(folders) > 1 or any(map(study_runs.is_study, folders))
    board = Board(root, {name: folder for folder, name in names.items()}, models)
    asked, own = [names[f] for f in folders], {names[f]: names[b] for f, b in of.items() if b != base}
    for folder in dict.fromkeys((base, *of.values(), *folders)):
        for finding in review.findings(folder):
            show(note(f"{names[folder]}: {finding.text}", "warning"))
    if args.benefits:
        from .core.compare_benefits import compare_benefits

        told, cannot = compare_benefits(board, names[base], asked, args.segment, args.by, args.anyway, own)
        show("\n".join(told))
        return 1 if cannot else 0
    found = compare_many(board, names[base], asked, args.segment, args.anyway, own)
    write(found)
    show("\n".join(lines(found)))
    if not models:
        show(f"\n{mark('quiet', 'what every model chose too: add')} {mark('next', '--models')}")
    return 1 if found.view.said["refused"] or found.view.said["cannot"] else 0


def _what_did_what(args) -> int:
    from .core.settings import extends, segments
    from .core.split import Split, out_of_reach
    from .core.split_table import before, lines

    if other := [f for f in ("models", "anyway", "benefits", "by") if getattr(args, f)]:
        raise SpecError(f"--parts has no --{other[0]}: it says what each change did to the tables of `compare`")
    if args.at_once is not None and args.at_once < 1:
        raise NotRun("--at-once is at least 1")
    scenario, base, flow = _scenario_of(args.run, args.project)
    project = args.project or runs.find_project() or "."
    split = Split.of(project, scenario, flow)
    base = args.base or base
    if split.parts.wrong:
        raise SpecError(split.parts.wrong)
    if refused := split.refused(base):
        raise NotRun(refused)
    there, why = split.standing(base)
    if args.segment and not args.again:
        filters = segments.one(extends.chain_of(split.root)[0], args.segment).filters
        if wrong := out_of_reach({name: f for name, f in there.items() if f is not None}, filters):
            raise SpecError(f"{wrong}: make them again with --again")
    show("\n".join(before(split, there, why, args.again)))
    machine = {"memory": args.memory, "cores": args.cores, "at_once": args.at_once, "again": args.again}
    with split.made(base, **machine) as (board, called):
        show("\n" + "\n".join(lines(board, called, split, args.segment)))
    return 0


def _scenario_of(given: str, project: str | None) -> tuple[str, Path | None, str | None]:
    """The scenario that `compare NAME --parts` is about, and the base run and the flow of its run. NAME: that run, or a scenario that
    was not run yet."""
    if "," in given:
        raise SpecError("--parts takes one scenario at a time apart")
    try:
        run = runs.resolve_run(given, project)
    except SpecError:
        return given, None, None
    if seeds.is_seeds(run):
        run = next(iter(seeds.finished(run).values()), run)
    meta = runs.read(run)
    if not meta.get("scenario"):
        raise SpecError(f"{given} is a run of no scenario, so there is nothing to take apart")
    base = None
    if meta.get("base_run"):
        base = Path(runs.project_of(run, meta)) / meta["base_run"]
    return meta["scenario"], base if base is not None and base.is_dir() else None, meta.get("flow")


def add_compare_activitysim(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        COMPARE_ACTIVITYSIM,
        help="whether each model of a project chooses what ActivitySim chose, from its output folder",
        description="Run each model of the project from the tables of a finished ActivitySim 1.6 run, as they stood just "
        "before ActivitySim ran that model, with the random numbers ActivitySim drew, and list every choice and column "
        "that differs. The exit code: 0 nothing is left to look into, as all that was compared is the same but for "
        "rounding and known faults of ActivitySim's own (the report says what was not compared), 1 something is: a "
        "difference, a choice that others had to make, a model that the project lacks or that could not run, a step of "
        "its own that changes ActivitySim's columns or what a compared model reads, or steps in another order, 2 the two "
        "cannot be compared (the message says why).",
    )
    p.add_argument("output", help="the output folder of the ActivitySim run, which holds pipeline.parquetpipeline/")
    p.add_argument(
        "project", nargs="?", help="a project with the run's input files (default: the one this folder is in)"
    )
    p.add_argument(
        "--model",
        action="append",
        default=[],
        metavar="NAME",
        help="only this model, by either side's name (repeatable), with the utilities of its first differing choices",
    )
    p.add_argument(
        "--base-seed",
        type=int,
        default=0,
        metavar="N",
        help="rng_base_seed of the ActivitySim run, when its settings.yaml has one (default: 0, as ActivitySim's)",
    )
    p.add_argument(
        "-o", "--out", metavar="FOLDER", help="where the files of differences go (default: compare-activitysim/ here)"
    )
    _folder_flags(p)
    p.set_defaults(fn=cmd_compare_activitysim)


def cmd_compare_activitysim(args) -> int:
    # here and not at the top, as in cmd_import
    from .extensions.activitysim.compare import comparison, report

    began = time.time()
    found = comparison.compare(
        args.output,
        args.project,
        args.model,
        base_seed=args.base_seed,
        options=option_pairs(args.option, "--option"),
        told=lambda line: show(mark("quiet", line), sys.stderr),
    )
    folder = Path(args.out or report.FOLDER)
    asked = {"output": str(Path(args.output).resolve()), "asked_for": args.model}
    report.write(found, folder, {**asked, "began": began, "seconds": round(time.time() - began, 1)})
    show("\n".join(report.lines(found, folder)))
    return int(found.unexplained)


def _own_bases(folders: dict[Path, str]) -> dict[Path, Path]:
    """The run that each of these runs, {folder: how it was given}, is compared with when nobody says which."""
    out = {}
    for folder, given in folders.items():
        base = nearest(folder)
        if base is None:
            where = " or ".join(map(str, read_against(folder)))
            raise SpecError(f"there is no base run at {where} to compare {given} with: run it, or give --base")
        if base == folder:
            raise SpecError(f"{folder} is the run itself; give --base another run, or leave {given} out")
        out[folder] = base
    return out


def add_list(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser("list", help="list the project's saved runs: name, status, time, memory, households, disk")
    p.add_argument("project", nargs="?", help="the project folder (default: the one this folder is in)")
    p.set_defaults(fn=cmd_list)


def cmd_list(args) -> int:
    root = Path(args.project) if args.project else runs.find_project()
    if root is None:
        raise SpecError("no project.yaml in this folder or above: give the project folder")
    if not (root / "project.yaml").exists():
        raise SpecError(f"{root}: no project.yaml")
    rows = runs.list_runs(root)
    if not rows:
        how = mark("next", f"choicegraph run {root}")
        show(f"{root}: no runs yet ({how} saves one to {runs.run_folder(root, None)})")
        return 0
    show(runs.format_runs(rows))
    return 0


def add_calibrate(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "calibrate",
        help="move coefficients until summaries meet their targets: calibrate NAME reads "
        "calibrations/NAME/calibration.yaml",
    )
    p.add_argument("calibration", metavar="NAME", help="a folder of calibrations/, which holds calibration.yaml")
    p.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    p.add_argument("--option", action="append", help="one of the project's own options, name=value (repeatable)")
    _data_flags(p)
    p.add_argument("--passes", type=int, metavar="N", help="runs from the checkpoint at most (default: the file's)")
    p.add_argument(
        "--resume",
        action="store_true",
        help="carry on from the last pass of this calibration, when it was stopped, failed or used up its passes; --passes "
        "counts the ones done too, and the run's options (--sample) are the ones it had",
    )
    p.add_argument("--name", help="the run's name: saved to runs/NAME (default: the calibration's name)")
    p.add_argument(
        "--accept",
        action="store_true",
        help="run nothing: make the coefficients the calibration found the project's own, cell by cell, and "
        "take its scenario away",
    )
    p.add_argument("--cores", metavar="N", help=CORES_HELP)
    p.set_defaults(fn=cmd_calibrate, flow=None)


def cmd_calibrate(args) -> int:
    """`choicegraph calibrate NAME`: move the coefficient rows a calibration file names until its targets are
    met, and keep the result as the scenario of its name (core.calibration.calibrate)."""
    # a mistake in what is asked is refused (exit code 2, said on stderr, as every command's: main)
    cal = calibration.read(ProjectDecl.load(args.project).chain, args.calibration)
    decl = ProjectDecl.load(args.project, flow=cal.flow)
    name = args.name or cal.name
    if args.accept:
        for line in calibrate.accept(decl, cal, runs.run_folder(decl.root, name)):
            show(line)
        return 0
    options = option_pairs(args.option, "--option")
    folder = runs.run_folder(decl.root, name)
    done = Progress.read(folder) if args.resume else None
    if args.resume and done is None:
        raise SpecError(f"calibrate {cal.name} --resume: {folder} holds no pass of a calibration to carry on from")
    if done is not None:
        options = {**done.asked["options"], **options}
    # everything the files say is checked first: a mistake in one leaves the earlier calibration's result as it is
    calibration.scenario(decl.root, cal.name).free()
    graph = describe(args.project, None, options, flow=cal.flow)
    problems: list = graph.problems
    if not problems:
        cal = observed.worked_out(decl, cal)
        light = Project(decl, None, options, build=False)
        light.graph = graph
        at, problems = calibrate.problems(light, cal)
        if done is not None and at is not None:
            done.check(at, options, args.passes or cal.passes)
    if problems:
        raise NotRun("check found problems, so nothing was run:", problems)
    if done is None:  # one that carries on starts from a checkpoint
        refuse_unready(graph)
    saved = Saved(RunRequest(project=args.project, name=name, flow=cal.flow, options=options), decl)
    try:  # the run this one replaces is set aside; a run of the name that is still going is refused
        saved.begin()
    except BaseException:
        saved.end("failed")  # puts the run it was to replace back
        raise
    # the last result stays until this one is done: put back if this run is stopped or fails
    previous = calibrate.Previous.keep(decl.root, cal.name, saved)
    if previous.recovered:
        print(f"the scenario of calibration {cal.name}, left aside by a run that was killed, was put back first")
    assert saved.folder is not None
    own = saved.folder / calibrate.FOLDER
    shutil.rmtree(own, ignore_errors=True)  # an earlier calibration's, now replaced
    work = own / "work"
    if done is not None:  # what it did stays there also when this run is stopped before its first pass ends
        done.write(own)
    began, t = runs.now(), time.perf_counter()
    try:
        with working(None, events=saved.folder / EVENTS):  # its passes' steps, for programs that follow the run
            result = calibrate.run(
                decl, cal, work, passes=args.passes, run_id=name, into=saved.folder, keep=own, done=done, **options
            )
        project = result.project
        project.name = saved.name
        shutil.rmtree(saved.folder / runs.CONFIG, ignore_errors=True)  # save writes the calibrated project's own
        project._save_over(saved.folder)
        out = calibrate.write(result, saved.folder)
        if not project.plan.loops:  # a loop's road times are files of the pass that made them: kept with it
            shutil.rmtree(work, ignore_errors=True)
        best = result.passes[result.kept - 1]
        inside, rows = best.inside, best.rows  # of those not left out
        took = mark("good", f"done in {time.perf_counter() - t:.1f} s")
        met = mark("good" if inside == rows else "care", f"{inside} of {rows}")
        show(f"{took} after {len(result.passes)} passes: {met} target rows inside ({reason_text(result.reason)})")
        for shift, value in zip(result.plan.shifts, result.x):
            at_limit = value <= shift.lo + 1e-9 or value >= shift.hi - 1e-9
            show(
                f"  {shift.name}: {signed(f'{value:+.4f}', value)}{mark('care', ' (at its limit)' if at_limit else '')}"
            )
        page = mark("next", str(out / "report.html"))
        show(f"saved the calibrated run to {saved.folder}; what the calibration did is in {page}")
        drawn = targets.lines_of(saved.folder)
        if drawn:
            show("as the saved run drew them (a drawn value differs from its expected one by drawing noise):")
        for text in drawn:
            show(f"  targets: {text}")
        if result.scenario is not None:
            where = result.scenario.relative_to(decl.root).as_posix()
            show(
                ticked(
                    f"the shifts are the scenario {cal.name} ({where}): `choicegraph run --scenario {cal.name}` runs "
                    f"them, `choicegraph calibrate {cal.name} --accept` makes them the project's own"
                )
            )
        else:
            print("no coefficient moved, so no scenario was written")
        saved.end("finished", peak=memory().peak)
        previous.drop()
    except BaseException as exc:
        with interrupt.held():  # pressed twice, or asked again by the app: the last result would be left half put back
            try:
                saved.over(exc)
            finally:
                saved.close()
                kept = previous.kept
                previous.restore()
                if kept:
                    print(f"the last result of calibration {cal.name} is put back as it was", flush=True)
                _say_resume(folder, cal, name, began, args.passes)
        return 1
    finally:
        saved.close()
    return 0


def _say_resume(folder: Path, cal: calibration.Calibration, run: str, began: str, asked: int | None) -> None:
    """After a calibration that began then has stopped: how to carry on, when a pass of it was done."""
    try:
        done = Progress.read(folder)
    except SpecError:
        return
    if done is not None and done.reason in GOES_ON and done.when >= began:
        how = f"choicegraph calibrate {cal.name} --resume" + (f" --name {run}" if run != cal.name else "")
        if asked and done.passes >= cal.passes:  # without it, no pass would follow
            how += f" --passes {asked}"
        passes = "1 pass is" if done.passes == 1 else f"{done.passes} passes are"
        show(f"its {passes} kept: {mark('next', how)} carries on from there")


def add_new(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "new", help="make a project folder with every file of a starter, yours to edit (--extends: only your changes)"
    )
    p.add_argument("name", help="the new project's folder")
    of = p.add_mutually_exclusive_group()
    of.add_argument(
        "--from",
        dest="source",
        metavar="STARTER",  # no default=: Python 3.11 lets a value that is the default stand beside --extends
        help="copy every file of this starter (mtc, sandag), example (brisbane, arc, ...) or project "
        "folder (default mtc)",
    )
    of.add_argument(
        "--extends",
        metavar="STARTER",
        help="hold only what you change: the rest is read from this starter or project folder, with its later fixes",
    )
    p.add_argument(
        "--scenario",
        metavar="NAME",
        help="with --from: the project as this scenario of it is, with the scenarios that start from that one",
    )
    p.add_argument("--alone", action="store_true", help="with --scenario: without those scenarios")
    p.add_argument(
        "--with-inputs",
        action="store_true",
        help="with --scenario: copy the input files too (by default the new project reads them where they are)",
    )
    p.set_defaults(fn=cmd_new)


def cmd_new(args) -> int:
    if args.scenario is not None:
        return _new_from_scenario(args)
    if args.alone or args.with_inputs:
        raise SpecError(f"{'--alone' if args.alone else '--with-inputs'} goes with --from PROJECT --scenario NAME")
    if args.extends is None:
        source = args.source or "mtc"
        folder = new.make(args.name, source)
        about = f"a copy of {source}"
        if (folder / "packages").is_dir():
            about += f"; its models and their coefficients are in {folder / 'packages'}"
    else:
        folder = new.make(args.name, args.extends, extend=True)
        about = f"extends {args.extends}, and holds only what you change"
    show(f"{mark('good', f'made {folder}')}: {about}")
    go, check = mark("next", f"cd {folder}"), mark("next", "choicegraph check")
    if args.source in examples.examples() and not (Path(args.source) / "project.yaml").is_file():
        bring = mark("next", "choicegraph fetch --all --run")
        size = examples.examples()[args.source].mb
        show(f"next: {go} and run {bring} to download its data (about {size} MB), then {check}")
    else:
        show(f"next: put the input files in {folder / 'inputs'} (see its README.md), then {go} and run {check}")
    install = mark("next", f"choicegraph skills install {folder}")
    show(f"agent skills (for writing specs and projects): {install} copies them to match this version")
    return 0


def _new_from_scenario(args) -> int:
    from .ui import own_project  # the settings files are written by the code of the app

    if args.source is None:
        raise SpecError("--scenario names a scenario of a project: --from . --scenario 2050")
    root, folder = new.find_starter(args.source)[0], Path(args.name)
    out = own_project.save(root, args.scenario, folder, along=not args.alone, inputs=args.with_inputs)
    show("\n".join(own_project.lines(root, out)))
    show(f"next: {mark('next', f'cd {folder}')} and run {mark('next', 'choicegraph run')}")
    return 0


def add_copy(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "copy", help="copy one step's files (its spec, coefficients) from the project's parent into it, to edit them"
    )
    p.add_argument("steps", nargs="+", metavar="STEP", help="a step's name, such as tour_mode_choice")
    p.add_argument("--project", help="the project folder (default: the one this folder is in)")
    p.set_defaults(fn=cmd_copy)


def cmd_copy(args) -> int:
    for name in args.steps:
        got = own_files.copy(args.project, name)
        for path in got.made:
            others = got.shared.get(path)
            show(f"{mark('good', 'copied')} {path}" + mark("quiet", f" (also read by {few(others)})" if others else ""))
        for path in got.had:
            show(mark("quiet", f"already here: {path}"))
    return 0


def add_promote(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "promote",
        help="make a scenario the project, and keep what the project is now as a scenario: every one keeps its numbers",
        description="Make a scenario the project. The project as it is now becomes a scenario, of the name that --keep-as "
        "gives, and the scenarios that start from the project start from that one. So every scenario keeps its numbers, and "
        "the saved runs go along under their new names: none has to run again. To make the kept one the project is the way "
        "back.",
    )
    p.add_argument("scenario", metavar="NAME", help="a scenario of the project, such as 2050")
    p.add_argument("--project", help="the project folder (default: the one this folder is in)")
    p.add_argument(
        "--keep-as",
        metavar="NAME",
        help="what the project of now is called as a scenario from then on, such as today (default: the description: in "
        "project.yaml, where that is a name)",
    )
    p.add_argument(
        "--others",
        choices=("keep", "follow"),
        default="keep",
        help="the other scenarios that start from the project: keep their numbers, and start from the one that is kept "
        "(default), or follow: go on from the project, with its new numbers, and need a new run",
    )
    p.set_defaults(fn=cmd_promote)


def cmd_promote(args) -> int:
    from .ui import promote  # the settings files are written by the code of the app

    root = Path(args.project)
    keep = args.keep_as or promote.default_name(root)
    if not keep:
        raise SpecError("say what the project of now is called as a scenario from then on, such as --keep-as today")
    follow = promote.beside(root, args.scenario) if args.others == "follow" else ()
    show("\n".join(promote.lines(promote.promote(root, args.scenario, keep, follow))))
    return 0


def add_skills(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "skills",
        help="install or list the agent skills this version ships, for the agents that write specs and projects",
    )
    sk_sub = p.add_subparsers(dest="action", required=True)
    for action, text in [
        ("install", "copy the skills into the project's .claude/skills (or --user, --dir), stamped with this version"),
        ("list", "list the skills this version ships, and whether the target holds them at this version"),
    ]:
        one = sk_sub.add_parser(action, help=text)
        one.add_argument(
            "project", nargs="?", help="the project folder to put the skills in (default: the one this folder is in)"
        )
        one.add_argument("--user", action="store_true", help="the user's ~/.claude/skills instead of a project")
        one.add_argument("--dir", help="any folder to put the skills in")
        one.set_defaults(fn=cmd_skills)


def cmd_skills(args) -> int:
    here = None if args.user or args.dir else runs.find_project()  # a project left out is the one this folder is in
    folder = agent_skills.target(args.project or here, args.user, args.dir)
    if args.action == "install":
        for name in agent_skills.install(folder):
            show(f"{mark('good', 'installed')} {name} into {folder} (choicegraph {__version__})")
        again = mark("next", "choicegraph skills install")
        show(f"run {again} again after each upgrade, so the skills match the commands")
        return 0
    have = agent_skills.installed(folder)
    print(f"choicegraph {__version__} ships these skills; {folder}:")
    names = agent_skills.bundled()
    width = max(map(len, names)) + 2
    for name in names:
        if name not in have:
            state = mark("quiet", "not installed")
        elif have[name] == __version__:
            state = f"{mark('good', 'installed')}, choicegraph {__version__}"
        else:
            old = mark("care", f"installed from choicegraph {have[name] or 'an unknown version'}")
            state = f"{old}: run {mark('next', 'choicegraph skills install')}"
        show(f"  {name:<{width}}{state}")
    return 0


def add_import(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser("import", help="turn another tool's configs into a project: import activitysim CONFIGS OUT")
    im_sub = p.add_subparsers(dest="tool", required=True)
    ia = im_sub.add_parser(
        "activitysim", help="an ActivitySim configs folder into a project folder, and import_report.md of what is left"
    )
    ia.add_argument("configs", help="the configs folder (the first of activitysim run's -c flags)")
    ia.add_argument("out", help="the new project folder")
    ia.add_argument(
        "--configs-dir",
        action="append",
        default=[],
        metavar="DIR",
        help="more configs folders, as activitysim run's later -c flags: a file is taken from the first folder that has it",
    )
    ia.add_argument("--name", help="the project's name (default: the configs folder's example)")
    ia.set_defaults(fn=cmd_import)


def cmd_import(args) -> int:
    # here and not at the top, like compile_kernels below: they take 0.02 and 0.2 s to load, and few commands need them
    from .extensions.activitysim.importer.project import import_project

    out = Path(args.out)
    report = import_project([args.configs, *args.configs_dir], out, name=args.name)
    steps = sum(1 for m in report.models if m.step)
    left = [f"{len(report.rows)} rows not converted", f"{len(report.not_imported)} models not imported"]
    rows, models = (mark("care", x) if not x.startswith("0 ") else x for x in left)
    page = mark("next", str(out / "import_report.md"))
    show(f"{mark('good', f'made {out}')}: {steps} steps; {rows}, {models}; see {page}")
    if report.unfinished:
        check = mark("next", "choicegraph check")
        show(f"{check} fails until you write what is left: the project names it under not_imported:")
    return 0


def add_trace(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser("trace", help="where a column comes from and which steps use it: trace tours.cars")
    p.add_argument("column", help="table.column, such as tours.tour_mode")
    p.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    p.add_argument("--packages", help="comma-separated subset of packages")
    p.add_argument("--json", action="store_true", help="print the steps as JSON")
    p.set_defaults(fn=cmd_trace)


def cmd_trace(args) -> int:
    if (Path(args.column) / "project.yaml").exists():
        raise SpecError(f"the column comes first: choicegraph trace tours.tour_mode {args.column}")
    packages = package_list(args.packages)
    t = trace.trace(
        describe(args.project, packages), args.column, ProjectDecl.load(args.project).declarations(packages)
    )
    if args.json:
        print(json.dumps(t.to_json(), indent=1))
    else:
        show(trace.format_text(t))
    return 0


def add_fetch(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "fetch", help="download the data files that the project lacks, from the addresses in its project.yaml"
    )
    p.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    p.add_argument("--only", metavar="NAME", help="one entry of fetch:, by its name, also when no run needs its files")
    p.add_argument("--all", action="store_true", help="every entry of fetch: whose files are not there, needed or not")
    p.add_argument(
        "--run",
        action="store_true",
        help="run the commands under fetch: too: they are the project's own code, so trust who wrote it",
    )
    p.add_argument("--again", action="store_true", help="bring files that are there too, and write over them")
    p.add_argument(
        "--file", metavar="ARCHIVE", help="take the archive from this file and download nothing (with --only NAME)"
    )
    p.add_argument("--option", action="append", help="one of the project's own options, name=value (repeatable)")
    _folder_flags(p)
    p.set_defaults(fn=cmd_fetch)


def cmd_fetch(args) -> int:
    """Download what fetch: has an address for. A command under fetch: is the project's own code, so it is shown, and run
    only with --run."""
    from .core.check.ready import files_to_get, map_says
    from .core.settings import archive
    from .core.settings.fetch import run_command
    from .core.world.catalog import inputs_folder

    decl = ProjectDecl.load(args.project)
    given = option_pairs(args.option, "--option")
    check_options(given, decl, "--option")
    options = {**decl.options, **given}
    inputs = inputs_folder(decl.root, options)
    if args.file and not args.only:
        raise SpecError("--file ARCHIVE needs --only NAME, the entry of fetch: that it is of")
    if args.only:
        chosen = [f for f in decl.fetch if f.name == args.only]
        if not chosen:
            has = ", ".join(f.name for f in decl.fetch) or "none"
            raise SpecError(f"fetch: has no entry {args.only!r}; it has: {has}")
        wanted = chosen
    elif args.all:
        wanted = [f for f in decl.fetch if args.again or not archive.is_here(f, inputs)]
        if not wanted:
            print("every file is there")
            return 0
    else:
        lacks = files_to_get(decl, decl.inputs, options)
        shapes = [t for notes in map_says(decl, options) for t in notes]
        wanted = [t.fetch for t in [*lacks, *shapes] if t.fetch]
        if args.again:
            wanted += [f for f in decl.fetch if archive.has_any(f, inputs)]
        for t in (t for t in lacks if t.fetch is None):
            show(f"{problem(t.text)}, and fetch: does not say where from")
        if not wanted:
            print("nothing to bring" if lacks else "every file is there")
            return 1 if lacks else 0
    left = 0
    for fetch in dict.fromkeys(wanted):
        if not fetch.address and args.run:
            show(f"getting {fetch.name}: {fetch.shown(inputs)}")
            run_command(fetch, inputs, decl.root)
            continue
        if not fetch.address:
            left += 1
            show(f"{fetch.name} comes with a command of the project's own. Run it if you trust who wrote it:")
            show(f"      {mark('next', fetch.shown(inputs))}")
            continue
        came = archive.bring(
            fetch, inputs, say=print, again=args.again, file=args.file and Path(args.file).expanduser()
        )
        folder = fetch.folder(inputs)
        show(
            f"{mark('good', 'got')} {fetch.name}: {_many(len(came), 'file')} in {folder}"
            if came
            else f"{fetch.name}: every file is in {folder}"
        )
    return 1 if left else 0


def add_validate(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "validate",
        help="compare the saved base run with data that no calibration or estimation used, and write a report",
        description="Compare the saved base run with the data of validation/validation.yaml: shares and totals of a "
        "survey or a census, and traffic counts. No model runs and no coefficient moves. It writes report.html, "
        "measures.csv and rows.csv into the run's validation/ folder. Data that a calibration or an estimation used "
        "is shown apart and not counted. Only a base run is validated, never a scenario's. `check` finds mistakes in "
        "files and `compare activitysim` compares choices with ActivitySim's; `validate` compares with the real world.",
    )
    p.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    p.set_defaults(fn=cmd_validate)


def cmd_validate(args) -> int:
    say_local(args.project)
    out = validate.validate(args.project, say=show)
    show("\n".join(validate.lines(out)))
    return 1 if out.cannot else 0


def add_status(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser("status", help="which steps of a saved run an edit made stale; no data is loaded")
    p.add_argument("run", nargs="?", default="base", help="a saved run: its folder or its name (default base)")
    p.add_argument("project", nargs="?", help="the project folder (default: the one the run was made from)")
    p.add_argument(
        "--flow",
        help="the flow of run: to compare the run with, by name (default: the flow the run ran)",
    )
    p.add_argument(
        "--scenario",
        metavar="NAME|FILE",
        help="the scenario to compare the run with (default: the scenario the run ran, if any)",
    )
    p.add_argument("--json", action="store_true", help="print the stale steps as JSON")
    p.set_defaults(fn=cmd_status)


def cmd_status(args) -> int:
    run = runs.resolve_run(args.run, args.project)
    s = status.status(run, args.project, flow=args.flow, scenario=args.scenario)
    if args.json:
        print(json.dumps(s.to_json(), indent=1))
    else:
        show(status.format_text(s))
    return 1 if s.stale or s.gone else 0


def _say_skills(project) -> None:
    """A warning line when the project's agent skills were installed by another choicegraph version."""
    line = agent_skills.warn(project)
    if line:
        show(said(line), sys.stderr)


def add_ui(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "ui",
        help="open the project in the app, in your browser: the run order, each model's utilities and coefficients",
    )
    p.add_argument(
        "project",
        nargs="?",
        help="project folder (default: the project this folder is in; where there is none, a page to open or make one)",
    )
    p.add_argument("--port", type=int, default=0, help="the port on 127.0.0.1 (default: a free one)")
    p.add_argument("--no-open", action="store_true", help="print the address but do not open a browser")
    p.add_argument("--flow", help="the flow of run: to show, by name (default: the first one in project.yaml)")
    p.set_defaults(fn=cmd_ui)


def cmd_ui(args) -> int:
    from .ui.server import serve  # here: the other commands do without the server

    return serve(args.project, port=args.port, open_browser=not args.no_open, flow=args.flow)


def add_mcp(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "mcp",
        help="let an AI program on this computer, such as the Claude desktop app, read a project's totals, write scenarios and "
        "run them (Model Context Protocol; needs choicegraph[mcp])",
        description="Let an AI program on this computer use a project: it reads totals, writes new scenarios and runs them. The program "
        "starts this command by itself; type it in a terminal to read how to connect one.",
    )
    p.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    p.add_argument("--flow", help="the flow of run: to use, by name (default: the first one in project.yaml)")
    p.add_argument(
        "--name",
        default="",
        help="what you call the project in the chat, such as brisbane, when you connect several; the AI sees it",
    )
    p.set_defaults(fn=cmd_mcp)


def cmd_mcp(args) -> int:
    from .chat.connect import serve  # here: the other commands do without it

    return serve(args.project or ".", flow=args.flow, name=args.name)


def add_check(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "check",
        help="check declarations, models, links and measures; --data checks the input tables and skims too",
    )
    p.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    p.add_argument("--packages", help="comma-separated subset of packages")
    p.add_argument("--flow", help="the flow of run: to check, by name (default: the first one in project.yaml)")
    p.add_argument(
        "--scenario",
        metavar="NAME|FILE",
        help="check the project with scenarios/NAME.yaml, or the scenario file FILE (.yaml), applied, and the coefficient "
        "rows it changes",
    )
    p.add_argument(
        "--calibration",
        metavar="NAME",
        help="also check calibrations/NAME/calibration.yaml and say what it would do: its shifts, where a pass starts "
        "and stops, and the models each target is worked out from. Writes calibrations/NAME/parameters.csv, every "
        "cell that may move with its file, value, bounds, group and the targets it is linked to",
    )
    p.add_argument("--option", action="append", help="one of the project's own options, name=value (repeatable)")
    p.add_argument(
        "--data",
        action="store_true",
        help="also load the data and check it: every table against entities.yaml, and the skims that steps read. Every "
        "household, whatever sample: says, unless --sample is given. No model runs, but loading runs the project's "
        "python: and data: functions",
    )
    p.add_argument("--report-line", action="store_true", help=argparse.SUPPRESS)  # what --data found, for the app
    _data_flags(p)
    p.add_argument(
        "--blocks",
        action="store_true",
        help="also show the phase each step would run in under `run --blocks`: where the blocks start, which steps "
        "are put off, and what a run in blocks cannot do",
    )
    p.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="also list the files the project replaces and adds, what the kernels are given from NumPy, and what the "
        "inputs must hold",
    )
    p.add_argument(
        "--estimation",
        metavar="NAME",
        help="check estimations/NAME/estimation.yaml and its survey project instead: that each model can be computed "
        "alone, that the survey's files hold what was observed, and which coefficients would be fitted",
    )
    p.add_argument(
        "--validation",
        action="store_true",
        help="check validation/validation.yaml instead, from the files alone: its keys, its CSVs, the summaries and "
        "traffic counts it names. `choicegraph validate` compares a saved run with it",
    )
    p.set_defaults(fn=cmd_check)


def cmd_check(args) -> int:
    say_local(args.project)
    _say_skills(args.project)
    if args.validation:
        if args.data or args.estimation or args.calibration or args.scenario:
            raise SpecError("--validation checks the validation file of the project alone: leave out the other flags")
        return _check_validation(args)
    if args.estimation:
        if args.data:
            raise SpecError("--data loads the project's own data, not an estimation's: leave out one of the two flags")
        return _check_estimation(args)
    g = describe(
        args.project,
        package_list(args.packages),
        option_pairs(args.option, "--option"),
        flow=args.flow,
        scenario=args.scenario,
    )
    decl = ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario)

    def say(line: str) -> None:
        if args.verbose or line.startswith(("extends ", "note: ")):
            show(said(line) if line.startswith("note: ") else mark("quiet", line))

    say_extends(decl, say)
    name = mark("strong", f"{g.name}:")
    n_models = sum(n.kind == "model" for n in g.nodes.values())
    if len(decl.flows) > 1:
        show(f"{name} flows {', '.join(decl.flows)}; this checks {decl.flow} (--flow NAME checks another)")
    if not args.scenario and (left := scenarios.names(decl.chain)):
        are = "scenario {} is" if len(left) == 1 else "scenarios {} are"
        show(f"{name} {are.format(', '.join(left))} not checked (--scenario NAME checks one)")
    if g.order_text:
        show(f"{name} runs {g.order_text}")
    notes = [*g.notes, *g.details] if args.verbose else [*g.notes]
    if not g.problems:
        options = option_pairs(args.option, "--option")
        plan = make_plan(Project(decl, package_list(args.packages), options, build=False), g)
        # a project that blocks cannot run is always in one piece
        if not plan.problems and (own := plan.own_note(shared=True, mark=" (with `--workers`)")):
            notes.insert(len(g.notes), own)
    if notes:
        show(f"{name} {mark('care', _many(len(notes), 'note'))}")
        for n in notes:
            show(f"  - {problem(n)}")
    if g.to_get:  # not the project's fault, so not a problem of it: the check passes before the data is there
        show(f"{name} {mark('care', 'not on this machine yet, and a run needs it:')}")
        for t in g.to_get:
            show(f"  - {problem(t.text)}" + (f". {t.how}:\n      {mark('next', t.command)}" if t.command else ""))
    # the other flows of run: are checked too, unless --flow names one: a broken flow shows up at check, not when chosen
    others = (
        {}
        if args.flow
        else {
            f: describe(
                args.project,
                package_list(args.packages),
                option_pairs(args.option, "--option"),
                flow=f,
                scenario=args.scenario,
            ).problems
            for f in decl.flows
            if f != decl.flow
        }
    )
    if not g.problems and not any(others.values()) and args.calibration:
        g.problems += [Problem(p) for p in _check_calibration(args, g)]
    if not args.scenario:
        g.problems += [Problem(p) for p in scenarios.problems(decl.chain)]
    if not g.problems and not any(others.values()):
        show(
            f"{name} {mark('good', 'no problems')} in {_many(len(g.packages), 'package')} and {_many(n_models, 'model')} "
            + mark("quiet", f"(names and links checked{'' if args.data else '; data is not loaded'})")
            + (f"; every flow checked: {', '.join(decl.flows)}" if others else "")
        )
        failed = _check_data(args, decl, g) if args.data else 0
        return (_check_blocks(args, g) if args.blocks else 0) or failed
    for flow, problems in others.items():
        for p in problems:
            g.problems.append(p.of(f"flow {flow}: {p}"))
    failed = _say_problems(g.name, g.problems)
    if args.data:
        show(mark("care", "the data is not loaded: fix these first"))
        _report_line(args, problems=[str(p) for p in g.problems])
    return failed


def _many(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def _check_data(args, decl: ProjectDecl, g) -> int:
    """`check --data`: load the project and say what is wrong with its tables and skims. 1 when a run would stop, or a
    model could not use a value; warnings and notes alone are 0."""
    found, project = check_data(decl, package_list(args.packages), option_pairs(args.option, "--option"), g)
    name = mark("strong", f"{g.name}:")
    loaded = {}
    if project is not None:
        loaded = {
            table: rows.height
            for table in decl.inputs
            if table in project.declarations.entities and (rows := project.world.snapshot().raw(table)) is not None
        }
        if loaded:
            show(f"{name} " + mark("quiet", f"loaded {', '.join(f'{n:,} {table}' for table, n in loaded.items())}"))
    for lines, what, colour in (
        (found.errors, "problem in the data", "bad"),
        (found.warnings, "warning", "care"),
        (found.notes, "note", "care"),
    ):
        if lines:
            many = what.replace("problem in", "problems in") if len(lines) != 1 else what
            many = many if what.startswith("problem") else many + ("s" if len(lines) != 1 else "")
            show(f"{name} {mark(colour, f'{len(lines)} {many}')}")
            for line in lines:
                show(f"  - {problem(line)}")
    if not found.errors:
        after = ", but read the warnings" if found.warnings else ""
        show(f"{name} {mark('good', 'no problems in the data')}{after}")
    files = {table: str(decl.inputs[table].file) for table in loaded if decl.inputs[table].file}
    _report_line(args, loaded=loaded, files=files, errors=found.errors, warnings=found.warnings, notes=found.notes)
    return 1 if found.errors else 0


def _report_line(args, **found) -> None:
    """With --report-line, what `check --data` found as one line of JSON. problems: those of the plain check, with which the
    data is not loaded."""
    if args.report_line:
        said = {"problems": [], "loaded": {}, "files": {}, "errors": [], "warnings": [], "notes": [], **found}
        print(REPORT + json.dumps(said), flush=True)


def _check_estimation(args) -> int:
    """Whether the estimation can write its bundles, from the survey project's files alone."""
    found = estimation.survey(args.project, args.estimation)
    for n in [*found.graph.notes, *found.graph.details] if args.verbose else found.missing:
        show(f"  - {problem(n)}")
    if found.plan is not None and not found.plan.missing:  # without parameters: it may still be for its bundles alone
        try:
            estimate.need_parameters(found)
        except SpecError as exc:
            found.problems.append(Problem(str(exc)))
    if found.problems:
        return _say_problems(found.estimation.name, found.problems)
    for line in found.lines():
        show(line)
    checked = mark("quiet", "(names, links and columns checked; data is not loaded)")
    how = mark("next", f"`choicegraph estimate {args.estimation}`")
    show(
        f"{mark('strong', f'{args.estimation}:')} {mark('good', 'no problems')} {checked}. {how} checks each observed choice"
    )
    return 0


def _check_validation(args) -> int:
    """`check --validation`: what `validate` would compare, and the problems in the file that would stop it."""
    decl = ProjectDecl.load(args.project, flow=args.flow)
    found, compared = validate.problems(decl)
    if found:
        return _say_problems("validation", [Problem(p) for p in found])
    for line in compared:
        show(f"{mark('quiet', 'validation:')} {said(line)}")
    checked = mark("quiet", "(the files alone; no data is read and no run)")
    show(f"{mark('strong', 'validation:')} {mark('good', 'no problems')} {checked}")
    return 0


def _say_problems(name: str, problems: list[Problem]) -> int:
    show(f"{mark('strong', f'{name}:')} {mark('bad', _many(len(problems), 'problem'))}")
    for p in problems:
        show(f"  - {problem(p)}")
    return 1


def _check_calibration(args, g) -> list[str]:
    """`check --calibration NAME`: what the calibration would do, said, and the problems that would stop it."""
    try:
        cal = calibration.read(ProjectDecl.load(args.project).chain, args.calibration)
        decl = ProjectDecl.load(args.project, flow=cal.flow or args.flow)
        light = Project(decl, package_list(args.packages), option_pairs(args.option, "--option"), build=False)
        cal = observed.worked_out(decl, cal)
    except (SpecError, DataError) as exc:
        return [str(exc)]
    if cal.flow == args.flow or cal.flow is None:
        light.graph = g
    found, problems = calibrate.problems(light, cal)
    if found is None:
        return problems
    for line in calibrate.describe(light, found):
        show(f"{mark('quiet', f'{cal.label}:')} {said(line)}")
    table = calibration.table(found.shifts, calibrate.file_of(light, found), found.linked, found.link_shown)
    for line in calibration.table_lines(found.shifts, found.linked, found.link_shown):
        show(f"  {line}")
    out = decl.root / calibration.FOLDER / cal.name / "parameters.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    table.write_csv(out)
    file = mark("next", out.relative_to(decl.root).as_posix())
    show(f"{mark('quiet', f'{cal.label}:')} the {table.height} cells that may move are listed in {file}")
    return []


def _check_blocks(args, g) -> int:
    """`check --blocks`: the phase each step runs in under blocks (core.parallel.blocks), what that run would refuse, and
    the blocks the memory budget would pick."""
    packages, options = package_list(args.packages), option_pairs(args.option, "--option")
    decl = ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario)
    plan = make_plan(Project(decl, packages, options, build=False), g)
    show(mark("strong", "a run in blocks:"))
    for line in plan.lines():
        show(f"  {line}")
    for s in plan.steps:
        phase = f"{s.blocks} blocks" if s.phase == BLOCKS and s.blocks else PHASES[s.phase]
        show(f"    {mark('quiet', f'{phase:18s}')} {s}" + mark("quiet", f"  ({s.why})" if s.why else ""))
    for p in plan.problems:
        show(f"  - {mark('bad', p)}")
    limit, households = budget.settle(None, decl), budget.count_households(decl, options)
    if limit is not None and households is not None:
        with budget.learnt(runs.busiest_block(decl.root, list(plan.graph.packages))):
            print("  " + "\n  ".join(budget.pick(households, limit, plan=plan, tuned=decl.tuned).lines()))
    return 1 if plan.problems else 0


def add_estimate(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser("estimate", help="experimental: fit a model's coefficients to what a survey's people chose")
    p.add_argument("name", help="the estimation: estimations/NAME/estimation.yaml")
    p.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    how = p.add_mutually_exclusive_group()
    how.add_argument(
        "--bundle-only",
        action="store_true",
        help="write what each model computes from the survey to runs/NAME/estimation/ and stop, with nothing fitted",
    )
    how.add_argument(
        "--accept",
        action="store_true",
        help="run nothing: make the values of the last fit the project's own, each where the value it replaces stands: in "
        "the project's CSV, or under coefficients: in project.yaml",
    )
    how.add_argument(
        "--keep-as",
        metavar="SCENARIO",
        help="run nothing: make the fitted --specification a scenario of the project, whose own model stays as it is",
    )
    how.add_argument(
        "--new",
        metavar="SPECIFICATION",
        help="run nothing: make a specification, another way to write a model, in estimations/NAME/specifications/. It "
        "starts as the project's model is now, or as the --specification that is named",
    )
    how.add_argument(
        "--compare",
        nargs="*",
        metavar="SPECIFICATION",
        help="run nothing: list the specifications with what each fit found, and say which of two fits better: the project's "
        "own model and the one named, or the two named",
    )
    p.add_argument(
        "--specification",
        metavar="SPECIFICATION",
        help="fit this one of estimations/NAME/specifications/ and not the project's own model. With --accept it takes the "
        "place of the project's model, which is kept as a specification",
    )
    p.add_argument(
        "--model",
        action="append",
        default=[],
        help="with --new: a model of the estimation to write another way; give it again for more (default: the first)",
    )
    p.set_defaults(fn=cmd_estimate)


def cmd_estimate(args) -> int:
    """Write the bundle of every model of an estimation and fit its coefficients to them."""
    say_local(args.project)
    if args.new or args.keep_as or args.compare is not None or (args.accept and args.specification):
        return _specifications(args)
    if args.accept:
        decl = ProjectDecl.load(args.project)
        for line in estimate.accept(decl, args.name, runs.run_folder(args.project, args.name) / estimation.OUT):
            show(line)
        return 0
    found = estimation.survey(args.project, args.name, args.specification)
    if found.problems:
        return _say_problems(found.estimation.name, found.problems)
    if not args.bundle_only:
        estimate.need_parameters(found)
        if not args.specification:
            estimate.scenario(args.project, args.name).free()
    for line in found.lines():
        show(line)
    try:
        done = estimation.run(found, args.project, show, fit=not args.bundle_only)
    except DataError as exc:
        _say_error("estimate", str(exc))
        return 1
    show(f"wrote {mark('next', str(done.folder if args.bundle_only else done.folder / 'report.md'))}")
    empty = [w.model for w in done.written if not w.written]
    if empty:
        none = mark("care", f"no chooser could be used for {', '.join(empty)}")
        show(f"{none}; the reasons are above and in left_out.parquet")
    settled = all(lot.converged for lot in done.lots)
    if done.scenario is not None and args.specification:
        compare = mark(
            "next", f"`choicegraph estimate {args.name}{_given(args.project)} --compare {args.specification}`"
        )
        show(f"compare it with the project's own model: {compare}")
        show(f"run the project with it, which changes nothing in it: {mark('next', f'--scenario {done.scenario}')}")
        show(f"--specification {args.specification} --accept puts it in the project, --keep-as makes it a scenario")
    elif done.scenario is not None:
        given = _given(args.project)
        by = mark("next", f"--scenario {done.scenario.stem}")
        accept = mark("next", f"`choicegraph estimate {args.name}{given} --accept`")
        show(f"wrote {done.scenario}: run the project with the new values by {by}, or make them its own with {accept}")
    elif not args.bundle_only and settled:
        show(f"{mark('care', 'no coefficient could be fitted')}, so there are no new values; report.md says why")
    return 1 if empty or not settled else 0


def _given(project: str) -> str:
    """The project as a command names it, nothing from inside it: the command finds it by itself there."""
    here = runs.find_project()
    if here is not None and here.resolve() == Path(project).resolve():
        return ""
    return f" {subprocess.list2cmdline([project]) if sys.platform == 'win32' else shlex.quote(project)}"


def _specifications(args) -> int:
    """What `estimate` does with specifications besides fitting one."""
    from .core.estimation import overview, specifications, writing

    root, name, one = args.project, args.name, args.specification
    if args.new:
        est = estimation.read(ProjectDecl.load(root).chain, name)
        folder = specifications.new(root, est, args.new, one, args.model)
        show(f"wrote {mark('next', str(folder))}, as {one or 'the project'} has it now: change its specs there")
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            show(f"  {path.relative_to(folder).as_posix()}")
        fits = mark("next", f"`choicegraph estimate {name}{_given(root)} --specification {args.new}`")
        show(f"then fit it with {fits}")
        return 0
    if args.compare is not None:
        if len(args.compare) > 2:
            raise SpecError("--compare: name one specification, to set it beside the project's own model, or two")
        listed = overview.listing(root, name)
        for line in overview.lines(listed):
            show(line)
        if args.compare:
            first, second = [overview.of(listed, n) for n in ([specifications.PROJECT] * 2 + args.compare)[-2:]]
            for line in ["", *overview.pair_lines(first, second)]:
                show(line)
        return 0
    if not one:
        raise SpecError("--keep-as: say which one with --specification")
    fit = writing.fit_of(root, name, one)
    if args.keep_as:
        made = writing.keep(root, fit, args.keep_as)
        show(f"wrote {made[0]}: run it with {mark('next', f'--scenario {args.keep_as}')}")
        show(note(writing.SAME_MODEL))
        return 0
    for line in writing.replacing(root, fit).write():
        show(line)
    return 0


def add_config(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "config", help="print what project.yaml resolves to, each value with the file it came from (no run)"
    )
    p.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    p.add_argument("--option", action="append", help="option, name=value, as a run would be given it (repeatable)")
    _data_flags(p)
    p.add_argument(
        "--scenario",
        metavar="NAME|FILE",
        help="show the project with scenarios/NAME.yaml, or the scenario file FILE (.yaml), applied, as its run would see it",
    )
    p.set_defaults(fn=cmd_config)


def cmd_config(args) -> int:
    """Print what project.yaml resolves to, and which file each value came from. Nothing is run or loaded."""
    decl = ProjectDecl.load(args.project, scenario=args.scenario)
    options = option_pairs(args.option, "--option")
    check_options(options, decl, "--option")
    rows = extends.config_rows(decl, options)
    files = " over ".join(layer.label for layer in reversed(decl.scenario.layers)) if decl.scenario else ""
    show(f"{mark('strong', f'{decl.name}:')} {decl.root}" + (f" with {files}" if files else ""))
    for layer in decl.chain[1:]:
        show(mark("quiet", f"extends {layer.label}: {layer.folder}"))
    width = max([len(k) for k, _, _ in rows] + [4])
    value = max([len(v) for _, v, _ in rows] + [5])
    parents = {layer.label for layer in decl.chain[1:]}
    for key, text, source in rows:  # what this project sets itself stands out from what it takes over
        style = "quiet" if source == extends.BY_DEFAULT or source in parents else "strong"
        show(f"  {mark(style, f'{key:<{width}}')}  {text:<{value}}  {mark(style, source)}")
    return 0


def add_compile(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "compile", help="build the kernels the project's models need, so that runs start warm; no data is loaded"
    )
    p.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    p.add_argument("--packages", help="comma-separated subset of packages")
    p.add_argument("--flow", help="the flow of run: to compile for, by name (default: the first one in project.yaml)")
    p.add_argument("--option", action="append", help="one of the project's own options, name=value (repeatable)")
    _data_flags(p)
    p.add_argument(
        "--processes", type=int, help="kernels to compile at once, in separate processes (default 4 or fewer)"
    )
    p.add_argument("--list", action="store_true", help="say which kernels there are and compile none")
    p.add_argument("--cores", metavar="N", help=CORES_HELP)
    p.set_defaults(fn=cmd_compile)


def cmd_compile(args) -> int:
    if not worth.NUMBA:
        raise NotRun(f"there is nothing to compile: {worth.WITHOUT}")
    from .core.compile_kernels import (
        Helper,
        Kernel,
        built_types,
        compile_all,
        compiled_models,
        find,
        helpers,
        store_types,
    )

    options = option_pairs(args.option, "--option")
    problems = describe(args.project, package_list(args.packages), options, flow=args.flow).problems
    if problems:
        raise NotRun("check found problems, so nothing was compiled:", problems)
    try:
        project = Project(
            ProjectDecl.load(args.project, flow=args.flow), package_list(args.packages), options, build=False
        )
        kernels, refused = find(compiled_models(project))
    except (KeyError, ValueError) as exc:
        raise SpecError(str(exc)) from exc
    for model, reason in refused.items():
        show(mark("quiet", f"  {model}: no kernel plan, so NumPy computes its utilities: {reason}"))
    if not kernels:
        print(f"{project.decl.name}: no model has a kernel to compile")
        return 0
    names = lambda k: k.label
    if args.list:  # looks at the store if it is built, and builds nothing
        listed: list[Kernel | Helper] = [*kernels, *helpers(store_types(project)[0])]
        for k in listed:
            print(f"  {names(k)}: {k.what}")
        print(f"{len(kernels)} kernels and their helpers, kept in {cache.folder()}")
        return 0
    try:
        types, unbuilt = built_types(project)  # as a run does: a kernel is built for the types of its skims
    except (KeyError, ValueError, OSError) as exc:
        raise SpecError(f"the skim store could not be built: {exc}") from exc
    if unbuilt:
        raise SpecError(
            f"the skim store {unbuilt[0]} is not built and there is nothing to build it from. Kernels are"
            " built for the types of the skims a run reads, and the store keeps them as codes: compile once it exists"
        )
    todo: list[Kernel | Helper] = [*kernels, *helpers(types)]
    name = mark("strong", f"{project.decl.name}:")
    show(f"{name} {len(kernels)} kernels and {len(todo) - len(kernels)} helpers to build")
    start, fresh, failed = time.perf_counter(), 0, 0
    try:
        for done in compile_all(todo, args.processes, types):
            fresh += done.compiled
            how = (
                f"compiled in {done.seconds:.1f} s"
                if done.compiled
                else mark("quiet", f"in the cache already ({done.seconds:.1f} s)")
            )
            show(f"  {names(done.kernel)}: {how}")
    except Exception as exc:  # a compile that fails says why; the run would stop at it as well
        show(f"{mark('bad', 'stopped:')} a kernel did not compile: {type(exc).__name__}: {exc}", sys.stderr)
        failed = 1
    show(
        f"{mark('bad' if failed else 'good', f'{fresh} of {len(todo)} kernels compiled')} in "
        f"{time.perf_counter() - start:.1f} s, kept in {cache.folder()}; "
        "a run on this machine now loads them (a new CPU model compiles them again)"
    )
    return failed


def add_tune(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "tune",
        help="find how many blocks of households are best run at once on this machine, and save it as max_workers: in "
        "local.yaml",
    )
    p.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    p.add_argument("--packages", help="comma-separated subset of packages")
    p.add_argument("--flow", help="the flow of run: to time, by name (default: the first one in project.yaml)")
    p.add_argument("--option", action="append", help="one of the project's own options, name=value (repeatable)")
    _data_flags(p)
    p.add_argument("--memory", metavar="GB", help="the memory a run may use, as for run (16, 16GB or 80%%)")
    p.add_argument("--cores", metavar="N", help=CORES_HELP)
    p.add_argument("--dry-run", action="store_true", help="time and say, and save nothing")
    p.set_defaults(fn=cmd_tune)


def cmd_tune(args) -> int:
    from .core.tune import tune
    from .machine.memory import parse_memory

    request = RunRequest(
        project=args.project,
        packages=package_list(args.packages),
        options=option_pairs(args.option, "--option"),
        flow=args.flow,
        memory=None if args.memory is None else parse_memory(args.memory, "--memory"),
        save=False,
    )
    return 0 if tune(request, dry_run=args.dry_run) is not None else 1


def add_benchmark(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "benchmark",
        help="time the project on this computer: how long a run takes and how much memory it needs (tune, not this, "
        "finds and saves how many blocks to run at once)",
    )
    p.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    p.add_argument("--runs", type=int, default=3, metavar="N", help="timed runs; the middle one counts (default 3)")
    p.add_argument(
        "-o",
        "--out",
        metavar="FOLDER",
        help="where benchmark.json and each run's output go (default: PROJECT/benchmarks/DATE-TIME). With a folder "
        "of an earlier benchmark of the same flags, the runs that are done are kept",
    )
    p.add_argument(
        "--anyway",
        action="store_true",
        help="time the runs although the computer is on battery or busy; benchmark.json says so",
    )
    # what is run, as for run
    p.add_argument("--packages", help="comma-separated subset of packages")
    p.add_argument("--flow", help="the flow of run: to time, by name (default: the first one in project.yaml)")
    p.add_argument("--scenario", metavar="NAME|FILE", help="time the project with this scenario, as for run")
    p.add_argument(
        "--seed", type=int, metavar="K", help="the seed of the random draws, instead of project.yaml's seed:"
    )
    _data_flags(p)
    p.add_argument("--option", action="append", help="one of the project's own options, name=value (repeatable)")
    p.add_argument("--memory", metavar="GB", help="the memory a run may use, as for run (16, 16GB or 80%%)")
    p.add_argument("--cores", metavar="N", help=CORES_HELP)
    p.add_argument("--workers", metavar="N", help="blocks of households run at the same time, as for run")
    p.add_argument("--blocks", metavar="B", type=int, help="the number of blocks of households, as for run")
    p.add_argument("--no-compile", action="store_true", help="time runs that do not compile their kernels, as for run")
    p.set_defaults(fn=cmd_benchmark)


def cmd_benchmark(args) -> int:
    from .core.benchmark import Benchmark, Uncounted, benchmark

    flags: list[str] = []
    named: list[str] = []  # as flags, without the folders
    for name in ("packages", "flow", "scenario", "seed", "memory", "cores", "workers", "blocks"):
        if (value := getattr(args, name)) is not None:
            flags += [f"--{name}", str(value)]
            named += [f"--{name}", Path(value).name if name == "scenario" else str(value)]
    if args.no_compile:
        flags.append("--no-compile")
        named.append("--no-compile")
    for option in args.option or []:
        flags += ["--option", option]
        key, _, value = option.partition("=")
        if key not in (INPUTS_OPTION, SKIMS_OPTION):
            named += ["--option", f"{key}={Path(value).name}" if key == "sample" else option]
    request = RunRequest(
        project=args.project,
        packages=package_list(args.packages),
        options=option_pairs(args.option, "--option"),
        flow=args.flow,
        scenario=args.scenario,
        seed=args.seed,
        compile=not args.no_compile,
        save=False,
    )
    asked = Benchmark(
        request,
        tuple(flags),
        tuple(named),
        times=args.runs,
        out=None if args.out is None else Path(args.out).expanduser().absolute(),
        anyway=args.anyway,
    )
    try:
        benchmark(asked)
    except Uncounted as exc:
        _say_error("benchmark", str(exc))
        return 1
    return 0


def add_run(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser("run", help="run the project in its run order")
    # what to run
    p.add_argument(
        "project",
        nargs="?",
        help="the project folder (default: the project this folder is in; left out with --from, which knows it)",
    )
    p.add_argument("--packages", help="comma-separated subset of packages")
    p.add_argument(
        "--flow",
        help="the flow of run: to run, by name (default: the first one in project.yaml; the run is then named "
        "after the flow unless --name is given, when it is not the default flow)",
    )
    p.add_argument(
        "--scenario",
        metavar="NAME|FILE",
        help="run the project with scenarios/NAME.yaml applied, or with the scenario file FILE, a path that ends in .yaml: "
        "the constants, coefficients, inputs, skims and options it changes. The run is saved to runs/NAME (the "
        "file's name without .yaml) unless --name is given, and keeps the base's seed. Several, a,b, run side by side",
    )
    p.add_argument(
        "--seed", type=int, metavar="K", help="the seed of the random draws, instead of project.yaml's seed:"
    )
    p.add_argument(
        "--seeds",
        type=int,
        metavar="N",
        help="run the project, or each scenario of --scenario, N times, with the seed and the ones after it, each "
        "saved to runs/NAME/seed_K. Run the base and a scenario with the same --seeds, and compare gives the range "
        "of each change",
    )
    p.add_argument(
        "--cold",
        action="store_true",
        help="run every step of a scenario, its loop from the project's skims and its shadow prices afresh, as the base run "
        "did, instead of taking the steps before its change, the final road times and the prices from the base run",
    )
    p.add_argument(
        "--base",
        metavar="RUN",
        help="the run that a scenario takes the steps before its change from, and starts from the final road times and shadow "
        "prices of: a run's name or its folder "
        "(default: the run of the scenario that it starts from, else the run of its flow without a scenario, base). compare "
        "then puts the run beside that one",
    )
    p.add_argument("--steps-from", metavar="RUN", help=argparse.SUPPRESS)  # what a study and a batch give their runs
    p.add_argument("--mode", choices=["micro", "fractional"], help="default micro")
    _data_flags(p)
    p.add_argument("--option", action="append", help="one of the project's own options, name=value (repeatable)")

    # where it is saved
    p.add_argument(
        "--name",
        help="the run's name: it is saved to PROJECT/runs/NAME (default base). A rerun under the same name "
        "replaces that run; another name keeps both",
    )
    p.add_argument("--out", help="save the run to exactly this folder, instead of PROJECT/runs/NAME")
    p.add_argument(
        "--no-save",
        action="store_true",
        help="keep nothing: the run's files go to a temporary folder that is removed when it ends",
    )

    # checkpoints, and carrying on from one
    p.add_argument(
        "--until",
        metavar="STEP",
        help="stop before this step and save a checkpoint to the run's folder, to carry on from with --from",
    )
    p.add_argument(
        "--checkpoint",
        metavar="STEPS",
        help="save a checkpoint to the run's state/checkpoints/ folder after these steps as the run goes: all, stages (the "
        "last step of each stage), none or step names a,b (default: checkpoints: under save: in project.yaml, else stages "
        "for a run that scenarios start from)",
    )
    p.add_argument(
        "--checkpoint-keep",
        choices=["all", "latest"],
        help="latest leaves only the newest checkpoint folder, for tight disks",
    )
    p.add_argument(
        "--resume-after",
        metavar="STEP",
        help="with --from a run's folder: carry on from the checkpoint made after this step (default: the latest "
        "before the first step that `choicegraph status` calls stale)",
    )
    p.add_argument(
        "--from",
        dest="resume_from",
        metavar="FOLDER",
        help="carry on from a checkpoint (made with --until or --checkpoint: the folder of the run or of one checkpoint), through the "
        "rest of the run; --name (or --out) then gets the finished run and the checkpoint is left as it was",
    )

    # the memory and the cores it may use
    p.add_argument(
        "--workers",
        metavar="N",
        help="run N blocks of households at the same time (a number; 1: one after another; auto: as many as the cores, up to 8 or half of them, "
        "in blocks however small the run). The shared phase (steps where households meet) runs on N processes too when shadow prices are the "
        "only place they meet, else on one. The choices are the same as in one piece. Default: as many as the cores (up to 8, or half of them) and the memory allow, and one piece "
        "for a run so small that blocks would save little time",
    )
    p.add_argument(
        "--blocks",
        metavar="B",
        type=int,
        help="the number of blocks of households, instead of the one --memory (or --workers) picks; the peak memory "
        "is set by the size of a block. Rarely needed",
    )
    p.add_argument(
        "--memory",
        metavar="GB|PERCENT",
        help="the memory the run may use, in GB (16 or 16GB) or as a percent of the machine's memory (80%%), of its own (the skims, which every process shares, are not "
        "counted). choicegraph picks how many blocks of households to run, and how many at once, to stay "
        "under it. Default: local.yaml's memory:, else the memory available at start less 10%% of the machine's. --workers and --blocks override",
    )
    p.add_argument(
        "--at-once",
        type=int,
        metavar="N",
        help="with --seeds or several scenarios: how many runs go at the same time. Default: as many as the memory "
        "(--memory) and the cores allow, else one after another",
    )
    p.add_argument("--cores", metavar="N", help=CORES_HELP)

    # what it prints
    p.add_argument(
        "--heartbeat",
        metavar="SECONDS",
        help="the seconds between the lines a run in blocks says how far it is (0: none). "
        "Default: heartbeat: in local.yaml, else 120",
    )
    p.add_argument("-q", "--quiet", action="store_true", help="print no row per step")
    p.add_argument(
        "--verbose",
        action="store_true",
        help="print what otherwise only goes to the run's run.log: a line for every step of every block, what the "
        "project replaces of the extensions, and the plan of the phases",
    )

    p.add_argument(
        "--no-compile",
        action="store_true",
        help="do not compile the kernels the cache lacks before the run starts (they compile when a step first "
        "needs them; for tests and quick small runs). `choicegraph compile` does it without a run",
    )
    p.set_defaults(fn=cmd_run)


def cmd_run(args) -> int:
    if args.resume_from and Path(args.resume_from).name == args.resume_from:  # a run's name; a path says itself
        args.resume_from = runs.resolve_run(args.resume_from)
    request = RunRequest.from_args(args)
    request.check()
    if args.seeds is not None and args.resume_from:
        raise NotRun("--seeds cannot go with --from: a checkpoint carries on with the seed its run had")
    if args.project:
        _say_skills(args.project)
    if args.seeds is not None or (args.scenario and len(listed(args.scenario)) > 1):
        return run_each(args)
    if args.at_once is not None:
        raise NotRun("--at-once goes with --seeds or several scenarios (--workers N runs one run on N processes)")
    return 0 if execute(request).error is None else 1


def add_study(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "study",
        help="run the project many times with uncertain numbers drawn, and say how far its results can move and why",
        description="Run studies/NAME.yaml: the project as it is, then again with each draw of the numbers the file says "
        "are uncertain, and the same for its scenarios. Prints the range of the main results and the input that moves "
        "each most; every result is in runs/NAME/ (report.html, ranges/, effects.csv). Stopped, or given more --runs, "
        "the same command carries on from the runs that are there.",
    )
    p.add_argument("study", nargs="?", metavar="NAME", help="the study: studies/NAME.yaml (left out: list them)")
    p.add_argument("project", nargs="?", help="the project folder (default: the project this folder is in)")
    p.add_argument("--runs", type=int, metavar="N", help="how many draws to make, instead of the file's runs:")
    p.add_argument(
        "--plan",
        action="store_true",
        help="check the study and say what varies, by how much and how many runs that takes; run nothing",
    )
    p.add_argument(
        "--again",
        action="store_true",
        help="make every run again, also those that are there: needed once the project or the ranges have changed. Leave it "
        "out to carry on a study that stopped",
    )
    p.add_argument("--flow", help="the flow of run: to run, by name (default: the first one in project.yaml)")
    _data_flags(p)
    p.add_argument("--option", action="append", help="one of the project's own options, name=value (repeatable)")
    p.add_argument(
        "--at-once",
        type=int,
        metavar="N",
        help="how many runs go at the same time. Default: as many as the memory (--memory) and the cores allow",
    )
    p.add_argument(
        "--memory",
        metavar="GB|PERCENT",
        help="the memory all the runs may use together, as for choicegraph run. Default: local.yaml's memory:, else the "
        "memory available",
    )
    p.add_argument("--cores", metavar="N", help=CORES_HELP)
    p.set_defaults(fn=cmd_study)


def cmd_study(args) -> int:
    from .core.study import format_studies, run_study

    if args.study is None:
        show("\n".join(format_studies(args.project, args.flow)))
        return 0
    if args.at_once is not None and args.at_once < 1:
        raise NotRun("--at-once is at least 1")
    return run_study(args)


def add_find(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "find",
        help="find the value of one number at which a result is what you want, by running the model",
        description="Find the value of one number of the project, such as a toll or a cost per mile, at which a result "
        "is what you want: `choicegraph find costPerMile --between 18 73 --until 'trip_mode_choice[DRIVE*]' --is -5%%`. "
        "Three values run at the same time, then one after another, each nearer, until the result is near enough. "
        "The answer comes with the range that chance alone gives it. The runs are in runs/NAME/; stopped, the same command "
        "carries on from them, and another goal for the same number uses them again.",
    )
    p.add_argument(
        "what",
        metavar="NUMBER",
        help="what to change: a constant (costPerMile), one number of a table of constants (fare_factor[bus]), or skims by "
        "name (*_FAR), which are read times the number",
    )
    p.add_argument("project", nargs="?", help="the project folder (default: the project this folder is in)")
    p.add_argument(
        "--between",
        nargs=2,
        required=True,
        metavar=("LOW", "HIGH"),
        help="the lowest and the highest value to try, or changes from the project's own as +10%%",
    )
    p.add_argument(
        "--until",
        required=True,
        metavar="TABLE[ROWS]",
        help="the result to watch: a table of the Results screen (a model's or a summary's), and in brackets its rows, "
        "added up: * is any text, a|b either, a/b one for each column that names the rows, and a nest is all its alternatives",
    )
    p.add_argument(
        "--is",
        required=True,
        metavar="GOAL",
        help="what the result is to be: a change from the base (-5%%, +2000), or the value itself (330000; 12%% of a share)",
    )
    p.add_argument("--value", metavar="COLUMN", help="what to watch of the table: count (the default), share, mean ...")
    p.add_argument(
        "--within",
        metavar="NEAR",
        help="how near is near enough, as 0.1%% or 500. Default: a hundredth of the way to the goal",
    )
    p.add_argument("--runs", type=int, default=10, metavar="N", help="the most runs to make (default 10)")
    p.add_argument("--keep", metavar="SCENARIO", help="write the answer as scenarios/SCENARIO.yaml")
    p.add_argument("--base", metavar="RUN", help="the saved run to start from (default: the project's own, runs/base)")
    p.add_argument("--name", help="the folder in runs/ for the runs (default: find- and the number's name)")
    p.add_argument("--again", action="store_true", help="make every run again, also those that are there")
    p.add_argument("--flow", help="the flow of run: to run, by name (default: the first one in project.yaml)")
    p.add_argument(
        "--at-once",
        type=int,
        metavar="N",
        help="how many runs go at the same time. Default: as many as the memory (--memory) and the cores allow",
    )
    p.add_argument(
        "--memory",
        metavar="GB|PERCENT",
        help="the memory all the runs may use together, as for choicegraph run. Default: local.yaml's memory:, else the "
        "memory available",
    )
    p.add_argument("--cores", metavar="N", help=CORES_HELP)
    p._negative_number_matcher = re.compile(r"^-(\d[\d,]*\.?\d*|\.\d+)%?$")  # -5% is no flag
    p.set_defaults(fn=cmd_find)


def cmd_find(args) -> int:
    from .core.find import run_find

    if args.at_once is not None and args.at_once < 1:
        raise NotRun("--at-once is at least 1")
    return run_find(args)


def add_explain(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser("explain", help="why choosers chose what they chose, from a saved run")
    p.add_argument("run", help="a saved run: its folder, or its name in this project's runs/")
    p.add_argument("model")
    p.add_argument(
        "--pass",
        dest="loop_pass",
        type=int,
        metavar="K",
        help="explain pass K of the loop, not the last one (of a run made with save: {passes: ...})",
    )
    p.add_argument("--where", action="append", help="filter, e.g. chosen_zone=412 or option=bus (repeatable)")
    p.add_argument("--top", type=int, default=3, help="how many reasons to name for and against (default 3)")
    p.add_argument("--detail", action="store_true", help="a table of every term, side by side with the best rivals")
    p.add_argument(
        "--what-if",
        action="append",
        nargs="?",
        const="",
        metavar="PART=TIMES",
        help="what would have changed the choices, with the same random draws: every part of the utility by itself, or "
        "one that counts so many times as much, e.g. --what-if parking=2 (repeatable)",
    )
    p.add_argument("--shares", action="store_true", help="print shares by option instead")
    p.add_argument(
        "--analytic",
        action="store_true",
        help="with --shares: the shares the model's probabilities give, against the logged choices and their z",
    )
    p.add_argument("--by", action="append", help="with --analytic: a chooser column to group by (repeatable)")
    p.set_defaults(fn=cmd_explain)


def cmd_explain(args) -> int:
    run = runs.resolve_run(args.run)
    if args.loop_pass is not None:
        run = passes.find(run, args.model, args.loop_pass)
    project = Project.load(run)
    if (args.analytic or args.by) and not args.shares:
        raise SpecError("--analytic and --by go with --shares")
    if args.what_if and (args.shares or args.detail):
        raise SpecError(f"--what-if is an answer of its own, without --{'shares' if args.shares else 'detail'}")
    change = option_pairs([item for item in args.what_if or () if item], "--what-if")
    if args.analytic and args.where:
        raise SpecError(
            "--analytic computes utilities for every chooser the run logged; group them with --by instead of --where"
        )
    filters = {"model": args.model, **option_pairs(args.where, "--where")}
    models = project.log.models
    if filters["model"] not in models:
        hint = near(filters["model"], models, f"; its models: {', '.join(models)}")
        raise SpecError(f"{run} has no model {filters['model']!r}{hint}")
    try:
        q = project.log.where(**filters)
    except (KeyError, TypeError, ValueError, pl.exceptions.PolarsError) as exc:
        message = str(exc.args[0] if exc.args else exc).splitlines()[0]  # polars adds the query plan below
        raise SpecError(f"cannot filter: {message}") from exc
    if args.shares and args.analytic:
        try:
            call = project.model(args.model)
            table = call.check(by=args.by)
        except (ChoicegraphError, KeyError) as exc:
            raise SpecError(f"cannot compare: {str(exc.args[0] if exc.args else exc).splitlines()[0]}") from exc
        show(why_words.against_the_model(table))
        return 0
    if args.shares:
        show(why.shares(project, q))
        return 0
    where = {k: v for k, v in filters.items() if k != "model"}
    show(why.explain(project, args.model, args.top, args.detail, change or bool(args.what_if), **where).marked)
    return 0


def _load_spec_in_project(path):
    """The spec at path, reading the constants (c.name) of the project it sits in, the nearest folder above it with a
    project.yaml, the coefficients that the project changes, and the files it names from the folders of its package, as a
    run does. A spec outside any project loads on its own."""
    path = Path(path).resolve()
    home = next((f for f in path.parents if (f / "project.yaml").exists()), None)
    if home is None:
        return load_spec(path)
    project = ProjectDecl.load(home)
    inside = path.relative_to(home).parts
    in_package = len(inside) > 2 and inside[0] == "packages"
    spec = load_spec(path, folders=tuple(package_roots(project.folders, inside[1])) if in_package else ())
    overlay_constants(spec, project.constants)
    if in_package and project.changed_rows:
        own = spec.coefficients
        overlay_coefficients(spec, project.declarations().packages.values())
        if spec.coefficients != own:
            show(note("with the values that coefficients: in project.yaml changes"), sys.stderr)
    return spec


def add_coefficients(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "coefficients", help="print a spec's coefficients: by key and alternative for p.name[..., alt]"
    )
    p.add_argument("spec", help="a model's spec file; its coefficients: CSV is read")
    p.add_argument("names", nargs="*", help="parameters to show (default: all)")
    p.set_defaults(fn=cmd_coefficients)


def cmd_coefficients(args) -> int:
    compiled = compile_model(_load_spec_in_project(args.spec))
    names = args.names or sorted(set(compiled.coefficients["name"].to_list()))
    with pl.Config(tbl_rows=-1, tbl_cols=-1, tbl_hide_dataframe_shape=True, tbl_hide_column_data_types=True):
        for name in names:
            print(f"{name}:")
            print(compiled.coefficient_table(name).with_columns(pl.selectors.float().cast(pl.String).fill_null("")))
    return 0


def add_spec(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser("spec", help="show how a model spec reads: spec show SPEC prints its terms and attributes")
    show = p.add_subparsers(dest="what", required=True).add_parser(
        "show", help="print the terms by alternative, then the attribute grid"
    )
    show.add_argument("spec", help="a model's spec file")
    show.add_argument("--width", type=int, default=40, help="characters of an expression to print (default 40)")
    show.set_defaults(fn=cmd_spec_show)


def cmd_spec_show(args) -> int:
    spec = _load_spec_in_project(args.spec)
    compiled = compile_model(spec)
    alts = list(spec.alternative_names)
    config = pl.Config(
        tbl_rows=-1,
        tbl_cols=-1,
        tbl_width_chars=10_000,
        fmt_str_lengths=args.width,
        tbl_hide_dataframe_shape=True,
        tbl_hide_column_data_types=True,
    )
    with config:
        print(f"{spec.name} terms (the coefficient's value; blank: the term does not enter):")
        terms: dict[str, list] = {"term": list(spec.written)}
        for alt in compiled.spec.alternatives:
            terms[alt.name] = [None if item is None else compiled.cell(item) for item in alt.items]
        print(pl.DataFrame(terms, schema=dict.fromkeys(terms, pl.String)).fill_null(""))
        if spec.attributes:
            rows: dict[str, list] = {"alternative": alts}
            for name, values in spec.attributes.items():
                rows[name] = [values.get(a) for a in alts]
            print(f"{spec.name} attributes (a blank reads as 0):")
            print(pl.DataFrame(rows, schema=dict.fromkeys(rows, pl.String)).fill_null(""))
    return 0


def add_tables(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "tables", help="describe every table, as a page or as Markdown: its columns, units, ranges, codes and links"
    )
    p.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    p.add_argument("--packages", help="comma-separated subset of packages")
    p.add_argument(
        "-o", "--out", help="file to write: .html for a page, else Markdown; without it, the Markdown goes to stdout"
    )
    p.set_defaults(fn=cmd_tables)


def cmd_tables(args) -> int:
    packages = package_list(args.packages)
    g = describe(args.project, packages, {})  # what the steps read, for the columns an input must fill
    decl = ProjectDecl.load(args.project).declarations(packages)
    if args.out and render.SUFFIX.get(Path(args.out).suffix.lower()) == "html":
        text = tables_page.to_html(g.name, decl, g.needs)
    else:
        text = to_markdown(decl, g.needs)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


def add_schema(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser("schema", help="write JSON Schemas so editors check and complete the project's YAML")
    p.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    p.add_argument("--out", help="folder for the schemas (default: PROJECT/.choicegraph/schemas)")
    p.add_argument("--vscode", action="store_true", help="also set yaml.schemas in PROJECT/.vscode/settings.json")
    p.set_defaults(fn=cmd_schema)


def cmd_schema(args) -> int:
    project = Path(args.project)
    if not (project / "project.yaml").exists():
        raise SpecError(f"{project}: no project.yaml")
    folder = Path(args.out) if args.out else project / ".choicegraph" / "schemas"
    files = schema.write(folder)
    print(f"wrote {len(files)} schemas to {folder}")
    setting = schema.vscode_settings(project, files)
    if not args.vscode:
        show(
            f"VS Code (YAML extension): add this to .vscode/settings.json, or run again with {mark('next', '--vscode')}"
        )
        print(json.dumps(setting, indent=2))
        return 0
    path = project / ".vscode" / "settings.json"
    current = {}
    if path.exists():
        try:
            current = json.loads(path.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError:
            print(f"{path} is not plain JSON (comments?), so it is left as it is; add this to it:")
            print(json.dumps(setting, indent=2))
            return 0
    current["yaml.schemas"] = {**(current.get("yaml.schemas") or {}), **setting["yaml.schemas"]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=2) + "\n", encoding="utf-8")
    print(f"set yaml.schemas in {path}")
    return 0


def _find_project(args) -> None:
    """A project left out is the one this folder is in. `run --from` knows its project; `list`, `compare`, `status` and
    `skills` look for it themselves (a run given as a folder needs none)."""
    left_out = hasattr(args, "project") and args.project is None
    if not left_out or args.command in ("list", "compare", "status", "skills") or getattr(args, "resume_from", None):
        return
    found = runs.find_project()
    if found is None and args.command != "ui":  # the app opens on its first page, where a project is picked or made
        raise SpecError("no project folder given, and no project.yaml in this folder or above")
    args.project = found and str(found)


class _Parser(argparse.ArgumentParser):
    """A parser that takes a flag only as it is written in full: a short form that works today would stop working once
    another flag starts the same way. The parsers of the commands are made of this class too."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**{"allow_abbrev": False, **kwargs})

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        show(f"{mark('bad', f'{self.prog}: error:')} {message}", sys.stderr)
        sys.exit(2)


def add_prune(commands: argparse._SubParsersAction) -> None:
    p = commands.add_parser(
        "prune",
        help="free the disk that the runs take: lists what can go, and deletes only what you ask for",
        description="With none of --failed, --checkpoints, --detail and --run it lists what can go and deletes nothing. "
        "It never touches inputs, skims or models, nor a run that is going.",
    )
    p.add_argument("project", nargs="?", help="the project folder (default: the one this folder is in)")
    p.add_argument("--failed", action="store_true", help="delete the runs that failed or were stopped")
    p.add_argument(
        "--checkpoints",
        action="store_true",
        help="delete the checkpoints of runs; of a run that others start from, only with --run",
    )
    p.add_argument(
        "--detail",
        action="store_true",
        help="delete the tables and choices of finished runs; their results stay, but Explain and new filters do not",
    )
    p.add_argument(
        "--run",
        action="append",
        default=[],
        metavar="NAME",
        help="this run: alone, all of it; with --failed, --checkpoints or --detail, that of it. Can be given again",
    )
    p.add_argument("--yes", action="store_true", help="delete without asking first")
    p.set_defaults(fn=cmd_prune)


def cmd_prune(args) -> int:
    root = Path(args.project) if args.project else runs.find_project()
    if root is None:
        raise SpecError("no project.yaml in this folder or above: give the project folder")
    kinds = [kind for kind in prune.KINDS if getattr(args, kind)]
    survey = prune.Survey(root)
    if not kinds and not args.run:
        _say_offers(survey)
        return 0
    asked = prune.picks(kinds, args.run)
    items = survey.items(asked)
    for name, reason in survey.busy.items():
        if name in survey.runs:
            show(said(note(f"runs/{name} is left alone: {reason}")))
    if not items:
        show("nothing to delete")
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            raise SpecError("nothing was deleted: add --yes to delete without being asked")
        _say_items(items)
        try:
            yes = input("delete? [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            yes = False
        if not yes:
            show("nothing was deleted")
            return 0
    done = prune.prune(root, asked)
    for line in done.notes:
        show(said(note(line)))
    for item in done.items:
        if item.restores is not None:
            show(f"runs/{item.run.name} is the finished run again that was kept as {item.restores.name}")
    show(f"{mark('good', 'freed')} {runs.size_of(done.freed)}")
    return 0 if len(done.items) == len(items) else 1


def _wrapped(text: str, indent: int) -> str:
    """`text` for the column that starts at `indent`: broken to the width of a terminal, one line elsewhere."""
    if not sys.stdout.isatty():
        return text
    width = max(30, shutil.get_terminal_size().columns - indent - 1)
    return ("\n" + " " * indent).join(textwrap.wrap(text, width))


def _say_items(items: list[prune.Item]) -> None:
    what = {
        prune.RUN: "all of it",
        prune.FAILED: "all of it",
        prune.CHECKPOINTS: "checkpoints",
        prune.DETAIL: "tables and choices",
    }
    rows = [(item.run.name, what[item.kind], runs.size_of(prune.freed(item.paths))) for item in items]
    widths = [max(len(row[i]) for row in rows) for i in range(3)]
    for item, (name, kind, size) in zip(items, rows):
        then = f"  {', '.join(item.scenarios)} would run every step" if item.scenarios else ""
        show(f"  {mark('strong', name.ljust(widths[0]))}  {kind.ljust(widths[1])}  {size.rjust(widths[2])}{then}")
    roughly = "about " if prune.about(items) else ""
    show(f"frees {roughly}{runs.size_of(prune.freed(prune.paths_of(items)))}. Lost for good:")
    for kind in dict.fromkeys(item.kind for item in items):
        show(f"  {_wrapped(prune.LOST[kind], 2)}")


def _say_offers(survey: prune.Survey) -> None:
    offers = prune.offers(survey)
    show(f"{survey.folder} takes {mark('strong', runs.size_of(prune.used(survey.folder)))}")
    for name, reason in survey.busy.items():
        if name in survey.runs:
            show(said(note(f"runs/{name} is left alone: {reason}")))
    if not offers:
        show("nothing to delete but whole runs (choicegraph list names them): --run NAME")
        return
    rows = [("what", "frees", "what is lost")]
    rows += [(offer.what, runs.size_of(offer.freed), offer.lost) for offer in offers]
    widths = [max(len(row[i]) for row in rows) for i in range(2)]
    for n, (what, size, lost) in enumerate(rows):
        line = f"  {what.ljust(widths[0])}  {size.rjust(widths[1])}  {_wrapped(lost, widths[0] + widths[1] + 6)}"
        show(mark("quiet", line) if n == 0 else line)
    show("nothing was deleted; delete with " + mark("next", "--failed, --checkpoints, --detail or --run NAME"))
    for offer in offers:
        kind, run = offer.pick
        if run is not None:
            show(f"  the checkpoints of {run} go with: " + mark("next", f"--{kind} --run {run}"))


def build_parser() -> argparse.ArgumentParser:
    """The command line's parser, without running anything. A command is in one place above: add_NAME declares its flags,
    and cmd_NAME below it does the work and returns the exit code."""
    ap = _Parser(prog="choicegraph", description="Declare, check, draw, run and explain choice models.")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = ap.add_subparsers(dest="command", required=True)

    for add in (
        add_graph,
        add_ui,
        add_mcp,
        add_check,
        add_estimate,
        add_config,
        add_list,
        add_prune,
        add_compare,
        add_compare_activitysim,
        add_calibrate,
        add_new,
        add_copy,
        add_promote,
        add_import,
        add_trace,
        add_fetch,
        add_status,
        add_validate,
        add_compile,
        add_run,
        add_tune,
        add_benchmark,
        add_study,
        add_find,
        add_explain,
        add_coefficients,
        add_spec,
        add_tables,
        add_schema,
        add_skills,
    ):  # in the order --help lists them
        add(commands)
    return ap


def _wanted_cores(args) -> int | None:
    """The cores a command with --cores may use: that flag, else `cores:` in local.yaml (None: not asked for)."""
    if args.cores is not None:
        return cores.parse(args.cores, "--cores")
    start = getattr(args, "resume_from", None)
    if not (args.project or start):
        return None
    try:
        project = runs.project_of(runs.resolve_run(start)) if start else args.project
        return ProjectDecl.load(project, flow=getattr(args, "flow", None)).cores
    except (SpecError, DataError, OSError, KeyError, ValueError):
        return None  # the command reports it


def _say_error(command: str, text: str) -> None:
    show(f"{mark('bad', f'choicegraph {command}:')} " + "\n".join(map(problem, text.split("\n"))), sys.stderr)


def main(argv: list[str] | None = None) -> int:
    """Run the command line. The exit code: 0 it did what was asked; 1 the run failed, or a check (check, status) found
    something; 2 the command was refused and nothing was done; 130 Ctrl-C. Errors go to stderr."""
    limits.raise_open_file_limit()  # before any store is opened: each matrix holds a file handle
    atexit.register(gc.freeze)  # Python looks for garbage as it ends, in all it holds: 0.6 s after a check, for nothing
    for stream in (sys.stdout, sys.stderr):  # graph labels use arrows; Windows pipes default to cp1252
        if (getattr(stream, "encoding", None) or "utf-8").lower().replace("-", "") != "utf8" and hasattr(
            stream, "reconfigure"
        ):
            stream.reconfigure(encoding="utf-8")
            os.environ["PYTHONIOENCODING"] = "utf-8"  # the processes a run starts print there too
    given = list(sys.argv[1:] if argv is None else argv)
    two = " ".join(given[:2])
    args = build_parser().parse_args([two, *given[2:]] if two == COMPARE_ACTIVITYSIM else given)
    args.argv = given  # a run of several scenarios runs each with it
    try:
        _find_project(args)
        if hasattr(args, "cores") and getattr(args, "parts", True):  # compare makes runs only with --parts
            code, more = cores.apply(_wanted_cores(args), sys.argv[1:] if argv is None else None)
            if code is not None:  # the command ran again, with every thread pool sized to --cores
                return code
            if more:
                show(said(more))
        with interrupt.noted(), warnings_as_notes():
            code = args.fn(args)
        print(end="", flush=True)  # what is still to be written: a reader that is gone is said here, not as Python ends
        return code
    except (ChoicegraphError, FileNotFoundError) as exc:
        _say_error(args.command, f"{exc}{files.too_long(exc)}")
        return 2  # refused: nothing was done
    except KeyboardInterrupt:
        _say_error(args.command, "interrupted")
        return 130  # as a shell says of a command stopped by Ctrl-C
    except BrokenPipeError:
        try:
            print(flush=True)
        except BrokenPipeError:  # what read the output has all it wants: `| head`
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())  # Python writes the rest out as it ends
            return 141  # as a shell says of a command that stopped for it
        raise


if __name__ == "__main__":
    raise SystemExit(main())
