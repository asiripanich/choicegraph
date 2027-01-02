"""A project: packages on one world, run for one year.

    cg = choicegraph.open("examples/mtc/loop")
    cg.simulate()                      # the packages of run:, in order
    cg.explain("tour_mode_choice", option="WALK")

project.yaml says which packages run, in order, and which files fill the tables (core.world.inputs):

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
                       reads: and writes: say what fn may touch (core.packages.reads_and_writes)
"""

from __future__ import annotations

import contextlib
import copy
import inspect
import shutil
import tempfile
import time
import weakref
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from functools import cached_property, partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from .._closest_name import near
from ..compact_columns import WEIGHT, weighted
from ..engine import SAMPLE_KEY, CompiledModel
from ..errors import DataError, SpecError
from ..kernels.engine_used import collecting
from ..machine import system_limits
from ..machine.files import delete, discard, once_gone
from ..machine.memory import memory
from ..no_alternative import NoAlternative
from ..random_draws import RandomStreams
from ..spec import ChoiceModel
from ..yaml_lines import at_file
from .choices.choice import ChoiceResult, ChoiceSummary
from .choices.chunks import noting_all_at_once
from .choices.coefficient_changes import override, reads_of
from .choices.entity_choice import EntityChoice
from .choices.models import Models
from .choices.reasons import Reasons, Scope, parse_reasons
from .choices.skip_households import OPTION as SKIP_OPTION, Skipper, parse_skip_limit
from .packages.declarations import HOUSEHOLDS, PackageDecl, StepDecl
from .packages.reads_and_writes import Contract
from .packages.run_order import PlanLoop, Ref, RunPlan, make_run_plan, step_id
from .packages.step_dependencies import StepReads
from .reporting import run_log
from .reporting.progress import Progress, passed, saved_steps, taken_steps
from .result_tables import results_only_runs as panels_kept
from .saved import (
    checkpoints,
    fingerprint,
    kept_passes,
    resume as saved_resume,
    run_state as saved_state,
    runs,
    warm_start,
)
from .saved.checkpoints import Under
from .saved.explain_choices import explain
from .settings import coefficient_rows
from .settings.options import (
    FLAGS,
    KERNELS_OPTION,
    MARGIN_OPTION,
    PASSES_OPTION,
    REASONS_OPTION,
    STATE_OPTION,
    check as check_options,
    given as given_options,
)
from .settings.project_settings import ProjectDecl, parse_kernels
from .settings.save import parse_checkpoints
from .steps.block_processes import ALONE, Carried, Team
from .steps.loop import LoopState
from .steps.step_checks import known
from .steps.step_context import StepContext, handed
from .steps.steps import ModelStep, PythonStep, ShippedStep
from .tables.join_parquet import link_file
from .tables.matrices import OdMatrices
from .tables.summaries import Summary, compute_all
from .tables.targets import against, sample_scale
from .world.block_rows import overlap
from .world.choice_log import ChoiceLog
from .world.input_checks import Found, check_inputs, check_needed, empty_links, needed_problems, problems
from .world.inputs import (
    SAMPLE_OPTION,
    LeftOut,
    adapter,
    check_numbered,
    keep_share,
    load_inputs,
    read_sample,
    sample_after,
)
from .world.links import end_others, households_of, link_path, partitioned_entities
from .world.run_folder_layout import Layout, phases_of
from .world.run_tables import World
from .world.skim_catalog import build_catalog
from .world.spec_tables import model_files, read_model_files

if TYPE_CHECKING:
    from .check.graph import SystemGraph
    from .steps.call_model import ModelCall
    from .world.choice_log import Explanation

KINDS = ("micro", "fractional")


def with_rows(project: Project, compiled, rows: dict[Path, tuple[str, pl.DataFrame]]):
    """A compiled model, and the models it reads the logsum of, with rows changed in memory: what a calibration
    computes a model call with at other values of its shifts (core.calibration.calibrate). rows: by the package's own
    coefficients file (`Project._own_file`). The model a destination model draws its sample with keeps its
    coefficients: the call's sample of zones stays the one it has, with the correction for how it was drawn, so that
    the same zones are compared at every value."""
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
        found: Found | None = None,  # `check --data`: write what the input checks find here, and don't stop at it
    ):
        data_options = dict(options or {})
        if build:  # a saved run's options were checked when it ran
            check_options(data_options, decl)
        # what the project's files say for the whole run; a saved run keeps what they said when it ran (_open)
        self.settings = saved_resume.settings_of(
            decl, [*data_options, *(["seed"] if decl.origins.get("seed") == "--seed" else [])]
        )
        self.decl = decl
        self._team = team  # the block this run is (core.steps.block_processes); ALONE for a run of every household in one process
        # where the run writes files while it runs (skim versions, what the steps write under outputs/); of a run read
        # back, the folder it is in; runs/<run_id> by default (run_id: the run's name)
        self.run_dir = Path(run_dir) if run_dir is not None else runs.run_folder(decl.root, run_id)
        self._temporary = False  # run_dir is a temporary folder: what is in it goes where the project is saved
        self._replaced: runs.Replaced | None = None  # the run that was in run_dir, until this one is saved there
        self._still_there: Callable[[], None] = lambda: None  # raises once run_dir is another run's (_take)
        self.warm = warm_start.COLD  # where a scenario's loop and its shadow prices start: what its base run ended on
        self._clean_up: weakref.finalize | None = None  # removes that folder
        named = [packages] if isinstance(packages, str) else packages
        self._packages_named = named or None  # those the command named (--packages); None: all of the project's
        self._packages_told = True  # False: carried on from a run of choicegraph 0.2.0, which kept no record of that
        self.packages = named or decl.packages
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
        self.started = runs.now()
        self._t0 = time.perf_counter()
        self._models = Models(decl, self.declarations)
        self._key_makers: dict[str, list[StepDecl]] = {}  # entity -> the steps that may add its rows (key_maker)
        self._held = saved_state.Held(self.declarations)  # the columns, windows and chains the steps so far made
        self._saved_from: Path | None = None  # the shadow_prices folder of the run a loaded project was read from
        self._saved_run: Path | None = None  # the folder of the saved run a project was loaded from
        self._carried_on: dict | None = (
            None  # the run and the step whose checkpoint it goes on from (checkpoints.origin)
        )
        self._read_back: dict | None = None  # its run.json, when it was loaded to be read, not carried on from
        self._ran: list[str] = []  # the packages run so far, for the summaries
        self._files: dict[str, str] = {}  # table -> the hash of the file that a model's spec names for it
        self._read_in: dict = {}  # what else it read as it started: the inputs and the code (core.saved.fingerprint)
        self._made: dict[str, saved_resume.Made] = {}  # step -> what it was made of when it ran (core.saved.resume)
        self.results: dict[str, ChoiceSummary] = {}
        self._matrices: dict[str, OdMatrices] = {}  # name -> od_matrices steps read
        self._loop: LoopState | None = None  # the loop running now
        self._graph: SystemGraph | None = graph  # describe() of this project, made when first needed
        self._step_reads_made: StepReads | None = None  # _step_reads, made from the graph when first needed
        self._mode = "micro"  # micro or fractional, as the steps run so far ran
        self._checkpoints = checkpoints.Writer(self)  # saves a checkpoint after the steps wanted (checkpoint_to)
        self._carried: Layout | None = None  # the checkpoint this run carries on from
        self._put_off: frozenset[tuple[str, int]] = (
            frozenset()
        )  # steps left to the end of a run in blocks (package, index)
        self._upto: tuple[int, bool] | None = (
            None  # where run_until stopped: (position in the run plan of the next step, in a loop)
        )
        self._own_files: dict[Path, Path] | None = None  # own_file, made when first needed
        self._plan_made: RunPlan | None = None  # plan, made when first needed
        self._walking: RunPlan | None = None  # the plan being walked now
        self._heading: str | None = None  # the package the last step run belongs to
        self._solo: dict[str, RunPlan] = {}  # a package's own plan, for one that run: does not name
        # what the command sets for this run of what project.yaml and the models say; no option of the project's own
        self._given = {
            k: data_options.pop(k)
            for k in (REASONS_OPTION, KERNELS_OPTION, SKIP_OPTION, STATE_OPTION, MARGIN_OPTION, PASSES_OPTION)
            if k in data_options
        }
        override = self._given.get(REASONS_OPTION)  # --option save.reasons=all: whose reasons are kept
        self._reasons_override = None if override is None else parse_reasons(override, f"--option {REASONS_OPTION}")
        self._kernels_required = parse_kernels(self._given.get(KERNELS_OPTION))
        skip = self._given.get(SKIP_OPTION)  # --option skip_failed_households=10 or 0.01%
        self._skip = Skipper(
            self, decl.skip_failed_households if skip is None else parse_skip_limit(skip, f"--option {SKIP_OPTION}")
        )
        self._save_state = decl.save.keeps_state(self._given.get(STATE_OPTION))  # --option save.state=false
        self._keep_margin = decl.save.keeps_margin(self._given.get(MARGIN_OPTION))  # --option save.margin=true
        self._keep_passes = decl.save.keeps_passes(self._given.get(PASSES_OPTION))  # --option save.passes=all
        if self._keep_passes.on and not self._save_state:
            raise SpecError("save: passes need the tables and the choices, so not save: {state: false}")
        self._saving_pass: dict | None = None  # what run.json says of the pass being saved (core.saved.kept_passes)
        # the segments whose tables the run works out as it ends, as segments.yaml has them now; None: none are needed
        self._segments = panels_kept.to_keep(decl, self.declarations, self._given) if build and team.alone else None
        self.options = {**decl.options, **data_options}
        self._data_options = frozenset(data_options)  # the options this run was given, over the files'
        self._option_sources = {
            k: "--option" if k in data_options else decl.option_sources.get(k, "--option") for k in self.options
        }
        if graph is not None:
            self._leave_out(graph)
        self.world.skim_catalog = build_catalog(decl.skims, decl.root, self.options, decl.scaling)
        if build:
            self._read_in = fingerprint.of(decl, self.options, self._logs)
            if team.alone:  # a run of its own, starting: its skims are those of the OMX files as they are now
                self.world.skim_catalog.refresh()
            whole = set(self.packages) == set(decl.packages)
            left = LeftOut()
            if decl.survey_part is not None and decl.keep_aside is not None and HOUSEHOLDS not in decl.inputs:
                raise SpecError("keep_aside: picks homes of the survey, and inputs: names no file for households")
            if decl.inputs:
                repeated = None if found is None else found.errors
                homes = (
                    None if decl.survey_part is None or decl.keep_aside is None else (decl.keep_aside, decl.survey_part)
                )
                left = load_inputs(
                    self.world, decl.inputs, decl.root, self.options, whole, decl.folders, repeated, homes
                )
            # the tables the models' specs name under files: (alternatives files)
            files = model_files(self._specs())
            self._files = saved_resume.hashes(files)
            read_model_files(self.world, files, whole=whole)
            self.world._numbered = None if team.alone else {}
            self._fill(self.world, left)
            if self.options.get(SAMPLE_OPTION) is not None and HOUSEHOLDS not in decl.inputs and not decl.data:
                raise SpecError("sample: picks households, and inputs: names no file for households")
            empty = empty_links(self.world)
            elsewhere = keep_share(self.world, left)
            if decl.data and not team.alone:
                check_numbered(self.world, decl.data, team.gather)
                self.world._numbered = None
            if not team.alone:  # the limit is one for the whole run: a share of every process's households
                self._skip.share_total(team)
            needs = decl.inputs and not decl.data  # a data: function may fill what inputs: does not
            if found is not None:
                errors, warned = problems(self.world, elsewhere)
                found.errors += [*empty, *errors]
                found.warnings += warned
                if needs:
                    found.errors += needed_problems(self.world, self.graph, self._team.gather)
                return
            if decl.inputs or decl.data:
                check_inputs(self.world, elsewhere, empty)
            if needs:
                check_needed(self.world, self.graph, self._team.gather)

    def _fill(self, world: World, left: LeftOut) -> None:
        """Fill `world` with what the project's data: function makes, if it names one. left: gets the households that the
        sample leaves out, where the function knows of none."""
        if not self.decl.data:
            return
        function = adapter(self.decl.folders, self.decl.data, "data")
        takes = inspect.signature(function).parameters  # sample: and the folders, when it has a place for them
        given = {k: v for k, v in self.options.items() if k not in FLAGS or k in takes}
        if SAMPLE_OPTION in given and HOUSEHOLDS in self.declarations.entities:  # a file as the ids it lists
            key = self.declarations.entities[HOUSEHOLDS].key
            given[SAMPLE_OPTION] = read_sample(self.options, self.decl.root, key)
        fill = partial(function, world, packages=self.packages, **given)
        picks = self.options.get(SAMPLE_OPTION) not in (None, "all")
        if picks and SAMPLE_OPTION not in takes and HOUSEHOLDS not in self.decl.inputs:
            sample_after(world, fill, self.options, self.decl.root, left)
        else:
            fill()

    # ---------------------------------------------------------------- the described system
    @property
    def graph(self) -> "SystemGraph":
        """What `describe` reads of this project without loading data: the steps in run order
        and what each reads and writes. Made once; the CLI hands over the one its check made."""
        if self._graph is None:
            from .check.graph import describe  # here to avoid an import cycle

            self._graph = describe(
                self.decl.root,
                self.packages,
                {k: v for k, v in self.options.items() if k in self._data_options},
                config=self.decl.config,
                flow=self.decl.flow,
                scenario=self.decl.scenario.ref if self.decl.scenario else None,
            )
            self._leave_out(self._graph)
        return self._graph

    @graph.setter
    def graph(self, graph: "SystemGraph") -> None:
        self._graph, self._step_reads_made = graph, None
        self._leave_out(graph)

    def _leave_out(self, graph: "SystemGraph") -> None:
        """Leave out of the packages the summaries of the projects this one extends that the run cannot work out,
        as check found (core.check.graph): a project that runs fewer steps than its parent does not stop for them."""
        dropped = {p: names for p, names in graph.dropped.items() if p in self.declarations.packages}
        if not dropped or self.decl.dropped == dropped:
            return
        self.decl = replace(self.decl, dropped=dropped)
        for p, names in dropped.items():
            self.declarations.packages[p] = self.declarations.packages[p].without(names)

    def _parents_summaries_checked(self) -> None:
        """Before the summaries are worked out: when a summary of a parent project reads a column that no table
        declares, describe the project (once) to find whether a step makes it, else leave the summary out."""
        if self._graph is not None or self.decl.dropped:
            return
        decl = self.declarations
        for name in self._ran or self.packages:
            pkg = decl.packages.get(name)
            for s in (pkg.summaries[n] for n in pkg.inherited if n in pkg.summaries) if pkg is not None else ():
                for t in s.tables() if s.kind == "python" else [str(s.table)]:
                    wanted = (s.wanted(t) if s.kind == "python" else set(s.columns())) or set()
                    if t not in decl.entities or not wanted <= known(decl, {}, t):
                        self.graph  # noqa: B018 - describes, and leaves out what the run cannot work out
                        return

    @property
    def plan(self) -> RunPlan:
        """The steps a run runs, in order, with the loops over them (core.packages.run_order): ``run:`` over the loaded
        packages."""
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

    def _described(self) -> "SystemGraph | None":
        """`graph`, or None when the project does not describe cleanly: a run goes on without it."""
        try:
            return self.graph
        except (SpecError, DataError, OSError, KeyError, ValueError):
            return None

    @property
    def _step_reads(self) -> StepReads:
        """What each step reads of the tables; every column when the project does not describe cleanly."""
        if self._step_reads_made is None:
            g = self._described()
            self._step_reads_made = StepReads(self.declarations, () if g is None or g.problems else g.touched)
        return self._step_reads_made

    # ---------------------------------------------------------------- models
    def _compiled(self, step: ModelStep) -> tuple[Any, Any]:
        """The step's model and its compiled form. It is the model that runs, whenever its step does, so what the step
        is made of is noted now, for the runs saved from here on."""
        found = self._models.of(step)
        saved_resume.note(self, step)
        return found

    def _change_coefficients(self, rows: dict[str, Path], why: str) -> None:
        """From here on the project's models read these rows too (model -> a CSV of changed rows), over those it has, as
        with `coefficients:` in project.yaml. Nothing a step has made is made again."""
        more = [coefficient_rows.Named(m, path, why, 1) for m, path in rows.items()]
        self.decl = replace(self.decl, changed_rows=[*self.decl.changed_rows, *more])
        for package in self.declarations.packages.values():
            package.whole = {rel: by | {why} for rel, by in package.whole.items()}  # over a file of a scenario's too
            package.changed = self.decl.changed_files(package)
        self._models = Models(self.decl, self.declarations)

    def _specs(self):
        """(spec file, spec) of every model step, loaded but not compiled."""
        packages = self.declarations.packages
        steps = [packages[name].steps[i] for name, i in self.plan.steps]
        for name, labels in (self.decl.estimated or {}).items():  # read by an estimation, in the run or not
            steps += [s for s in packages[name].steps if s.label in labels]
        for step in steps:
            if isinstance(step, ModelStep):
                with at_file(step.target):
                    yield Path(step.target).name, step.load()

    def _own_file(self, path: str | Path) -> Path:
        """The package's own coefficients file, for one a model reads: itself, or the file it reads another in place
        of, with the rows changed that `coefficients:` of project.yaml or a scenario gives
        (core.settings.coefficient_rows)."""
        if self._own_files is None:
            self._own_files = {
                read.resolve(): own
                for pkg in self.declarations.packages.values()
                for own, read in pkg.changed_files().items()
            }
        path = Path(path).resolve()
        return self._own_files.get(path, path)

    def _coefficient_files(self, compiled) -> list[Path]:
        """The coefficients files (`_own_file`) a compiled model reads: its own and those of the models it reads the
        logsum of or draws its sample with, and theirs."""
        return list(dict.fromkeys(path for path, _ in self._file_models(compiled)))

    def _file_models(self, compiled) -> list[tuple[Path, CompiledModel]]:
        """The same files, each with the model that reads it."""
        out = []
        todo = [compiled]
        while todo:
            c = todo.pop()
            if isinstance(c, CompiledModel):
                if c.spec.coefficients:
                    out.append((self._own_file(c.spec.coefficients), c))
                todo += list(c.submodels.values())
            elif hasattr(c, "models"):  # a kind's own model that says which it reads (Kind.marginals)
                todo += list(c.models())
        return out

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

    def model(
        self, name: str, sample: int | str | None = None, shadow: Any = "run", under: "Project | None" = None
    ) -> "ModelCall":
        """Compute the utilities of one model on the tables as they stand, with nothing drawn, logged or changed
        (core.steps.call_model): `cg.model("tour_mode").probabilities()`. Stop a run before the model with
        run_until, so it sees what the model saw.

        name is the model step's name.
        sample is for a destination model: "all" (the default) every zone, computed in chunks,
        "run" the sample the run draws, or a number of draws from the spec's sample model.

        shadow is for a step whose kind has shadow prices (activitysim.location): "run" (the
        default) computes utilities with the prices the run settled on, None without prices, or pass
        choicegraph.shadow_prices.ShadowPrices of your own.

        under is another run of the project: this run's people, as they stand, with the skims, constants and coefficients
        that the other run had (core.steps.other_run_settings)."""
        from .steps.call_model import open_call  # here to avoid an import cycle

        self._still_there()
        if under is not None:
            from .steps.other_run_settings import call_under

            under._still_there()
            return call_under(self, under, name, sample, shadow)
        return open_call(self, name, sample, shadow)

    def explain(
        self, model: str, top: int = 3, detail: bool = False, what_if: bool | dict[str, float] = False, **where
    ) -> "Explanation":
        """Why the choosers of a model chose what they chose: `project.explain("tour_mode_choice", option="BIKE")`,
        or `key=584` for one of them. where filters as `project.log.where` does; top: how many reasons to name for
        and against; detail: a table of every term instead (core.saved.explain_choices). what_if: what would have changed the choices,
        with the same random draws: True for every amount in the utility by itself, or how many times as much some count,
        `what_if={"parking": 2}` (core.saved.what_if)."""
        return explain(self, model, top, detail, what_if, **where)

    # ---------------------------------------------------------------- running
    def _write_to_scratch(self, folder: Path) -> None:
        """What the steps write goes to `folder`, a temporary one that goes with the project; `save` takes it along."""
        self.run_dir, self._temporary = folder, True
        self._clean_up = once_gone(self, folder, partial(discard, folder))

    def _not_a_saved_run(self, or_resumed: bool = False) -> None:
        """Refuse to run what choicegraph.load gave: a resume alone checks that a checkpoint still fits the project.
        or_resumed: what choicegraph.resume gave may go on."""
        if self._saved_run is not None and not (or_resumed and self._carried is not None):
            raise SpecError(
                f"this project is {self._saved_run} read back, which running it would write over: open the project "
                "again to run it, or carry on from a checkpoint with choicegraph.resume(folder).finish()"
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
        system_limits.raise_open_file_limit()  # run, simulate and run_until all start here
        if mode not in KINDS:
            raise ValueError(f"mode must be one of {KINDS}")
        if package not in self._ran:
            self._ran.append(package)
        self._upto = None  # a run_until stop is over once steps run another way
        self._mode = mode
        self._heading = package
        self.progress.package(self.declarations.packages[package])

    def _walk(
        self,
        plan: RunPlan,
        first: int,
        stop: int,
        mode: str,
        hold: bool = False,
        keep: bool = False,
        loops: bool = True,
    ) -> list[ChoiceResult]:
        """The steps of the plan at positions first..stop-1, loops whole. hold: stop is a step of a loop, which runs
        to the end; the tables are then put back as the loop's last iteration found them before step `stop`.
        keep: collect the steps' full results for the caller; otherwise each is dropped once logged.
        loops: False runs the steps of a loop once each."""
        if wrong := self._not_fractional(mode, plan, first, stop):
            raise SpecError("; ".join(wrong))
        if plan is self.plan:
            for name in self.packages:  # packages of tables alone have no steps to run, and ran
                if not self.declarations.packages[name].steps and name not in self._ran:
                    self._ran.append(name)
        was, self._walking = self._walking, plan
        try:
            return self._walk_steps(plan, first, stop, mode, hold, keep, loops)
        finally:
            self._walking = was

    def _not_fractional(self, mode: str, plan: RunPlan, first: int, stop: int) -> list[str]:
        """The steps among those that need one choice for each chooser, which a run in fractional mode doesn't make."""
        if mode != "fractional":
            return []
        decl = self.declarations
        steps = [decl.packages[name].steps[i] for name, i in plan.steps[first:stop]]
        return [
            f"{st.package}.{st.label} runs in micro mode only: {why}" for st in steps if (why := st.micro_only(decl))
        ]

    def _step_at(self, plan: RunPlan, k: int, mode: str) -> tuple[PackageDecl, int]:
        """The step at position k of the plan, the run having reached its package first."""
        name, i = plan.steps[k]
        if name != self._heading:
            self._enter(name, mode)
        return self.declarations.packages[name], i

    def _walk_steps(
        self, plan: RunPlan, first: int, stop: int, mode: str, hold: bool, keep: bool, loops: bool
    ) -> list[ChoiceResult]:
        loop = plan.loop_of(stop) if hold and stop < len(plan) else None
        end = stop if loop is None else loop.first
        out: list[ChoiceResult] = []
        k = first
        while k < end:
            lp = plan.loop_at(k) if loops else None
            if lp is not None:
                out += self._run_loop(plan, lp, mode, collect=keep)
                k = lp.last + 1
                continue
            pkg, i = self._step_at(plan, k, mode)
            result = self._run_logged(pkg, i, mode)
            if keep and result is not None:
                out.append(result)
            k += 1
            self._checkpoints.after(plan, k)
        if loop is not None:
            out += self._run_loop(plan, loop, mode, hold=stop, collect=keep)
        return out

    def checkpoint_to(
        self, folder: str | Path, steps: str | list[str] | tuple[str, ...] = "all", keep: str = "all"
    ) -> "Project":
        """Save a checkpoint into folder after each step wanted as the run goes: "all", or the
        names of some steps. Each is a folder choicegraph.resume reads, and a table the step did
        not replace is linked to the checkpoint before's file, not written again (core.saved.checkpoints).
        keep="latest" leaves only the newest folder. "none" stops checkpointing. An earlier run's checkpoints that are in
        folder already go when the first of these is written; those this run made stay."""
        spec = parse_checkpoints(
            {"steps": list(steps) if isinstance(steps, tuple) else steps, "keep": keep}, "checkpoint"
        )
        self._checkpoints.to(Path(folder), spec)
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
        self._not_a_saved_run(or_resumed=True)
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

    def _run_to(self, stop: int, mode: str | None = None, *, loops: bool = True) -> None:
        """Run on from where the project stands to position `stop` of the plan, which may be its end, in the mode the
        steps before ran in unless `mode` says another. loops: False runs the steps of a loop once each, for a run in
        blocks, which goes round the loop itself (core.parallel.loop_passes)."""
        first = 0 if self._upto is None else self._upto[0]
        self._mode, self._upto = mode or self._mode, None
        self._walk(self.plan, first, stop, self._mode, loops=loops)
        if stop < len(self.plan):
            self._upto = (stop, False)

    def _run_on_to(self, stop: int) -> None:
        """Run on to the place `stop` of the run plan and stop before the step there: the loops before it whole, and
        a loop that starts there not begun. finish() carries on from there. For a calibration pass that stops after a
        model (core.calibration.calibrate)."""
        state = self._upto
        if (state is not None and state[1]) or (state is None and self._ran):
            raise SpecError("run_to: the project is inside a loop or has run to its end; open it again")
        start = 0 if state is None else state[0]
        loop = self.plan.loop_of(stop) if stop < len(self.plan) else None
        if stop < start or (loop is not None and loop.first != stop):
            raise SpecError(f"run_to: place {stop} of the run is behind the run or inside a loop")
        self._run_to(stop)

    def _label_at(self, position: int) -> str:
        name, i = self.plan.steps[position]
        return self.declarations.packages[name].steps[i].label

    def finish(self, mode: str | None = None) -> "Project":
        """Run on from where run_until stopped, or from a resumed checkpoint: the rest of the run plan, as
        simulate() runs it, in the mode the steps before ran in unless mode says another.

        A project stopped inside a loop cannot go on, as the loop's earlier iterations are not
        in the tables; resume from a step before the loop."""
        self._not_a_saved_run(or_resumed=True)
        state = self._upto
        if state is None:
            raise SpecError("finish: the project is not stopped before a step (run_until, or choicegraph.resume)")
        at, in_loop = state
        if in_loop:
            raise SpecError(
                f"finish: stopped inside a loop before {self._label_at(at)}, whose earlier iterations are not "
                f"in the tables; stop (or resume) before the loop instead"
            )
        self._run_to(len(self.plan), mode)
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

    @property
    def _logs(self) -> str:
        """What the choice log keeps beside the choices."""
        return f"reasons {self._reasons_override or self.decl.save.reasons}, margin {self._keep_margin}"

    def _reasons_scope(self, step: ModelStep) -> Scope:
        return Scope(self._reasons_setting(step), self.world)

    def _run_logged(self, pkg: PackageDecl, i: int, mode: str) -> ChoiceResult | None:
        """Run step i of the package, and log its time and memory (core.reporting.progress)."""
        self._still_there()  # the step may write there
        step, plan = pkg.steps[i], self._walking or self.plan
        if (pkg.name, i) in self._put_off:
            return None
        self.world._keep_derived(self._step_reads.wanted(step, plan, after=False))
        with (
            self.progress.step(pkg, i, self._loop) as row,
            collecting(self._kernels_required) as engines,
            noting_all_at_once() as reasons,
        ):
            try:
                result = self._run_step(pkg, step, mode)
            finally:
                self.world._keep_derived(self._step_reads.wanted(step, plan, after=True))
            if result is not None:
                again = self._team.rank and result.chooser not in partitioned_entities(self.declarations)
                row["rows"] = 0 if again else len(result.keys)  # every block holds a whole table: the first counts it
            row.update(engines.row())
            row["all_at_once"] = "; ".join(reasons) or None
        return result

    def _run_step(self, pkg: PackageDecl, step: StepDecl, mode: str) -> ChoiceResult | None:
        if not isinstance(step, ModelStep):  # _compiled notes a model
            saved_resume.note(self, step)
        result = step.run(StepContext(self, pkg, step, mode))
        self._log_windows(step)
        return result

    def _log_windows(self, step: StepDecl) -> None:
        """Log the time windows that the step wrote through StepContext.timetable: a call on a finished run sets the windows
        back from the log (core.choices.choice_rounds.rewind), and these are in no model's choices."""
        wrote = []
        for (owner, alternatives), tt in self._held.timetables.items():
            if (changed := tt.changes()) is not None:
                keys, windows = changed
                states = pl.Series("window", windows, dtype=pl.Array(pl.Int8, windows.shape[1])).cast(pl.List(pl.Int8))
                frame = pl.DataFrame({"key": pl.Series(keys, dtype=pl.Int64), "window": states})
                wrote.append(frame.with_columns(of=pl.lit(owner), alternatives=pl.lit(alternatives)))
        if wrote:
            self.log._record_windows(run=self.run_id, step=step_id(step), windows=wrote)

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
        that makes tours makes them afresh; only skims, measures, the averaged matrices and what
        steps keep (step.keep) carry over from one iteration to the next.
        Draws are keyed by step and chooser, not by iteration, so a chooser draws the same
        numbers each time and choices move only when utilities move. The log keeps the last
        iteration's choices (a re-run replaces a model's rows), one summary row per
        iteration (log.loops) and the final averaged matrices (log.demand).

        hold: a step of the loop to leave the tables before, as its last iteration found them
        (what run_until stops at): the loop runs on to the end, then the tables, the skim
        versions and the averaged matrices of that iteration come back."""
        if hold is not None:  # what that iteration read must outlive all that it writes
            loop = replace(loop, settings=replace(loop.settings, keep_versions=None))
        keeping = hold is None and self._keep_passes.on
        if keeping and not self._team.alone:  # each process of the team holds a share of the households alone
            keeping = False
            self.progress.note(f"loop {loop.name}: its passes are not kept, as it runs on several processes")
        keep_versions = loop.keep_versions
        if keeping:  # what a pass read must outlive what it writes, until it is saved
            loop = replace(loop, settings=replace(loop.settings, keep_versions=None))
        state = self._loop = LoopState(loop)
        state.keep_raw = keeping
        self._start_loop(loop)
        out: list[ChoiceResult] = []
        start = self._checkpoint()
        held = None
        logged: set[str] = set()
        changes, reuse, several = None, checkpoints.Reuse(), len(self.plan.loops) > 1
        if keeping:
            where = kept_passes.of_loop(self.run_dir, loop.name, several)
            for old in kept_passes.saved(where):  # of an earlier simulate()
                delete(where / str(old))
            changes = kept_passes.Changes(self.run_dir, loop.name)
        try:
            for k in range(1, loop.max_iterations + 1):
                if k > 1:
                    self._restore(start)
                state.begin(k)
                began = time.perf_counter()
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
                    row = state.row()
                    if row["demand_change"] is not None:
                        notes.append(f"demand changed {row['demand_change']:.2%}")
                    passed(loop.name, row, time.perf_counter() - began)
                # a step with no choosers may log nothing: its earlier choices are not this iteration's
                for model in sorted(logged - self.log._logged):
                    self.log._forget(self.run_id, model)
                    self.results.pop(model, None)
                logged = set(self.log._logged)
                self.log._record_loop(run=self.run_id, loop=loop.name, **row)
                if changes is not None:
                    changes.add(k, self._chosen_in_pass(logged), state.raw)
                    if self._keep_passes.wants(k):
                        reuse = self._save_pass(where, loop, k, state, start, reuse)
                        kept_passes.drop_old(where, k, self._keep_passes.last)
                    self.world.skim_catalog.prune(keep_versions)
                if row["converged"]:
                    break
        finally:
            self._loop = None
            if changes is not None:
                changes.close()
        for average in state.averages().values():
            self.log._record_demand(self.run_id, average)
        if held is not None:
            self._restore(held[0])
            self.world.skim_catalog, self._matrices = held[1], held[2]
        if keeping and (missed := [n for n in self._keep_passes.numbers if n > state.iteration]):
            self.progress.note(
                f"loop {loop.name} ended at pass {state.iteration}, so there is no pass "
                f"{', '.join(map(str, missed))} to keep"
            )
        return out

    def _chosen_in_pass(self, models: set[str]) -> Iterator[tuple[str, pl.DataFrame]]:
        """What each model that chose in a pass of a loop chose, as core.saved.kept_passes compares it."""
        for model in sorted(models):
            scan = self.log._scan("choices", model, self.run_id)
            if scan is not None:
                yield model, kept_passes.compared(scan, self.log.models[model].kind == "fractional")

    def _save_pass(
        self,
        where: Path,
        loop: PlanLoop,
        k: int,
        state: LoopState,
        start: tuple,
        reuse: checkpoints.Reuse,
    ) -> checkpoints.Reuse:
        """Save pass k of a loop into where/k, as a run stopped after the loop's last step, and return what the next save
        links to: the files of the tables as they stood before the loop, which the loop holds anyway."""
        folder = where / str(k)
        self._saving_pass = {"loop": loop.name, "iteration": k}
        try:
            self._save_stopped(folder, loop.last + 1, reuse)
        finally:
            self._saving_pass = None
        kept_passes.write_demand(folder / "log", self.run_id, state.averages(), state.raw)
        rows, links, _ = start[0]
        held = {**{("entity", n): df for n, df in rows.items()}, **{("link", n): df for n, df in links.items()}}
        return checkpoints.Reuse(folder, {at: df for at, df in reuse.frames.items() if held.get(at) is df})

    def _start_loop(self, loop: PlanLoop) -> None:
        """Lay the base run's final road times over the skims read before: a scenario's first loop starts there, and a
        later loop from where the one before ended."""
        if self.warm.times is None or loop.name != self.plan.loops[0].name:
            return
        skims = self.world.skim_catalog
        for part in (*self.warm.times.under, self.warm.times):
            here = Layout(self.run_dir).skims / f"iter_{skims.next_iteration():02d}"
            skims.add_version(part.copy_to(here), keep=loop.keep_versions)

    def _checkpoint(self) -> tuple:
        """What steps change in the tables: the world's rows and links, and what the run holds besides."""
        return self.world._checkpoint(), self._held.copy()

    def _restore(self, checkpoint: tuple) -> None:
        """Back to a checkpoint, which can be restored again."""
        world, held = checkpoint
        self.world._restore(world)
        self._skip.remove()  # households skipped since the checkpoint stay out
        self._held = held.copy()

    @contextlib.contextmanager
    def _scratch(self):
        """What steps change in the tables is a copy that a call may write to (the rounds of a model keep what they
        chose on the chooser rows); the project's own is back on exit."""
        world, held = self.world, self._held
        self.world, self._held = world._copy(), held.copy()
        try:
            yield
        finally:
            self.world, self._held = world, held

    def _keep_matrices(self, name: str, raw: OdMatrices) -> None:
        """The matrices an od_matrices step summed: averaged over a loop's iterations, and kept for the steps that read
        them."""
        if self._loop is not None and not self._loop.block:  # a step of the loop that runs now
            raw = self._loop.add(raw)  # what later steps read: the average over the iterations
        self._matrices[name] = raw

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

    def _part(self, rows: dict[str, np.ndarray], links: dict[str, np.ndarray]) -> "Project":
        """The project with some rows of these tables and some pairs of these links only (`World._part`), which are
        True in `rows` and `links`: a copy that shares everything else."""
        part = copy.copy(self)
        part.world = self.world._part(rows, links)

        part._held = self._held.part(lambda entity: part._keys(entity) if entity in rows else None)
        return part

    @cached_property
    def _of_no_household(self) -> World:
        """The tables of the saved run that belong to no household, read once for all that `_of_household` gives."""
        assert self._saved_run is not None
        others = dict.fromkeys(self.declarations.entities.keys() - partitioned_entities(self.declarations))
        return World.load(Layout.of(self._saved_run).world, self.declarations, only=others, streams=self.streams)

    def _of_household(self, *households: int) -> "Project":
        """The saved run that this project was loaded from, with the rows of one household, or of some, and what belongs to
        them, read from the run's folder now; the tables that belong to no household are whole. A copy that shares everything
        else, so a project loaded without its tables (`_load(only={})`) gives one household after another."""
        assert self._saved_run is not None and self._read_back is not None, "a saved run, loaded to be read"
        here, part = Layout.of(self._saved_run), copy.copy(self)
        mine = dict.fromkeys(partitioned_entities(self.declarations))
        part.world = World.load(here.world, self.declarations, households=households, only=mine, streams=self.streams)
        part.world._borrow(self._of_no_household)
        part.world.skim_catalog, part.world.zones = self.world.skim_catalog, self.world.zones
        made = {
            "extra": [],
            **(self._read_back.get("state") or {}),
            "timetables": [],
            "chains": [],
        }  # none is asked for
        part._held = saved_state.Held(self.declarations, self._read_back["views"])
        part._held.read([(here.state, made)], part.world._shares)
        keys = {table: part._keys(table) for table in partitioned_entities(self.declarations)}
        part.log = self.log._of_rows(keys, self.run_id, part.world)
        return part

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

    def _ran_before(self, step: StepDecl) -> bool:
        """Whether the step has run on these tables: in an earlier pass of its loop, in this process, or in the run that
        they were read from."""
        if self._loop is not None and self._loop.iteration > 1:
            return True
        return any((r["package"], r["name"]) == (step.package, step.label) for r in self.progress.rows) or bool(
            self.progress.before.filter(package=step.package, name=step.label).height
        )

    def _contract(self, step: StepDecl) -> Contract:
        """What a python step or a then: hook may touch, from its reads: and writes:."""
        pkg = self.declarations.packages[step.package]
        where = f"{pkg.name}.steps[{next(i for i, s in enumerate(pkg.steps) if s is step)}]"
        c, problems = step.contract(self.declarations, where)
        if problems:
            raise SpecError("\n  ".join(problems))
        return c

    def view(
        self,
        entity: str,
        derived: set[str] | None = None,
        columns: frozenset[str] | None = None,
        wide: bool = True,
    ) -> pl.DataFrame:
        """The entity, with the columns that the run's choices made.
        derived: the derived columns to work out (None: those `columns` names, or all); others may be there.
        columns: the only columns to give besides the key, the links and the weight (None: every column).
        wide: narrow integers as Int64 and labels as text, as a step is handed a table; False: as stored,
        for core's own reads, which widen the rows they compute with (a chunk) and not the whole table."""
        entities = self.declarations.entities
        if entity not in entities:
            raise SpecError(f"there is no table {entity!r}{near(entity, entities)}; have {', '.join(sorted(entities))}")
        e = entities[entity]
        theirs: frozenset[str] = (
            frozenset()
        )  # each person's number of what a scenario changes for a group: for the models alone
        if derived is None and columns is not None:
            derived = set(columns.intersection(e.derived))
        elif derived is None and e.of_groups:
            theirs = frozenset(e.of_groups)
            derived = e.derived.keys() - theirs
        snap = self.world.snapshot()
        df = snap.table(entity) if derived is None else snap.columns(entity, derived)
        df = self._held.onto(entity, df, columns).drop(theirs, strict=False)
        if columns is not None:
            keep = {e.key, WEIGHT, *(link.name for link in self.declarations.one_links(entity))} | columns
            df = df.select([c for c in df.columns if c in keep])
        return handed(df) if wide else weighted(df)

    def attach(self, entity: str, df: pl.DataFrame) -> None:
        """Columns a python step works out for this run only (vacant floorspace):
        later steps see them, nothing is stored in the world."""
        self._held.attach(entity, df, self._keys)

    @contextlib.contextmanager
    def _made_alike(self, tables: frozenset[str]) -> Iterator[None]:
        """Around what adds the same rows to these tables in every process of a run in blocks: each keeps its share."""
        share = self.world._slice
        if share is None or share[1] == 1 or not tables:
            yield
            return
        divided = partitioned_entities(self.declarations) & self.world._rows.keys()
        before = {table: self._keys(table) for table in divided}
        yield
        end_others(self.world, before)
        for table in tables:
            if table in self.world._rows:
                self._held.only_rows_of(table, self._keys(table))

    def _keys(self, entity: str) -> pl.Series:
        """The keys of the rows a table has now."""
        return self.world.snapshot().columns(entity, set())[self.declarations.entities[entity].key]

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
        merged: package -> name -> the summaries a run in blocks added up from its blocks' sums
        (core.parallel.combine_phase)."""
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
        summary that names a table alone gets every column. One of traffic counts gets what the road assignment wrote."""
        if s.counts is not None:
            found = self._road_volumes()
            assert found is not None  # a calibration asks for it when it reads its file (calibrate.declare)
            position, file = found
            if not file.exists():
                raise DataError(f"{s.name}: {self._label_at(position)} has not put the traffic on the roads yet")
            return pl.read_parquet(file)
        wanted = s.wanted(name) if s.kind == "python" else set(s.columns())
        return self.view(name) if wanted is None else self._following(name, wanted)

    def _road_volumes(self) -> tuple[int, Path] | None:
        """The last step of the run that puts traffic on the roads, as its place in the run, and the file it writes the
        volumes to (`ExtensionStep.volumes`)."""
        for position in reversed(range(len(self.plan.steps))):
            package, i = self.plan.steps[position]
            step = self.declarations.packages[package].steps[i]
            if isinstance(step, ShippedStep) and step.shipped.volumes:
                return position, Layout(self.run_dir).of_package(package) / step.shipped.volumes
        return None

    def _following(self, entity: str, names: set[str], wide: bool = True) -> pl.DataFrame:
        """The entity with these columns, of which some are at the end of links (person.home_zone_id). wide: as `view`."""
        df = self.view(entity, columns=frozenset(names), wide=False)
        paths = sorted(n for n in names if "." in n)
        if paths:
            df = df.with_columns(self.world.snapshot().path_values(entity, df, paths, self.view).values())
        return handed(df) if wide else df

    # ---------------------------------------------------------------- for a run in blocks (core.parallel.blocks)
    def _run_once(self, package: str, index: int) -> None:
        """A python step that changes nothing in the world, run on its own: what a run in blocks puts off until
        every block has finished."""
        self._still_there()
        if package not in self._ran:
            self._enter(package, self._mode)
        pkg = self.declarations.packages[package]
        step = pkg.steps[index]
        assert isinstance(step, PythonStep)
        with self.progress.step(pkg, index, self._loop):
            saved_resume.note(self, step)
            step.call(replace(StepContext(self, pkg, step, self._mode), contract=self._contract(step)))

    def _take_loop(
        self,
        name: str,
        rows: list[dict],
        averages: dict[str, OdMatrices],
        made: dict[str, saved_resume.Made],
        shadow_rounds: list[pl.DataFrame],
    ) -> None:
        """Take over a loop that ran in passes (core.parallel.loop_passes), of which no block's save tells: its row for every
        pass, the averages that its last pass left, what its steps were made of, and the rounds in which its models found
        their shadow prices. Every step before the combine phase has run, those that no block ran too."""
        tables_only = [p for p in self.packages if not self.declarations.packages[p].steps]
        self._ran = list(dict.fromkeys([*tables_only, *(p for p, _ in self.plan.steps)]))
        self._made.update(made)
        self._matrices.update(averages)
        self.log._shadow.clear()  # those of the last pass are here, and come after the others'
        for rounds in shadow_rounds:
            self.log._take_shadow(rounds)
        for row in rows:
            self.log._record_loop(run=self.run_id, loop=name, **row)
        for average in averages.values():
            self.log._record_demand(self.run_id, average)

    # ---------------------------------------------------------------- storage
    def save(self, folder: str | Path | None = None, reuse: Any = None, final: bool = True) -> Path:
        """The world, the choice log and the view columns, so a run can be
        queried later (choicegraph explain) without running it again, the run's
        summaries as outputs/<package>/summaries/<name>.csv and each step's time and memory as steps.csv.
        With save: {state: false}, a finished run has nothing in state/ but the shadow prices, which always go in
        state/shadow_prices/<model>.parquet, for a later run to start from.
        reuse: what core.saved.checkpoints keeps of the checkpoint before, so tables a step did not
        change are linked to its files and not written again.
        final: False leaves out the summaries, which a run split across
        the blocks' saves put together (core.parallel.join_block_saves).
        folder: left out, the run's own folder (run_dir), or runs/<name> of the project when it has none. A run that is
        there is replaced, once this one is written: a save that fails leaves a finished one as it was. Where none was,
        what was written stays, and can be loaded when only the summaries are missing.
        A finished run has the layout of core.world.run_folder_layout (outputs/ and state/); a checkpoint, and a part of a
        run in blocks, keep world/, log/ and state/ at the top of their folder."""
        if folder is None:
            folder = self._own_folder() if self._temporary else self.run_dir
        folder = Path(folder)
        if not final:
            return self._save(folder, reuse, final)
        self._still_there()
        if folder.resolve() == self.run_dir.resolve():
            return self._save_in_place(reuse)
        if folder.resolve() in self.run_dir.resolve().parents:
            raise SpecError(
                f"{folder} holds {self.run_dir}, which this run writes to: save it there, or outside {folder}"
            )
        replaced = runs.prepare(folder, protect=() if self._saved_run is None else (self._saved_run,))
        try:
            had = runs.read(self.run_dir) if runs.is_run(self.run_dir) else {}
            began = {k: v for k, v in had.items() if k == runs.CHANGE_LOG}  # of the run that it is
            runs.Record.start(folder, self.decl.root, self.name, self.decl.seed, git=False, **began)
            checkpoints.copy_outputs(self.run_dir, folder, reuse)
            if self._upto is None and kept_passes.root(self.run_dir).is_dir():
                shutil.copytree(kept_passes.root(self.run_dir), kept_passes.root(folder), copy_function=link_file)
            self._save(folder, reuse, final)
        except BaseException:
            self._save_failed(folder, replaced)
            raise
        if replaced is not None:
            replaced.delete()
        return folder

    def _put_log_together(self, phases: list[list[Path]], folder: Path | None, record: Path) -> None:
        """Make the log of a checkpoint that a run in blocks made one log in `folder`, which the run goes on writing, with
        its loop.parquet in `record`; None: in a scratch folder, to be read."""
        if folder is None:
            scratch = Path(tempfile.mkdtemp(prefix="choicegraph-log-"))
            once_gone(self, scratch, partial(discard, scratch))
            folder = record = scratch / "log"
        elif folder.exists():
            shutil.rmtree(folder)
        logs = [Layout.of(save).log for saves in phases for save in saves]
        ChoiceLog._merge(logs, folder, record, partitioned_entities(self.declarations), keep=True)
        self.log = ChoiceLog.load(folder, record)

    def _own_folder(self) -> Path:
        """runs/NAME of the project, as the command names a run: after its flow and its scenario when it is not the
        project's own run."""
        named = None if self.run_id == runs.default_name(self.decl) else self.run_id
        return runs.run_folder(self.decl.root, runs.saved_as(self.decl, named))

    def _save_over(self, folder: Path) -> Path:
        """Save into a run folder that the command running this project holds already, though the project ran in
        another below it: a calibration's runs/NAME, set aside and claimed as it began, and its pass in
        runs/NAME/calibration/work (core.calibration.calibrate). What the steps wrote is copied over first."""
        self._still_there()
        checkpoints.copy_outputs(self.run_dir, folder)
        return self._save(folder, None, final=True)

    @staticmethod
    def _save_failed(folder: Path, replaced: runs.Replaced | None) -> None:
        """Leave the better of the two runs in `folder`: the one that was there, unless it had failed too and this one
        can be loaded (only its summaries are missing)."""
        try:
            said = runs.read(folder)
        except (SpecError, ValueError):  # a disk so full that run.json is not there, or empty
            said = {}
        if replaced is not None:
            if replaced.finished or not said.get("saved_run"):
                replaced.put_back()
                return
            replaced.delete()
        if said:
            with contextlib.suppress(OSError):
                runs.write(folder, {**said, "status": "failed"})

    def _begin(self, replaced: runs.Replaced | None) -> None:
        """The run has run_dir to itself from here on, and its run.json says it is running. replaced: the run that was
        there (runs.prepare), which goes when this one is saved in its place."""
        self._replaced = replaced
        size: dict[str, Any] = {
            "flow": self.decl.flow,
            "options": self.options,
        }  # by which others tell how long it may take
        if self._carried_on is not None:
            size["carried_on"] = self._carried_on
        runs.Record.start(self.run_dir, self.decl.root, self.name, self.decl.seed, git=False, **size)
        self._take(self.run_dir)

    def _take(self, folder: Path, key: str | None = None) -> None:
        """The run in `folder` is this one (key: the one with this key). Another may be opened or saved there later, and
        this one is then over: its files are gone, so it runs no step, reads no choices from there, and is not saved."""
        self._still_there = self.log._still_there = runs.claim(folder, key)

    def _save_in_place(self, reuse: Any) -> Path:
        """Save into run_dir, which holds nothing but this run: what was there was set aside when it began."""
        self._begin(self._replaced)  # its files are written over from here on
        if self._upto is None:  # a checkpoint this run saved here before, which the folder would be read as (Layout.of)
            flat = Layout(self.run_dir, flat=True)
            for old in (flat.world, flat.log, flat.shadow, flat.state / "matrices"):
                shutil.rmtree(old, ignore_errors=True)
        self._save(self.run_dir, reuse, final=True)
        if self._replaced is not None:
            self._replaced.delete()
            self._replaced = None
        return self.run_dir

    def _save_stopped(self, folder: Path, at: int, reuse: Any) -> None:
        """Save the project as stopped before position `at` of the plan, while the run goes on
        (core.saved.checkpoints)."""
        was, self._upto = self._upto, (at, False)
        try:
            self.save(folder, reuse=reuse)
        finally:
            self._upto = was

    def _save_share(self, folder: Path, at: int, reuse: Any) -> None:
        """Save what this process of a run in blocks holds, as stopped before position `at` of the plan, while the run goes
        on (core.parallel.block_checkpoints)."""
        was, self._upto = self._upto, (at, False)
        try:
            self._save(folder, reuse, final=False)
        finally:
            self._upto = was

    def _save(self, folder: Path, reuse: Any, final: bool) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        whole = final and self._upto is None  # not a checkpoint, nor a part of a run in blocks
        where = Layout(folder, flat=not whole)
        kept = self._save_state or where.flat  # a checkpoint, or a part of a run in blocks, is there to go on from
        if kept:
            self.world.save(where.world, reuse)
            self.log._save(where.log, link=reuse is not None, record=where.record)
        else:
            self.log._save_record(where.record)
        self._skip.flush(where)  # skipped_households.parquet
        if (steps := self.progress.frame()).height:  # none when no step ran
            steps.write_csv(where.steps)
        before = self._saved_from  # the prices of the steps before those run since
        if before is not None and before.exists() and before.resolve() != where.shadow.resolve():
            shutil.copytree(before, where.shadow, dirs_exist_ok=True)
        for model, result in self.results.items():
            if result.shadow is not None:
                where.shadow.mkdir(parents=True, exist_ok=True)
                result.shadow.write_parquet(where.shadow / f"{model}.parquet")
        meta: dict[str, Any] = {
            **runs.identity(self.decl.root, folder, self.name, self.decl.seed, self.started, git=whole),
            "run_id": self.run_id,
            "status": "finished" if whole else "checkpoint",
            **({} if self._saving_pass is None else {kept_passes.META: self._saving_pass}),
            "ended": runs.now(),
            "seconds": round(time.perf_counter() - self._t0, 1),
            "peak_gb": None if (peak := memory().peak) is None else round(peak / 1e9, 3),
            "packages": self.packages,
            "flow": self.decl.flow,  # the flow of run: the run ran (resume and status read it back)
            **runs.scenario_record(self.decl),
            **self.warm.record(),
            **({} if self._carried_on is None else {"carried_on": self._carried_on}),
            "extends": [layer.label for layer in self.decl.chain[1:]],  # the projects this one extends
            "saved_run": kept,
            "options": self.options,
            "option_sources": self._option_sources,
            SKIP_OPTION: str(self._skip.limit),
            "skipped": self._skip.summary(),
            "sample_rates": self.world.sample_rates,
            "households": self.world._size(HOUSEHOLDS) + self._skip.skipped,  # those that it began with
            "views": self._held.chosen(),
            # a run read back is the run it was, but for how it ended and where its files are
            **{k: v for k, v in (self._read_back or {}).items() if k not in ("status", "message")},
            # one that stopped before the last steps is not finished by saving it: what they make is missing
            **({"status": "failed"} if saved_state.NOT_RUN in (self._read_back or {}) else {}),
            "project": runs.project_ref(self.decl.root, folder),
            "state": saved_state.write(self, folder, part=not final, kept=kept),
        }
        if whole:  # a checkpoint has no summaries, which need a finished run
            if not (folder / runs.CONFIG).exists():  # the command writes it as the run starts
                runs.write_config(self.decl, folder)
            # everything but the summaries is there: when one of them stops the run, it can be read back
            runs.write(folder, {**meta, "status": "running"})
            summaries = self._write_results(folder)
            if not kept:  # the summaries read the last road times
                panels_kept.write(self, self._segments or {}, folder, done=summaries)
                saved_state.drop(folder, by=self)
        runs.write(folder, meta)  # last: until here run.json says the run is being written
        return folder

    def _write_results(
        self, folder: Path, merged: dict[str, dict[str, pl.DataFrame]] | None = None
    ) -> dict[str, dict[str, pl.DataFrame]]:
        """The summaries (in outputs/<package>/summaries/), from the run as it stands. The tables are a step's
        (core.steps.outputs).
        merged: the summaries a run in blocks added up from its blocks (core.parallel.combine_phase). Returns the summaries of
        each package."""
        written = self._summaries_by_package(merged)
        for package, tables in written.items():
            summaries = Layout(folder).summaries(package)
            summaries.mkdir(parents=True, exist_ok=True)
            for name, df in tables.items():
                df.write_csv(summaries / f"{name}.csv")
            pkg = self.declarations.packages[package]
            for name, target in pkg.targets.items():  # each summary that has a target, beside it (core.tables.targets)
                s = pkg.summaries[name]  # a count or a sum of a sample is held to its share of the target
                beside = against(s, target, tables[name], scale=self._target_scale(s, target))
                Layout(folder).targets(package).mkdir(parents=True, exist_ok=True)
                beside.write_csv(Layout(folder).targets(package) / f"{name}.csv")
        return written

    def _targets(self) -> dict[str, pl.DataFrame]:
        """Each summary that has a target beside it, over the packages that ran: name -> its group columns, model,
        target, gap, tolerance, inside and noise (core.tables.targets)."""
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
        return cls._load(Path(folder).absolute(), None if project is None else Path(project).absolute())

    @classmethod
    def _load(
        cls,
        folder: str | Path,
        project: str | Path | None = None,
        *,
        only: dict[str, set[str] | None] | None = None,
        links: bool = True,
        run_dir: str | Path | None = None,
        carried: Carried | None = None,
    ) -> "Project":
        """load, for a run in blocks and for the dashboard.

        only: the tables to read and the columns of each besides its key and links (None: every column); the
        other tables are left out (what the summaries and tables of a run in blocks read, core.parallel.combine_phase).
        links: False leaves out the links that are not among these columns (World.load).
        run_dir: where the project writes files; the saved run's own folder by default.
        carried: what the phases before this one leave besides their saves (core.steps.block_processes)."""
        to = Path(run_dir or folder)
        return cls._open(Path(folder), to, None, project, only=only, links=links, carried=carried)[0]

    @classmethod
    def resume(cls, folder: str | Path, into: str | Path | None = None) -> "Project":
        """A project that carries on from a checkpoint (run_until(name, save=folder)): finish()
        runs the rest of it, and the result equals a run that never stopped.

        The checkpoint stays as it was, so it can be resumed again: the choice log is copied to
        into/state/log and the run writes there, with its skim versions. into: the run's own folder, as run_dir of
        `choicegraph.open`; a new temporary folder when left out.
        A change to a file that a step the checkpoint holds read (a spec, a coefficient file, a
        Python module) is refused, naming the file and the step; core.saved.resume says what is covered."""
        folder = Path(folder).absolute()
        if into is None:
            project = cls._resume(folder)
            project._carried_on = checkpoints.origin(folder)
            return project
        into = Path(into).absolute()
        replaced = runs.prepare(into, protect=(folder,))
        try:
            # first of all, as a run that stops while the checkpoint is read is one that a later run may replace
            runs.Record.start(into, runs.project_of(folder), into.name, None, git=False)
            project = cls._resume(folder, into)
            project._carried_on = checkpoints.origin(folder)
        except BaseException:
            runs.clear(runs.real(into))
            if replaced is not None:
                replaced.put_back()
            raise
        project._begin(replaced)
        return project

    @classmethod
    def _resume(
        cls,
        folder: str | Path,
        into: str | Path | None = None,
        *,
        team: Team = ALONE,
        saves: Sequence[Path] = (),
        shared: bool = False,
        carried: Carried | None = None,
        cold: bool = False,
        under: Under | None = None,
        first: Path | None = None,
    ) -> "Project":
        """resume, for a run in blocks and for `choicegraph run --from`.

        cold: a scenario's loop and shadow prices start afresh, wherever the checkpoint's run started them (--cold).

        team: a block of a run in blocks (core.steps.block_processes.BlockTeam): the project then holds the block's share of the
        households only, and its log starts empty (the choices before the checkpoint stay in the checkpoint's log).
        saves: the saves the blocks go on from, when each holds a share of the households: `folder` is then the first of
        those the team's share is in (World.load).

        shared: the same for a project that holds every household (steps that run together, core.parallel.phase_work):
        its log starts empty. carried: what the phases before this one leave besides their saves (core.steps.block_processes).

        first: of the first phase of a run in blocks that carries on from a checkpoint, that one: its folder, which the run has
        checked, and of which `folder` is a part.

        under: carry on as another run than the checkpoint's, which changes only what the steps after it read."""
        folder = Path(folder)
        temporary = into is None
        into = Path(tempfile.mkdtemp(prefix="choicegraph-resume-")) if into is None else Path(into)
        try:
            project, meta = cls._open(
                folder,
                into,
                Layout(into).log,
                team=team,
                saves=saves,
                shared=shared,
                carried=carried,
                under=under,
            )
            if kept_passes.META in meta:
                raise SpecError(
                    f"cannot resume {folder}: it is a saved pass of a loop, kept to be looked at (load, explain), not a "
                    "checkpoint. Run with --checkpoint all and resume from before the loop"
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
            if first is None and (under is None or under.own is None):  # it was checked already
                saved_resume.check(project, meta["state"], folder)
            saved_resume.check_tables(project, meta["packages"], meta["state"], first or folder)
        except Exception:
            if temporary:
                discard(into)
            raise
        if temporary:
            project._write_to_scratch(into)
        project._carried = Layout.of(folder)
        if carried is None or first is not None:
            saved_resume.read_files_again(project, meta["state"])
        if carried is None:  # a run of its own from here on: what the steps before the checkpoint left is its own too
            project._segments = panels_kept.to_keep(project.decl, project.declarations, project._given)
            checkpoints.copy_outputs(folder, into)
            own = None if under is None else under.own
            ran, base = (meta, None) if own is None else (None, own.base)
            project.warm = warm_start.find(project, project._mode, cold=cold, base=base, into=into, ran=ran)
            prices = Layout(into).shadow  # its own copy: the checkpoint's folder may be written again as this run goes
            if project._saved_from is not None and project._saved_from.exists():
                shutil.copytree(project._saved_from, prices, dirs_exist_ok=True)
            project._saved_from = prices
        return project

    @classmethod
    def _open(
        cls,
        folder: Path,
        run_dir: Path,
        log_to: Path | None,
        inputs: str | Path | None = None,
        team: Team = ALONE,
        only: dict[str, set[str] | None] | None = None,
        links: bool = True,
        saves: Sequence[Path] = (),
        shared: bool = False,
        carried: Carried | None = None,
        under: Under | None = None,
    ) -> "tuple[Project, dict]":
        meta = runs.read(folder)
        if "saved_run" not in meta:  # written when the run is saved, at its end
            state = {"failed": "failed", "running": "is still going"}.get(runs.status(meta) or "", "was stopped")
            log = folder / run_log.FILE  # which a run in Python (Project.save) has none of
            see = f" (see {log})" if log.exists() else f": {meta['message']}" if meta.get("message") else ""
            raise DataError(f"the run in {folder} {state}, so it cannot be read back{see}")
        if not meta["saved_run"]:
            how = "had its tables and choices deleted by choicegraph prune" if runs.pruned(meta) else None
            raise DataError(
                f"{folder} {how or 'was run with save: {state: false}'}, so it kept its results only: its tables, summaries and "
                f"matrices are in {Layout(folder).outputs}, and the choices and the state that load, explain and --from "
                "read are gone. Run it again with --option save.state=true to keep them"
            )
        # a checkpoint is read against the live project, whose edits resume checks; a saved pass, as its run was made
        a_pass = kept_passes.META in meta
        kept = (kept_passes.run_of(folder) if a_pass else folder) / runs.CONFIG
        use = kept if kept.is_dir() and (a_pass or not Layout.of(folder).flat) else None
        saved = meta.get("state")  # None: a run saved before state was kept, which can be read but not resumed
        # the saves that hold its households, when several hold a share each
        phases = [] if saves else phases_of(folder)  # a checkpoint of a run in blocks, read by one process
        saves = saves or (phases[-1] if phases else ())
        parts = [saves[k] for k in overlap(team.rank, team.size, len(saves))] if saves else [folder]
        metas = [meta, *(runs.read(save) for save in parts[1:])]
        root = Path(inputs) if inputs else runs.project_of(folder, meta)
        named = (saved or {}).get("packages", meta["packages"])
        own = None if under is None else under.own
        project = cls(
            ProjectDecl.load(
                root,
                use,
                flow=meta.get("flow"),
                scenario=under.scenario
                if under is not None
                else (meta.get("scenario") if use else runs.scenario_of(folder, meta, root)),
                seed=meta.get("seed"),  # the run may have been given --seed
            ),
            meta["packages"] if use or log_to is None else named,  # today's are for the steps still to run
            {**meta["options"], **(saved or {}).get("given", {})} if own is None else own.options,
            run_id=meta["run_id"],
            build=False,
            run_dir=run_dir,
            team=team,
        )
        project._packages_named, project._packages_told = named, saved is None or "packages" in saved
        if own is None:
            project._option_sources = meta["option_sources"]
        if saved is not None:
            told = saved.get("project", project.settings)
            # nothing else can differ (core.reused_steps); the seed is given to the project above as if the command had
            project.settings = told if own is None else {**project.settings, "seed": told.get("seed")}
            project._mode, project._ran = saved.get("mode", "micro"), list(saved["ran"])
            project._made, project._files = saved_resume.noted(saved), saved.get("files", {})
            project._read_in = {k: saved[k] for k in fingerprint.KEYS if k in saved}
            # a saved pass (core.saved.kept_passes) is read as a run that is over: its choices are explained as they were made
            project._upto = None if saved["upto"] is None or kept_passes.META in meta else tuple(saved["upto"])
        catalog, zones = project.world.skim_catalog, project.world.zones  # from project.yaml's skims:
        here = Layout.of(folder)
        share = project.world._slice  # a block's share of the households, as the team made it
        project.world = World.load(
            Layout.of(phases[-1][0]).world if phases else here.world,
            project.declarations,
            slice=share,
            saves=[Layout.of(save).world for save in saves],
            streams=project.streams,
            only=only,
            links=links,
        )
        project.world.skim_catalog, project.world.zones = catalog, zones
        if not catalog and project.decl.data:  # skims an input adapter builds in memory: build them again
            scratch = World(project.declarations, streams=project.streams)
            scratch._slice = share
            project._fill(scratch, LeftOut())
            project.world.skim_catalog, project.world.zones = scratch.skim_catalog, scratch.zones
        project.world.sample_rates = meta["sample_rates"]
        if not team.alone or shared:
            assert log_to is not None, "a phase's log has a folder to stream to"
            project.log = ChoiceLog._begin_stream([Layout.of(save).log for save in parts], log_to, here.record)
        elif phases:
            project._put_log_together(phases, log_to, Layout(run_dir).outputs)
        elif log_to is not None:
            project.log = ChoiceLog._carry_on(here.log, log_to, here.record, Layout(run_dir).outputs)
        else:
            project.log = ChoiceLog.load(here.log, here.record)
        project.log.world = project.world
        project._saved_from = here.shadow  # the folder a call reads the run's shadow prices from
        project._saved_run = folder
        if log_to is None:  # it is read, and not carried on from
            project._read_back = meta
            project._take(folder)
        project._held = saved_state.Held(project.declarations, saved_state.views(metas))
        if saved is not None:
            versions = None if carried is None else carried.versions
            states = [(save, m["state"]) for save, m in zip(parts, metas)]
            saved_state.read(project, folder, saved, project.world._shares, only, versions, states)
        if carried is None:
            project.warm = warm_start.Warm.recorded(meta)
            before = saved_steps(here.steps)
            project.progress.before = (
                before if log_to is None else taken_steps(before, checkpoints.origin(folder)["run"])
            )
            project._skip.read(here, meta["skipped"])
        else:
            project._loop = carried.loop
            project._skip.carry(carried.skip_total, carried.skipped)
        return project, meta


def open(
    project: str | Path,
    *,
    packages: str | list[str] | None = None,
    scenario: str | Path | None = None,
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
    scenario: the name of a file of scenarios/, or the path of a scenario file (.yaml), as `run --scenario` takes it.
    flow: which flow of run: to take, as `run --flow` does.
    seed: the seed of the random draws, instead of project.yaml's.
    sample: the households to use, as `run --sample` takes them: a number, a share ("10%"), ids or a file of ids.
    inputs_dir, skims_dir: the folder of the input files and of the skim stores.
    options: the project's own options, as `run --option` gives them; one the project does not take is an error.
    run_dir: the run's own folder: the steps write their files there as they run, and `save` saves to it. A run that is
    there is set aside as NAME.before until this one is saved, and a folder with other files is refused. Another project
    that was opened there before runs no further and cannot be saved: give each a folder of its own. Left out, the
    steps write to a temporary folder: nothing is written to the project until `save`, and runs/base stays the run it was."""
    # absolute: the working folder may change before the run is saved
    decl = ProjectDecl.load(Path(project).absolute(), flow=flow, scenario=scenario, seed=seed)
    run_dir = None if run_dir is None else Path(run_dir).absolute()
    given = given_options(options, sample, inputs_dir, skims_dir)
    opened = Project(decl, packages, given, run_id=runs.default_name(decl), run_dir=run_dir)
    if run_dir is None:
        opened._write_to_scratch(Path(tempfile.mkdtemp(prefix="choicegraph-open-")))
    else:
        opened._begin(runs.prepare(run_dir))
    return opened


def load(folder: str | Path, project: str | Path | None = None) -> Project:
    """A saved run (a folder under PROJECT/runs, or one made with Project.save). It reads its specs from its own
    config/; project names the folder its inputs are read from when run.json's is not where they are."""
    return Project.load(folder, project)


def resume(folder: str | Path, into: str | Path | None = None) -> Project:
    """A project that carries on from a checkpoint saved with run_until(name, save=folder):
    .finish() runs the rest and equals a run that never stopped. See Project.resume."""
    return Project.resume(folder, into)
