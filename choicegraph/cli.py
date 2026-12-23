"""The choicegraph command.

choicegraph graph   examples/mtc_small                  # Mermaid text to stdout
choicegraph graph   examples/mtc_small -o mtc_small.html    # an interactive page, with lint and Mermaid
choicegraph graph   examples/mtc_small -o mtc_small.svg     # also .dot, .json, .mmd, .md
choicegraph lint    examples/mtc_small
choicegraph config  examples/mtc_small                  # what project.yaml resolves to, and which file each value came from
choicegraph compile examples/mtc_small                  # build the kernels the models need, before the runs
choicegraph run     examples/mtc_small              # the run order in project.yaml; saved to examples/mtc_small/runs/base
choicegraph run     examples/mtc_small --mode fractional
choicegraph new     my_project --from mtc              # a project that extends the MTC starter (--copy: with all its files)
choicegraph copy    tour_mode_choice                   # one step's files, into the project this folder is in
choicegraph list                                       # the saved runs of the project this folder is in
choicegraph trace   tours.tour_mode                    # the steps that write and read a column
choicegraph explain base tour_mode_choice --where household=72220
choicegraph explain runs/base tour_mode_choice --shares
choicegraph explain runs/base tour_mode_choice --shares --analytic   # against the model's probabilities
choicegraph coefficients examples/mtc_small/packages/activitysim/models/auto_ownership.yaml coef_asc
choicegraph schema  examples/mtc_small --vscode         # JSON Schemas for editors, and VS Code's setting
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from ._near import near
from .core import interrupt
from .core.launch import (
    NotRun,
    RunRequest,
    Saved,
    execute,
    option_pairs,
    package_list,
    run_each,
    say_local,
)
from .core.options import INPUTS_OPTION, SKIMS_OPTION
from .core.problems import Problem
from .errors import ChoicegraphError
from .spec import SpecError


def cmd_graph(args) -> int:
    from .core.graph import describe
    from .core.render import FORMATS, SUFFIX, to_svg

    g = describe(args.project, package_list(args.packages), flow=args.flow)
    fmt = args.format or (SUFFIX.get(Path(args.out).suffix.lower()) if args.out else "mermaid")
    if fmt is None:
        raise SpecError(f"cannot tell the format from {args.out!r}; pass --format ({', '.join(FORMATS)})")
    text = to_svg(g, io=True) if args.io and fmt == "svg" else FORMATS[fmt](g)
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
        print(f"{len(g.problems)} lint problems; run choicegraph lint {args.project}", file=sys.stderr)
    return 0


def cmd_compare(args) -> int:
    from .core import runs, seeds
    from .core.compare import FOLDER, compare
    from .core.project_decl import ProjectDecl
    from .core.warm import base_name

    if args.project and not args.base and not (Path(args.project) / "project.yaml").exists():
        root = runs.find_project()  # compare A B: B is a run, not a project
        if root is not None and runs.run_folder(root, args.project).exists():
            raise SpecError(f"to compare two runs, use choicegraph compare {args.run} --base {args.project}")
    scenario = runs.resolve_run(args.run, args.project)
    if args.base:
        base = runs.resolve_run(args.base, args.project)
    else:
        home = seeds.set_of(scenario) or scenario  # runs/NAME, of runs/NAME/seed_K too
        run = seeds.folder_of(home, seeds.read(home)["seeds"][0]) if seeds.is_seeds(home) else scenario
        meta = runs.read(run)
        decl = ProjectDecl.load(runs.project_of(run, meta), flow=meta.get("flow"))
        base = home.parent / base_name(decl)
        if not any((base / marker).exists() for marker in runs.MARKERS):
            raise SpecError(f"there is no base run at {base} to compare {scenario.name} with: run it, or give --base")
    result = compare(scenario, base, anyway=args.anyway)
    folder = result.write(scenario / FOLDER)
    print(f"{result.scenario.name} beside {result.base.name} ({result.base.folder}); the tables are in {folder}")
    for line in result.told:
        print(f"note: {line}")
    if any(result.left_out.values()):
        counts = ", ".join(f"{n} by {name}" for name, n in result.left_out.items() if n)
        print(
            f"households left out of both runs: those a run skipped ({counts}); the summaries are worked out "
            "without them, and the trip matrices and road volumes are as the runs wrote them"
        )
    for line in result.lines():
        print(line)
    return 0


def cmd_list(args) -> int:
    from .core import runs

    root = Path(args.project) if args.project else runs.find_project()
    if root is None:
        raise SpecError("no project.yaml in this folder or above: give the project folder")
    rows = runs.list_runs(root)
    if not rows:
        print(f"{root}: no runs yet (choicegraph run {root} saves one to {runs.run_folder(root, None)})")
        return 0
    print(runs.format_runs(rows))
    return 0


def cmd_new(args) -> int:
    from .core import new

    folder = new.make(args.name, args.source, args.copy)
    print(f"made {folder}: {'a copy of' if args.copy else 'extends'} {args.source}")
    print(
        f"next: put the input files in {folder / 'inputs'} (see its README.md), then cd {folder} and run choicegraph lint"
    )
    print(
        f"agent skills (for writing specs and projects): choicegraph skills install {folder} copies them to match this version"
    )
    return 0


def cmd_copy(args) -> int:
    from .core import own_files

    for name in args.steps:
        got = own_files.copy(args.project, name)
        for path in got.made:
            others = got.shared.get(path)
            print(f"copied {path}" + (f" (also read by {_few(others)})" if others else ""))
        for path in got.had:
            print(f"already here: {path}")
    return 0


def _few(names: list[str], most: int = 3) -> str:
    """The first few names, and how many more there are."""
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


def cmd_skills(args) -> int:
    from . import __version__
    from .core import agent_skills as skills

    folder = skills.target(args.project, args.user, args.dir)
    if args.action == "install":
        for name in skills.install(folder):
            print(f"installed {name} into {folder} (choicegraph {__version__})")
        print("run choicegraph skills install again after each upgrade, so the skills match the commands")
        return 0
    have = skills.installed(folder)
    print(f"choicegraph {__version__} ships these skills; {folder}:")
    for name in skills.bundled():
        if name not in have:
            state = "not installed"
        elif have[name] == __version__:
            state = f"installed, choicegraph {__version__}"
        else:
            state = f"installed from choicegraph {have[name] or 'an unknown version'}: run choicegraph skills install"
        print(f"  {name:<28}{state}")
    return 0


def cmd_import(args) -> int:
    from .extensions.activitysim.importer.project import import_project

    out = Path(args.out)
    report = import_project([args.configs, *args.configs_dir], out, name=args.name)
    bad = len(report.rows) + len(report.not_imported)
    steps = sum(1 for m in report.models if m.step)
    print(
        f"made {out}: {steps} steps; {len(report.rows)} rows not converted, {len(report.not_imported)} models not imported; "
        f"see {out / 'import_report.md'}"
    )
    if bad:
        print("steps with rows left fail choicegraph lint until you write them (their spec has not_imported:)")
    return 0


def cmd_trace(args) -> int:
    from .core.graph import describe
    from .core.project_decl import ProjectDecl
    from .core.trace import format_text, trace

    if (Path(args.column) / "project.yaml").exists():
        raise SpecError(f"the column comes first: choicegraph trace tours.tour_mode {args.column}")
    packages = package_list(args.packages)
    t = trace(describe(args.project, packages), args.column, ProjectDecl.load(args.project).declarations(packages))
    print(json.dumps(t.to_json(), indent=1) if args.json else format_text(t))
    return 0


def cmd_status(args) -> int:
    from .core.status import format_text, status

    s = status(args.run, args.project, flow=args.flow, scenario=args.scenario)
    if args.json:
        print(json.dumps(s.to_json(), indent=1))
    else:
        print(format_text(s))
    return 1 if s.stale or s.gone else 0


def _say_skills(project) -> None:
    """A warning line when the project's agent skills were installed by another choicegraph version."""
    from .core import agent_skills

    line = agent_skills.warn(project)
    if line:
        print(line, file=sys.stderr)


def cmd_lint(args) -> int:
    from .core import coefficient_rows, extends
    from .core.graph import describe
    from .core.project_decl import ProjectDecl

    say_local(args.project)
    _say_skills(args.project)
    g = describe(
        args.project,
        package_list(args.packages),
        option_pairs(args.option, "--option"),
        flow=args.flow,
        scenario=args.scenario,
    )
    decl = ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario)
    for line in extends.report(decl.chain, decl.packages, decl.step_changes) + coefficient_rows.said(decl.changed_rows):
        if args.verbose or line.startswith(("extends ", "note: ")):
            print(line)
    n_models = sum(n.kind == "model" for n in g.nodes.values())
    if len(decl.flows) > 1:
        print(f"{g.name}: flows {', '.join(decl.flows)}; this checks {decl.flow} (--flow NAME checks another)")
    if g.order_text:
        print(f"{g.name}: runs {g.order_text}")
    notes = [*g.notes, *g.details] if args.verbose else g.notes
    if notes:
        print(f"{g.name}: {len(notes)} note{'s' if len(notes) > 1 else ''}")
        for n in notes:
            print(f"  - {n}")
    # the other flows of run: are checked too, unless --flow names one: a broken flow shows up at lint, not when chosen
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
        g.problems += [Problem(p) for p in _lint_calibration(args, g)]
    if not g.problems and not any(others.values()):
        print(
            f"{g.name}: no problems in {len(g.packages)} packages and {n_models} models "
            f"(names and links checked; data is not loaded)"
            + (f"; every flow checked: {', '.join(decl.flows)}" if others else "")
        )
        return _lint_blocks(args, g) if args.blocks else 0
    for name, problems in others.items():
        for p in problems:
            g.problems.append(p.of(f"flow {name}: {p}"))
    print(f"{g.name}: {len(g.problems)} problem{'s' if len(g.problems) > 1 else ''}")
    for p in g.problems:
        print(f"  - {p}")
    return 1


def _lint_calibration(args, g) -> list[str]:
    """`lint --calibration NAME`: what the calibration would do, said, and the problems that would stop it."""
    from .core import calibrate, calibration
    from .core.project import Project
    from .core.project_decl import ProjectDecl

    try:
        cal = calibration.read(ProjectDecl.load(args.project).chain, args.calibration)
        decl = ProjectDecl.load(args.project, flow=cal.flow or args.flow)
        light = Project(decl, package_list(args.packages), option_pairs(args.option, "--option"), build=False)
    except SpecError as exc:
        return [str(exc)]
    if cal.flow == args.flow or cal.flow is None:
        light.graph = g
    found, problems = calibrate.problems(light, cal)
    if found is None:
        return problems
    for line in calibrate.describe(light, found):
        print(f"{cal.label}: {line}")
    table = calibration.table(found.shifts, calibrate.file_of(light, found), found.linked, found.link_shown)
    for line in calibration.table_lines(found.shifts, found.linked, found.link_shown):
        print(f"  {line}")
    out = decl.root / calibration.FOLDER / cal.name / "parameters.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    table.write_csv(out)
    print(f"{cal.label}: the {table.height} cells that may move are listed in {out.relative_to(decl.root)}")
    return []


def cmd_calibrate(args) -> int:
    """`choicegraph calibrate NAME`: move the coefficient rows a calibration file names until its targets are
    met, and keep the result as the scenario of its name (core.calibrate)."""
    from .core import calibrate, calibration, runs, targets
    from .core.graph import describe
    from .core.layout import Layout
    from .core.progress import memory
    from .core.project import Project
    from .core.project_decl import ProjectDecl

    # a mistake in what is asked is refused (exit code 2, said on stderr, as every command's: main)
    cal = calibration.read(ProjectDecl.load(args.project).chain, args.calibration)
    decl = ProjectDecl.load(args.project, flow=cal.flow)
    name = args.name or cal.name
    if args.accept:
        for line in calibrate.accept(decl, cal, runs.run_folder(decl.root, name)):
            print(line)
        return 0
    options = option_pairs(args.option, "--option")
    # everything the files say is checked first: a mistake in one leaves the earlier calibration's result as it is
    calibration.free_scenario(decl.root, cal.name)
    graph = describe(args.project, None, options, flow=cal.flow)
    problems: list = graph.problems
    if not problems:
        light = Project(decl, None, options, build=False)
        light.graph = graph
        problems = calibrate.problems(light, cal)[1]
    if problems:
        raise NotRun("lint found problems, so nothing was run:", problems)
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
    shutil.rmtree(saved.folder / calibrate.FOLDER, ignore_errors=True)  # an earlier calibration's, now replaced
    work = saved.folder / calibrate.FOLDER / "work"
    t = time.perf_counter()
    try:
        result = calibrate.run(decl, cal, work, passes=args.passes, run_id=name, into=saved.folder, **options)
        project = result.project
        project.name, project._config_kept = saved.name, None
        made = Layout(project.run_dir).outputs  # the files its steps wrote, when a pass that ran whole is the one kept
        if project.run_dir.resolve() != saved.folder.resolve() and made.is_dir():
            shutil.copytree(made, Layout(saved.folder).outputs, dirs_exist_ok=True)
        project.save(saved.folder)
        out = calibrate.write(result, saved.folder)
        if not project.plan.loops:  # a loop's road times are files of the pass that made them: kept with it
            shutil.rmtree(work, ignore_errors=True)
        inside = int((abs(result.after - result.target) <= result.tolerance).sum())
        print(
            f"done in {time.perf_counter() - t:.1f} s after {len(result.passes)} passes: {inside} of "
            f"{result.target.size} target rows inside ({calibrate._why(result.reason)})"
        )
        for shift, value in zip(result.plan.shifts, result.x):
            at_limit = " (at its limit)" if value <= shift.lo + 1e-9 or value >= shift.hi - 1e-9 else ""
            print(f"  {shift.name}: {value:+.4f}{at_limit}")
        print(f"saved the calibrated run to {saved.folder}; what the calibration did is in {out / 'report.html'}")
        drawn = targets.lines_of(saved.folder)
        if drawn:
            print("as the saved run drew them (a drawn value differs from its expected one by drawing noise):")
        for text in drawn:
            print(f"  targets: {text}")
        if result.scenario is not None:
            where = result.scenario.relative_to(decl.root)
            print(
                f"the shifts are the scenario {cal.name} ({where}): `choicegraph run --scenario {cal.name}` runs "
                f"them, `choicegraph calibrate {cal.name} --accept` makes them the project's own"
            )
        else:
            print("no coefficient moved, so no scenario was written")
        saved.end("finished", peak=memory().peak)
        previous.drop()
    except BaseException as exc:  # noqa: BLE001 - whatever stopped it is said, and kept in run.json and run.log
        try:
            saved.over(exc)
        finally:
            saved.close()
            kept = previous.kept
            previous.restore()
            if kept:
                print(f"the last result of calibration {cal.name} is put back as it was", flush=True)
        return 1
    finally:
        saved.close()
    return 0


def cmd_config(args) -> int:
    """Print what project.yaml resolves to, and which file each value came from. Nothing is run or loaded."""
    from .core import extends
    from .core.options import check as check_options
    from .core.project_decl import ProjectDecl

    decl = ProjectDecl.load(args.project, scenario=args.scenario)
    options = option_pairs(args.option, "--option")
    check_options(options, decl, "--option")
    rows = extends.config_rows(decl, options)
    print(f"{decl.name}: {decl.root}" + (f" with {decl.scenario.label}" if decl.scenario else ""))
    for layer in decl.chain[1:]:
        print(f"extends {layer.label}: {layer.folder}")
    width = max([len(k) for k, _, _ in rows] + [4])
    value = max([len(v) for _, v, _ in rows] + [5])
    for key, text, source in rows:
        print(f"  {key:<{width}}  {text:<{value}}  {source}")
    return 0


def _lint_blocks(args, g) -> int:
    """`lint --blocks`: the phase each step runs in under blocks (core.blocks), what that run would refuse, and the blocks
    the memory budget would pick."""
    from .core import blocks, budget
    from .core.phases import PHASES
    from .core.project import Project
    from .core.project_decl import ProjectDecl

    packages, options = package_list(args.packages), option_pairs(args.option, "--option")
    plan = blocks.make_plan(
        Project(ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario), packages, options, build=False),
        g,
    )
    print("a run in blocks:")
    for line in plan.lines():
        print(f"  {line}")
    for s in plan.steps:
        print(f"    {PHASES[s.phase]:18s} {s}" + (f"  ({s.why})" if s.why else ""))
    for p in plan.problems:
        print(f"  - {p}")
    decl = ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario)
    try:
        budget_gb = decl.memory_gb or budget.default_budget_gb()
        households = budget.count_households(decl, options)
    except SpecError:
        budget_gb = households = None
    if budget_gb is not None and households is not None:
        print("  " + "\n  ".join(budget.pick(households, budget_gb, plan=plan, given=bool(decl.memory_gb)).lines()))
    return 1 if plan.problems else 0


def cmd_compile(args) -> int:
    from .compile_kernels import Helper, Kernel, built_coding, compile_all, compiled_models, find, helpers, store_coding
    from .core.graph import describe
    from .core.project import Project
    from .core.project_decl import ProjectDecl
    from . import _cache

    options = option_pairs(args.option, "--option")
    problems = describe(args.project, package_list(args.packages), options, flow=args.flow).problems
    if problems:
        raise NotRun("lint found problems, so nothing was compiled:", problems)
    try:
        project = Project(
            ProjectDecl.load(args.project, flow=args.flow), package_list(args.packages), options, build=False
        )
        kernels, refused = find(compiled_models(project))
    except (KeyError, ValueError) as exc:
        raise SpecError(str(exc)) from exc
    for model, why in refused.items():
        print(f"  {model}: no kernel plan, so NumPy computes its utilities: {why}")
    if not kernels:
        print(f"{project.decl.name}: no model has a kernel to compile")
        return 0
    names = lambda k: k.label
    if args.list:  # looks at the store if it is built, and builds nothing
        listed: list[Kernel | Helper] = [*kernels, *helpers(store_coding(project)[0])]
        for k in listed:
            print(f"  {names(k)}: {k.what}")
        print(f"{len(kernels)} kernels and their helpers, kept in {_cache.folder()}")
        return 0
    try:
        coding, unbuilt = built_coding(project)  # as a run does: a kernel is built for the types of its skims
    except (KeyError, ValueError, OSError) as exc:
        raise SpecError(f"the skim store could not be built: {exc}") from exc
    if unbuilt:
        raise SpecError(
            f"the skim store {unbuilt[0]} is not built and there is nothing to build it from. Kernels are"
            " built for the types of the skims a run reads, and the store keeps them as codes: compile once it exists"
        )
    todo: list[Kernel | Helper] = [*kernels, *helpers(coding)]
    print(f"{project.decl.name}: {len(kernels)} kernels and {len(todo) - len(kernels)} helpers to build", flush=True)
    start, fresh, failed = time.perf_counter(), 0, 0
    try:
        for done in compile_all(todo, args.processes, coding):
            fresh += done.compiled
            how = (
                f"compiled in {done.seconds:.1f} s" if done.compiled else f"in the cache already ({done.seconds:.1f} s)"
            )
            print(f"  {names(done.kernel)}: {how}", flush=True)
    except Exception as exc:  # a compile that fails says why; the run would stop at it as well
        print(f"stopped: a kernel did not compile: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        failed = 1
    print(
        f"{fresh} of {len(todo)} kernels compiled in {time.perf_counter() - start:.1f} s, kept in {_cache.folder()}; "
        "a run on this machine now loads them (a new CPU model compiles them again)"
    )
    return failed


def cmd_run(args) -> int:
    request = RunRequest.from_args(args)
    request.check()
    if args.seeds is not None and args.resume_from:
        raise NotRun("--seeds cannot go with --from: a checkpoint carries on with the seed its run had")
    if args.project:
        _say_skills(args.project)
    if args.seeds is not None or (args.scenario and "," in args.scenario):
        return run_each(args)
    if args.at_once is not None:
        raise NotRun("--at-once goes with --seeds or several scenarios (--workers N runs one run on N processes)")
    return 0 if execute(request).error is None else 1


def cmd_explain(args) -> int:
    import polars as pl

    from .core.project import Project
    from .core.why import explain

    project = Project.load(args.run)
    if (args.analytic or args.by) and not args.shares:
        raise SpecError("--analytic and --by go with --shares")
    if args.analytic and args.where:
        raise SpecError(
            "--analytic computes utilities for every chooser the run logged; group them with --by instead of --where"
        )
    filters = {"model": args.model, **option_pairs(args.where, "--where")}
    models = project.log.models
    if filters["model"] not in models:
        hint = near(filters["model"], models, f"; its models: {', '.join(models)}")
        raise SpecError(f"{args.run} has no model {filters['model']!r}{hint}")
    try:
        q = project.log.where(**filters)
    except (KeyError, ValueError, pl.exceptions.PolarsError) as exc:
        message = str(exc.args[0] if exc.args else exc).splitlines()[0]  # polars adds the query plan below
        raise SpecError(f"cannot filter: {message}") from exc
    if args.shares and args.analytic:
        try:
            call = project.model(args.model)
            table = call.check(by=args.by)
        except (ChoicegraphError, KeyError) as exc:
            raise SpecError(f"cannot compare: {str(exc.args[0] if exc.args else exc).splitlines()[0]}") from exc
        for note in call.warnings:
            print(f"note: {note}", file=sys.stderr)
        with pl.Config(tbl_rows=-1):
            print(table)
        return 0
    if args.shares:
        with pl.Config(tbl_rows=-1):  # every option, however many
            print(q.shares())
        return 0
    print(explain(project, q, top=args.top))
    return 0


def _load_spec_in_project(path):
    """The spec at path, reading the constants (c.name) of the project it sits in, the nearest folder above it with a
    project.yaml, and the files it names from the folders of its package, as a run does. A spec outside any project
    loads on its own."""
    from pathlib import Path

    from .core.choice import overlay_constants
    from .core.extensions import package_roots
    from .core.project_decl import ProjectDecl
    from .spec import load_spec

    path = Path(path).resolve()
    home = next((f for f in path.parents if (f / "project.yaml").exists()), None)
    if home is None:
        return load_spec(path)
    project = ProjectDecl.load(home)
    inside = path.relative_to(home).parts
    in_package = len(inside) > 2 and inside[0] == "packages"
    spec = load_spec(path, folders=tuple(package_roots(project.folders, inside[1])) if in_package else ())
    overlay_constants(spec, project.constants)
    return spec


def cmd_coefficients(args) -> int:
    import polars as pl

    from .engine import compile_model

    compiled = compile_model(_load_spec_in_project(args.spec))
    names = args.names or sorted({n for n in compiled.coefficients["name"].to_list()})
    with pl.Config(tbl_rows=-1, tbl_cols=-1, tbl_hide_dataframe_shape=True, tbl_hide_column_data_types=True):
        for name in names:
            print(f"{name}:")
            print(compiled.coefficient_table(name).with_columns(pl.selectors.float().cast(pl.String).fill_null("")))
    return 0


def cmd_spec_show(args) -> int:
    import polars as pl

    from .engine import compile_model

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
        print(pl.DataFrame(terms, schema={k: pl.String for k in terms}).fill_null(""))
        if spec.attributes:
            rows: dict[str, list] = {"alternative": alts}
            for name, values in spec.attributes.items():
                rows[name] = [values.get(a) for a in alts]
            print(f"{spec.name} attributes (a blank reads as 0):")
            print(pl.DataFrame(rows, schema={k: pl.String for k in rows}).fill_null(""))
    return 0


def cmd_tables(args) -> int:
    from .core.columns import to_markdown
    from .core.graph import describe
    from .core.project_decl import ProjectDecl

    packages = package_list(args.packages)
    g = describe(args.project, packages, {})  # what the steps read, for the columns an input must fill
    text = to_markdown(ProjectDecl.load(args.project).declarations(packages), g.needs, g.nodes)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


def cmd_schema(args) -> int:
    import json

    from .schema import vscode_settings, write

    project = Path(args.project)
    if not (project / "project.yaml").exists():
        raise SpecError(f"{project}: no project.yaml")
    folder = Path(args.out) if args.out else project / ".choicegraph" / "schemas"
    files = write(folder)
    print(f"wrote {len(files)} schemas to {folder}")
    setting = vscode_settings(project, files)
    if not args.vscode:
        print("VS Code (YAML extension): add this to .vscode/settings.json, or run again with --vscode")
        print(json.dumps(setting, indent=2))
        return 0
    path = project / ".vscode" / "settings.json"
    current = {}
    if path.exists():
        try:
            current = json.loads(path.read_text() or "{}")
        except json.JSONDecodeError:
            print(f"{path} is not plain JSON (comments?), so it is left as it is; add this to it:")
            print(json.dumps(setting, indent=2))
            return 0
    current["yaml.schemas"] = {**(current.get("yaml.schemas") or {}), **setting["yaml.schemas"]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, indent=2) + "\n")
    print(f"set yaml.schemas in {path}")
    return 0


def _find_what_was_left_out(args) -> None:
    """A project left out is the one this folder is in; a run given by name is that project's runs/NAME."""
    from .core import runs

    if hasattr(args, "project") and args.project is None and args.command not in ("list", "status", "skills"):
        if not (args.command == "run" and args.resume_from):  # --from knows its project
            found = runs.find_project()
            if found is None:
                raise SpecError("no project folder given, and no project.yaml in this folder or above")
            args.project = str(found)
    if args.command == "status":
        args.run = str(runs.resolve_run(args.run, args.project))
    elif args.command == "explain":
        args.run = str(runs.resolve_run(args.run))
    elif args.command == "run" and args.resume_from and os.sep not in args.resume_from:  # a path says itself
        args.resume_from = str(runs.resolve_run(args.resume_from))


CORES_HELP = (
    "the cores the run may use in all: every thread pool (Numba, BLAS, OpenMP, Polars) and every process "
    "(--workers, blocks at once, the shared phase, kernel compiling) is held to N; --cores 1 is one process on one "
    "thread, on macOS too. --workers above N is cut to N, and each of W workers gets N//W threads. The command "
    "starts itself again once with the pools sized, a second or two. Default: cores: in local.yaml, else every core"
)


def _data_flags(parser: argparse.ArgumentParser) -> None:
    """--sample, --inputs-dir and --skims-dir: local.yaml's keys, for one command (options, core.options)."""

    def folder(name: str):
        return lambda text: f"{name}={Path(text).expanduser().absolute()}"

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


class _Parser(argparse.ArgumentParser):
    """A parser that takes a flag only as it is written in full: a short form that works today would stop working once
    another flag starts the same way. The parsers of the commands are made of this class too."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**{"allow_abbrev": False, **kwargs})


def build_parser() -> argparse.ArgumentParser:
    """The command line's parser, without running anything."""
    from . import __version__

    ap = _Parser(prog="choicegraph", description="Declare, check, draw, run and explain choice models.")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    g = sub.add_parser("graph", help="draw the model system: entities, links, models, inputs and run order")
    g.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    g.add_argument(
        "-o",
        "--out",
        help="file to write; the format follows the extension "
        "(.html .svg .dot .json .mmd .md). Without it, Mermaid goes to stdout",
    )
    g.add_argument("--format", choices=["mermaid", "dot", "json", "svg", "html"])
    g.add_argument("--packages", help="comma-separated subset of packages")
    g.add_argument("--flow", help="the flow of run: to draw, by name (default: the first one in project.yaml)")
    g.add_argument(
        "--io",
        action="store_true",
        help="in .svg, also draw a line from each step to the entities it chooses, chooses from and writes",
    )
    g.set_defaults(fn=cmd_graph)

    lint = sub.add_parser("lint", help="check declarations, models, links and measures without loading data")
    lint.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    lint.add_argument("--packages")
    lint.add_argument("--flow", help="the flow of run: to check, by name (default: the first one in project.yaml)")
    lint.add_argument(
        "--scenario",
        metavar="NAME",
        help="check the project with scenarios/NAME.yaml applied, and the coefficient rows it changes",
    )
    lint.add_argument(
        "--calibration",
        metavar="NAME",
        help="also check calibrations/NAME/calibration.yaml and say what it would do: its shifts, where a pass starts "
        "and stops, and the models each target is worked out from. Writes calibrations/NAME/parameters.csv, every "
        "cell that may move with its file, value, bounds, group and the targets it is linked to",
    )
    lint.add_argument("--option", action="append", help="one of the project's own options, name=value (repeatable)")
    _data_flags(lint)
    lint.add_argument(
        "--blocks",
        action="store_true",
        help="also show the phase each step would run in under `run --blocks`: where the blocks start, which steps "
        "are put off, and what a run in blocks cannot do",
    )
    lint.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="also list the files the project replaces and adds, what the kernels are given from NumPy, and what the "
        "inputs must hold",
    )
    lint.set_defaults(fn=cmd_lint)

    cfg = sub.add_parser(
        "config", help="print what project.yaml resolves to, each value with the file it came from (no run)"
    )
    cfg.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    cfg.add_argument("--option", action="append", help="option, name=value, as a run would be given it (repeatable)")
    _data_flags(cfg)
    cfg.add_argument(
        "--scenario", metavar="NAME", help="show the project with scenarios/NAME.yaml applied, as its run would see it"
    )
    cfg.set_defaults(fn=cmd_config)

    rs = sub.add_parser("list", help="list the project's saved runs: name, status, time, memory, households, disk")
    rs.add_argument("project", nargs="?", help="the project folder (default: the one this folder is in)")
    rs.set_defaults(fn=cmd_list)

    cm = sub.add_parser(
        "compare", help="a scenario's run beside its base run: summaries, trips, roads, time and memory"
    )
    cm.add_argument("run", help="the scenario's run: its folder or its name, such as dearer_driving")
    cm.add_argument("project", nargs="?", help="the project folder (default: the one this folder is in)")
    cm.add_argument(
        "--base",
        metavar="RUN",
        help="the run to compare it with (default: the run of its flow without a scenario, base)",
    )
    cm.add_argument(
        "--anyway",
        action="store_true",
        help="compare runs of different households or seeds too; much of the change is then the sample or the random draws",
    )
    cm.set_defaults(fn=cmd_compare)

    cb = sub.add_parser(
        "calibrate",
        help="move coefficients until summaries meet their targets: calibrate NAME reads "
        "calibrations/NAME/calibration.yaml",
    )
    cb.add_argument("calibration", metavar="NAME", help="a folder of calibrations/, which holds calibration.yaml")
    cb.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    cb.add_argument("--option", action="append", help="one of the project's own options, name=value (repeatable)")
    _data_flags(cb)
    cb.add_argument("--passes", type=int, metavar="N", help="runs from the checkpoint at most (default: the file's)")
    cb.add_argument("--name", help="the run's name: saved to runs/NAME (default: the calibration's name)")
    cb.add_argument(
        "--accept",
        action="store_true",
        help="run nothing: make the coefficients the calibration found the project's own, cell by cell, and "
        "take its scenario away",
    )
    cb.add_argument("--cores", metavar="N", help=CORES_HELP)
    cb.set_defaults(fn=cmd_calibrate, flow=None)

    nw = sub.add_parser(
        "new", help="make a project folder that extends a starter and holds only your changes (--copy: all its files)"
    )
    nw.add_argument("name", help="the new project's folder")
    nw.add_argument(
        "--from", dest="source", default="mtc", help="a starter (mtc, mwcog, sandag) or a project folder (default mtc)"
    )
    nw.add_argument(
        "--copy", action="store_true", help="copy every file of the starter instead: later fixes to it don't reach you"
    )
    nw.set_defaults(fn=cmd_new)

    cy = sub.add_parser(
        "copy", help="copy one step's files (its spec, coefficients) from the project's parent into it, to edit them"
    )
    cy.add_argument("steps", nargs="+", metavar="STEP", help="a step's name, such as tour_mode_choice")
    cy.add_argument("--project", help="the project folder (default: the one this folder is in)")
    cy.set_defaults(fn=cmd_copy)

    im = sub.add_parser("import", help="turn another tool's configs into a project: import activitysim CONFIGS OUT")
    im_sub = im.add_subparsers(dest="tool", required=True)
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

    tr = sub.add_parser("trace", help="where a column comes from and which steps use it: trace tours.cars")
    tr.add_argument("column", help="table.column, such as tours.tour_mode")
    tr.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    tr.add_argument("--packages")
    tr.add_argument("--json", action="store_true", help="print the steps as JSON")
    tr.set_defaults(fn=cmd_trace)

    st = sub.add_parser("status", help="which steps of a saved run an edit made stale; no data is loaded")
    st.add_argument("run", nargs="?", default="base", help="a saved run: its folder or its name (default base)")
    st.add_argument("project", nargs="?", help="the project folder (default: the one the run was made from)")
    st.add_argument(
        "--flow",
        help="the flow of run: to compare the run with, by name (default: the flow the run ran)",
    )
    st.add_argument(
        "--scenario",
        metavar="NAME",
        help="the scenario to compare the run with (default: the scenario the run ran, if any)",
    )
    st.add_argument("--json", action="store_true", help="print the stale steps as JSON")
    st.set_defaults(fn=cmd_status)

    cp = sub.add_parser(
        "compile", help="build the kernels the project's models need, so that runs start warm; no data is loaded"
    )
    cp.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    cp.add_argument("--packages")
    cp.add_argument("--flow", help="the flow of run: to compile for, by name (default: the first one in project.yaml)")
    cp.add_argument("--option", action="append", help="one of the project's own options, name=value (repeatable)")
    _data_flags(cp)
    cp.add_argument(
        "--processes", type=int, help="kernels to compile at once, in separate processes (default 4 or fewer)"
    )
    cp.add_argument("--list", action="store_true", help="say which kernels there are and compile none")
    cp.add_argument("--cores", metavar="N", help=CORES_HELP)
    cp.set_defaults(fn=cmd_compile)

    r = sub.add_parser("run", help="run the project in its run order")
    r.add_argument(
        "project",
        nargs="?",
        help="the project folder (default: the project this folder is in; left out with --from, which knows it)",
    )
    r.add_argument("--packages")
    r.add_argument(
        "--flow",
        help="the flow of run: to run, by name (default: the first one in project.yaml; the run is then named "
        "after the flow unless --name is given, when it is not the default flow)",
    )
    r.add_argument(
        "--scenario",
        metavar="NAME",
        help="run the project with scenarios/NAME.yaml applied: the constants, coefficient rows, inputs, skims and "
        "options it changes. The run is saved to runs/NAME unless --name is given, and keeps the base's seed",
    )
    r.add_argument(
        "--seed", type=int, metavar="K", help="the seed of the random draws, instead of project.yaml's seed:"
    )
    r.add_argument(
        "--seeds",
        type=int,
        metavar="N",
        help="run the project, or each scenario of --scenario, N times, with the seed and the ones after it, each "
        "saved to runs/NAME/seed_K. Run the base and a scenario with the same --seeds, and compare gives the range "
        "of each change",
    )
    r.add_argument(
        "--cold",
        action="store_true",
        help="start a scenario's loop from the project's skims and its shadow prices afresh, as the base run did, "
        "instead of from the base run's final road times and prices",
    )
    r.add_argument("--mode", choices=["micro", "fractional"], help="default micro")
    _data_flags(r)
    r.add_argument("--option", action="append", help="one of the project's own options, name=value (repeatable)")
    r.add_argument(
        "--name",
        help="the run's name: it is saved to PROJECT/runs/NAME (default base). A rerun under the same name "
        "replaces that run; another name keeps both",
    )
    r.add_argument("--out", help="save the run to exactly this folder, instead of PROJECT/runs/NAME")
    r.add_argument(
        "--no-save",
        action="store_true",
        help="keep nothing: the run's files go to a temporary folder that is removed when it ends",
    )
    r.add_argument(
        "--until",
        metavar="STEP",
        help="stop before this step and save a checkpoint to the run's folder, to carry on from with --from",
    )
    r.add_argument(
        "--checkpoint",
        metavar="STEPS",
        help="save a checkpoint to the run's checkpoints/ folder after these steps as the run goes: all, none "
        "or step names a,b (default: checkpoints: under save: in project.yaml, else none)",
    )
    r.add_argument(
        "--checkpoint-keep",
        choices=["all", "latest"],
        help="latest leaves only the newest checkpoint folder, for tight disks",
    )
    r.add_argument(
        "--resume-after",
        metavar="STEP",
        help="with --from a run's folder: carry on from the checkpoint made after this step; left out, from the latest",
    )
    r.add_argument(
        "--from",
        dest="resume_from",
        metavar="FOLDER",
        help="carry on from a checkpoint (made with --until, or in a run's --checkpoint folder), through the "
        "rest of the run; --name (or --out) then gets the finished run and the checkpoint is left as it was",
    )
    r.add_argument(
        "--workers",
        metavar="N",
        help="run N blocks of households at the same time, for speed (a number, or auto: what the memory budget "
        "picks). The shared phase (steps where households meet) runs on N processes too when shadow prices are the "
        "only place they meet, else on one. The choices are the same as in one piece. Default: the memory budget decides",
    )
    r.add_argument(
        "--blocks",
        metavar="B",
        type=int,
        help="the number of blocks of households, instead of the one --memory (or --workers) picks; the peak memory "
        "is set by the size of a block. Rarely needed",
    )
    r.add_argument(
        "--memory",
        metavar="GB|PERCENT",
        help="the memory the run may use, in GB (16 or 16GB) or as a percent of the machine's memory (80%%), of its own (the skims, which every process shares, are not "
        "counted); the one option most runs need. choicegraph picks how many blocks of households to run, and how many at once, to stay "
        "under it. Default: local.yaml's memory:, else the memory available at start less 10%% of the machine's. --workers and --blocks override",
    )
    r.add_argument(
        "--at-once",
        type=int,
        metavar="N",
        help="with --seeds or several scenarios: how many runs go at the same time. Default: as many as the memory "
        "(--memory) and the cores allow, else one after another",
    )
    r.add_argument("--cores", metavar="N", help=CORES_HELP)
    r.add_argument(
        "--heartbeat",
        metavar="SECONDS",
        help="the seconds between the lines a run in blocks says how far it is (0: none). "
        "Default: heartbeat: in local.yaml, else 120",
    )
    r.add_argument("-q", "--quiet", action="store_true", help="print no row per step")
    r.add_argument(
        "--verbose",
        action="store_true",
        help="print what otherwise only goes to the run's run.log: a line for every step of every block, what the "
        "project replaces of the extensions, and the plan of the phases",
    )
    r.add_argument(
        "--no-compile",
        action="store_true",
        help="do not compile the kernels the cache lacks before the run starts (they compile when a step first "
        "needs them; for tests and quick small runs). `choicegraph compile` does it without a run",
    )
    r.set_defaults(fn=cmd_run)

    e = sub.add_parser("explain", help="why choosers chose what they chose, from a saved run")
    e.add_argument("run", help="a saved run: its folder, or its name in this project's runs/")
    e.add_argument("model")
    e.add_argument("--where", action="append", help="filter, e.g. chosen_zone=412 or option=bus (repeatable)")
    e.add_argument("--top", type=int, default=2)
    e.add_argument("--shares", action="store_true", help="print shares by option instead")
    e.add_argument(
        "--analytic",
        action="store_true",
        help="with --shares: the shares the model's probabilities give, against the logged choices and their z",
    )
    e.add_argument("--by", action="append", help="with --analytic: a chooser column to group by (repeatable)")
    e.set_defaults(fn=cmd_explain)

    c = sub.add_parser("coefficients", help="print a spec's coefficients: by key and alternative for p.name[..., alt]")
    c.add_argument("spec", help="a model's spec file; its coefficients: CSV is read")
    c.add_argument("names", nargs="*", help="parameters to show (default: all)")
    c.set_defaults(fn=cmd_coefficients)

    sp = sub.add_parser("spec", help="show how a model spec reads: spec show SPEC prints its terms and attributes")
    show = sp.add_subparsers(dest="what", required=True).add_parser(
        "show", help="print the terms by alternative, then the attribute grid"
    )
    show.add_argument("spec", help="a model's spec file")
    show.add_argument("--width", type=int, default=40, help="characters of an expression to print (default 40)")
    show.set_defaults(fn=cmd_spec_show)

    tb = sub.add_parser("tables", help="describe every table as Markdown: its columns, units, ranges, codes and links")
    tb.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    tb.add_argument("--packages")
    tb.add_argument("-o", "--out", help="file to write; without it, the text goes to stdout")
    tb.set_defaults(fn=cmd_tables)

    sc = sub.add_parser("schema", help="write JSON Schemas so editors check and complete the project's YAML")
    sc.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    sc.add_argument("--out", help="folder for the schemas (default: PROJECT/.choicegraph/schemas)")
    sc.add_argument("--vscode", action="store_true", help="also set yaml.schemas in PROJECT/.vscode/settings.json")
    sc.set_defaults(fn=cmd_schema)

    sk = sub.add_parser(
        "skills",
        help="install or list the agent skills this version ships, for the agents that write specs and projects",
    )
    sk_sub = sk.add_subparsers(dest="action", required=True)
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
    return ap


def _wanted_cores(args) -> int | None:
    """The cores a run or compile may use: `--cores`, else `cores:` in local.yaml (None: not asked for)."""
    from . import _cores
    from .core.project_decl import ProjectDecl
    from .data import DataError

    if getattr(args, "cores", None) is not None:
        return _cores.parse(args.cores, "--cores")
    if args.command in ("run", "compile", "calibrate") and args.project:
        try:
            return ProjectDecl.load(args.project, flow=args.flow).cores
        except (SpecError, DataError, OSError, KeyError, ValueError):
            return None  # the command reports it
    return None


def main(argv: list[str] | None = None) -> int:
    """Run the command line. The exit code: 0 it did what was asked; 1 the run failed, or a check (lint, status) found
    something; 2 the command was refused and nothing was done; 130 Ctrl-C. Errors go to stderr."""
    from . import _cores
    from ._limits import raise_open_file_limit

    raise_open_file_limit()  # before any store is opened: each matrix holds a file handle
    args = build_parser().parse_args(argv)
    args.argv = list(sys.argv[1:] if argv is None else argv)  # a run of several scenarios runs each with it
    for stream in (sys.stdout, sys.stderr):  # graph labels use arrows; Windows pipes default to cp1252
        if (getattr(stream, "encoding", None) or "utf-8").lower().replace("-", "") != "utf8" and hasattr(
            stream, "reconfigure"
        ):
            stream.reconfigure(encoding="utf-8")
    try:
        _find_what_was_left_out(args)
        if args.command in ("run", "compile", "calibrate"):
            code, note = _cores.apply(_wanted_cores(args), sys.argv[1:] if argv is None else None)
            if code is not None:  # the command ran again, with every thread pool sized to --cores
                return code
            if note:
                print(note, flush=True)
        with interrupt.noted():
            return args.fn(args)
    except (ChoicegraphError, FileNotFoundError) as exc:
        print(f"choicegraph {args.command}: {exc}", file=sys.stderr, flush=True)
        return 2  # refused: nothing was done
    except KeyboardInterrupt:
        print(f"choicegraph {args.command}: interrupted", file=sys.stderr)
        return 130  # as a shell says of a command stopped by Ctrl-C


if __name__ == "__main__":
    raise SystemExit(main())
