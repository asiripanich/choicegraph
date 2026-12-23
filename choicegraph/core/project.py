"""A project: packages on one world, run for one year.

    cg = choicegraph.open("examples/mtc_small")
    cg.simulate()                      # the packages of run:, in order
    cg.log.where(model="tour_mode_choice", option="WALK").explain()

project.yaml says which packages run, in order, and which files fill the tables (core.inputs):

    run: [aequilibrae, activitysim]
    skims: skims.omx
    inputs:                        # which file of inputs/ fills which table
      households: {file: households, rename: {HHID: household_id}}
    data: data.py:build            # optional: more of the data, from a function build(world, **options)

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
import inspect
import json
import re
import shutil
import tempfile
import time
import weakref
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

from .._near import near
from ..data import DataError
from ..no_alternative import NoAlternative
from ..kernel_report import collecting
from ..narrow import narrow_frame
from ..rng import RandomStreams
from ..engine import SAMPLE_KEY, CompiledModel
from ..spec import ChoiceModel, SpecError, load_logsum_spec, load_sample_spec
from ..timetable import Timetable
from .rounds import Chain, combine, inside_timetable, owner_link, run_rounds, timetable_for
from .choice import (
    ChoiceResult,
    ChoiceSummary,
    EntityChoice,
    ExtensionModel,
    compile_any,
    overlay_constants,
    noting_all_at_once,
)
from . import resume as saved_resume
from .checkpoints import Writer, link_file
from .checkpoints import parse as parse_checkpoint
from . import runs
from .layout import OUTPUTS, SKIMS, Layout
from . import state as saved_state
from .catalog import build_catalog
from .contract import Contract
from .decl import (
    PackageDecl,
    WEIGHT,
    StepDecl,
)
from .constants import Constants
from .warm import WarmStart
from ..yaml_lines import at_file
from .checks import check_inputs, check_needed
from .inputs import adapter, load_inputs
from .model_files import model_files, read_model_files
from .log import ChoiceLog
from .save import parse_state
from .matrices import Msa, OdMatrices
from .progress import Progress, memory
from .runplan import PlanLoop, Ref, RunPlan, make_run_plan
from .skip import OPTION as SKIP_OPTION, Skipper, parse_skip_limit
from .reasons import (
    Reasons,
    Scope,
    end_households,
    households_of,
    link_path,
    parse_reasons,
)
from .store import HOUSEHOLDS, World
from .team import ALONE, Team
from .summaries import Summary, compute_all, leave_out
from .targets import against, sample_scale
from .options import FLAGS, KERNELS_OPTION, REASONS_OPTION, SAMPLE_OPTION, STATE_OPTION
from .options import check as check_options
from .options import given as given_options
from .project_decl import ProjectDecl, parse_kernels
from .steps import ModelStep, PythonStep
from .step_context import StepContext, _Prepare, handed, weighted

if TYPE_CHECKING:
    from .call import ModelCall
    from .graph import SystemGraph
    from .log import Explanation

KINDS = ("micro", "fractional")


def _overlay_coefficients(model: ChoiceModel | EntityChoice | ExtensionModel, pkg: PackageDecl, spec_path: str) -> None:
    """The specs read the coefficients files whose rows the project changes (core.coefficient_rows)."""
    if not pkg.changed:
        return
    specs: list
    if isinstance(model, ExtensionModel):
        specs = model.specs()
    else:
        specs = [model.spec if isinstance(model, EntityChoice) else model]
    for spec in specs:
        if not spec.coefficients:
            continue
        rel = pkg.relative(spec_path).parent / Path(spec.coefficients).name
        found = pkg.changed.get(rel)
        if found is not None:
            object.__setattr__(spec, "coefficients", str(found.resolve()))


def _logsum_models(model, pkg: PackageDecl, constants: Constants, seen: tuple[str, ...] = ()) -> dict:
    """The compiled models whose logsums a spec reads (logsums: name: file.yaml), each
    with its own logsum models and the project's coefficients overlay."""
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
        sub = load_logsum_spec(model, name)
        _overlay_coefficients(sub, pkg, path)
        overlay_constants(sub, constants)
        out[name] = compile_any(sub, _logsum_models(sub, pkg, constants, (*seen, model.name)))
    if model.sample:
        sub = load_sample_spec(model)
        _overlay_coefficients(sub, pkg, model.sample.spec)
        overlay_constants(sub, constants)
        out[SAMPLE_KEY] = compile_any(sub, _logsum_models(sub, pkg, constants, (*seen, model.name)))
    return out


def with_rows(project: Project, compiled, rows: dict[Path, tuple[str, pl.DataFrame]]):
    """A compiled model, and the models it reads the logsum of, with rows changed in memory: what a calibration
    computes a model call with at other values of its shifts (core.calibrate). rows: by the package's own coefficients
    file (`Project._own_file`). The model a destination model draws its sample with keeps its coefficients: the call's
    sample of zones stays the one it has, with the correction for how it was drawn, so that the same zones are compared
    at every value."""
    if not rows:
        return compiled
    if not isinstance(compiled, CompiledModel):  # a kind's own model that says how (Kind.marginals)
        change = getattr(compiled, "with_rows", None)
        if change is None:
            return compiled

        def file_rows(path):
            hit = rows.get(project._own_file(path))
            return None if hit is None else hit[1]

        return change(lambda part: with_rows(project, part, rows), file_rows)
    from ..coef_edit import override, reads_of

    subs = {
        name: sub if name == SAMPLE_KEY else with_rows(project, sub, rows) for name, sub in compiled.submodels.items()
    }
    moved = any(subs[name] is not sub for name, sub in compiled.submodels.items())
    hit = rows.get(project._own_file(compiled.spec.coefficients)) if compiled.spec.coefficients else None
    if hit is not None:  # the rows of coefficients it reads: a file read by several models has some it does not
        mine = hit[1].filter(pl.col("name").is_in(list(reads_of(compiled.declared or compiled.spec))))
        hit = (hit[0], mine) if mine.height else None
    if hit is None and not moved:
        return compiled
    table = compiled.coefficients if hit is None else override(compiled, hit[1])
    return compiled.with_coefficients(table, subs if moved else None)


class Project:
    """A project folder with its tables, skims and choices in memory: what `choicegraph.open` and `choicegraph.load` give.

    Run it with `simulate`, or up to a step with `run_until`; read it with `view`, `log`, `summaries` and `explain`; compute one
    model with `model`; keep it with `save`."""

    def __init__(
        self,
        decl: ProjectDecl,
        packages: str | list[str] | None = None,
        options: dict[str, Any] | None = None,
        *,
        run_id: str = "base",
        build: bool = True,
        run_dir: str | Path | None = None,
        team: Team = ALONE,
        graph: "SystemGraph | None" = None,  # describe() of this project when the caller has it: not made again
    ):
        data_options = dict(options or {})
        if build:  # a saved run's options were checked when it ran
            check_options(data_options, decl)
        # what the project's files say for the whole run; a saved run keeps what they said when it ran (_open)
        self.settings = saved_resume.settings_of(
            decl, [*data_options, *(["seed"] if decl.origins.get("seed") == "--seed" else [])]
        )
        self.decl = decl
        self._team = team  # the block this run is (core.team); ALONE for a run of every household in one process
        # where the run writes files while it runs (skim versions); runs/<run_id> by default (run_id: the run's name)
        self.run_dir = Path(run_dir) if run_dir is not None else runs.run_folder(decl.root, run_id)
        self._temporary = False  # run_dir is a temporary folder: what is in it goes where the project is saved
        self._keep_versions: int | None = 2  # skim versions kept: the final one and the one before
        self._warm: WarmStart | None = None  # a scenario's loop starts from the base run's final road times (core.warm)
        self._clean_up: weakref.finalize | None = None  # removes that folder
        self._warmed = False  # the warm start was laid over the skims
        self._warm_prices: Path | None = (
            None  # a scenario's shadow prices start from the base run's (core.warm.base_prices)
        )
        self.packages = [packages] if isinstance(packages, str) else packages or decl.packages
        self.declarations = decl.declarations(self.packages)
        self.streams = RandomStreams(decl.seed)
        self.world = World(self.declarations, streams=self.streams)
        if not team.alone:
            self.world._slice = (team.rank, team.size)
        self.log = ChoiceLog(world=self.world)
        self.progress = Progress()  # the steps run so far, with their time and memory
        self.run_id = run_id  # the choice log's "run" column
        self.name = (
            run_id  # what run.json calls the run (a run carried on from a checkpoint is named by its own folder)
        )
        self._config_kept: Path | None = (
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
        self._own_files: dict[Path, Path] | None = None  # own_file, made when first needed
        self._plan_made: RunPlan | None = None  # plan, made when first needed
        self._walking: RunPlan | None = None  # the plan being walked now
        self._heading: str | None = None  # the package the last step run belongs to
        self._solo: dict[str, RunPlan] = {}  # a package's own plan, for one that run: does not name
        # --option save.reasons=all sets whose reasons are kept for this run, over project and models
        override = data_options.pop(REASONS_OPTION, None)
        self._reasons_override = None if override is None else parse_reasons(override, f"--option {REASONS_OPTION}")
        self._kernels_required = parse_kernels(data_options.pop(KERNELS_OPTION, None))
        skip = data_options.pop(SKIP_OPTION, None)  # --option skip_failed_households=10 or 0.01%
        self._skip = Skipper(
            self, decl.skip_failed_households if skip is None else parse_skip_limit(skip, f"--option {SKIP_OPTION}")
        )
        state = data_options.pop(STATE_OPTION, None)  # --option save.state=false
        self._save_state = decl.save.state if state is None else parse_state(state, f"--option {STATE_OPTION}")
        self.options = {**decl.options, **data_options}
        self._data_options = frozenset(data_options)  # the options this run was given, over the files'
        if graph is not None:
            self._leave_out(graph)
        self.world.skim_catalog = build_catalog(decl.skims, decl.root, self.options)
        if build:
            if team.alone:  # a run of its own, starting: its skims are those of the OMX files as they are now
                self.world.skim_catalog.refresh()
            whole = set(self.packages) == set(decl.packages)
            if decl.inputs:
                load_inputs(self.world, decl.inputs, decl.root, self.options, whole=whole, folders=decl.folders)
            # the tables the models' specs name under files: (alternatives files)
            read_model_files(self.world, model_files(self._specs()), whole=whole)
            if decl.data:
                function = adapter(decl.folders, decl.data, "data")
                takes = inspect.signature(function).parameters  # sample: and the folders, when it has a place for them
                given = {k: v for k, v in self.options.items() if k not in FLAGS or k in takes}
                function(self.world, packages=self.packages, **given)
            if self.options.get(SAMPLE_OPTION) is not None and HOUSEHOLDS not in decl.inputs and not decl.data:
                raise SpecError("sample: picks households, and inputs: names no file for households")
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
            mine = world._in_slice(table[self.declarations.entities[HOUSEHOLDS].key])
            if not mine.all():
                end_households(world, table.filter(pl.Series(~mine))[self.declarations.entities[HOUSEHOLDS].key])
        self._skip.share_total(self._team)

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
                {k: v for k, v in self.options.items() if k in self._data_options},
                config=self.decl.config,
                flow=self.decl.flow,
                scenario=self.decl.scenario.name if self.decl.scenario else None,
            )
            self._leave_out(self._graph)
        return self._graph

    @graph.setter
    def graph(self, graph: "SystemGraph") -> None:
        self._graph, self._places = graph, None
        self._leave_out(graph)

    def _leave_out(self, graph: "SystemGraph") -> None:
        """Leave out of the packages the summaries of the projects this one extends that the run cannot work out,
        as lint found (core.graph): a project that runs fewer steps than its parent does not stop for them."""
        dropped = {p: names for p, names in graph.dropped.items() if p in self.declarations.packages}
        if not dropped or self.decl.dropped == dropped:
            return
        self.decl = replace(self.decl, dropped=dropped)
        for p, names in dropped.items():
            self.declarations.packages[p] = leave_out(self.declarations.packages[p], names)

    def _parents_summaries_checked(self) -> None:
        """Before the summaries are worked out: when a summary of a parent project reads a column that no table
        declares, describe the project (once) to find whether a step makes it, else leave the summary out."""
        if self._graph is not None or self.decl.dropped:
            return
        decl = self.declarations
        for name in self._ran or self.packages:
            pkg = decl.packages.get(name)
            for s in (pkg.summaries[n] for n in pkg.inherited if n in pkg.summaries) if pkg is not None else ():
                from .step_checks import known  # here to avoid an import cycle

                for t in s.tables() if s.kind == "python" else [str(s.table)]:
                    wanted = (s.wanted(t) if s.kind == "python" else set(s.columns())) or set()
                    if t not in decl.entities or not wanted <= known(decl, {}, t):
                        self.graph  # noqa: B018 - describes, and leaves out what the run cannot work out
                        return

    @property
    def plan(self) -> RunPlan:
        """The steps a run runs, in order, with the loops over them (core.runplan): ``run:`` over the loaded packages."""
        if self._plan_made is None:
            self._plan_made = make_run_plan(
                self.declarations, self.decl.run, self.packages, packages=self.decl.packages
            )
        return self._plan_made

    def _solo_plan(self, package: str) -> RunPlan:
        """What run_package(package) runs: the package whole, in the order and the loops of the run when the run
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

    def _named_columns(self, pkg: PackageDecl, step: StepDecl) -> dict[str, frozenset[str]] | None:
        """The derived columns of each entity that a model step reads by name, the columns
        they are worked out from included (entity -> columns); the tables the step is given
        hold these and no others. None (every column) when the project does not describe cleanly."""
        at = self._place(pkg, step)
        return None if at is None else self._named[at]

    def _named_reads(self, pkg: PackageDecl, step: StepDecl) -> dict[str, frozenset[str] | None] | None:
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
        read = self._named_reads(pkg, step)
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
    def _compiled(self, step: ModelStep):
        key = step.spec_key
        if key not in self._models:
            pkg = self.declarations.packages[step.package]
            with at_file(step.target):  # an error in the spec or its coefficients names the file
                m = step.load()
                _overlay_coefficients(m, pkg, step.target)
                overlay_constants(m, self.decl.constants)
                self._models[key] = (m, compile_any(m, _logsum_models(m, pkg, self.decl.constants)))
        return self._models[key]

    def _specs(self):
        """(spec file, spec) of every model step, loaded but not compiled."""
        for name, i in self.plan.steps:
            step = self.declarations.packages[name].steps[i]
            if isinstance(step, ModelStep):
                with at_file(step.target):
                    yield Path(step.target).name, step.load()

    def _own_file(self, path: str | Path) -> Path:
        """The package's own coefficients file, for one a model reads: itself, or the file it reads another in place
        of, with the rows changed that `coefficients:` of project.yaml or a scenario gives (core.coefficient_rows)."""
        if self._own_files is None:
            self._own_files = {
                read.resolve(): found.resolve()
                for pkg in self.declarations.packages.values()
                for rel, read in pkg.changed.items()
                if (found := pkg.find(rel)) is not None
            }
        path = Path(path).resolve()
        return self._own_files.get(path, path)

    def _coefficient_files(self, compiled) -> list[Path]:
        """The coefficients files (`_own_file`) a compiled model reads: its own and those of the models it reads the
        logsum of or draws its sample with, and theirs."""
        out: dict[Path, None] = {}
        todo = [compiled]
        while todo:
            c = todo.pop()
            if isinstance(c, CompiledModel):
                if c.spec.coefficients:
                    out[self._own_file(c.spec.coefficients)] = None
                todo += list(c.submodels.values())
            elif hasattr(c, "models"):  # a kind's own model that says which it reads (Kind.marginals)
                todo += list(c.models())
        return list(out)

    def models(self):
        """(package, step, model) for every model step, in run order."""
        for name in self.packages:
            for step in self.declarations.packages[name].models:
                yield name, step, self._compiled(step)[0]

    def _step(self, name: str, models_only: bool = True) -> tuple[PackageDecl, StepDecl]:
        """The step called `name`: its label (a model's name, a python step's function), or
        package.label when two packages use one. models_only: steps that choose."""
        every = [
            (self.declarations.packages[p], s)
            for p in self.packages
            for s in self.declarations.packages[p].steps
            if isinstance(s, ModelStep) or not models_only
        ]
        found = [(pkg, s) for pkg, s in every if name in (s.label, f"{pkg.name}.{s.label}")]
        if not found:  # a model may go by another name than its step's
            found = [(pkg, s) for pkg, s in every if isinstance(s, ModelStep) and self._compiled(s)[0].name == name]
        if len(found) != 1:
            have = sorted(f"{p.name}.{s.label}" for p, s in (found or every))
            what = "no step" if not found else "several steps"
            close = near(name, [s.label for _, s in every]) if not found else ""
            raise SpecError(f"{what} called {name!r}{close}; have {', '.join(have)}")
        return found[0]

    def _in_run(self, name: str, asked: str) -> tuple[str, int]:
        """The step called `name` as (package, index), which the run order has to hold. asked: who names it."""
        pkg, step = self._step(name, models_only=False)
        at = pkg.steps.index(step)
        if self.plan.position(pkg.name, at) is None:
            raise SpecError(f"{asked}: {pkg.name}.{step.label} is not in the run")
        return pkg.name, at

    def _step_chunk_mb(self, step: StepDecl) -> float | None:
        """The memory budget of a step, in MB: its own chunk_mb, else the project's (None: unlimited)."""
        return step.options.get("chunk_mb", self.decl.chunk_mb)

    def _compile_variant(self, model: ChoiceModel, step: ModelStep):
        """The step's spec changed (a sample of another size), compiled with the step's coefficients."""
        pkg = self.declarations.packages[step.package]
        return compile_any(model, _logsum_models(model, pkg, self.decl.constants))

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

    def explain(self, model: str, top: int = 2, **where) -> "Explanation":
        """Why the choosers of a model chose what they chose: `project.explain("tour_mode_choice", option="BIKE")`.
        where filters as `project.log.where` does. Reasons the run did not keep (`save: reasons:`) are worked out
        now, from its tables (core.why)."""
        from .why import explain

        return explain(self, self.log.where(model=model, **where), top)

    # ---------------------------------------------------------------- running
    def _write_to_scratch(self, folder: Path) -> None:
        """What the steps write goes to `folder`, a temporary one that goes with the project; `save` takes it along."""
        self.run_dir, self._temporary = folder, True
        self._clean_up = weakref.finalize(self, shutil.rmtree, folder, ignore_errors=True)

    def _not_a_saved_run(self) -> None:
        if self._saved_run is not None:
            raise SpecError(
                f"this project is {self._saved_run} read back, which running it again would write over: open the "
                "project again to run it, or finish() a checkpoint that choicegraph.resume gave"
            )

    def simulate(self, mode: str = "micro") -> None:
        """The run plan, in order. Packages that are not loaded are skipped, so a travel-only project
        runs travel alone. What it writes is kept by `save`."""
        self._not_a_saved_run()
        self._walk(self.plan, 0, len(self.plan), mode)

    def run_package(self, package: str, mode: str = "micro") -> list[ChoiceResult]:
        """Run a package whole, in its own order; the full results of its steps, rows and all, come back as a
        list that the caller holds. simulate() and the CLI do not keep it: project.results keeps
        the small part (ChoiceSummary) and the rows are in project.log."""
        if package not in self.declarations.packages:
            raise SpecError(f"package {package!r} is not loaded; loaded: {', '.join(self.packages)}")
        self._not_a_saved_run()
        plan = self._solo_plan(package)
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
        names of some steps. Each is a folder choicegraph.resume reads, and a table the step did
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
        package, at = self._in_run(name, "run_until")
        return self._run_until_at(self.declarations.packages[package], at, mode, save)

    def _run_until_at(
        self, pkg: PackageDecl, at: int, mode: str = "micro", save: str | Path | None = None
    ) -> "Project":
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

    def _run_to(self, stop: int, mode: str | None = None) -> "Project":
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

    def _run_range(self, first: int, stop: int, mode: str | None = None) -> None:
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

    def _reasons_setting(self, step: ModelStep) -> Reasons:
        """Whose reasons a model step logs: --option save.reasons, else the model's own
        reasons:, else project.yaml's save: reasons:, else none."""
        model = self._compiled(step)[0]
        own = (
            model.spec.reasons
            if isinstance(model, EntityChoice)
            else model.reasons
            if isinstance(model, ChoiceModel)
            else None
        )
        return self._reasons_override or own or self.decl.save.reasons

    def _reasons_scope(self, step: ModelStep) -> Scope:
        return Scope(self._reasons_setting(step), self.world)

    def _run_logged(self, pkg: PackageDecl, i: int, mode: str) -> ChoiceResult | None:
        """Run step i of the package, and log its time and memory (core.progress)."""
        self.world._keep_derived(self._derived_wanted(pkg, i, after=False))
        with (
            self.progress.step(pkg, i) as row,
            collecting(self._kernels_required) as engines,
            noting_all_at_once() as reasons,
        ):
            try:
                result = self._run_step(pkg, pkg.steps[i], mode)
            finally:
                self.world._keep_derived(self._derived_wanted(pkg, i, after=True))
            if result is not None:
                row["rows"] = len(result.keys)
            row.update(engines.row())
            row["all_at_once"] = "; ".join(reasons) or None
        return result

    def _run_step(self, pkg: PackageDecl, step: StepDecl, mode: str) -> ChoiceResult | None:
        return step.run(StepContext(self, pkg, step, mode))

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
        if self._clean_up is not None:
            self._clean_up.detach()  # the message names a file in it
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
        keep, state = self._keep_versions, _LoopState(loop)
        self._keep_versions, self._loop = loop.keep_versions, state
        if self._warm is not None and not self._warmed:  # the base run's final road times, over the skims read before
            self._warmed = True  # the first loop starts there; a later loop from where the one before ended
            cat = self.world.skim_catalog
            here = Layout(self.run_dir).skims / f"iter_{cat.next_iteration():02d}"
            cat.add_version(self._warm.copy_to(here), keep=self._keep_versions)
        out: list[ChoiceResult] = []
        start = self._checkpoint()
        held = None
        logged: set[str] = set()
        try:
            for k in range(1, loop.max_iterations + 1):
                if k > 1:
                    self._restore(start)
                state.begin(k)
                self.log._logged.clear()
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
                for model in sorted(logged - self.log._logged):
                    self.log._forget(self.run_id, model)
                    self.results.pop(model, None)
                logged = set(self.log._logged)
                done = loop.demand_change is not None and change is not None and change < loop.demand_change
                self.log._record_loop(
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
            self._keep_versions, self._loop = keep, None
        for name, msa in state.msa.items():
            if msa.average is not None:
                self.log._record_demand(self.run_id, msa.average)
        if held is not None:
            self._restore(held[0])
            self.world.skim_catalog, self._matrices = held[1], held[2]
        return out

    def _checkpoint(self) -> tuple:
        """What steps change in the tables: the world's rows and links, the columns made,
        and the time windows and chains that scheduling models fill."""
        return (
            self.world._checkpoint(),
            {k: dict(v) for k, v in self._views.items()},
            dict(self._extra),
            {k: tt.copy() for k, tt in self._timetables.items()},
            {k: v.copy() for k, v in self._chains.items()},
        )

    def _restore(self, checkpoint: tuple) -> None:
        """Back to a checkpoint, which can be restored again: what steps fill in place is copied."""
        world, views, extra, timetables, chains = checkpoint
        self.world._restore(world)
        self._skip.remove()  # households skipped since the checkpoint stay out
        self._views = {k: dict(v) for k, v in views.items()}
        self._extra = dict(extra)
        self._timetables = {k: tt.copy() for k, tt in timetables.items()}
        self._chains = {k: v.copy() for k, v in chains.items()}

    @contextlib.contextmanager
    def _scratch(self):
        """Tables a call may write to (the rounds of a model keep what they chose on the chooser rows);
        put back on exit. Frames are never changed in place, so this copies no data."""
        world, views, extra = self.world._checkpoint(), dict(self._views), dict(self._extra)
        try:
            yield
        finally:
            self.world._restore(world)
            self._views, self._extra = views, extra

    def _keep_matrices(self, step: StepDecl, raw: OdMatrices) -> None:
        """The matrices of an od_matrices step, once every household's trips are added up: scaled by the share
        of households sampled, averaged over a loop's iterations, and kept for the steps that read them."""
        table = step.options["from"]
        rate = self.sample_rate(table) if step.options["expand"] else 1.0
        if rate != 1.0:
            raw = raw.scaled(1 / rate)
        if self._loop is not None and not self._loop.block:  # a step of the loop that runs now
            raw = self._loop.add(raw)  # what later steps read: the average over the iterations
        self._matrices[step.target] = raw

    def _target_scale(self, summary: Any, target: Any) -> float:
        """What a target is multiplied by in this run: the sample's share, for a count or a sum (targets.sample_scale)."""
        return sample_scale(summary, target, self.sample_rate(summary.table) if summary.table else 1.0)

    def sample_rate(self, entity: str) -> float:
        """The share of all its rows that this run has of an entity: the rate at which the
        input adapter sampled it, or the table it links to (trips -> tours -> persons ->
        households). 1 where nothing was sampled."""
        for sampled, rate in self.world.sample_rates.items():
            if link_path(self.declarations, entity, sampled) is not None:
                return rate
        return 1.0

    def _sandbox(self) -> "Project":
        """A project with the same packages, seed and skims and an empty world: a place to
        run this project's steps on made-up rows (ActivitySim's proto population) without
        touching this world or its log."""
        p = Project(self.decl, self.packages, self.options, run_id=f"{self.run_id}.sandbox", build=False)
        p.world.skim_catalog, p.world.zones = self.world.skim_catalog.copy(), self.world.zones
        return p

    def _key_maker(self, step: StepDecl, entity: str) -> int:
        """The step's digit in the keys it makes for `entity` from parent rows: its place
        among the loaded packages' steps that may add rows of the entity, in the order
        package.yaml lists them. It is read from the declarations, not from what has run,
        so a step that had no choosers does not move the others' digits."""
        makers = self._key_makers.get(entity)
        if makers is None:
            makers = self._key_makers[entity] = [
                st
                for name in self.packages
                for st in self.declarations.packages[name].steps
                if entity in st.adds(self.declarations)
            ]
        for digit, st in enumerate(makers):
            if st is step:
                return digit
        raise SpecError(
            f"{step.package}.{step.label}: makes keys for {entity!r}, but does not say it adds its rows: a python "
            f"step names {entity} under writes:, and a model kind in what its writes() returns"
        )

    def _contract(self, step: StepDecl) -> Contract:
        """What a python step or a then: hook may touch, from its reads: and writes:."""
        pkg = self.declarations.packages[step.package]
        where = f"{pkg.name}.steps[{next(i for i, s in enumerate(pkg.steps) if s is step)}]"
        c, problems = step.contract(self.declarations, where)
        if problems:
            raise SpecError("\n  ".join(problems))
        return c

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
        entities = self.declarations.entities
        if entity not in entities:
            raise SpecError(f"there is no table {entity!r}{near(entity, entities)}; have {', '.join(sorted(entities))}")
        e = entities[entity]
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
        for tables in self._summaries_by_package().values():
            for name, df in tables.items():
                parts.setdefault(name, []).append(df)
        return {n: pl.concat(frames, how="diagonal_relaxed") for n, frames in parts.items()}

    def _summaries_by_package(
        self, merged: dict[str, dict[str, pl.DataFrame]] | None = None
    ) -> dict[str, dict[str, pl.DataFrame]]:
        """The summaries of each package that ran, which have a package's outputs folder to go to:
        package -> name -> table (a package with none is left out).
        merged: package -> name -> the summaries a run in blocks added up from its blocks' sums (core.combine)."""
        self._parents_summaries_checked()
        out: dict[str, dict[str, pl.DataFrame]] = {}
        for name in self._ran:
            pkg = self.declarations.packages[name]
            if pkg.summaries:
                given = (merged or {}).get(name)
                out[name] = compute_all(
                    pkg, self._summary_table, self.world.current_skims(), given, self.declarations.constants
                )
        return out

    def _summary_table(self, s: Summary, name: str) -> pl.DataFrame:
        """Table `name` as summary `s` is given it: the columns it names, and of the derived ones only those. A python
        summary that names a table alone gets every column."""
        entities = self.declarations.entities
        wanted = s.wanted(name) if s.kind == "python" else set(s.columns())
        if wanted is None:
            return self.view(name)
        return self.view(name, derived=wanted & set(entities[name].derived), columns=frozenset(wanted))

    def _run_once(self, pkg: PackageDecl, step: StepDecl, mode: str = "micro") -> None:
        """A python step that changes nothing in the world, run on its own: what a run in blocks puts off until
        every block has finished (core.blocks)."""
        assert isinstance(step, PythonStep)
        step.call(replace(StepContext(self, pkg, step, mode), contract=self._contract(step)))

    # ---------------------------------------------------------------- storage
    def save(self, folder: str | Path | None = None, reuse: Any = None, final: bool = True) -> Path:
        """The world, the choice log and the view columns, so a run can be
        queried later (choicegraph explain) without running it again, the run's
        summaries as outputs/<package>/summaries/<name>.csv, each step's time and memory as steps.csv,
        and graph.html. With save: {state: false}, the world and
        the choices are left out. Shadow prices always go in
        state/shadow_prices/<model>.parquet, for a later run to start from.
        reuse: what core.checkpoints keeps of the checkpoint before, so tables a step did not
        change are linked to its files and not written again.
        final: False leaves out the summaries, which a run split across
        the blocks' saves put together (core.merge).
        folder: left out, runs/<name> of the project. A run that is there is replaced, once this one is written.
        A finished run has the layout of core.layout (outputs/ and state/); a checkpoint, and a part of a
        run in blocks, keep world/, log/ and state/ at the top of their folder."""
        if not self._temporary:
            return self._save(self.run_dir if folder is None else Path(folder), reuse, final)
        folder = runs.run_folder(self.decl.root, self.run_id) if folder is None else Path(folder)
        whole = final and self._upto is None
        read_from = () if self._saved_run is None else (self._saved_run,)
        streamed = self.log.folder is not None and folder.resolve() in self.log.folder.resolve().parents
        # (log._stream_to: the choices of this run are in the folder already)
        replaced = runs.prepare(folder, protect=read_from) if whole and not streamed else None
        self._config_kept = None  # what an earlier save wrote there is set aside
        try:
            for part in (OUTPUTS, SKIMS) if whole else (SKIMS,):  # what the steps wrote as they ran
                if (self.run_dir / part).is_dir():
                    shutil.copytree(self.run_dir / part, folder / part, dirs_exist_ok=True)
            self._save(folder, reuse, final)
        except BaseException:
            if replaced is not None:
                replaced.put_back()
            raise
        if replaced is not None:
            replaced.delete()
        return folder

    def _save(self, folder: Path, reuse: Any, final: bool) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        where = Layout(folder, flat=not (final and self._upto is None))
        if self._save_state:
            self.world.save(where.world, reuse)
            self.log._save(where.log, link=reuse is not None, record=where.record)
        else:
            if where.world.exists():  # an earlier run's, which this one replaces
                shutil.rmtree(where.world)
            self.log._save_record(where.log, record=where.record)
        views = [
            {"entity": e, "column": c, "model": m, "label": label}
            for e, cols in self._views.items()
            for c, (m, label) in cols.items()
        ]
        self._skip.flush(where.outputs)  # skipped_households.parquet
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
                    "warm_start": None if self._warm is None else self._warm.record(),  # where the loop started
                    "warm_prices": None
                    if self._warm_prices is None
                    else str(self._warm_prices),  # where prices started
                    "extends": [layer.label for layer in self.decl.chain[1:]],  # the projects this one extends
                    "saved_run": self._save_state,
                    "options": self.options,
                    "option_sources": {
                        k: "--option" if k in self._data_options else self.decl.option_sources.get(k, "--option")
                        for k in self.options
                    },
                    SKIP_OPTION: str(self._skip.limit),
                    "skipped": self._skip.summary(),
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
        if self._config_kept is None or self._config_kept.resolve() != folder.resolve():
            runs.write_config(self.decl, folder)
            self._config_kept = folder
        self._write_results(folder)
        return folder

    def _write_results(self, folder: Path, merged: dict[str, dict[str, pl.DataFrame]] | None = None) -> None:
        """The summaries (in outputs/<package>/summaries/) and graph.html (the run's step graph, at the top, to open beside what
        `choicegraph status` says), from the run as it stands. The tables are a step's (core.outputs).
        merged: the summaries a run in blocks added up from its blocks (core.combine)."""
        from .render import to_html  # here to avoid an import cycle

        (Path(folder) / "graph.html").write_text(to_html(self.graph), encoding="utf-8")
        for package, tables in self._summaries_by_package(merged).items():
            summaries = Layout(folder).summaries(package)
            summaries.mkdir(parents=True, exist_ok=True)
            for name, df in tables.items():
                df.write_csv(summaries / f"{name}.csv")
            pkg = self.declarations.packages[package]
            for name, target in pkg.targets.items():  # each summary that has a target, beside it (core.targets)
                s = pkg.summaries[name]  # a count or a sum of a sample is held to its share of the target
                beside = against(s, target, tables[name], scale=self._target_scale(s, target))
                Layout(folder).targets(package).mkdir(parents=True, exist_ok=True)
                beside.write_csv(Layout(folder).targets(package) / f"{name}.csv")

    def _targets(self) -> dict[str, pl.DataFrame]:
        """Each summary that has a target beside it, over the packages that ran: name -> its group columns, model,
        target, gap, tolerance, inside and noise (core.targets)."""
        out = {}
        for package, tables in self._summaries_by_package().items():
            pkg = self.declarations.packages[package]
            for name, target in pkg.targets.items():
                s = pkg.summaries[name]
                out[name] = against(s, target, tables[name], scale=self._target_scale(s, target))
        return out

    @classmethod
    def load(cls, folder: str | Path, project: str | Path | None = None) -> "Project":
        """A saved run, ready to query and to call a model of (cg.model). The tables, the choice
        log, the columns steps attached, time windows and the skim versions it wrote come back.
        The specs and coefficients are read from the run's own config/, so editing the project later
        does not change what the run says; the inputs (the skim store) are read from the project folder
        run.json names, or `project` when another is given. To carry on from a checkpoint use resume."""
        return cls._load(folder, project)

    @classmethod
    def _load(
        cls,
        folder: str | Path,
        project: str | Path | None = None,
        *,
        only: dict[str, set[str] | None] | None = None,
        run_dir: str | Path | None = None,
        skims: list[dict] | None = None,
    ) -> "Project":
        """load, for a run in blocks.

        only: the tables to read and the columns of each besides its key and links (None: every column); the
        other tables are left out (what the summaries and tables of a run in blocks read, core.combine).
        run_dir: where the project writes files; the project's runs/<run id> by default.
        skims: the skim versions to lay over the skims instead of the run's own (core.passes)."""
        return cls._open(
            Path(folder), None if run_dir is None else Path(run_dir), None, project, only=only, skims=skims
        )[0]

    @classmethod
    def resume(cls, folder: str | Path, into: str | Path | None = None) -> "Project":
        """A project that carries on from a checkpoint (run_until(name, save=folder)): finish()
        runs the rest of it, and the result equals a run that never stopped.

        The checkpoint stays as it was, so it can be resumed again: the choice log is copied to
        into/log and the run writes there, with its skim versions (into: a new temporary folder when
        left out), and the skim versions the checkpoint holds are read from where they were written, never deleted.
        A change to a file that a step the checkpoint holds read (a spec, a coefficient file, a
        Python module) is refused, naming the file and the step; core.resume says what is covered."""
        return cls._resume(folder, into)

    @classmethod
    def _resume(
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
        """resume, for a run in blocks.

        team: a block of a run in blocks (core.blocks.BlockTeam): the project then holds the block's share of the
        households only, its log starts empty (the choices before the checkpoint stay in the checkpoint's log),
        and what it saves has the world and the log, whatever save: {state:} says.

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
                    f"Run the project with --checkpoint all to save checkpoints that a later run can start --from "
                    f"(in Python, run_until(name, save=folder) saves one)"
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
        if temporary:
            project._write_to_scratch(into)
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
        meta = runs.read(folder)
        if "saved_run" not in meta:  # written when the run is saved, at its end
            state = {"failed": "failed", "running": "is still going"}.get(runs.status(meta) or "", "was stopped")
            raise DataError(f"the run in {folder} {state}, so it cannot be read back (see {folder / 'run.log'})")
        if not meta["saved_run"]:
            raise DataError(
                f"{folder} was run with save: {{state: false}}, so it has no world or choices to read; "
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
                seed=meta.get("seed"),  # the run may have been given --seed
            ),
            meta["packages"],
            {
                **meta["options"],
                **({SKIP_OPTION: meta[SKIP_OPTION]} if meta.get(SKIP_OPTION, "none") != "none" else {}),
                **({} if team.alone and not shared else {STATE_OPTION: True}),  # a block is merged from its files
            },
            run_id=meta["run_id"],
            build=False,
            run_dir=run_dir,
            team=team,
            graph=None,  # nothing is built here, so nothing asks for it; the caller hands one over when it has it
        )
        project.settings = (meta.get("state") or {}).get("project", project.settings)
        catalog, zones = project.world.skim_catalog, project.world.zones  # from project.yaml's skims:
        here = Layout.of(folder)
        share = project.world._slice  # a block's share of the households, as the team made it
        project.world = World.load(here.world, project.declarations, slice=share, streams=project.streams, only=only)
        project.world.skim_catalog, project.world.zones = catalog, zones
        if not catalog and project.decl.data:  # skims an input adapter builds in memory: build them again
            scratch = World(project.declarations, streams=project.streams)
            scratch._slice = share
            adapter(project.decl.folders, project.decl.data, "data")(
                scratch, packages=project.packages, **project.options
            )
            project.world.skim_catalog, project.world.zones = scratch.skim_catalog, scratch.zones
        project.world.sample_rates = meta["sample_rates"]
        record = here.record if here.record != here.log else None
        if (not team.alone or shared) and not keep_log:
            assert log_to is not None, "a phase's log has a folder to stream to"
            project.log = ChoiceLog._begin_stream(here.log, log_to, record)
        elif log_to is not None:  # a copy, so the run on from here does not write into the checkpoint
            if log_to.exists():
                shutil.rmtree(log_to)
            shutil.copytree(here.log, log_to, copy_function=link_file if keep_log else shutil.copy2)
            project.log = ChoiceLog.load(log_to, record)
            for name in ("loop.parquet", "demand.parquet"):  # loop.parquet goes to outputs/ when this run is saved
                (log_to / name).unlink(missing_ok=True)
            project.log._record_to = Layout(run_dir).outputs if run_dir is not None else None
        else:
            project.log = ChoiceLog.load(here.log, record)
        project.log.world = project.world
        project._saved_from = here.shadow  # the folder a call reads the run's shadow prices from
        project._saved_run = folder
        for v in meta["views"]:
            project._views.setdefault(v["entity"], {})[v["column"]] = (v["model"], v["label"])
        saved_state.read(project, folder, meta, project.world._share, only, skims)
        return project, meta


def open(  # noqa: A001
    project: str | Path,
    *,
    packages: str | list[str] | None = None,
    scenario: str | None = None,
    flow: str | None = None,
    seed: int | None = None,
    sample: int | str | Path | list[int] | None = None,
    inputs_dir: str | Path | None = None,
    skims_dir: str | Path | None = None,
    run_dir: str | Path | None = None,
    options: dict[str, Any] | None = None,
) -> Project:
    """Load a project folder: its packages, its data and an empty log.

    packages: the packages to load; every one by default.
    scenario: a file of scenarios/ to apply (core.scenarios), as `run --scenario` does.
    flow: which flow of run: to take, as `run --flow` does.
    seed: the seed of the random draws, instead of project.yaml's.
    sample: the households to use, as `run --sample` takes them: a number, a share ("10%"), ids or a file of ids.
    inputs_dir, skims_dir: the folder of the input files and of the skim stores.
    options: the project's own options, as `run --option` gives them; one the project does not take is an error.
    run_dir: where the steps write their files as they run. Left out, that is a temporary folder: nothing is written to
    the project until `save`, and runs/base stays the run it was."""
    decl = ProjectDecl.load(project, flow=flow, scenario=scenario, seed=seed)
    opened = Project(decl, packages, given_options(options, sample, inputs_dir, skims_dir), run_dir=run_dir)
    if run_dir is None:
        opened._write_to_scratch(Path(tempfile.mkdtemp(prefix="choicegraph-open-")))
    return opened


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
