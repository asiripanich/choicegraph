"""The choicegraph command.

choicegraph graph   examples/mtc_small                  # Mermaid text to stdout
choicegraph graph   examples/mtc_small -o mtc_small.html    # an interactive page, with lint and Mermaid
choicegraph graph   examples/mtc_small -o mtc_small.svg     # also .dot, .json, .mmd, .md
choicegraph lint    examples/mtc_small
choicegraph config  examples/mtc_small                  # what project.yaml resolves to, and which file each value came from
choicegraph compile examples/mtc_small                  # build the kernels the models need, before the runs
choicegraph run     examples/mtc_small              # the run order in project.yaml; saved to examples/mtc_small/runs/base
choicegraph run     examples/mtc_small --mode fractional --option segment_size=50
choicegraph new     my_project --from mtc              # a copy of the MTC starter (--extends: only your changes)
choicegraph runs                                       # the saved runs of the project this folder is in
choicegraph explain base tour_mode_choice --where household=72220
choicegraph explain runs/base tour_mode_choice --shares
choicegraph explain runs/base tour_mode_choice --shares --analytic   # against the model's probabilities
choicegraph coefficients examples/mtc_small/packages/activitysim/models/auto_ownership.yaml coef_asc
choicegraph schema  examples/mtc_small --vscode         # JSON Schemas for editors, and VS Code's setting
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from .spec import SpecError


def _packages(text: str | None) -> list[str] | None:
    return [p.strip() for p in text.split(",") if p.strip()] if text else None


def _value(text: str):
    for cast in (int, float):
        try:
            return cast(text)
        except ValueError:
            pass
    return {"true": True, "false": False}.get(text.lower(), text)


def _pairs(items: list[str] | None, flag: str) -> dict:
    out = {}
    for item in items or []:
        k, sep, v = item.partition("=")
        if not sep or not k:
            raise SystemExit(f"{flag} {item!r}: write it as name=value")
        out[k] = _value(v)
    return out


def cmd_graph(args) -> int:
    from .core.graph import describe
    from .core.render import FORMATS, SUFFIX, to_svg

    g = describe(args.project, _packages(args.packages), flow=args.flow)
    fmt = args.format or (SUFFIX.get(Path(args.out).suffix.lower()) if args.out else "mermaid")
    if fmt is None:
        raise SystemExit(f"cannot tell the format from {args.out!r}; pass --format ({', '.join(FORMATS)})")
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


def _picks_stale(args) -> bool:
    """--from a run's folder (not one checkpoint) with no --resume-after: start at the first stale step."""
    from .core.layout import Layout

    run = Path(args.resume_from)
    return not args.resume_after and Layout(run).checkpoints.exists()


def _from_stale(run: str):
    """The checkpoint to carry on from after an edit: the latest before the first stale step. "none" when
    nothing is stale (it says so)."""
    from .core.status import checkpoint_before_stale, format_text, status

    st = status(run)
    if not st.stale:
        print(format_text(st))
        print("nothing to rerun")
        return "none"
    print(format_text(st))
    found = checkpoint_before_stale(run, st)
    first = st.stale[0]
    if found is None:
        raise SpecError(
            f"no checkpoint of {run} is before {first.step}, the first stale step. Run the project again "
            f"from its start, with --checkpoint all (or checkpoint: in project.yaml) so a later edit has one to start from"
        )
    print(f"carrying on from {found.name}, the latest checkpoint before {first.step}")
    return found


def cmd_compare(args) -> int:
    from .core import runs
    from .core.compare import FOLDER, compare
    from .core.project_decl import ProjectDecl
    from .core.warm import base_name

    scenario = runs.resolve_run(args.run, args.project)
    if args.base:
        base = runs.resolve_run(args.base, args.project)
    else:
        meta = runs.read(scenario)
        decl = ProjectDecl.load(runs.project_of(scenario, meta), flow=meta.get("flow"))
        base = scenario.parent / base_name(decl)
        if not (base / "run.json").exists():
            raise SpecError(f"there is no base run at {base} to compare {scenario.name} with: run it, or give --base")
    result = compare(scenario, base)
    folder = result.write(scenario / FOLDER)
    print(f"{scenario.name} beside {result.base.name} ({base}); the tables are in {folder}")
    if any(result.left_out.values()):
        counts = ", ".join(f"{n} by {name}" for name, n in result.left_out.items() if n)
        print(
            f"households left out of both runs: those a run skipped ({counts}); the summaries are worked out "
            "without them, and the trip matrices and road volumes are as the runs wrote them"
        )
    for line in result.lines():
        print(line)
    return 0


def cmd_runs(args) -> int:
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

    folder = new.make(args.name, args.source, args.extends)
    print(f"made {folder}: {'extends' if args.extends else 'a copy of'} {args.source}")
    print(
        f"next: put the input files in {folder / 'inputs'} (see its README.md), then cd {folder} and run choicegraph lint"
    )
    print(
        f"agent skills (for writing specs and projects): choicegraph skills install {folder} copies them to match this version"
    )
    return 0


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

    packages = _packages(args.packages)
    g = describe(args.project, packages)
    decl = ProjectDecl.load(args.project).declarations(packages)
    derived = {name: dict(e.derived) for name, e in decl.entities.items()}
    t = trace(g, args.column, derived)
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


def _say_local(root) -> None:
    """The first line of a run or lint: what this machine's local.yaml sets."""
    from .core import local

    here = local.read(root)
    if here.options:
        print(f"local.yaml sets {', '.join(f'{k}={v}' for k, v in here.options.items())}")
    if here.runs:
        print(f"local.yaml puts the runs in {here.runs}")


def _say_skills(project) -> None:
    """A warning line when the project's agent skills were installed by another choicegraph version."""
    from .core import agent_skills

    line = agent_skills.warn(project)
    if line:
        print(line, file=sys.stderr)


def _say_extends(decl) -> None:
    """The first lines of a run or lint about extends: the chain, and every file the project replaces or adds."""
    from .core import extends

    for line in extends.report(decl.chain, decl.packages, decl.step_changes):
        print(line)


def cmd_lint(args) -> int:
    from .core.graph import describe
    from .core.project_decl import ProjectDecl

    _say_local(args.project)
    _say_skills(args.project)
    g = describe(
        args.project, _packages(args.packages), _pairs(args.option, "--option"), flow=args.flow, scenario=args.scenario
    )
    decl = ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario)
    _say_extends(decl)
    n_models = sum(n.kind == "model" for n in g.nodes.values())
    if len(decl.flows) > 1:
        print(f"{g.name}: flows {', '.join(decl.flows)}; this checks {decl.flow} (--flow NAME checks another)")
    if g.order_text:
        print(f"{g.name}: runs {g.order_text}")
    if g.notes:
        print(f"{g.name}: {len(g.notes)} notes")
        for n in g.notes:
            print(f"  - {n}")
    # the other flows of run: are checked too, unless --flow names one: a broken flow shows up at lint, not when chosen
    others = (
        {}
        if args.flow
        else {
            f: describe(
                args.project, _packages(args.packages), _pairs(args.option, "--option"), flow=f, scenario=args.scenario
            ).problems
            for f in decl.flows
            if f != decl.flow
        }
    )
    if not g.problems and not any(others.values()):
        print(
            f"{g.name}: no problems in {len(g.packages)} packages and {n_models} models "
            f"(names and links checked; data is not loaded)"
            + (f"; every flow checked: {', '.join(decl.flows)}" if others else "")
        )
        return _lint_blocks(args, g) if args.blocks else 0
    for name, problems in others.items():
        for p in problems:
            g.problems.append(f"flow {name}: {p}")
    print(f"{g.name}: {len(g.problems)} problems")
    for p in g.problems:
        print(f"  - {p}")
    return 1


def cmd_config(args) -> int:
    """Print what project.yaml resolves to, and which file each value came from. Nothing is run or loaded."""
    from .core import extends
    from .core.project_decl import ProjectDecl

    decl = ProjectDecl.load(args.project, scenario=args.scenario)
    rows = extends.config_rows(decl, _pairs(args.option, "--option"))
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
    from .core.project import Project
    from .core.project_decl import ProjectDecl

    packages, options = _packages(args.packages), _pairs(args.option, "--option")
    plan = blocks.make_plan(
        Project(
            ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario), packages, build=False, **options
        ),
        g,
    )
    print("a run in blocks:")
    for line in plan.lines():
        print(f"  {line}")
    for s in plan.steps:
        print(f"    {blocks.PHASES[s.phase]:18s} {s}" + (f"  ({s.why})" if s.why else ""))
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
    from .data import DataError
    from . import _cache

    options = _pairs(args.option, "--option")
    problems = describe(args.project, _packages(args.packages), options, flow=args.flow).problems
    if problems:
        print("lint found problems, so nothing was compiled:", *problems, sep="\n  - ")
        return 1
    try:
        project = Project(
            ProjectDecl.load(args.project, flow=args.flow), _packages(args.packages), build=False, **options
        )
        kernels, refused = find(compiled_models(project))
    except (SpecError, DataError, KeyError, ValueError) as exc:
        print(f"stopped: {exc}")
        return 1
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
    except (SpecError, DataError, KeyError, ValueError, OSError) as exc:
        print(f"stopped: the skim store could not be built: {exc}")
        return 1
    if unbuilt:
        print(
            f"stopped: the skim store {unbuilt[0]} is not built and there is nothing to build it from. Kernels are"
            " built for the types of the skims a run reads, and the store keeps them as codes: compile once it exists"
        )
        return 1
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
        print(f"stopped: a kernel did not compile: {type(exc).__name__}: {exc}")
        failed = 1
    print(
        f"{fresh} of {len(todo)} kernels compiled in {time.perf_counter() - start:.1f} s, kept in {_cache.folder()}; "
        "a run on this machine now loads them (a new CPU model compiles them again)"
    )
    return failed


@contextlib.contextmanager
def _show_steps():
    """Print the rows of core.progress, each as it comes."""
    from .core.progress import logger

    handler = logging.StreamHandler(sys.stdout)
    before = logger.level, logger.propagate
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        yield
    finally:
        logger.removeHandler(handler)
        logger.setLevel(before[0])
        logger.propagate = before[1]


class _Saved:
    """Where a run is saved, and the run.json that says how it is going: running when it starts,
    then finished, failed or stopped (core.runs). No folder when the run is not saved (--no-save)."""

    def __init__(self, args, decl, protect: tuple[Path, ...] = ()):
        from .core import runs

        if args.name:
            runs.check_name(args.name)
        default = runs.default_name(decl)  # the flow's name, unless it is the default flow: then base
        self.folder: Path | None = (
            None if args.no_save else Path(args.out) if args.out else runs.run_folder(decl.root, args.name or default)
        )
        self.name = args.name or (self.folder.name if args.out and self.folder else default)
        self.decl, self.root, self.seed, self.protect = decl, decl.root, decl.seed, protect
        self.checkpoint = bool(args.until)  # --until saves a checkpoint, which is read against the live project
        self.record: runs.Record | None = None
        self.tee: runs.Tee | None = None
        self._stdout = sys.stdout

    def begin(self) -> None:
        """Clear the run this one replaces, say so, and write run.json as running. console.txt keeps what
        is printed from here."""
        from .core import runs

        if self.folder is None:
            return
        _say_local(self.root)
        _say_extends(self.decl)
        note = runs.prepare(self.folder, protect=self.protect)
        if note:
            print(note, flush=True)
        self.record = runs.Record.start(self.folder, self.root, self.name, self.seed)
        if not self.checkpoint:  # what the run is made from, kept before anything can fail
            runs.write_config(self.decl, self.folder)
        self.tee = runs.Tee(self.folder / "console.txt")
        sys.stdout = self.tee

    def end(self, status: str, message: str | None = None, peak: float | None = None) -> None:
        if self.record is not None:
            self.record.end(status, message, peak)
            self.record = None

    def close(self) -> None:
        if self.tee is not None:
            sys.stdout = self._stdout
            self.tee.close()
            self.tee = None


def _refuse_same_run(args) -> None:
    """`run --from RUN` writes a new run and leaves RUN as it was: the new run cannot be named like it."""
    from .core import runs

    if args.no_save:
        return
    source = Path(args.resume_from)
    target = Path(args.out) if args.out else runs.run_folder(runs.project_of(source), args.name)
    if target.resolve() == source.resolve():
        raise SpecError(
            f"--from {source} would write the new run over {source}, which is left as it is: "
            f"give it another name, as in: choicegraph run --from {source} --name {target.name}2"
        )


def _check_save_flags(args) -> str | None:
    """Why the flags about saving cannot go together, or None."""
    if args.no_save:
        given = [f for f, v in [("--out", args.out), ("--name", args.name), ("--until", args.until)] if v]
        given += [f for f, v in [("--checkpoint", args.checkpoint), ("--checkpoint-keep", args.checkpoint_keep)] if v]
        if given:
            return f"--no-save keeps nothing, so it cannot go with {', '.join(given)}"
    return None


def cmd_run(args) -> int:
    from .core import runs
    from .core.layout import Layout
    from .core.checkpoints import find as find_checkpoint
    from .core.checkpoints import parse as parse_checkpoint
    from .core.progress import memory
    from .core.project import Project
    from .core.project_decl import ProjectDecl
    from .data import DataError
    from .core.graph import describe

    if bool(args.project) == bool(args.resume_from):
        print("stopped: give the project to run, or --from a checkpoint (which knows its project), not both")
        return 1
    if args.project:
        _say_skills(args.project)
    if args.resume_from:
        given = [
            flag
            for flag, value in [
                ("--packages", args.packages),
                ("--option", args.option),
                ("--mode", args.mode),
                ("--until", args.until),
                ("--flow", args.flow),
                ("--scenario", args.scenario),
            ]
            if value
        ]
        if given:
            print(
                f"stopped: {', '.join(given)} cannot go with --from: "
                "the checkpoint holds the packages, flow, scenario, options and mode it ran with"
            )
            return 1
        if not (args.name or args.out or args.no_save):
            print(
                f"stopped: --from starts a new run and leaves {args.resume_from} as it is, so name it: "
                f"choicegraph run --from {args.resume_from} --name NAME (or --out FOLDER, or --no-save)"
            )
            return 1
    problem = _check_save_flags(args)
    if problem:
        print(f"stopped: {problem}")
        return 1
    if args.scenario and "," in args.scenario:
        return _run_scenarios(args)
    if args.resume_after and not args.resume_from:
        print("stopped: --resume-after chooses a checkpoint of the run --from names")
        return 1
    if args.until and (args.checkpoint or args.checkpoint_keep):
        print("stopped: --until saves one checkpoint; --checkpoint saves them as a whole run goes")
        return 1
    routed = _route(args)
    if routed is not None:
        return routed
    checkpoint = None
    flow = args.flow  # a checkpoint carries on with the flow its run ran, and its scenario
    scenario = args.scenario
    if args.resume_from:
        try:
            _refuse_same_run(args)
            checkpoint = _from_stale(args.resume_from) if _picks_stale(args) else None
            if checkpoint == "none":
                return 0
            checkpoint = checkpoint or find_checkpoint(args.resume_from, args.resume_after)
            folder = _checkpoint_project(checkpoint)
            flow = runs.read(checkpoint).get("flow")
            scenario = runs.read(checkpoint).get("scenario")
        except (ValueError, SpecError) as exc:
            print(f"stopped: {exc}")
            return 1
        problems = describe(folder, None, flow=flow, scenario=scenario).problems
        graph = None
    else:
        graph = describe(args.project, _packages(args.packages), flow=flow, scenario=args.scenario)
        problems = graph.problems
    if problems:
        print("lint found problems, so nothing was run:", *problems, sep="\n  - ")
        return 1
    decl = ProjectDecl.load(folder if args.resume_from else args.project, flow=flow, scenario=scenario)
    saved = _Saved(args, decl, (Path(args.resume_from),) if args.resume_from else ())
    try:
        saved.begin()
    except SpecError as exc:
        print(f"stopped: {exc}")
        return 1
    folder_out = saved.folder
    t = time.perf_counter()
    background = None if args.no_compile or args.resume_from else _compile_ahead(args)
    # choices and reasons go to disk as each step logs them, so memory holds one step;
    # when the run doesn't keep them, they go to a folder that is deleted when it ends
    scratch: list[Path] = []  # folders that are removed when the run ends
    try:
        mode = args.mode or "micro"
        if args.resume_from:
            assert checkpoint is not None
            project = Project.resume(checkpoint, folder_out)
            project.name = saved.name
            project.config_kept = None if saved.folder is None or saved.checkpoint else saved.folder
            if folder_out is None:
                scratch.append(project.run_dir)  # a temporary folder: gone when this ends
            print(f"resuming {project.decl.name} from {checkpoint}", flush=True)
            project.warm = _warm_start(args, project, project._mode, folder_out)
        else:
            if folder_out is None:  # skim versions and matrices go here
                scratch.append(Path(tempfile.mkdtemp(prefix="choicegraph-run-")))
            project = Project(
                decl,
                _packages(args.packages),
                run_id=args.name or runs.default_name(decl),
                run_dir=folder_out if folder_out is not None else scratch[0],
                **_pairs(args.option, "--option"),
            )
            project.name = saved.name
            project.config_kept = None if saved.folder is None or saved.checkpoint else saved.folder
            if graph is not None:
                project.graph = graph  # the run's cache keeps the columns this describes later steps read
            if folder_out is not None and project.outputs.saved_run:
                saving = Layout(folder_out, flat=bool(args.until))  # --until saves a checkpoint
                project.log.stream_to(saving.log, None if saving.flat else saving.record)
            else:
                scratch.append(Path(tempfile.mkdtemp(prefix="choicegraph-log-")))
                project.log.stream_to(scratch[-1])
            if background is not None:
                said, background = background.wait(), None
                if said:
                    print(f"kernels: {said}", flush=True)
            print(f"running {project.decl.name} ({mode})", flush=True)
            flows = (
                f"flow {project.decl.flow} of {', '.join(project.decl.flows)}: " if len(project.decl.flows) > 1 else ""
            )
            print(f"run order: {flows}{project.plan.order(project.declarations)}", flush=True)
            project.warm = _warm_start(args, project, mode, folder_out)
        every = parse_checkpoint(args.checkpoint, "--checkpoint") if args.checkpoint else project.decl.checkpoint
        if args.checkpoint_keep:
            every = replace(every, keep=args.checkpoint_keep)
        if every.on and not args.until:
            if folder_out is not None:
                project.checkpoint_to(Layout(folder_out).checkpoints, every.steps, every.keep)
            else:
                print("project.yaml asks for checkpoints, which a run with --no-save does not make")
        with contextlib.nullcontext() if args.quiet else _show_steps():
            if args.until:
                project.run_until(args.until, mode=mode)
            elif args.resume_from:
                project.finish()
            else:
                project.simulate(mode=mode)
        peak = memory().peak
        held = "" if peak is None else f", {peak / 1e9:.2f} GB peak"
        print(f"done in {time.perf_counter() - t:.1f} s: {project.log.count():,} choice rows{held}")
        if project.skip.skipped:
            n = project.skip.summary()
            where = (
                f": {Layout(folder_out).outputs / 'skipped_households.parquet'}"
                if folder_out
                else " (--no-save keeps no list of them)"
            )
            print(f"skipped {n['households']:,} households ({n['share']:.4%}) with no available alternative{where}")
        if not args.quiet:
            print(f"slowest: {project.progress.slowest()}")
        if folder_out is not None:
            project.save(folder_out)
            if args.until:
                print(f"stopped before {args.until}; checkpoint saved to {folder_out}")
                print(f"carry on with: choicegraph run --from {folder_out} --name NAME")
            else:
                kept = ["the world and the choice log"] if project.outputs.saved_run else []
                written = len(list(Layout(folder_out).tables()))
                kept += [f"{written} tables"] if written else []
                print(f"saved {' and '.join(kept) or 'the summaries'}, with steps.csv, to {folder_out}")
            saved.end("checkpoint" if args.until else "finished", peak=peak)
    except (SpecError, DataError, KeyError, ValueError) as exc:
        print(f"stopped: {exc}")
        saved.end("failed", str(exc.args[0] if exc.args else exc))
        return 1
    except KeyboardInterrupt:
        saved.end("stopped", "interrupted")
        raise
    except Exception as exc:
        saved.end("failed", f"{type(exc).__name__}: {exc}")
        raise
    finally:
        if background is not None:  # the run stopped before it needed them: leave them whole in the cache
            background.wait()
        for path in scratch:
            shutil.rmtree(path, ignore_errors=True)
        saved.close()
    return 0


def _run_scenarios(args) -> int:
    """`run --scenario a,b`: each scenario in a process of its own, one after another, so that each has the whole
    memory budget and every core and gives all of it back when it ends. A scenario that fails is reported and the
    next one still runs; the exit code is 1 when any failed."""
    from .core import runs
    from .core.project_decl import ProjectDecl

    names = [n.strip() for n in args.scenario.split(",")]
    if any(not n for n in names) or len(set(names)) < len(names):
        print(f"stopped: --scenario {args.scenario}: name each scenario once, separated by commas (a,b)")
        return 1
    given = [flag for flag, value in [("--name", args.name), ("--out", args.out), ("--until", args.until)] if value]
    if given:
        print(
            f"stopped: {', '.join(given)} cannot go with several scenarios: each is saved to runs/<its name>, "
            f"so run them one by one to name them"
        )
        return 1
    try:  # a misspelt name stops the lot before anything runs
        folders = {
            name: runs.run_folder(decl.root, runs.default_name(decl))
            for name in names
            for decl in [ProjectDecl.load(args.project, flow=args.flow, scenario=name)]
        }
    except SpecError as exc:
        print(f"stopped: {exc}")
        return 1
    outcome: list[tuple[str, int, float]] = []
    for k, name in enumerate(names, 1):
        print(f"== scenario {k} of {len(names)}: {name}", flush=True)
        t = time.perf_counter()
        code = _run_child([*_without_scenario(args.argv), "--scenario", name])
        outcome.append((name, code, time.perf_counter() - t))
    print(f"== {len(names)} scenarios:")
    for name, code, seconds in outcome:
        where = "not saved" if args.no_save else str(folders[name])
        print(f"  {name}: {'finished' if code == 0 else f'failed (exit code {code})'} in {seconds:.0f} s, {where}")
    return 0 if all(code == 0 for _, code, _ in outcome) else 1


def _without_scenario(argv: list[str]) -> list[str]:
    """The command line without its --scenario."""
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
        elif a == "--scenario":
            skip = True
        elif not a.startswith("--scenario="):
            out.append(a)
    return out


def _run_child(argv: list[str]) -> int:
    """`choicegraph ARGV` in a new process, its output this one's; its exit code."""
    import subprocess

    return subprocess.run([sys.executable, "-m", "choicegraph", *argv]).returncode


def _warm_start(args, project, mode: str, into: Path | None):
    """Where a scenario's loop starts (core.warm): the base run's final road times, or the project's skims with
    --cold or when there is no base to start from; and where its shadow prices start (project.warm_prices). Says
    which on the run's first lines."""
    from .core import warm

    found, line = warm.find(
        project.decl,
        project.packages,
        project.options,
        mode,
        loop=bool(project.plan.loops),
        cold=bool(getattr(args, "cold", False)),
        into=into,
    )
    if line:
        print(line, flush=True)
    prices, said = warm.base_prices(
        project.decl,
        project.packages,
        project.options,
        mode,
        cold=bool(getattr(args, "cold", False)),
        into=into,
    )
    if said:
        print(said, flush=True)
    project.warm_prices = prices
    return found


def _workers(value) -> int | str | None:
    """`--workers`: None (not given, or 1: one process), a number above 1, or "auto". A wrong value raises SpecError."""
    if value is None:
        return None
    text = str(value).strip().lower()
    if text == "auto":
        return "auto"
    try:
        n = int(text)
    except ValueError:
        raise SpecError(f"--workers is a number or auto, not {value!r}") from None
    if n < 1:
        raise SpecError(f"--workers is at least 1, not {n}")
    return n if n > 1 else None


def _route(args) -> int | None:
    """Where a run goes by the memory it may use (core.budget): None to run in one piece as before, else the exit
    code of the run in blocks. A run in one piece that fits the budget is not announced unless the budget was asked
    for (`--memory`, `memory:`). `--workers N` runs N blocks at once, in blocks even when one piece would fit;
    `--blocks` overrides the number of blocks."""
    from . import _cores
    from .core import budget
    from .core.project_decl import ProjectDecl
    from .data import DataError

    try:
        cli_memory = budget.parse_memory(args.memory, "--memory")
        workers = _workers(args.workers)
    except SpecError as exc:
        print(f"stopped: {exc}")
        return 1
    if _cores.capped() and isinstance(workers, int) and workers > _cores.available():
        cores = _cores.available()
        print(
            f"--workers {workers}: the run has {cores} core{'s' if cores > 1 else ''} (--cores), so {cores} at once",
            flush=True,
        )
        workers = cores if cores > 1 else None  # one core: one process
    flags = [
        f
        for f, value in [("--workers", workers), ("--blocks", args.blocks), ("--memory", args.memory)]
        if value is not None
    ]
    others = [
        flag
        for flag, value in [
            ("--from", args.resume_from),
            ("--until", args.until),
            ("--checkpoint", args.checkpoint),
            ("--checkpoint-keep", args.checkpoint_keep),
        ]
        if value
    ]
    if flags and others:
        print(
            f"stopped: {', '.join(others)} cannot go with {', '.join(flags)}: blocks run to the end and save their part"
        )
        return 1
    if others and args.project:  # these run in one piece; still say the memory the run has
        _say_memory(args, cli_memory)
    if others or not args.project:
        return None
    if args.blocks is not None and args.blocks < 1:
        print("stopped: --blocks is at least 1")
        return 1
    try:
        decl = ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario)
    except (SpecError, DataError, OSError, KeyError, ValueError) as exc:
        if not flags:
            return None  # the run reports it
        print(f"stopped: {exc}")
        return 1
    asked = cli_memory if cli_memory is not None else decl.memory_gb
    budget_gb = asked if asked is not None else budget.default_budget_gb()
    options = _pairs(args.option, "--option")
    households = budget.count_households(decl, options)
    if args.blocks is None and workers is None:
        if budget_gb is None:
            return None
        if households is None:
            if asked is not None:
                print(
                    "memory: the households cannot be counted before the run (inputs: has no households file), so the "
                    "run is in one piece; give --blocks B to run in blocks",
                    flush=True,
                )
            return None
        if budget.one_piece_gb(households) <= budget_gb:
            how = "asked for" if asked is not None else budget._default_how
            print(
                f"memory: {budget_gb:.1f} GB ({how}); {households:,} households fit in one piece "
                f"(about {budget.one_piece_gb(households):.1f} GB)",
                flush=True,
            )
            return None
    return _run_in_blocks(args, budget_gb, asked is not None, households, workers)


def _say_memory(args, cli_memory: float | None) -> None:
    """The memory line for a run that goes in one piece whatever the budget (--until, --from, --checkpoint)."""
    from .core import budget
    from .core.project_decl import ProjectDecl
    from .data import DataError

    try:
        decl = ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario)
        asked = cli_memory if cli_memory is not None else decl.memory_gb
        gb = asked if asked is not None else budget.default_budget_gb()
        if gb is None:
            return
        how = "asked for" if asked is not None else budget._default_how
        households = budget.count_households(decl, _pairs(args.option, "--option"))
    except (SpecError, DataError, OSError, KeyError, ValueError):
        return
    count = f"; {households:,} households" if households is not None else ""
    print(f"memory: {gb:.1f} GB ({how}){count}; this run goes in one piece", flush=True)


def _run_in_blocks(
    args, budget_gb: float | None, asked: bool, households: int | None, workers: int | str | None = None
) -> int | None:
    """`run --blocks B`, `run --workers N`, or a run whose memory budget asks for blocks: the project in three phases
    (core.blocks). None: the plan cannot split (or blocks would not help), so the run goes on in one piece."""
    from .core import blocks, budget, runs
    from .core.graph import describe
    from .core.layout import Layout
    from .core.project import Project
    from .core.project_decl import ProjectDecl
    from .data import DataError

    packages, options = _packages(args.packages), _pairs(args.option, "--option")
    graph = describe(args.project, packages, options, flow=args.flow, scenario=args.scenario)
    if graph.problems:
        print("lint found problems, so nothing was run:", *graph.problems, sep="\n  - ")
        return 1
    try:
        plan = blocks.make_plan(
            Project(
                ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario), packages, build=False, **options
            ),
            graph,
        )
    except (SpecError, DataError, KeyError, ValueError) as exc:
        print(f"stopped: {exc}")
        return 1
    auto = args.blocks is None and workers is None  # the budget picks the blocks
    if plan.problems and not auto:
        print("blocks cannot run this project, so nothing was run:", *plan.problems, sep="\n  - ")
        return 1
    picked = None
    at_once = None  # how many blocks run at once: --workers, else what the budget picks, else 1
    if workers is not None:
        if plan.split is None:
            for line in plan.lines():
                print(line, flush=True)
            print(
                f"--workers {workers}: every step of this project has households meet, so blocks cannot split it; "
                "the run goes in one piece",
                flush=True,
            )
            return None
        by_budget = None  # --workers auto: what the budget picks, when one piece does not fit
        if workers == "auto" and households and budget_gb:
            by_budget = budget.pick(households, budget_gb, plan=plan, given=asked)
        notes: list[str] = []
        if by_budget is not None and by_budget.blocks is not None:
            args.blocks, at_once = by_budget.blocks, by_budget.at_once
        else:  # a number of workers, or auto with one piece that fits: as many as the cores
            want = workers if isinstance(workers, int) else budget.cores_at_once()
            args.blocks, at_once, notes = budget.for_workers(
                households, budget_gb, want, args.blocks, shared=not plan.shared_alone
            )
        if households is not None and budget_gb is not None:
            picked = budget.pick(households, budget_gb, plan=plan, given=asked, blocks=args.blocks, at_once=at_once)
            picked.notes += notes
            for line in picked.lines():
                print(line, flush=True)
        else:
            for line in notes:
                print(line, flush=True)
    elif households is not None and budget_gb is not None:
        picked = budget.pick(households, budget_gb, plan=plan, given=asked, blocks=args.blocks)
        if auto:
            for line in picked.lines():
                print(line, flush=True)
            if picked.blocks is None:
                return None
            args.blocks = picked.blocks
    elif auto:
        return None
    for line in plan.lines():
        print(line, flush=True)
    if plan.split is None:  # every step meets: one piece, as without the flag
        return None
    at_once = min(at_once or (picked.at_once if picked else 1), args.blocks)
    if picked is not None and not auto and workers is None:
        for line in picked.lines():
            print(line, flush=True)
    decl = ProjectDecl.load(args.project, flow=args.flow, scenario=args.scenario)
    saved = _Saved(args, decl)
    try:
        saved.begin()
    except SpecError as exc:
        print(f"stopped: {exc}")
        return 1
    t = time.perf_counter()
    background = None if args.no_compile else _compile_ahead(args)
    try:
        if background is not None:  # compiled before the blocks start, so that they do not all compile
            said = background.wait()
            if said:
                print(f"kernels: {said}", flush=True)
            background = None
        mode = args.mode or "micro"
        print(f"running {decl.name} ({mode}) in {args.blocks} blocks, {at_once} at once", flush=True)
        probe = Project(decl, packages, build=False, **options)
        warm = _warm_start(args, probe, mode, saved.folder)
        if decl.checkpoint.on:
            print("project.yaml asks for checkpoints, which a run in blocks does not make")
        outcome = blocks.run(
            args.project,
            packages,
            plan,
            args.blocks,
            at_once,
            mode=mode,
            run_id=args.name or runs.default_name(decl),
            out=saved.folder,
            name=saved.name,
            options=options,
            quiet=args.quiet,
            flow=args.flow,
            scenario=args.scenario,
            heartbeat=_heartbeat(args, decl),
            warm=warm,
            warm_prices=probe.warm_prices,
        )
        print(f"done in {time.perf_counter() - t:.1f} s: {blocks.describe(outcome)}")
        for line in budget.report(picked, outcome.phase_peaks_gb, outcome.block_peaks_gb, outcome.block_households):
            print(line)
        if outcome.skipped["households"]:
            where = (
                Layout(saved.folder).outputs / "skipped_households.parquet"
                if saved.folder
                else "--no-save keeps no list of them"
            )
            print(
                f"skipped {outcome.skipped['households']:,} households ({outcome.skipped['share']:.4%}) with no "
                f"available alternative: {where}"
            )
        if saved.folder:
            print(f"saved the run to {saved.folder}")
            peaks = [v for v in outcome.phase_peaks_gb.values() if v is not None]
            saved.end("finished", peak=max(peaks) * 1e9 if peaks else None)
    except (SpecError, DataError, KeyError, ValueError) as exc:
        print(f"stopped: {exc}")
        saved.end("failed", str(exc.args[0] if exc.args else exc))
        return 1
    except KeyboardInterrupt:
        saved.end("stopped", "interrupted")
        raise
    except Exception as exc:
        saved.end("failed", f"{type(exc).__name__}: {exc}")
        raise
    finally:
        if background is not None:
            background.wait()
        saved.close()
    return 0


def _compile_ahead(args):
    """Start compiling the kernels the cache lacks, in the background, while `run` loads its data
    (`--no-compile` skips it). None when the store cannot be built or looked at: then the kernels
    compile when a step first needs them."""
    from .compile_kernels import start
    from .core.project import Project
    from .core.project_decl import ProjectDecl

    try:
        project = Project(
            ProjectDecl.load(args.project, flow=args.flow),
            _packages(args.packages),
            build=False,
            **_pairs(args.option, "--option"),
        )
        return start(project)
    except Exception as exc:  # a run that will stop will say why itself
        print(f"kernels: not compiled ahead of the run ({type(exc).__name__}: {exc})", flush=True)
        return None


def _checkpoint_project(folder: str | Path) -> str:
    """The project folder a saved run or checkpoint was made from."""
    from .core import runs

    try:
        return str(runs.project_of(folder))
    except SpecError as exc:
        raise ValueError(str(exc)) from None


def cmd_explain(args) -> int:
    import polars as pl

    from .core.project import Project
    from .data import DataError

    try:
        project = Project.load(args.run)
    except DataError as exc:
        print(exc, file=sys.stderr)
        return 1
    if (args.analytic or args.by) and not args.shares:
        print("--analytic and --by go with --shares", file=sys.stderr)
        return 1
    if args.analytic and args.where:
        print(
            "--analytic computes utilities for every chooser the run logged; group them with --by instead of --where",
            file=sys.stderr,
        )
        return 1
    filters = {"model": args.model, **_pairs(args.where, "--where")}
    models = project.log.models
    if filters["model"] not in models:
        print(f"{args.run} has no model {filters['model']!r}; its models: {', '.join(models)}", file=sys.stderr)
        return 1
    try:
        q = project.log.where(**filters)
    except (KeyError, ValueError, pl.exceptions.PolarsError) as exc:
        message = str(exc.args[0] if exc.args else exc).splitlines()[0]  # polars adds the query plan below
        print(f"cannot filter: {message}", file=sys.stderr)
        return 1
    if args.shares and args.analytic:
        try:
            call = project.model(args.model)
            table = call.check(by=args.by)
        except (SpecError, DataError, KeyError) as exc:
            print(f"cannot compare: {str(exc.args[0] if exc.args else exc).splitlines()[0]}", file=sys.stderr)
            return 1
        for note in call.warnings:
            print(f"note: {note}", file=sys.stderr)
        with pl.Config(tbl_rows=-1):
            print(table)
        return 0
    if args.shares:
        with pl.Config(tbl_rows=-1):  # every option, however many
            print(q.shares())
        return 0
    print(q.explain(top=args.top))
    return 0


def _load_spec_in_project(path):
    """The spec at path, reading the constants (c.name) of the project it sits in: the nearest folder above it with a
    project.yaml. A spec outside any project loads on its own."""
    from pathlib import Path

    from .core.choice import overlay_constants
    from .core.project_decl import ProjectDecl
    from .spec import load_spec

    spec = load_spec(path)
    for folder in Path(path).resolve().parents:
        if (folder / "project.yaml").exists():
            overlay_constants(spec, ProjectDecl.load(folder).constants)
            break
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

    packages = _packages(args.packages)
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

    if hasattr(args, "project") and args.project is None and args.command not in ("runs", "status", "skills"):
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
    "starts itself again once with the pools sized, a second or two. Default: cores: in project.yaml, else every core"
)


def build_parser() -> argparse.ArgumentParser:
    """The command line's parser, without running anything."""
    from . import __version__

    ap = argparse.ArgumentParser(prog="choicegraph", description="Declare, check, draw, run and explain choice models.")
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
    lint.add_argument("--option", action="append", help="data option, name=value, to find the skim stores (repeatable)")
    lint.add_argument(
        "--blocks",
        action="store_true",
        help="also show the phase each step would run in under `run --blocks`: where the blocks start, which steps "
        "are put off, and what a run in blocks cannot do",
    )
    lint.set_defaults(fn=cmd_lint)

    cfg = sub.add_parser(
        "config", help="print what project.yaml resolves to, each value with the file it came from (no run)"
    )
    cfg.add_argument("project", nargs="?", help="project folder (default: the project this folder is in)")
    cfg.add_argument("--option", action="append", help="option, name=value, as a run would be given it (repeatable)")
    cfg.add_argument(
        "--scenario", metavar="NAME", help="show the project with scenarios/NAME.yaml applied, as its run would see it"
    )
    cfg.set_defaults(fn=cmd_config)

    rs = sub.add_parser("runs", help="list the project's saved runs: name, status, time, memory, households, disk")
    rs.add_argument("project", nargs="?", help="the project folder (default: the one this folder is in)")
    rs.set_defaults(fn=cmd_runs)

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
    cm.set_defaults(fn=cmd_compare)

    nw = sub.add_parser(
        "new", help="make a project folder from a starter: a copy of its files, or with --extends only your changes"
    )
    nw.add_argument("name", help="the new project's folder")
    nw.add_argument(
        "--from", dest="source", default="mtc", help="a starter (mtc, mwcog, sandag) or a project folder (default mtc)"
    )
    nw.add_argument(
        "--extends", action="store_true", help="extend the starter instead of copying its files: fixes to it reach you"
    )
    nw.set_defaults(fn=cmd_new)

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

    tr = sub.add_parser("trace", help="where a column comes from and which steps use it: trace PROJECT tours.cars")
    tr.add_argument("project")
    tr.add_argument("column", help="table.column, such as tours.tour_mode")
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
    cp.add_argument("--option", action="append", help="project option, name=value (repeatable)")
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
        "--cold",
        action="store_true",
        help="start a scenario's loop from the project's skims and its shadow prices afresh, as the base run did, "
        "instead of from the base run's final road times and prices",
    )
    r.add_argument("--mode", choices=["micro", "fractional"], help="default micro")
    r.add_argument("--option", action="append", help="data option, name=value (repeatable)")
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
        "or step names a,b (default: checkpoint: in project.yaml, else none)",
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
        "under it. Default: project.yaml's memory:, else the memory available at start less 10%% of the machine's. --workers and --blocks override",
    )
    r.add_argument("--cores", metavar="N", help=CORES_HELP)
    r.add_argument(
        "--heartbeat",
        metavar="SECONDS",
        help="in a run in blocks, the seconds between the lines a block says while a step runs long (0: none). "
        "Default: heartbeat: in project.yaml, else 120",
    )
    r.add_argument("-q", "--quiet", action="store_true", help="print no row per step")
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


def _heartbeat(args, decl) -> float | None:
    """`--heartbeat`, else `heartbeat:` in project.yaml (None: the default, 120 s). A wrong value raises SpecError."""
    from .core.progress import parse_heartbeat

    if getattr(args, "heartbeat", None) is not None:
        return parse_heartbeat(args.heartbeat, "--heartbeat")
    return decl.heartbeat


def _wanted_cores(args) -> int | None:
    """The cores a run or compile may use: `--cores`, else `cores:` in project.yaml (None: not asked for)."""
    from . import _cores
    from .core.project_decl import ProjectDecl
    from .data import DataError

    if getattr(args, "cores", None) is not None:
        return _cores.parse(args.cores, "--cores")
    if args.command in ("run", "compile") and args.project:
        try:
            return ProjectDecl.load(args.project, flow=args.flow).cores
        except (SpecError, DataError, OSError, KeyError, ValueError):
            return None  # the command reports it
    return None


def main(argv: list[str] | None = None) -> int:
    from . import _cores
    from ._limits import raise_open_file_limit

    raise_open_file_limit()  # before any store is opened: each matrix holds a file handle
    args = build_parser().parse_args(argv)
    args.argv = list(sys.argv[1:] if argv is None else argv)  # a run of several scenarios runs each with it
    for stream in (sys.stdout, sys.stderr):  # graph labels use arrows; Windows pipes default to cp1252
        if getattr(stream, "encoding", "utf-8").lower().replace("-", "") != "utf8" and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        _find_what_was_left_out(args)
        if args.command in ("run", "compile"):
            code, note = _cores.apply(_wanted_cores(args), sys.argv[1:] if argv is None else None)
            if code is not None:  # the command ran again, with every thread pool sized to --cores
                return code
            if note:
                print(note, flush=True)
        return args.fn(args)
    except (SpecError, FileNotFoundError) as exc:
        print(f"choicegraph {args.command}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
