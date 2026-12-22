"""A project: packages on one world, run for one year.

    cg = choicegraph.open("examples/mtc_small")
    cg.simulate()                      # the packages of run:, in order
    cg.log.where(model="tour_mode_choice", option="WALK").explain()

project.yaml names the packages, the files that fill the tables (core.inputs) and the run order,
a plain list of packages:

    name: mtc_small
    packages: [aequilibrae, activitysim]
    seed: 0
    inputs:                        # which file fills which table
      households: {file: inputs/households, rename: {HHID: household_id}}
    data: data.py:build            # optional: more of the data, from a function build(world, **options)
    run: [aequilibrae, activitysim]

A run is one year: there is one state of every table and no history.

Each package runs its steps in order. A model step logs every choice, then

    as: relocating     makes the choice a column of the chooser for the rest
                       of the run (a view of the log, not a stored column)
    link: building     moves the chooser to the chosen entity (a link)
    then: steps.fn     calls fn(step, result) to apply anything else; the step's
                       reads: and writes: say what fn may touch (core.contract)
"""

from __future__ import annotations

import contextlib
import difflib
import importlib.util
import inspect
import json
import re
import shutil
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from ..data import DataError
from ..no_alternative import NoAlternative
from ..kernel_report import collecting
from ..narrow import narrow_frame
from ..rng import RandomStreams
from ..engine import SAMPLE_KEY, CompiledModel
from ..spec import ChoiceModel, SpecError, load_sample_spec, load_spec
from ..timetable import Timetable
from . import expected
from .capacity import Solve
from .rounds import Chain, combine, inside_timetable, owner_link, run_rounds, timetable_for
from .choice import (
    ChoiceResult,
    ChoiceSummary,
    EntityChoice,
    ExtensionModel,
    choosing,
    chunked,
    compile_any,
    overlay_constants,
    gated,
    load_model,
    noting_all_at_once,
    run_entity,
)
from . import resume as saved_resume
from .checkpoints import Writer, link_file
from .checkpoints import parse as parse_checkpoint
from . import runs
from .layout import Layout
from . import state as saved_state
from .catalog import build_catalog
from .contract import Contract, contract
from .decl import (
    OD_MATRICES,
    Declarations,
    PackageDecl,
    WEIGHT,
    StepDecl,
    step_model,
)
from .constants import Constants
from .scenarios import Scenario
from .warm import WarmStart
from .extensions import find_kind, find_step, joins_blocks
from ..twozone import TwoZoneSkims
from ..yaml_lines import at_file
from .checks import check_inputs, check_needed
from .inputs import load_inputs
from .model_files import model_files, read_model_files
from .log import ChoiceLog, choice_column
from .outputs import parse_saved_run
from .matrices import Msa, OdMatrices, sum_trips
from .progress import Progress, memory
from .runplan import PlanLoop, Ref, RunPlan, make_run_plan
from .skip import OPTION as SKIP_OPTION, Skipper, parse_skip_limit, skipping
from .reasons import (
    Reasons,
    Scope,
    end_households,
    households_of,
    link_path,
    logging_reasons,
    parse_reasons,
)
from .store import HOUSEHOLDS, World
from .team import ALONE, OD_SUM, Team
from .summaries import Summary, compute_all
from .targets import against
from .options import KERNELS_OPTION, REASONS_OPTION, SAVED_RUN_OPTION
from .options import check as check_options
from .project_decl import ProjectDecl, parse_kernels
from .step_context import StepContext, _Prepare, handed, weighted

if TYPE_CHECKING:
    from .call import ModelCall
    from .graph import SystemGraph

KINDS = ("micro", "fractional")


def _overlay_coefficients(model: ChoiceModel | EntityChoice | ExtensionModel, pkg: PackageDecl, spec_path: str) -> None:
    """A project may replace only an extension's coefficients: the file with the
    same relative path in an earlier folder of the package wins."""
    if len(pkg.roots) < 2:
        return
    specs: list
    if isinstance(model, ExtensionModel):
        specs = model.specs()
    else:
        specs = [model.spec if isinstance(model, EntityChoice) else model]
    for spec in specs:
        if not spec.coefficients:
            continue
        found = pkg.find(pkg.relative(spec_path).parent / Path(spec.coefficients).name)
        if found is not None:
            object.__setattr__(spec, "coefficients", str(found.resolve()))


def scenario_rows(scenario: Scenario | None, declarations: Declarations) -> dict[Path, tuple[str, pl.DataFrame]]:
    """The coefficient rows a scenario (or a calibration) changes, by the coefficients file they belong to:
    {the CSV: (the models that named it, the rows)}. `coefficients: {tour_mode_choice: rows.csv}` names a model; its
    rows change that model's coefficients file, and so reach every step, logsum and sample that reads the file
    (`with_rows`). Two models that share a file may each give rows; a cell given twice is an error."""
    if scenario is None or not scenario.coefficients:
        return {}
    steps = {s.label: (pkg, s) for pkg in declarations.packages.values() for s in pkg.steps if s.kind == "model"}
    found: dict[Path, tuple[list[str], list[pl.DataFrame]]] = {}
    for model in scenario.coefficients:
        where = f"{scenario.label}: coefficients.{model}"
        if model not in steps:
            near = difflib.get_close_matches(model, list(steps), n=3)
            raise SpecError(
                f"{where}: the run has no model {model}" + (f"; closest: {', '.join(near)}" if near else "")
            )
        pkg, step = steps[model]
        with at_file(step.target):
            m = load_model(step.target, *step_model(step.options))
            _overlay_coefficients(m, pkg, step.target)
        if isinstance(m, ExtensionModel):
            raise SpecError(
                f"{where}: {model} is an extension's own kind of model, whose coefficients a scenario cannot change "
                "yet; change its CSV in a project that extends: this one"
            )
        spec = m.spec if isinstance(m, EntityChoice) else m
        if not spec.coefficients:
            raise SpecError(f"{where}: {model} has no coefficients file to change")
        names, tables = found.setdefault(Path(spec.coefficients).resolve(), ([], []))
        names.append(model)
        tables.append(scenario.coefficient_changes(model))
    return {path: (", ".join(names), pl.concat(tables)) for path, (names, tables) in found.items()}


def with_rows(compiled, rows: dict[Path, tuple[str, pl.DataFrame]], label: str = ""):
    """The compiled model with the rows a scenario changes in its coefficients file, if it changes any."""
    if not rows or not isinstance(compiled, CompiledModel) or not compiled.spec.coefficients:
        return compiled
    hit = rows.get(Path(compiled.spec.coefficients).resolve())
    if hit is None:
        return compiled
    from ..coef_edit import edit

    try:
        return edit(compiled, hit[1])[0]
    except SpecError as exc:
        raise SpecError(f"{label}: coefficients.{hit[0]}: {exc}") from None


def with_rows_all(compiled, rows: dict[Path, tuple[str, pl.DataFrame]]):
    """with_rows for a model already compiled, and for the models it reads the logsum of: what a calibration
    computes a model call with at other values of its shifts (core.calibrate). The model a destination model draws
    its sample with keeps its coefficients: the call's sample of zones stays the one it has, with the correction for
    how it was drawn, so that the same zones are compared at every value."""
    if not rows or not isinstance(compiled, CompiledModel):
        return compiled
    from ..coef_edit import override
    from ..engine import SAMPLE_KEY

    subs = {name: sub if name == SAMPLE_KEY else with_rows_all(sub, rows) for name, sub in compiled.submodels.items()}
    moved = any(subs[name] is not sub for name, sub in compiled.submodels.items())
    hit = rows.get(Path(compiled.spec.coefficients).resolve()) if compiled.spec.coefficients else None
    if hit is None and not moved:
        return compiled
    table = compiled.coefficients if hit is None else override(compiled, hit[1])
    return compiled.with_coefficients(table, subs if moved else None)


def rows_of(project) -> dict[Path, tuple[str, pl.DataFrame]]:
    """scenario_rows of a project (or of core.status's stand-in for one), read once."""
    rows = project.__dict__.get("_scenario_rows")
    if rows is None:
        rows = project.__dict__["_scenario_rows"] = scenario_rows(project.decl.scenario, project.declarations)
    return rows


def coefficient_files(compiled) -> list[Path]:
    """The coefficients files a compiled model reads: its own and those of the models it reads the logsum of or
    draws its sample with, and theirs."""
    out: dict[Path, None] = {}
    todo = [compiled]
    while todo:
        c = todo.pop()
        if isinstance(c, CompiledModel):
            if c.spec.coefficients:
                out[Path(c.spec.coefficients).resolve()] = None
            todo += list(c.submodels.values())
    return list(out)


def check_scenario(decl: ProjectDecl, declarations: Declarations, packages: list[str]) -> list[str]:
    """The problems of the scenario's coefficient changes, for lint: a model it names that the run does not
    have, a row its model does not read, and a step that reads a changed file but is an extension's own kind of
    model, which the rows do not reach."""
    scenario = decl.scenario
    if scenario is None or not scenario.coefficients:
        return []
    try:
        rows = scenario_rows(scenario, declarations)
    except (SpecError, OSError, KeyError, ValueError) as exc:
        return [str(exc)]
    problems = []
    for p in packages:
        if p not in declarations.packages:
            continue
        pkg = declarations.packages[p]
        for step in pkg.steps:
            if step.kind != "model":
                continue
            try:
                with at_file(step.target):
                    m = load_model(step.target, *step_model(step.options))
                    _overlay_coefficients(m, pkg, step.target)
                    if isinstance(m, ExtensionModel):
                        for spec in m.specs():
                            hit = rows.get(Path(spec.coefficients).resolve()) if spec.coefficients else None
                            if hit is not None:
                                problems.append(
                                    f"{scenario.label}: coefficients.{hit[0]}: {pkg.name}.{step.label} reads "
                                    f"{Path(spec.coefficients).name} too, but is an extension's own kind of model, "
                                    "which the rows do not reach yet"
                                )
                        continue
                    overlay_constants(m, decl.constants)
                    with_rows(
                        compile_any(m, _logsum_models(m, pkg, decl.constants, rows=rows, label=scenario.label)),
                        rows,
                        scenario.label,
                    )
            except (SpecError, OSError, KeyError, ValueError) as exc:
                if str(exc) not in problems:
                    problems.append(str(exc))
    return problems


def scenario_readers(decl: ProjectDecl, declarations: Declarations, packages: list[str]) -> dict[str, list[str]]:
    """{a model the scenario gives rows for: the steps its rows reach, as package.label}: the steps that read its
    coefficients file as their own or through a logsum or a sample."""
    rows = scenario_rows(decl.scenario, declarations)
    out: dict[str, list[str]] = {names: [] for names, _ in rows.values()}
    for p in packages:
        pkg = declarations.packages[p]
        for step in pkg.steps:
            if step.kind != "model":
                continue
            with at_file(step.target):
                m = load_model(step.target, *step_model(step.options))
                _overlay_coefficients(m, pkg, step.target)
                if isinstance(m, ExtensionModel):
                    continue
                overlay_constants(m, decl.constants)
                compiled = compile_any(m, _logsum_models(m, pkg, decl.constants))
            for path in coefficient_files(compiled):
                if path in rows:
                    out[rows[path][0]].append(f"{pkg.name}.{step.label}")
    return out


def _logsum_models(
    model, pkg: PackageDecl, constants: Constants, seen: tuple[str, ...] = (), rows: dict | None = None, label: str = ""
) -> dict:
    """The compiled models whose logsums a spec reads (logsums: name: file.yaml), each
    with its own logsum models, the project's coefficients overlay and the rows a scenario changes (rows)."""
    if isinstance(model, (EntityChoice, ExtensionModel)):
        return {}
    wanted = sorted({r.name for r in model.requires() if r.ns == "logsum"})
    missing = [n for n in wanted if n not in model.logsums]
    if missing:
        raise SpecError(
            f"{model.name}: reads logsum.{missing[0]}; name its spec under logsums:, "
            f"e.g. logsums: {{{missing[0]}: {missing[0]}.yaml}}"
        )
    out = {}
    for name, path in model.logsums.items():
        if name in seen:
            raise SpecError(f"{model.name}: logsums go round in a loop through {name}")
        sub = load_spec(path, name=name)  # one spec may serve two logsums (to and from a stop)
        _overlay_coefficients(sub, pkg, path)
        overlay_constants(sub, constants)
        out[name] = with_rows(
            compile_any(sub, _logsum_models(sub, pkg, constants, (*seen, model.name), rows, label)), rows or {}, label
        )
    if model.sample:
        sub = load_sample_spec(model)
        _overlay_coefficients(sub, pkg, model.sample.spec)
        overlay_constants(sub, constants)
        out[SAMPLE_KEY] = with_rows(
            compile_any(sub, _logsum_models(sub, pkg, constants, (*seen, model.name), rows, label)), rows or {}, label
        )
    return out


def _load_function(root: Path, ref: str):
    file, _, fn = ref.partition(":")
    path = root / file
    spec = importlib.util.spec_from_file_location(f"choicegraph_project_{root.name}_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise SpecError(f"cannot load {path} as a Python module")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return getattr(mod, fn)


class Project:
    def __init__(
        self,
        decl: ProjectDecl,
        packages: list[str] | None = None,
        run_id: str = "base",
        build: bool = True,
        run_dir: str | Path | None = None,
        team: Team = ALONE,
        graph: "SystemGraph | None" = None,  # describe() of this project when the caller has it: not made again
        **data_options,
    ):
        if build:  # a saved run's options were checked when it ran
            check_options(data_options, decl)
        self.decl = decl
        self.team = team  # the block this run is (core.team); ALONE for a run of every household in one process
        # where the run writes files while it runs (skim versions); runs/<run_id> by default (run_id: the run's name)
        self.run_dir = Path(run_dir) if run_dir is not None else runs.run_folder(decl.root, run_id)
        self.keep_versions: int | None = 2  # skim versions kept: the final one and the one before
        self.warm: WarmStart | None = None  # a scenario's loop starts from the base run's final road times (core.warm)
        self._warmed = False  # the warm start was laid over the skims
        self.warm_prices: Path | None = (
            None  # a scenario's shadow prices start from the base run's (core.warm.base_prices)
        )
        self.packages = packages or decl.packages
        self.declarations = decl.declarations(self.packages)
        self.streams = RandomStreams(decl.seed)
        self.world = World(self.declarations, streams=self.streams)
        if not team.alone:
            self.world.slice = (team.rank, team.size)
        self.log = ChoiceLog(world=self.world)
        self.progress = Progress()  # the steps run so far, with their time and memory
        self.run_id = run_id  # the choice log's "run" column
        self.name = (
            run_id  # what run.json calls the run (a run carried on from a checkpoint is named by its own folder)
        )
        self.config_kept: Path | None = (
            None  # the run folder whose config/ is already this project's (the CLI wrote it)
        )
        self.started = runs.now()
        self._t0 = time.perf_counter()
        self._models: dict[tuple[str, str | None, str | None], tuple] = {}
        self._key_makers: dict[str, list[StepDecl]] = {}  # entity -> the steps that may add its rows (key_maker)
        self._views: dict[
            str, dict[str, tuple]
        ] = {}  # entity -> {as: column: (model, label)}; its values are in _extra
        self._saved_from: Path | None = None  # the shadow_prices folder of the run a loaded project was read from
        self._saved_run: Path | None = None  # the folder of the saved run a project was loaded from
        self._extra: dict[str, pl.DataFrame] = {}  # entity -> columns python steps attached
        self._ran: list[str] = []  # the packages run so far, for the summaries
        self._timetables: dict[tuple, Timetable] = {}  # (owner entity, alternatives) -> windows (sequence models)
        self._chains: dict[tuple, Chain] = {}  # (choosers, previous_by, alternatives) -> last choice per chain
        self.results: dict[str, ChoiceSummary] = {}
        self._matrices: dict[str, OdMatrices] = {}  # name -> od_matrices steps read
        self._loop: _LoopState | None = None  # the loop running now
        self._graph: SystemGraph | None = graph  # describe() of this project, made when first needed
        self._places: dict[str, int] | None = None  # step id -> its place in the run order ({}: no clean describe)
        self._later: list[frozenset[tuple[str, str]]] = []  # derived columns read from each step on
        self._whole: list[frozenset[tuple[str, str]]] = []  # derived columns of the tables each step reads whole
        self._read: list[dict[str, frozenset[str] | None]] = []  # entity -> every column each step reads by name
        self._named: list[dict[str, frozenset[str]]] = []  # entity -> derived columns each step reads by name
        self._mode = "micro"  # micro or fractional, as the steps run so far ran
        self._checkpoints: Writer | None = None  # saves a checkpoint after the steps wanted (checkpoint_to)
        self._carried_shadow: Path | None = None  # a resumed checkpoint's shadow_prices/, kept in what is saved next
        self._upto: tuple[int, bool] | None = (
            None  # where run_until stopped: (position in the run plan of the next step, in a loop)
        )
        self._plan_made: RunPlan | None = None  # plan, made when first needed
        self._walking: RunPlan | None = None  # the plan being walked now
        self._heading: str | None = None  # the package the last step run belongs to
        self._solo: dict[str, RunPlan] = {}  # a package's own plan, for one that run: does not name
        # --option log.reasons=all sets whose reasons are kept for this run, over project and models
        override = data_options.pop(REASONS_OPTION, None)
        self.reasons_override = None if override is None else parse_reasons(override, f"--option {REASONS_OPTION}")
        self.kernels_required = parse_kernels(data_options.pop(KERNELS_OPTION, None))
        skip = data_options.pop(SKIP_OPTION, None)  # --option skip_failed_households=10 or 0.01%
        self.skip = Skipper(
            self, decl.skip_failed_households if skip is None else parse_skip_limit(skip, f"--option {SKIP_OPTION}")
        )
        saved_run = data_options.pop(SAVED_RUN_OPTION, None)  # --option outputs.saved_run=false
        self.outputs = decl.outputs
        if saved_run is not None:
            self.outputs = replace(decl.outputs, saved_run=parse_saved_run(saved_run, f"--option {SAVED_RUN_OPTION}"))
        self.options = {**decl.options, **data_options}
        self.data_options = frozenset(data_options)  # the options this run was given, over the files'
        self.world.skim_catalog = build_catalog(decl.skims, decl.root, self.options)
        if build:
            whole = set(self.packages) == set(decl.packages)
            if decl.inputs:
                load_inputs(self.world, decl.inputs, decl.root, self.options, whole=whole, folders=decl.folders)
            # the tables the models' specs name under files: (alternatives files)
            read_model_files(self.world, model_files(self._specs()), whole=whole)
            if decl.data:
                options = {**decl.options, **data_options}
                _load_function(decl.adapter_root(decl.data), decl.data)(self.world, packages=self.packages, **options)
            if (decl.inputs or decl.data) and not team.alone:
                self._keep_share()
            if decl.inputs or decl.data:
                check_inputs(self.world)
            if decl.inputs and not decl.data:  # a data: function may fill what inputs: does not
                check_needed(self.world, self.graph)

    def _keep_share(self) -> None:
        """Part 1 on several processes: keep this process's households and what belongs to them, for an input adapter that
        did not take its share through world.sample, and make the skipped-households limit one for the whole run: its
        total is the households' weight over every process."""
        world = self.world
        if HOUSEHOLDS in world._rows:
            table = world._rows[HOUSEHOLDS]
            mine = world.in_slice(table[self.declarations.entities[HOUSEHOLDS].key])
            if not mine.all():
                end_households(world, table.filter(pl.Series(~mine))[self.declarations.entities[HOUSEHOLDS].key])
        self.skip.share_total(self.team)

    # ---------------------------------------------------------------- the described system
    @property
    def graph(self) -> "SystemGraph":
        """What `describe` reads of this project without loading data: the steps in run order
        and what each reads and writes. Made once; the CLI hands over the one its lint made."""
        if self._graph is None:
            from .graph import describe  # here to avoid an import cycle

            self._graph = describe(
                self.decl.root,
                self.packages,
                {k: v for k, v in self.options.items() if k in self.data_options},
                config=self.decl.config,
                flow=self.decl.flow,
                scenario=self.decl.scenario.name if self.decl.scenario else None,
            )
        return self._graph

    @graph.setter
    def graph(self, graph: "SystemGraph") -> None:
        self._graph, self._places = graph, None

    @property
    def plan(self) -> RunPlan:
        """The steps a run runs, in order, with the loops over them (core.runplan): ``run:`` over the loaded packages."""
        if self._plan_made is None:
            self._plan_made = make_run_plan(
                self.declarations, self.decl.run, self.packages, packages=self.decl.packages
            )
        return self._plan_made

    def solo_plan(self, package: str) -> RunPlan:
        """What Project.run(package) runs: the package whole, in the order and the loops of the run when the run
        holds every step of it, else in its own order, with no loop."""
        if package not in self._solo:
            pkg = self.declarations.packages[package]
            whole = len(self.plan.of_package(package)) == len(pkg.steps)
            self._solo[package] = (
                self.plan.only(package)
                if whole and pkg.steps
                else make_run_plan(self.declarations, [Ref(package)], self.packages)
            )
        return self._solo[package]

    def _plan(self) -> bool:
        """Work out, once, from the described system what each step reads: False (and nothing
        planned) when the project does not describe cleanly, so every column is worked out and kept."""
        if self._places is None:
            try:
                g = self.graph
            except (SpecError, DataError, OSError, KeyError, ValueError):
                g = None
            if g is None or g.problems:
                self._places = {}
            else:
                from .depends import columns_by_entity, derived_by_entity, later_reads, whole_reads

                decl = self.declarations
                self._places = {t.step: k for k, t in enumerate(g.touched)}
                self._later = later_reads(decl, g.touched)
                self._whole = [whole_reads(decl, t) for t in g.touched]
                self._named = [derived_by_entity(decl, t) for t in g.touched]
                self._read = [columns_by_entity(decl, t) for t in g.touched]
        return bool(self._places)

    def _place(self, pkg: PackageDecl, step: StepDecl | int) -> int | None:
        """Where a step of the package stands in the run order of the described system."""
        i = step if isinstance(step, int) else next((k for k, s in enumerate(pkg.steps) if s is step), None)
        if i is None or not self._plan() or self._places is None:
            return None
        return self._places.get(f"s:{pkg.name}:{i}")

    def named_columns(self, pkg: PackageDecl, step: StepDecl) -> dict[str, frozenset[str]] | None:
        """The derived columns of each entity that a model step reads by name, the columns
        they are worked out from included (entity -> columns); the tables the step is given
        hold these and no others. None (every column) when the project does not describe cleanly."""
        at = self._place(pkg, step)
        return None if at is None else self._named[at]

    def named_reads(self, pkg: PackageDecl, step: StepDecl) -> dict[str, frozenset[str] | None] | None:
        """Every column of each entity that a model step reads by name, stored and derived (entity ->
        columns; None for a table read whole). The tables the step is given hold these, the key, the
        links and the weight, and no others. None (every column) when the project does not describe cleanly."""
        at = self._place(pkg, step)
        return None if at is None else self._read[at]

    def _left_out(self, pkg: PackageDecl, step: StepDecl, exc: Exception) -> Exception:
        """A model step is given the columns describe lists for it (stored and derived) and no others.
        When it then lacks one, say so, naming the step, the table and the column, instead of a bare
        missing column: a column that describe does not list is a gap in what the spec, kind or hook
        declares."""
        read = self.named_reads(pkg, step)
        if read is None:
            return exc
        text = str(exc)
        for entity, e in self.declarations.entities.items():
            given = read.get(entity, frozenset())
            if given is None:  # the whole table
                continue
            for c in (*e.attrs, *e.derived):
                if c not in given and re.search(rf"[\"']{re.escape(c)}[\"']", text):
                    return DataError(
                        f"{pkg.name}.{step.label}: {entity}.{c} is a column the step is not given, because "
                        f"nothing declares that it reads it (the spec, or the kind's reads); "
                        f"declare the read so lint, the run order and the tables agree ({text})"
                    )
        return exc

    def _left_out_python(self, step: StepDecl, c: Contract, exc: Exception) -> Exception:
        """A python step that reads a table by column (reads: [persons.age]) is given those columns and no
        others. When it then lacks one, say so, naming the step, the table and the column, instead of a bare
        missing column: name it under reads:, or read the table whole."""
        text = str(exc)
        asked = re.sub(r"valid columns: \[[^\]]*\]", "", text)  # polars lists the columns that are there
        for entity, named in c.read_columns.items():
            e = self.declarations.entities[entity]
            extra = self._extra.get(entity)
            candidates = {*e.attrs, *e.derived, *(link.name for link in self.declarations.one_links(entity))}
            candidates |= {*self._views.get(entity, ()), *(extra.columns if extra is not None else ())}
            for col in sorted(candidates - named - {e.key}):
                if re.search(rf"[\"']{re.escape(col)}[\"']", asked):
                    return DataError(
                        f"{c.where}: {entity}.{col} is a column the step is not given, because reads: names "
                        f"{', '.join(f'{entity}.{n}' for n in sorted(named))} and not {entity}.{col}; "
                        f"add {entity}.{col} to reads:, or read {entity} whole ({text})"
                    )
        return exc

    def _derived_wanted(self, pkg: PackageDecl, i: int, after: bool) -> frozenset[tuple[str, str]] | None:
        """The derived columns (entity, column) that step i of the package (after: the steps
        after it) and every step later in the run order read by name; the world keeps only
        these between snapshots. A step in a loop counts the loop's steps as later until the
        loop ends. While a step runs it also keeps every derived column of the tables it reads
        whole, so that one that writes and reads again does not work them all out each time.
        None (keep everything) when the project does not describe cleanly."""
        here = self._place(pkg, i)
        if here is None:
            return None
        plan = self._walking or self.plan
        here_at = plan.position(pkg.name, i)
        loop = None if here_at is None else plan.loop_of(here_at)
        if here_at is not None and loop is not None and (here_at < loop.last or not after):
            first, index = plan.steps[loop.first]
            at = self._place(self.declarations.packages[first], index)
        else:
            at = here + after
        if at is None:
            return None
        return self._later[at] if after else self._later[at] | self._whole[here]

    # ---------------------------------------------------------------- models
    def compiled(self, step: StepDecl):
        key = (step.target, *step_model(step.options))  # one spec may serve two models
        if key not in self._models:
            pkg = self.declarations.packages[step.package]
            with at_file(step.target):  # an error in the spec or its coefficients names the file
                m = load_model(*key)
                _overlay_coefficients(m, pkg, step.target)
                overlay_constants(m, self.decl.constants)
                rows = rows_of(self)  # the coefficient rows a scenario or a calibration changes, by file
                label = self.decl.scenario.label if rows and self.decl.scenario else ""
                compiled = compile_any(m, _logsum_models(m, pkg, self.decl.constants, rows=rows, label=label))
                self._models[key] = (m, with_rows(compiled, rows, label))
        return self._models[key]

    def _specs(self):
        """(spec file, spec) of every model step, loaded but not compiled."""
        for name, i in self.plan.steps:
            step = self.declarations.packages[name].steps[i]
            if step.kind == "model":
                with at_file(step.target):
                    yield Path(step.target).name, load_model(step.target, *step_model(step.options))

    def models(self):
        """(package, step, model) for every model step, in run order."""
        for name in self.packages:
            for step in self.declarations.packages[name].steps:
                if step.kind == "model":
                    yield name, step, self.compiled(step)[0]

    def step(self, name: str, models_only: bool = True) -> tuple[PackageDecl, StepDecl]:
        """The step called `name`: its label (a model's name, a python step's function), or
        package.label when two packages use one. models_only: steps that choose."""
        every = [
            (self.declarations.packages[p], s)
            for p in self.packages
            for s in self.declarations.packages[p].steps
            if s.kind == "model" or not models_only
        ]
        found = [(pkg, s) for pkg, s in every if name in (s.label, f"{pkg.name}.{s.label}")]
        if not found:  # a model may go by another name than its step's
            found = [(pkg, s) for pkg, s in every if s.kind == "model" and self.compiled(s)[0].name == name]
        if len(found) != 1:
            have = sorted(f"{p.name}.{s.label}" for p, s in (found or every))
            raise KeyError(f"{'no step' if not found else 'several steps'} called {name!r}; have {have}")
        return found[0]

    def step_chunk_mb(self, step: StepDecl) -> float | None:
        """The memory budget of a step, in MB: its own chunk_mb, else the project's (None: unlimited)."""
        return step.options.get("chunk_mb", self.decl.chunk_mb)

    def compile_variant(self, model: ChoiceModel, step: StepDecl):
        """The step's spec changed (a sample of another size), compiled with the step's coefficients."""
        rows = rows_of(self)
        label = self.decl.scenario.label if rows and self.decl.scenario else ""
        compiled = compile_any(
            model,
            _logsum_models(
                model, self.declarations.packages[step.package], self.decl.constants, rows=rows, label=label
            ),
        )
        return with_rows(compiled, rows, label)

    def model(self, name: str, sample: int | str | None = None, shadow: Any = "run") -> "ModelCall":
        """Compute the utilities of one model on the tables as they stand, with nothing drawn, logged or changed
        (core.call): `cg.model("tour_mode").probabilities()`. Stop a run before the model with
        run_until, so it sees what the model saw.

        name is the model step's name.
        sample is for a destination model: "all" (the default) every zone, computed in chunks,
        "run" the sample the run draws, or a number of draws from the spec's sample model.

        shadow is for a step whose kind has shadow prices (activitysim.location): "run" (the
        default) computes utilities with the prices the run settled on, None without prices, or pass
        choicegraph.shadow.ShadowPrices of your own."""
        from .call import open_call  # here to avoid an import cycle

        return open_call(self, name, sample, shadow)

    # ---------------------------------------------------------------- running
    def simulate(self, mode: str = "micro") -> None:
        """The run plan, in order. Packages that are not loaded are skipped, so a travel-only project
        runs travel alone."""
        self._walk(self.plan, 0, len(self.plan), mode)

    def run(self, package: str, mode: str = "micro") -> list[ChoiceResult]:
        """Run a package whole, in its own order; the full results of its steps, rows and all, come back as a
        list that the caller holds. simulate() and the CLI do not keep it: project.results keeps
        the small part (ChoiceSummary) and the rows are in project.log."""
        if package not in self.declarations.packages:
            raise KeyError(f"package {package!r} is not loaded; loaded: {self.packages}")
        plan = self.solo_plan(package)
        self._heading = None  # announce the package, whatever ran before
        if not len(plan):
            self._enter(package, mode)
        return self._walk(plan, 0, len(plan), mode, keep=True)

    def _enter(self, package: str, mode: str) -> None:
        """The run reaches a package (a step of it is next): it counts as run, and the progress log heads its steps."""
        from .._limits import raise_open_file_limit

        raise_open_file_limit()  # run, simulate and run_until all start here
        if mode not in KINDS:
            raise ValueError(f"mode must be one of {KINDS}")
        if package not in self._ran:
            self._ran.append(package)
        self._upto = None  # a run_until stop is over once steps run another way
        self._mode = mode
        self._heading = package
        self.progress.package(self.declarations.packages[package])

    def _walk(
        self, plan: RunPlan, first: int, stop: int, mode: str, hold: bool = False, keep: bool = False
    ) -> list[ChoiceResult]:
        """The steps of the plan at positions first..stop-1, loops whole. hold: stop is a step of a loop, which runs
        to the end; the tables are then put back as the loop's last iteration found them before step `stop`.
        keep: collect the steps' full results for the caller; otherwise each is dropped once logged."""
        if plan is self.plan:
            for name in self.packages:  # packages of tables alone have no steps to run, and ran
                if not self.declarations.packages[name].steps and name not in self._ran:
                    self._ran.append(name)
        was, self._walking = self._walking, plan
        try:
            return self._walk_steps(plan, first, stop, mode, hold, keep)
        finally:
            self._walking = was

    def _step_at(self, plan: RunPlan, k: int, mode: str) -> tuple[PackageDecl, int]:
        """The step at position k of the plan, the run having reached its package first."""
        name, i = plan.steps[k]
        if name != self._heading:
            self._enter(name, mode)
        return self.declarations.packages[name], i

    def _walk_steps(
        self, plan: RunPlan, first: int, stop: int, mode: str, hold: bool, keep: bool
    ) -> list[ChoiceResult]:
        loop = plan.loop_of(stop) if hold and stop < len(plan) else None
        end = stop if loop is None else loop.first
        out: list[ChoiceResult] = []
        k = first
        while k < end:
            lp = plan.loop_at(k)
            if lp is not None:
                out += self._run_loop(plan, lp, mode, collect=keep)
                k = lp.last + 1
                continue
            pkg, i = self._step_at(plan, k, mode)
            result = self._run_logged(pkg, i, mode)
            if keep and result is not None:
                out.append(result)
            k += 1
            if self._checkpoints is not None:
                self._checkpoints.after(plan, k)
        if loop is not None:
            out += self._run_loop(plan, loop, mode, hold=stop, collect=keep)
        return out

    def checkpoint_to(
        self, folder: str | Path, steps: str | list[str] | tuple[str, ...] = "all", keep: str = "all"
    ) -> "Project":
        """Save a checkpoint into folder after each step wanted as the run goes: "all", or the
        labels of some steps. Each is a folder choicegraph.resume reads, and a table the step did
        not replace is linked to the checkpoint before's file, not written again (core.checkpoints).
        keep="latest" leaves only the newest folder. "none" stops checkpointing."""
        spec = parse_checkpoint(
            {"steps": list(steps) if isinstance(steps, tuple) else steps, "keep": keep}, "checkpoint"
        )
        self._checkpoints = Writer(self, Path(folder), spec) if spec.on else None
        return self

    def run_until(self, name: str, mode: str = "micro", save: str | Path | None = None) -> "Project":
        """Run in run order up to the step `name` and stop before it, so the
        tables are as the step found them: cg.model(name) then computes what the step computed.
        Nothing after the step runs. Called again with a later step it carries on from there.

        Inside a loop the loop runs to its end (its last iteration's choices are the ones a run
        keeps) and the tables, skims and averaged matrices are put back as that iteration found
        them before the step. A project stopped in a loop cannot go on to another step.

        save: also write the project as it stands to this folder (Project.save), so that
        choicegraph.load(folder).model(name) later calls the model as it stood: a checkpoint."""
        pkg, step = self.step(name, models_only=False)
        return self.run_until_at(pkg, pkg.steps.index(step), mode, save)

    def run_until_at(self, pkg: PackageDecl, at: int, mode: str = "micro", save: str | Path | None = None) -> "Project":
        """run_until for the step at index `at` of `pkg` (a step with no name of its own to give)."""
        name = pkg.steps[at].label
        self._mode = mode
        plan = self.plan
        target = plan.position(pkg.name, at)
        if target is None:
            raise SpecError(f"run_until: {pkg.name}.{name} is not in the run")
        state = self._upto  # (position in the plan, in a loop), where an earlier call stopped
        if state is not None and state[1]:
            if state[0] != target:
                raise SpecError(
                    f"run_until: stopped inside a loop before {self._label_at(state[0])}; it cannot carry on "
                    f"from there, open the project again to stop before {name!r}"
                )
            return self
        if state is None and self._ran:
            raise SpecError(
                f"run_until: {', '.join(self._ran)} has already run; open the project again to stop before {name!r}"
            )
        start = 0 if state is None else state[0]
        if target < start:
            raise SpecError(f"run_until: the run is already past {name!r}; open the project again")
        self._walk(plan, start, target, mode, hold=True)
        self._upto = (target, plan.loop_of(target) is not None)
        if save is not None:
            self.save(save)
        return self

    def run_to(self, stop: int, mode: str | None = None) -> "Project":
        """Run on to the place `stop` of the run plan and stop before the step there: the loops before it whole, and
        a loop that starts there not begun (run_until_at would run it, to put the tables back as its last iteration
        found them). finish() carries on from there. For a calibration pass that stops after a model."""
        plan = self.plan
        state = self._upto
        if (state is not None and state[1]) or (state is None and self._ran):
            raise SpecError("run_to: the project is inside a loop or has run to its end; open it again")
        start = 0 if state is None else state[0]
        loop = plan.loop_of(stop) if stop < len(plan) else None
        if stop < start or (loop is not None and loop.first != stop):
            raise SpecError(f"run_to: place {stop} of the run is behind the run or inside a loop")
        self._mode = mode or self._mode
        self._walk(plan, start, stop, self._mode)
        self._upto = (stop, False)
        return self

    def run_range(self, first: int, stop: int, mode: str | None = None) -> None:
        """The steps of the plan at positions first..stop-1, each once, loops not wrapped: a run in blocks runs the
        loop pass by pass (core.passes) and calls this for the steps of one pass."""
        plan = self.plan
        mode = mode or self._mode
        self._mode = mode
        for name in self.packages:  # packages of tables alone have no steps to run, and ran
            if not self.declarations.packages[name].steps and name not in self._ran:
                self._ran.append(name)
        was, self._walking = self._walking, plan
        try:
            for k in range(first, stop):
                pkg, i = self._step_at(plan, k, mode)
                self._run_logged(pkg, i, mode)
        finally:
            self._walking = was

    def _label_at(self, position: int) -> str:
        name, i = self.plan.steps[position]
        return self.declarations.packages[name].steps[i].label

    def finish(self, mode: str | None = None) -> "Project":
        """Run on from where run_until stopped, or from a resumed checkpoint: the rest of the run plan, as
        simulate() runs it, in the mode the steps before ran in unless mode says another.

        A project stopped inside a loop cannot go on, as the loop's earlier iterations are not
        in the tables; resume from a step before the loop."""
        state = self._upto
        if state is None:
            raise SpecError("finish: the project is not stopped before a step (run_until, or choicegraph.resume)")
        at, in_loop = state
        mode = mode or self._mode
        if in_loop:
            raise SpecError(
                f"finish: stopped inside a loop before {self._label_at(at)}, whose earlier iterations are not "
                f"in the tables; stop (or resume) before the loop instead"
            )
        self._upto = None
        self._walk(self.plan, at, len(self.plan), mode)
        return self

    def reasons_setting(self, step: StepDecl) -> Reasons:
        """Whose reasons a model step logs: --option log.reasons, else the model's own
        reasons:, else project.yaml's log: reasons:, else none."""
        model = self.compiled(step)[0]
        own = (
            model.spec.reasons
            if isinstance(model, EntityChoice)
            else model.reasons
            if isinstance(model, ChoiceModel)
            else None
        )
        return self.reasons_override or own or self.decl.reasons

    def reasons_scope(self, step: StepDecl) -> Scope:
        return Scope(self.reasons_setting(step), self.world)

    def _run_logged(self, pkg: PackageDecl, i: int, mode: str) -> ChoiceResult | None:
        """Run step i of the package, and log its time and memory (core.progress)."""
        self.world.keep_derived(self._derived_wanted(pkg, i, after=False))
        with (
            self.progress.step(pkg, i) as row,
            collecting(self.kernels_required) as engines,
            noting_all_at_once() as reasons,
        ):
            try:
                result = self._run_step(pkg, pkg.steps[i], mode)
            finally:
                self.world.keep_derived(self._derived_wanted(pkg, i, after=True))
            if result is not None:
                row["rows"] = len(result.keys)
            row.update(engines.row())
            row["all_at_once"] = "; ".join(reasons) or None
        return result

    def _run_step(self, pkg: PackageDecl, step: StepDecl, mode: str) -> ChoiceResult | None:
        ctx = StepContext(self, pkg, step, mode)
        if step.kind == "python":
            c = self.contract(step)
            ctx = replace(ctx, contract=c)
            try:
                if self.team.alone:
                    self._run_python(ctx)
                else:
                    self._run_python_in_team(ctx)
            except (DataError, pl.exceptions.ColumnNotFoundError) as exc:
                raise self._left_out_python(step, c, exc) from exc
            return None
        if step.kind == OD_MATRICES:
            self._run_od(ctx)
            return None
        with (
            chunked(step.options.get("chunk_mb", self.decl.chunk_mb)),  # a step's own budget wins
            gated(f"{pkg.name}.{step.label}"),  # and its kind binds models through the chunker only
            choosing(self.decl.method),
            logging_reasons(self.reasons_scope(step)),
            skipping(self.skip if self.skip.limit.on else None),
        ):
            try:
                result = self._run_model(ctx)
            except NoAlternative as exc:
                raise self._explain_stop(exc) from None
            except (DataError, pl.exceptions.ColumnNotFoundError) as exc:
                raise self._left_out(pkg, step, exc) from exc
            finally:
                self.skip.flush()
            self.skip.remove()  # the households this step skipped leave every table
            return result

    def _explain_stop(self, exc: NoAlternative, reason: str | None = None) -> NoAlternative:
        """The error of a model that stops on choosers with no available alternative or blank
        utilities, with their households, and every row written to <run dir>/no_alternative/<model>.parquet
        (blank_utilities/ for the blank ones)."""
        if exc.explained:
            return exc
        households = households_of(self.world, exc.unit, exc.ids)
        path = self.run_dir / exc.folder / f"{exc.model}.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = exc.rows.rename({"id": exc.unit})
        if households:
            rows = rows.with_columns(pl.col(exc.unit).replace_strict(households, default=None).alias("household"))
        rows.write_parquet(path)
        return exc.with_households(households or {}, str(path), reason)

    def _run_loop(
        self, plan: RunPlan, loop: PlanLoop, mode: str, hold: int | None = None, collect: bool = False
    ) -> list[ChoiceResult]:
        """Run the loop's steps until the demand they sum stops changing or max_iterations.
        Every iteration starts from the tables as they stood before the loop, so a step
        that makes tours makes them afresh; only skims, measures and the averaged matrices
        carry over from one iteration to the next.
        Draws are keyed by step and chooser, not by iteration, so a chooser draws the same
        numbers each time and choices move only when utilities move. The log keeps the last
        iteration's choices (a re-run replaces a model's rows), one summary row per
        iteration (log.loops) and the final averaged matrices (log.demand).

        hold: a step of the loop to leave the tables before, as its last iteration found them
        (what run_until stops at): the loop runs on to the end, then the tables, the skim
        versions and the averaged matrices of that iteration come back."""
        keep, state = self.keep_versions, _LoopState(loop)
        self.keep_versions, self._loop = loop.keep_versions, state
        if self.warm is not None and not self._warmed:  # the base run's final road times, over the skims read before
            self._warmed = True  # the first loop starts there; a later loop from where the one before ended
            cat = self.world.skim_catalog
            here = Layout(self.run_dir).skims / f"iter_{cat.next_iteration():02d}"
            cat.add_version(self.warm.copy_to(here), keep=self.keep_versions)
        out: list[ChoiceResult] = []
        start = self._checkpoint()
        held = None
        logged: set[str] = set()
        try:
            for k in range(1, loop.max_iterations + 1):
                if k > 1:
                    self._restore(start)
                state.begin(k)
                self.log.logged.clear()
                out = []
                with self.progress.iteration(loop, k) as notes:
                    for k_step in range(loop.first, loop.last + 1):
                        if k_step == hold:
                            held = (self._checkpoint(), self.world.skim_catalog.copy(), dict(self._matrices))
                        step_pkg, i = self._step_at(plan, k_step, mode)
                        result = self._run_logged(step_pkg, i, mode)
                        if collect and result is not None:
                            out.append(result)
                    change = state.change()
                    if change is not None:
                        notes.append(f"demand changed {change:.2%}")
                # a step with no choosers may log nothing: its earlier choices are not this iteration's
                for model in sorted(logged - self.log.logged):
                    self.log.forget(self.run_id, model)
                    self.results.pop(model, None)
                logged = set(self.log.logged)
                done = loop.demand_change is not None and change is not None and change < loop.demand_change
                self.log.record_loop(
                    run=self.run_id,
                    loop=loop.name,
                    iteration=k,
                    demand_change=change,
                    trips=state.trips(),
                    skim_change=state.skim_change,
                    converged=done,
                    reported=state.reported,
                )
                if done:
                    break
        finally:
            self.keep_versions, self._loop = keep, None
        for name, msa in state.msa.items():
            if msa.average is not None:
                self.log.record_demand(self.run_id, msa.average)
        if held is not None:
            self._restore(held[0])
            self.world.skim_catalog, self._matrices = held[1], held[2]
        return out

    def _checkpoint(self) -> tuple:
        """What steps change in the tables: the world's rows and links, the columns made,
        and the time windows and chains that scheduling models fill."""
        return (
            self.world.checkpoint(),
            {k: dict(v) for k, v in self._views.items()},
            dict(self._extra),
            {k: tt.copy() for k, tt in self._timetables.items()},
            {k: v.copy() for k, v in self._chains.items()},
        )

    def _restore(self, checkpoint: tuple) -> None:
        """Back to a checkpoint, which can be restored again: what steps fill in place is copied."""
        world, views, extra, timetables, chains = checkpoint
        self.world.restore(world)
        self.skip.remove()  # households skipped since the checkpoint stay out
        self._views = {k: dict(v) for k, v in views.items()}
        self._extra = dict(extra)
        self._timetables = {k: tt.copy() for k, tt in timetables.items()}
        self._chains = {k: v.copy() for k, v in chains.items()}

    @contextlib.contextmanager
    def _scratch(self):
        """Tables a call may write to (the rounds of a model keep what they chose on the chooser rows);
        put back on exit. Frames are never changed in place, so this copies no data."""
        world, views, extra = self.world.checkpoint(), dict(self._views), dict(self._extra)
        try:
            yield
        finally:
            self.world.restore(world)
            self._views, self._extra = views, extra

    def _run_od(self, ctx: "StepContext") -> None:
        step = ctx.step
        o = step.options
        where = f"{ctx.package.name}.{step.label}"
        skims = self.world.current_skims()
        if skims is None:
            raise DataError(f"{where}: needs the skims for its zone order; the project has none")
        table = o["from"]
        if table not in self.declarations.entities:
            raise SpecError(f"{where}: from: {table!r} is not a declared table")
        key = self.declarations.entities[table].key
        modes = None
        if o.get("mode"):
            model = o["mode"]
            if model not in self.log.models:
                raise DataError(f"{where}: mode model {model!r} has no choices in the log; run it before this step")
            df = self.log.choices(model).filter(pl.col("run") == self.run_id)  # its partition alone
            if not df.height:
                raise DataError(f"{where}: mode model {model!r} made no choices")
            modes = self.log.labelled(df).select("key", pl.col("label").alias("mode"), "weight")
        large = skims.large_at if isinstance(skims, TwoZoneSkims) else None  # two zone levels: sum to the large zones
        raw = sum_trips(
            where,
            step.target,
            ctx.table(table),
            key,
            o,
            modes,
            np.asarray(skims.zone_ids),
            whole=None if large is None else (np.asarray(skims.whole.zone_ids), large),
        )
        raw = self.team.sum(f"{OD_SUM}{step.target}", raw)  # every block's households
        self.keep_matrices(step, raw)

    def keep_matrices(self, step: StepDecl, raw: OdMatrices) -> None:
        """The matrices of an od_matrices step, once every household's trips are added up: scaled by the share
        of households sampled, averaged over a loop's iterations, and kept for the steps that read them."""
        table = step.options["from"]
        rate = self.sample_rate(table) if step.options["expand"] else 1.0
        if rate != 1.0:
            raw = raw.scaled(1 / rate)
        if self._loop is not None and not self._loop.block:  # a step of the loop that runs now
            raw = self._loop.add(raw)  # what later steps read: the average over the iterations
        self._matrices[step.target] = raw

    def sample_rate(self, entity: str) -> float:
        """The share of all its rows that this run has of an entity: the rate at which the
        input adapter sampled it, or the table it links to (trips -> tours -> persons ->
        households). 1 where nothing was sampled."""
        for sampled, rate in self.world.sample_rates.items():
            if link_path(self.declarations, entity, sampled) is not None:
                return rate
        return 1.0

    def sandbox(self) -> "Project":
        """A project with the same packages, seed and skims and an empty world: a place to
        run this project's steps on made-up rows (ActivitySim's proto population) without
        touching this world or its log."""
        p = Project(self.decl, self.packages, run_id=f"{self.run_id}.sandbox", build=False, **self.options)
        p.world.skim_catalog, p.world.zones = self.world.skim_catalog.copy(), self.world.zones
        return p

    def _run_model(self, ctx: "StepContext") -> ChoiceResult | None:
        step = ctx.step
        model, compiled = self.compiled(step)
        snap = self.world.snapshot()
        if "kind" in step.options:  # an extension's model kind runs the project's spec
            result = find_kind(step.options["kind"]).run(ctx, model, compiled)
            if result is None:  # the kind wrote columns; nothing was chosen
                return None
        elif isinstance(model, ExtensionModel):
            raise SpecError(f"{model.name}: {step.target} is run by a model kind; name one with kind: in the step")
        elif isinstance(model, EntityChoice):
            result = run_entity(
                model,
                compiled,
                snap,
                ctx.table(model.chooser),
                ctx.table(model.alternatives),
                self.world,
                streams=self.streams,
                kind=ctx.mode,
                table=ctx.table,
                solve=Solve.of_step(step.options, model.name),
                start=_entity_start(ctx.iteration_before(model.name)) if model.shadow_pricing is not None else None,
            )
        elif "shadow_pricing" in (step.options.get("with") or {}):
            if model.alternatives_from is None or model.sequence is not None:
                raise SpecError(
                    f"{model.name}: with: shadow_pricing: is for a destination model (alternatives_from: zones)"
                )
            if ((step.options.get("with") or {}).get("shadow_pricing") or {}).get("method") is None:
                raise SpecError(
                    f"{model.name}: with: shadow_pricing: on a model step runs the core's expected method, which is "
                    f"opt-in: say method: expected. ActivitySim's methods run with kind: activitysim.location"
                )
            result = expected.solve(ctx, model, compiled, Solve.of_step(step.options, model.name))
        elif model.sequence is not None and model.sequence.timetable is None:
            result = self._run_plain_rounds(model, compiled, ctx)
        else:
            chooser = model.choosers
            if chooser not in self.declarations.entities:
                raise SpecError(f"{model.name}: chooser {chooser!r} is not a declared entity")
            entity = (
                model.alternatives_from
                if model.alternatives_table is None and model.alternatives_from in self.declarations.entities
                else None
            )
            if model.sequence is not None:
                prep = ctx.prepare(model)
                result = self._run_rounds(model, compiled, snap, prep.for_rounds(entity), prep.rows, ctx)
            else:
                result = ctx.run(model, compiled, entity=entity)
        self.log.record(
            run=self.run_id,
            model=result.model,
            chooser=result.chooser,
            keys=result.keys,
            options=result.options,
            prob=result.prob,
            logsum=result.logsum,
            weight=result.weight,
            labels=result.labels,
            alternatives=result.alternatives,
            kind=result.kind,
            reasons=result.reasons,
            margin=result.margin,
        )
        self.results[result.model] = result.summary()
        if "as" in step.options:
            if ctx.mode != "micro":
                raise SpecError(
                    f"{result.model}: 'as:' makes a column, which needs one choice per chooser "
                    f"(micro mode); read log.view() for fractional runs"
                )
            spec = step.options["as"]
            column, label = (spec, None) if isinstance(spec, str) else next(iter(spec.items()))
            label = None if label is None else str(label)  # as: {cars: 0} names alternative 0
            if label is not None and label not in (result.labels or []):
                raise SpecError(f"{result.model}: 'as: {{{column}: {label}}}' names an option the model does not have")
            e = self.declarations.entities[result.chooser]
            v = choice_column(result.keys, result.options, result.labels, column)  # from the result, not the log
            if label is not None:  # as: {relocating: move} -> True / False
                v = v.with_columns(pl.col(column) == (int(label) if v[column].dtype.is_integer() else label))
            v = v.rename({"key": e.key})
            if column in e.attrs:  # a declared column is stored, so formulas over it see it
                self.world.update(result.chooser, v)
            else:  # kept for the run, in the columns steps attached; view fills in a flag's rows with no choice
                self._views.setdefault(result.chooser, {})[column] = (result.model, label)
                self.attach(result.chooser, v)
        if "link" in step.options:
            if ctx.mode != "micro":
                raise SpecError(f"{result.model}: 'link:' moves each chooser to one entity, which needs micro mode")
            link = self.declarations.link(result.chooser, step.options["link"])
            if link is None:
                raise SpecError(f"{result.model}: link {step.options['link']!r} is not declared on {result.chooser}")
            if link.target != result.alternatives:
                raise SpecError(
                    f"{result.model}: link {link.name} goes {link.source} -> {link.target}, "
                    f"but the model has {result.chooser} choosing {result.alternatives}"
                )
            if len(result.keys):
                current = (
                    self.world.snapshot()
                    .columns(link.source, set())
                    .select(
                        pl.col(self.declarations.entities[link.source].key).alias("key"), pl.col(link.name).alias("cur")
                    )
                )
                moved = (
                    pl.DataFrame({"key": result.keys, "new": result.options})
                    .join(current, on="key", how="left")
                    .filter(pl.col("cur").is_null() | (pl.col("cur") != pl.col("new")))
                )
                self.world.link(link.id, moved["key"].to_numpy(), moved["new"].to_numpy())
        if "then" in step.options:
            ctx.package.function(step.options["then"])(replace(ctx, contract=self.contract(step)), result)
        return result

    def key_maker(self, step: StepDecl, entity: str) -> int:
        """The step's digit in the keys it makes for `entity` from parent rows: its place
        among the loaded packages' steps that may add rows of the entity, in the order
        package.yaml lists them. It is read from the declarations, not from what has run,
        so a step that had no choosers does not move the others' digits."""
        makers = self._key_makers.get(entity)
        if makers is None:
            makers = self._key_makers[entity] = [
                st for name in self.packages for st in self.declarations.packages[name].steps if self._adds(st, entity)
            ]
        for digit, st in enumerate(makers):
            if st is step:
                return digit
        raise SpecError(
            f"{step.package}.{step.label}: makes keys for {entity!r}, but does not say it adds its rows: a python "
            f"step names {entity} under writes:, and a model kind's writes() returns {{{entity!r}: ['*']}}"
        )

    def _adds(self, step: StepDecl, entity: str) -> bool:
        """Whether the step may add rows of the entity, from its writes: or its kind."""
        if step.kind == "python" or "then" in step.options:
            if entity in contract(self.declarations, step, "")[0].rows:
                return True
        if step.kind == "model" and "kind" in step.options:
            kind = find_kind(step.options["kind"])  # a kind that fails is an error here, not "adds nothing"
            wrote = kind.touches("writes", load_model(step.target), step.options.get("with") or {})
            return "*" in (wrote.get(entity) or [])
        return False

    def contract(self, step: StepDecl) -> Contract:
        """What a python step or a then: hook may touch, from its reads: and writes:."""
        pkg = self.declarations.packages[step.package]
        where = f"{pkg.name}.steps[{next(i for i, s in enumerate(pkg.steps) if s is step)}]"
        c, problems = contract(self.declarations, step, where)
        if problems:
            raise SpecError("\n  ".join(problems))
        return c

    def _run_python_in_team(self, ctx: "StepContext") -> None:
        """A python step in a block of a run in blocks (core.blocks.make_plan has refused every one a block cannot
        run). One that writes skims, or changes nothing in the world (it writes a file, such as the trip matrices), is
        put off until every block has finished; any other runs on the block's own households."""
        c = ctx.contract
        assert c is not None
        if joins_blocks(ctx.step):
            self._run_python(ctx)  # on this block's households; the combine phase joins what it wrote
        elif c.skims:
            self._skims_once(ctx)
        elif not (c.written() or c.measures or c.log):
            self.team.once(f"step {ctx.package.name}.{ctx.step.label}", lambda: self._run_python(ctx))
        else:
            self._run_python(ctx)

    def _skims_once(self, ctx: "StepContext") -> None:
        """A step that writes skims (a loop's road assignment): a block puts it off (core.blocks runs it once, with the
        whole region's matrices, after every block)."""
        self.team.once(f"step {ctx.package.name}.{ctx.step.label}", lambda: self._run_python(ctx))

    def _run_python(self, ctx: "StepContext") -> None:
        """A python step: a table step when its first argument names a table it reads,
        otherwise a step-object step that gets the step."""
        ext_step = find_step(ctx.step.options["use"]) if "use" in ctx.step.options else None
        fn: Any = ext_step.run if ext_step is not None else ctx.package.function(ctx.step.target)
        c = ctx.contract
        assert c is not None
        params = list(inspect.signature(fn).parameters)
        if not params or params[0] not in self.declarations.entities or params[0] not in c.reads:
            fn(ctx)
            return
        wrong = [p for p in params if p not in self.declarations.entities or p not in c.reads]
        if wrong:
            raise SpecError(f"{c.where}: a table step takes the tables under reads:; {wrong} are not among them")
        out = fn(**{p: ctx.table(p) for p in params})
        if isinstance(out, pl.DataFrame):
            tables = c.written()
            if len(tables) != 1 or c.measures or c.log:
                raise SpecError(
                    f"{c.where}: returns one table, but writes: names {tables or 'none'}; a table step that "
                    f"writes columns of several tables returns {{table: frame}}"
                )
            out = {tables[0]: out}
        if not isinstance(out, dict) or not all(isinstance(v, pl.DataFrame) for v in out.values()):
            raise SpecError(f"{c.where}: a table step returns a frame, or {{table: frame}}")
        for table, df in out.items():
            self._write_table(ctx, c, table, df)

    def _write_table(self, ctx: "StepContext", c: Contract, table: str, df: pl.DataFrame) -> None:
        """A table step's columns: declared ones are stored, others last the run."""
        ent = self.declarations.entities.get(table)
        if ent is None or table not in c.written():
            raise SpecError(f"{c.where}: returns columns of {table!r}, which is not under writes:")
        if ent.key not in df.columns:
            raise SpecError(f"{c.where}: returns {table} without its key column {ent.key!r}")
        if table in c.rows:  # written whole: its stored columns, and the new ones
            if c.columns_read(table) is None:
                have = set(ctx.table(table).columns)
            else:  # read by column: the table's columns, without reading them all
                extra = self._extra.get(table)
                have = {
                    ent.key,
                    WEIGHT,
                    *ent.attrs,
                    *ent.derived,
                    *(link.name for link in self.declarations.one_links(table)),
                }
                have |= {*self._views.get(table, ()), *(extra.columns if extra is not None else ())}
            keep = [col for col in df.columns if col in ent.attrs or col not in have]
        else:
            wanted = c.columns[table]
            missing = sorted(wanted - set(df.columns))
            if missing:
                raise SpecError(
                    f"{c.where}: writes {', '.join(f'{table}.{m}' for m in missing)} but does not return it"
                )
            keep = [col for col in df.columns if col in wanted]
        stored = [col for col in keep if col in ent.attrs or col == "weight"]
        temporary = [col for col in keep if col not in stored]
        if stored:
            self.world.update(table, df.select(ent.key, *stored))
        if temporary:
            self.attach(table, df.select(ent.key, *temporary))

    def _prepare(self, model: ChoiceModel, ctx: "StepContext", snap, df: pl.DataFrame | None = None) -> pl.DataFrame:
        """The choosers (df, or the whole table) with the columns in the model's prepare: block, for this
        run only, all at once. A model step prepares a chunk at a time instead (StepContext.run)."""
        prep = _Prepare(self, model, ctx, snap, df, ctx.table)
        return prep.chunk(prep.rows)

    def _round_setup(self, model, snap, ctx: "StepContext", timetables: dict, chains: dict) -> tuple:
        """What a timetable `sequence:` model's rounds work on: (the owners' windows, the alternatives
        table, the (owner, member) rows of a many link, the chains' last choices).
        The windows and chains are looked up in (and, first time, made in) the dicts given."""
        if ctx.mode != "micro":
            raise SpecError(
                f"{model.name}: sequence: chooses round by round, each round seeing the "
                f"windows the one before filled, so it runs in micro mode only"
            )
        seq = model.sequence
        link = owner_link(model, self.declarations)
        owner = link.target
        own_key = self.declarations.entities[owner].key
        table = model.alternatives_from
        # alternatives from a table like tdd_alts
        alts = model.alternatives_table if model.alternatives_table is not None else ctx.table(table)
        alt_id = table if model.alternatives_table is not None else self.declarations.entities[table].key
        if seq.inside:  # only the owner's own span is free
            tt = inside_timetable(alts, alt_id, ctx.table(owner), own_key, seq.inside, model.name)
        else:
            owners = snap.columns(owner, set())[own_key].to_numpy()
            tt = timetable_for(timetables, (owner, model.alternatives_from), alts, alt_id, owners, model.name)
        members = None
        if link.many:
            members = snap.links(link.id).select(pl.col("source").alias("owner"), pl.col("target").alias("member"))
        last = chains.setdefault((model.choosers, seq.previous_by, model.alternatives_from), Chain())
        return tt, alts, members, last

    def _run_rounds(self, model, compiled, snap, prepare, rows: pl.DataFrame, ctx: "StepContext") -> ChoiceResult:
        """A `sequence:` model: round by round, on the windows of the timetable owner. `rows` are the
        choosers without their prepare: columns, which each chunk of a round is given by `prepare`."""
        tt, alts, members, last = self._round_setup(model, snap, ctx, self._timetables, self._chains)
        result = run_rounds(
            compiled,
            prepare,
            rows,
            tt,
            alts,
            streams=self.streams,
            id_col=self.declarations.entities[model.choosers].key,
            members=members,
            last=last,
        )
        if model.sequence.keep and len(result.keys):  # the chosen times, on the chooser rows
            self._keep(model, result.keys, {c: alts[c].to_numpy()[result.options] for c in model.sequence.keep})
        return result

    def _run_plain_rounds(self, model, compiled, ctx: "StepContext") -> ChoiceResult:
        """A `sequence:` model without a timetable: round by round, each round preparing
        the choosers afresh after the round before stored its kept columns."""
        if ctx.mode != "micro":
            raise SpecError(
                f"{model.name}: sequence: chooses round by round, each round seeing the "
                f"choices the one before made, so it runs in micro mode only"
            )
        chooser, seq = model.choosers, model.sequence
        if chooser not in self.declarations.entities:
            raise SpecError(f"{model.name}: chooser {chooser!r} is not a declared entity")
        first = ctx.table(chooser)
        if seq.rounds not in first.columns:
            raise SpecError(f"{model.name}: sequence reads chooser column {seq.rounds!r}, which {chooser} lacks")
        entity = (
            model.alternatives_from
            if model.alternatives_table is None and model.alternatives_from in self.declarations.entities
            else None
        )
        values = sorted(first[seq.rounds].drop_nulls().unique().to_list())
        del first
        parts = []
        for r in values:
            # the table as the rounds before left it: a round's rows are cut out of it, and only they are prepared
            rows = ctx.table(chooser).filter(pl.col(seq.rounds) == r)
            res = ctx.run(model, compiled, rows, entity=entity)
            del rows
            if len(res.keys) == 0:
                continue
            if seq.keep:
                alts = model.alternatives_table if entity is None else ctx.table(entity)
                alt_id = model.alternatives_from if entity is None else self.declarations.entities[entity].key
                got = (
                    pl.DataFrame({alt_id: res.options})
                    .with_columns(pl.col(alt_id).cast(alts[alt_id].dtype))
                    .join(alts.select(alt_id, *seq.keep), on=alt_id, how="left", maintain_order="left")
                )
                self._keep(model, res.keys, {c: got[c] for c in seq.keep})
            parts.append(res)
        return combine(parts, model)

    def _keep(self, model, keys, values: dict) -> None:
        """A sequence's kept columns on the chooser rows: the ones the chooser entity
        declares are stored in the world, the others kept for the run."""
        e = self.declarations.entities[model.choosers]
        new = pl.DataFrame({e.key: keys, **values})
        stored = [c for c in values if c in e.attrs]
        if stored:
            self.world.update(model.choosers, new.select(e.key, *stored))
        rest = [c for c in values if c not in e.attrs]
        if rest:
            new = new.select(e.key, *rest)
            have = self._extra.get(model.choosers)
            if have is not None and all(c in have.columns for c in rest):  # another step kept them for other rows
                new = have.select(e.key, *rest).update(new, on=e.key, how="full")
            self.attach(model.choosers, new)

    def view(
        self,
        entity: str,
        derived: set[str] | None = None,
        columns: frozenset[str] | None = None,
        wide: bool = True,
    ) -> pl.DataFrame:
        """The entity, with the columns that the run's choices made.
        derived: the derived columns to work out (None: all of them); others may be there.
        columns: the only columns to give besides the key, the links and the weight (None: every column).
        wide: narrow integers as Int64 and labels as text, as a step is handed a table; False: as stored,
        for core's own reads, which widen the rows they compute with (a chunk) and not the whole table."""
        e = self.declarations.entities[entity]
        snap = self.world.snapshot()
        df = snap.table(entity) if derived is None else snap.columns(entity, derived)
        extra = self._extra.get(entity)
        if extra is not None:  # the columns made in this run: only those asked for, none: no join
            use = [c for c in extra.columns if c != e.key and (columns is None or c in columns)]
            if use:
                df = df.drop(use, strict=False).join(
                    extra.select(e.key, *use), on=e.key, how="left", maintain_order="left"
                )
        for column, (_, label) in self._views.get(entity, {}).items():
            if label is not None and column in df.columns:  # a flag is False where the model chose nothing
                df = df.with_columns(pl.col(column).fill_null(False))
        if columns is not None:
            keep = {e.key, WEIGHT, *(link.name for link in self.declarations.one_links(entity))} | columns
            df = df.select([c for c in df.columns if c in keep])
        return handed(df) if wide else weighted(df)

    def attach(self, entity: str, df: pl.DataFrame) -> None:
        """Columns a python step works out for this run only (vacant floorspace):
        later steps see them, nothing is stored in the world."""
        key = self.declarations.entities[entity].key
        if key not in df.columns:
            raise DataError(f"attach {entity}: needs the key column {key!r}")
        have = self._extra.get(entity)
        if have is not None:
            df = have.drop([c for c in df.columns if c != key], strict=False).join(
                df, on=key, how="full", coalesce=True
            )
        self._extra[entity] = narrow_frame(df, {key})

    def summaries(self) -> dict[str, pl.DataFrame]:
        """Each package's models/summaries.yaml, over the packages that ran: name -> table."""
        parts: dict[str, list[pl.DataFrame]] = {}
        for tables in self.summaries_by_package().values():
            for name, df in tables.items():
                parts.setdefault(name, []).append(df)
        return {n: pl.concat(frames, how="diagonal_relaxed") for n, frames in parts.items()}

    def summaries_by_package(
        self, merged: dict[str, dict[str, pl.DataFrame]] | None = None
    ) -> dict[str, dict[str, pl.DataFrame]]:
        """The summaries of each package that ran, which have a package's outputs folder to go to:
        package -> name -> table (a package with none is left out).
        merged: package -> name -> the summaries a run in blocks added up from its blocks' sums (core.combine)."""
        out: dict[str, dict[str, pl.DataFrame]] = {}
        for name in self._ran:
            pkg = self.declarations.packages[name]
            if pkg.summaries:
                given = (merged or {}).get(name)
                out[name] = compute_all(
                    pkg, self.summary_table, self.world.current_skims(), given, self.declarations.constants
                )
        return out

    def summary_table(self, s: Summary, name: str) -> pl.DataFrame:
        """Table `name` as summary `s` is given it: the columns it names, and of the derived ones only those. A python
        summary that names a table alone gets every column."""
        entities = self.declarations.entities
        wanted = s.wanted(name) if s.kind == "python" else set(s.columns())
        if wanted is None:
            return self.view(name)
        return self.view(name, derived=wanted & set(entities[name].derived), columns=frozenset(wanted))

    def run_once(self, pkg: PackageDecl, step: StepDecl, mode: str = "micro") -> None:
        """A python step that changes nothing in the world, run on its own: what a run in blocks puts off until
        every block has finished (core.blocks)."""
        ctx = replace(StepContext(self, pkg, step, mode), contract=self.contract(step))
        self._run_python(ctx)

    # ---------------------------------------------------------------- storage
    def save(self, folder: str | Path | None = None, reuse: Any = None, final: bool = True) -> Path:
        """The world, the choice log and the view columns, so a run can be
        queried later (choicegraph explain) without running it again, the run's
        summaries as outputs/<package>/summaries/<name>.csv, each step's time and memory as steps.csv,
        and graph.html. With outputs: saved_run: false, the world and
        the choices are left out. Shadow prices always go in
        state/shadow_prices/<model>.parquet, for a later run to start from.
        reuse: what core.checkpoints keeps of the checkpoint before, so tables a step did not
        change are linked to its files and not written again.
        final: False leaves out the summaries, which a run split across
        the blocks' saves put together (core.merge).
        folder: left out, the run's own folder (run_dir: runs/<name> of the project).
        A finished run has the layout of core.layout (outputs/ and state/); a checkpoint, and a part of a
        run in blocks, keep world/, log/ and state/ at the top of their folder."""
        folder = self.run_dir if folder is None else Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        where = Layout(folder, flat=not (final and self._upto is None))
        if self.outputs.saved_run:
            self.world.save(where.world, reuse)
            self.log.save(where.log, link=reuse is not None, record=where.record)
        else:
            if where.world.exists():  # an earlier run's, which this one replaces
                shutil.rmtree(where.world)
            self.log.save_record(where.log, record=where.record)
        views = [
            {"entity": e, "column": c, "model": m, "label": label}
            for e, cols in self._views.items()
            for c, (m, label) in cols.items()
        ]
        self.skip.flush(where.outputs)  # skipped_households.parquet
        (folder / "run.json").write_text(
            json.dumps(
                {
                    **runs.identity(
                        self.decl.root,
                        folder,
                        self.name,
                        self.decl.seed,
                        self.started,
                        git=final and self._upto is None,
                    ),
                    "run_id": self.run_id,
                    "status": "finished" if final and self._upto is None else "checkpoint",
                    "ended": runs.now(),
                    "seconds": round(time.perf_counter() - self._t0, 1),
                    "peak_gb": None if (peak := memory().peak) is None else round(peak / 1e9, 3),
                    "packages": self.packages,
                    "flow": self.decl.flow,  # the flow of run: the run ran (resume and status read it back)
                    "scenario": self.decl.scenario.name if self.decl.scenario else None,  # --scenario
                    "warm_start": None if self.warm is None else self.warm.record(),  # where the loop started
                    "warm_prices": None if self.warm_prices is None else str(self.warm_prices),  # where prices started
                    "extends": [layer.label for layer in self.decl.chain[1:]],  # the projects this one extends
                    "saved_run": self.outputs.saved_run,
                    "options": self.options,
                    "option_sources": {
                        k: "--option" if k in self.data_options else self.decl.option_sources.get(k, "--option")
                        for k in self.options
                    },
                    SKIP_OPTION: str(self.skip.limit),
                    "skipped": self.skip.summary(),
                    "sample_rates": self.world.sample_rates,
                    "views": views,
                    "state": saved_state.write(self, folder),
                },
                indent=1,
                default=str,
            )
        )
        if self.progress.rows:  # none in a run that was loaded
            self.progress.frame().write_csv(folder / "steps.csv")
        if self._carried_shadow is not None:  # the prices of steps the checkpoint ran before this run took over
            where.shadow.mkdir(parents=True, exist_ok=True)
            for f in self._carried_shadow.glob("*.parquet"):
                if f.parent.resolve() != where.shadow.resolve():
                    shutil.copy2(f, where.shadow / f.name)
        for model, result in self.results.items():
            if result.shadow is not None:
                where.shadow.mkdir(parents=True, exist_ok=True)
                result.shadow.write_parquet(where.shadow / f"{model}.parquet")
        if self._upto is not None or not final:  # a checkpoint: summaries need a finished run
            return folder
        if self.config_kept is None or self.config_kept.resolve() != folder.resolve():
            runs.write_config(self.decl, folder)
            self.config_kept = folder
        self.write_results(folder)
        return folder

    def write_results(self, folder: Path, merged: dict[str, dict[str, pl.DataFrame]] | None = None) -> None:
        """The summaries (in outputs/<package>/summaries/) and graph.html (the run's step graph, at the top, to open beside what
        `choicegraph status` says), from the run as it stands. The tables are a step's (core.outputs).
        merged: the summaries a run in blocks added up from its blocks (core.combine)."""
        from .render import to_html  # here to avoid an import cycle

        (Path(folder) / "graph.html").write_text(to_html(self.graph), encoding="utf-8")
        for package, tables in self.summaries_by_package(merged).items():
            summaries = Layout(folder).summaries(package)
            summaries.mkdir(parents=True, exist_ok=True)
            for name, df in tables.items():
                df.write_csv(summaries / f"{name}.csv")
            pkg = self.declarations.packages[package]
            for name, target in pkg.targets.items():  # each summary that has a target, beside it (core.targets)
                beside = against(pkg.summaries[name], target, tables[name])
                Layout(folder).targets(package).mkdir(parents=True, exist_ok=True)
                beside.write_csv(Layout(folder).targets(package) / f"{name}.csv")

    def targets(self) -> dict[str, pl.DataFrame]:
        """Each summary that has a target beside it, over the packages that ran: name -> its group columns, model,
        target, gap, tolerance, inside and noise (core.targets)."""
        out = {}
        for package, tables in self.summaries_by_package().items():
            pkg = self.declarations.packages[package]
            for name, target in pkg.targets.items():
                out[name] = against(pkg.summaries[name], target, tables[name])
        return out

    @classmethod
    def load(
        cls,
        folder: str | Path,
        project: str | Path | None = None,
        *,
        only: dict[str, set[str] | None] | None = None,
        run_dir: str | Path | None = None,
        skims: list[dict] | None = None,
    ) -> "Project":
        """A saved run, ready to query and to call a model of (cg.model). The tables, the choice
        log, the columns steps attached, time windows and the skim versions it wrote come back.
        The specs and coefficients are read from the run's own config/, so editing the project later
        does not change what the run says; the inputs (the skim store) are read from the project folder
        run.json names, or `project` when another is given. To carry on from a checkpoint use resume.

        only: the tables to read and the columns of each besides its key and links (None: every column); the
        other tables are left out (what the summaries and tables of a run in blocks read, core.combine).
        run_dir: where the project writes files; the project's runs/<run id> by default.
        skims: the skim versions to lay over the skims instead of the run's own (a run in blocks, core.passes)."""
        return cls._open(
            Path(folder), None if run_dir is None else Path(run_dir), None, project, only=only, skims=skims
        )[0]

    @classmethod
    def resume(
        cls,
        folder: str | Path,
        into: str | Path | None = None,
        *,
        team: Team = ALONE,
        shared: bool = False,
        keep_log: bool = False,
        skims: list[dict] | None = None,
        scenario: str | None = None,
    ) -> "Project":
        """A project that carries on from a checkpoint (run_until(name, save=folder)): finish()
        runs the rest of it, and the result equals a run that never stopped.

        The checkpoint stays as it was, so it can be resumed again: the choice log is copied to
        into/log and the run writes there, with its skim versions (into: a new temporary folder when
        left out), and the skim versions the checkpoint holds are read from where they were written, never deleted.
        A change to a file that a step the checkpoint holds read (a spec, a coefficient file, a
        Python module) is refused, naming the file and the step; core.resume says what is covered.

        team: a block of a run in blocks (core.blocks.BlockTeam): the project then holds the block's share of the
        households only, its log starts empty (the choices before the checkpoint stay in the checkpoint's log),
        and what it saves has the world and the log, whatever outputs: saved_run says.

        shared: the same for a project that holds every household (the shared phase of a pass, core.passes): its log starts empty.
        keep_log: a block whose log carries on from the checkpoint's (hard links to its files), for a step that reads
        the choices of a step the block ran before the checkpoint (the steps after a loop in blocks).
        skims: the skim versions to lay over the skims instead of the checkpoint's own.
        scenario: carry on under this scenario of the project and not the checkpoint's own (none): a pass of a
        calibration, whose rows change only files that steps after the checkpoint read (core.calibration)."""
        folder = Path(folder)
        temporary = into is None
        into = Path(tempfile.mkdtemp(prefix="choicegraph-resume-")) if into is None else Path(into)
        if into.resolve() == folder.resolve():
            raise SpecError(f"resume: {folder} is the checkpoint; give another folder to write the rest of the run to")
        try:
            project, meta = cls._open(
                folder,
                into,
                Layout(into).log,
                team=team,
                shared=shared,
                keep_log=keep_log,
                skims=skims,
                scenario=scenario,
            )
            if project._upto is None:
                raise SpecError(
                    f"cannot resume {folder}: it is a finished run, with nothing left to run. "
                    f"run_until(name, save=folder) saves a checkpoint to resume"
                )
            if project._upto[1]:
                raise SpecError(
                    f"cannot resume {folder}: it stopped inside a loop before {project._label_at(project._upto[0])}, "
                    f"whose earlier iterations are not in the tables. Save a checkpoint before the loop and "
                    f"resume that: the loop then runs from its start"
                )
            saved_resume.check(project, meta["state"], folder)
        except Exception:
            if temporary:
                shutil.rmtree(into, ignore_errors=True)
            raise
        project._mode = meta["state"].get("mode", "micro")
        shadow = Layout.of(folder).shadow
        project._carried_shadow = shadow if shadow.exists() else None
        return project

    @classmethod
    def _open(
        cls,
        folder: Path,
        run_dir: Path | None,
        log_to: Path | None,
        inputs: str | Path | None = None,
        team: Team = ALONE,
        only: dict[str, set[str] | None] | None = None,
        shared: bool = False,
        keep_log: bool = False,
        skims: list[dict] | None = None,
        scenario: str | None = None,
    ) -> "tuple[Project, dict]":
        meta = json.loads((folder / "run.json").read_text())
        if not meta["saved_run"]:
            raise DataError(
                f"{folder} was run with outputs: saved_run: false, so it has no world or choices to read; "
                f"its tables, summaries and matrices are in the folder"
            )
        kept = folder / runs.CONFIG  # a checkpoint is read against the live project, whose edits resume checks
        use = kept if kept.is_dir() and not Layout.of(folder).flat else None
        project = cls(
            ProjectDecl.load(
                Path(inputs) if inputs else runs.project_of(folder, meta),
                use,
                flow=meta.get("flow"),
                scenario=scenario or meta.get("scenario"),
            ),
            meta["packages"],
            meta["run_id"],
            build=False,
            run_dir=run_dir,
            **meta["options"],
            **({SKIP_OPTION: meta[SKIP_OPTION]} if meta.get(SKIP_OPTION, "none") != "none" else {}),
            **({} if team.alone and not shared else {SAVED_RUN_OPTION: True}),  # a block is merged from its files
            team=team,
            graph=None,  # nothing is built here, so nothing asks for it; the caller hands one over when it has it
        )
        catalog, zones = project.world.skim_catalog, project.world.zones  # from project.yaml's skims:
        here = Layout.of(folder)
        share = project.world.slice  # a block's share of the households, as the team made it
        project.world = World.load(here.world, project.declarations, slice=share, streams=project.streams, only=only)
        project.world.skim_catalog, project.world.zones = catalog, zones
        if not catalog and project.decl.data:  # skims an input adapter builds in memory: build them again
            scratch = World(project.declarations, streams=project.streams)
            scratch.slice = share
            _load_function(project.decl.adapter_root(project.decl.data), project.decl.data)(
                scratch, packages=project.packages, **project.options
            )
            project.world.skim_catalog, project.world.zones = scratch.skim_catalog, scratch.zones
        project.world.sample_rates = meta["sample_rates"]
        record = here.record if here.record != here.log else None
        if (not team.alone or shared) and not keep_log:
            assert log_to is not None, "a phase's log has a folder to stream to"
            project.log = ChoiceLog.begin_stream(here.log, log_to, record)
        elif log_to is not None:  # a copy, so the run on from here does not write into the checkpoint
            if log_to.exists():
                shutil.rmtree(log_to)
            shutil.copytree(here.log, log_to, copy_function=link_file if keep_log else shutil.copy2)
            project.log = ChoiceLog.load(log_to, record)
            for name in ("loop.parquet", "demand.parquet"):  # loop.parquet goes to outputs/ when this run is saved
                (log_to / name).unlink(missing_ok=True)
            project.log.record_to = Layout(run_dir).outputs if run_dir is not None else None
        else:
            project.log = ChoiceLog.load(here.log, record)
        project.log.world = project.world
        project._saved_from = here.shadow  # the folder a call reads the run's shadow prices from
        project._saved_run = folder
        for v in meta["views"]:
            project._views.setdefault(v["entity"], {})[v["column"]] = (v["model"], v["label"])
        saved_state.read(project, folder, meta, project.world.share, only, skims)
        return project, meta


def open(  # noqa: A001
    root: str | Path,
    packages: list[str] | None = None,
    scenario: str | None = None,
    flow: str | None = None,
    **options,
) -> Project:
    """Load a project folder: its packages, its data and an empty log. scenario: a file of scenarios/ to apply
    (core.scenarios), as `run --scenario` does. flow: which flow of run: to take, as `run --flow` does.
    options: the project's own, as `run --option` gives them; one the project does not take is an error."""
    return Project(ProjectDecl.load(root, flow=flow, scenario=scenario), packages, **options)


class _LoopState:
    """What one running loop keeps between its iterations."""

    def __init__(self, loop: PlanLoop, block: bool = False):
        self.loop = loop
        self.block = block  # a block of a run in blocks: it runs one pass's steps and sees no other pass (core.passes)
        self.msa: dict[str, Msa] = {}
        self.iteration = 0
        self.begin(0)

    def begin(self, k: int) -> None:
        self.iteration = k
        self.moved = self.base = 0.0
        self.skim_change: float | None = None
        self.reported: dict[str, float] = {}

    def add(self, raw: OdMatrices) -> OdMatrices:
        msa = self.msa.setdefault(raw.name, Msa())
        moved, base = msa.add(raw)
        self.moved += moved
        self.base += base
        assert msa.average is not None
        return msa.average

    def change(self) -> float | None:
        """Sum of |this iteration's trips - the previous average| over the previous
        average's total trips, across the loop's matrices; None on the first iteration."""
        if self.iteration < 2 or not self.msa:
            return None
        return self.moved / self.base if self.base else 0.0

    def trips(self) -> float:
        return sum(m.average.total() for m in self.msa.values() if m.average is not None)


def load(folder: str | Path, project: str | Path | None = None) -> Project:
    """A saved run (a folder under PROJECT/runs, or one made with Project.save). It reads its specs from its own
    config/; project names the folder its inputs are read from when run.json's is not where they are."""
    return Project.load(folder, project)


def resume(folder: str | Path, into: str | Path | None = None) -> Project:
    """A project that carries on from a checkpoint saved with run_until(name, save=folder):
    .finish() runs the rest and equals a run that never stopped. See Project.resume."""
    return Project.resume(folder, into)


def _entity_start(before) -> tuple[np.ndarray, np.ndarray] | None:
    """A choice among entities in a loop starts from the prices its iteration before found (alternative keys and
    prices), so a later iteration needs few rounds; None in the first iteration and outside a loop."""
    cap = None if before is None else before.capacity
    if cap is None or before.alt_ids is None or len(before.alt_ids) != len(cap.constants):
        return None
    return np.asarray(before.alt_ids, np.int64), np.asarray(cap.constants, float)
