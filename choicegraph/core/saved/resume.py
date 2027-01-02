"""What a checkpoint must still match for a run to carry on from it.

A checkpoint (a project saved with run_until(save=...)) is the tables as the steps before it left
them. Carrying on from it is only the same run if what those steps read is as it was: change a
spec or a coefficient CSV that a step already run used, and the saved tables are no longer what
the project would make. So a checkpoint records, for each step it holds the result of, a hash of
the files that step read, and a resume refuses a change to one, naming the file and the step.
Steps still to run are free to change: editing downstream specs and carrying on is the use of it.

A step's files are hashed as the step runs (`note`), not when the run is saved: a file edited in between is not what the
saved results are made of.

Recorded for every step that package.yaml lists by name: models/<step>.yaml. For a model step: its spec, every spec that
one names (its logsums, its sample, the models of its members) and the files they name (coefficients, a table of
probabilities or of alternatives), and the Python modules it names (prepare: python, then:). Of a coefficients CSV it is
the numbers that are hashed, and not how or where they are written (`digest_of`). For a python step: its
module. For every step: the files its settings name, and a hash of the settings, which project.yaml's steps: may change.
For a step whose code runs the models of other steps: what is recorded for those steps too.
Recorded apart: in state.project the settings of the whole run (seed, method, options, inputs:, skims:). Not recorded:
what is in the input data. A skim store that is not the one the run read is warned about, and so are the skim versions
a run wrote that are gone or differ (core.saved.run_state).

What the tables' declarations say (entities.yaml, or entities: of a package.yaml) is recorded for each step as it reads
them, from what `describe` notes of the step (core.packages.step_dependencies): any package may declare a column that a step of
another reads. The same goes for constants (constants.yaml, c.name), those that the step's models read and those in the
formulas of the derived columns it reads: by value, so an edit to one marks only the steps that read it. A step whose
code may read any table (a prepare: python: function, the models of other steps) is recorded with all of them. Of a run
that carries on from a checkpoint, the steps before it keep what they were recorded with. A run that choicegraph 0.2.0
saved has no state.tables, in state.declared the hash of each entities.yaml (`ByFile`), and of a step that runs the
models of other steps its own files alone (`as_kept`). A run carried on from its checkpoint has no state.tables of the
steps before that either, unless nothing they read was edited.

    run.json state.reads    {"<package>.<step label>": {"<file>": "<sha256>"}}  (every step the run ran), "numbers <sha256>" of
                            the numbers in a coefficients CSV
    run.json state.settings {"<package>.<step label>": "<sha256>"}
    run.json state.project  {"<setting>": "<value>", or null when the command gave it (--seed, --option)}
    run.json state.constants {"steps": {"<package>.<step label>": {"<name>": "<sha256>"}}, "declared": {"<name>": "<sha256>"}}
    run.json state.tables   {"<package>.<step label>": {"<table>": "<hash>"}}  (not checked on resume; read by status)
    run.json state.writes   {"<package>.<step label>": ["<table>.<column>"]}  (read by status)
    run.json state.files    {"<table>": "<sha256>"}: the tables that the models' specs name under files:, as a run starts
    run.json state.draws    {"<table>.<column>": "<normal or uniform> <name>"}
    run.json state.plan     the run plan: the step ids (package.label) in order, and each loop's first and last step

More are read by `compare` and `study` alone, which put two runs side by side, with state.constants declared, the
constants in the formulas of any table:

    run.json state.declared   {"<table>": "<hash>"}: all that is declared of each table
    run.json state.changed    ["<package>/<coefficients file>"]: those whose rows the run's scenario changes
    run.json state.own_settings {"<package>.<step label>": "<sha256>"}: state.settings of a step whose shadow prices the run's
                              scenario finds another way, as the project alone has it
    run.json state.methods    {"<package>.<step label>": "<method>", or null for none}: how each model of zones with a
                              shadow_pricing: block found its shadow prices
    run.json state.summaries  "<sha256>" of what the summaries say, and of the Python of those that are functions
"""

from __future__ import annotations

import hashlib
import warnings
from collections.abc import Collection, Iterable, Mapping
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from ..._yaml import read_yaml
from ...errors import SpecError
from ...skimstore import is_store
from ...spec_expressions import CONSTANT_PREFIX
from ..choices import coefficient_changes
from ..choices.entity_shadow_prices import EntityShadowPrice
from ..choices.skip_households import OPTION as SKIP_OPTION
from ..packages import run_order
from ..packages.declarations import StepDecl
from ..packages.run_order import label_in, package_of
from ..packages.step_changes import PRICES
from ..packages.step_dependencies import ALL, Touched, node_id, stored
from ..reporting.text_format import and_
from ..settings import scenario_specs
from ..settings.options import KERNELS_OPTION, MARGIN_OPTION, REASONS_OPTION, STATE_OPTION
from ..steps.steps import ModelStep, models_run
from ..tables import table_formulas as cexpr
from ..world.skim_catalog import INPUTS_OPTION, SKIMS_OPTION, held_skims, store_folders
from ..world.spec_tables import model_files, read_model_files

if TYPE_CHECKING:
    from ..choices.models import Models
    from ..packages.declarations import PackageDecl
    from ..project import Project
    from ..settings.project_settings import ProjectDecl


NOT_SET, HASH, NUMBERS = "not set", "sha256 ", "numbers "
CHANGED, GONE, NEW = "changed", "is gone", "is new"  # what files_changed says of a file
FROM_START = "A run reads its tables as it starts: run the project from its start"


def sha256_of(path: Path) -> str:
    """The hash of a file, whatever its line ends: git gives the files of a project other ones on Windows."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def digest_of(path: Path, numbers: bool) -> str:
    """The hash of what a step reads in a file. numbers: it is a coefficients CSV, of which the numbers count and not how they
    are written: a project and a scenario may give the same one in the CSV beside the model or under a coefficients: of
    their own."""
    if numbers:
        with suppress(SpecError):  # one that does not read is told by whoever loads it
            return f"{NUMBERS}{coefficient_changes.digest(path)}"
    return sha256_of(path)


def declared(models: Models, step: Touched | None = None) -> tuple[dict[str, str], dict[str, str]]:
    """What the project declares, in whichever file, of the columns that a step reads and of all that they are worked
    out from: {table: a hash}, which another formula, link or draw changes and a comment, a unit or a check does not.
    And the constants that the formulas read, {name: hash}. Of every table when no step is given, or nobody can say
    what the step's code reads."""
    decl, have = models.declarations, models.decl.constants
    reads = {(table, ALL) for table in decl.entities} if step is None or step.any_table else step.reads | step.pointed
    pairs = {(table, column) for table, column in reads if table in decl.entities}
    for table in [table for table, column in pairs if column == ALL]:
        links = [link.name for link in decl.links.values() if link.source == table]
        e = decl.entities[table]
        pairs |= {(table, c) for c in (*e.attrs, *e.derived, *links) if c not in e.of_groups}
    said: dict[str, list[str]] = {}
    names: set[str] = set()
    for table, column in sorted(stored(decl, pairs)):
        entity = decl.entities.get(table)
        if entity is None:  # a skim
            continue
        lines = said.setdefault(table, [f"{entity.key} {entity.weight}"])
        link, own = decl.link(table, column), entity.attrs.get(column)
        if column in entity.derived:
            lines.append(f"{column}: {cexpr.one_line(entity.derived[column])}")
            names |= cexpr.constants_read(cexpr.parse(entity.derived[column]))
        elif link is not None:
            lines.append(f"{column}: {link.target} {link.many}")
        elif own is not None and own.draw is not None:
            lines.append(f"{column}: {own.draw}")
        elif (table, ALL) in pairs:  # one more column is one more that the step is given
            lines.append(column)
    hashes = {table: hashlib.sha256("\n".join(lines).encode()).hexdigest()[:12] for table, lines in said.items()}
    return hashes, {n: have.digest(n) for n in sorted(names) if n in have}


def constants_now(models: Models) -> dict[str, str]:
    """Every constant of the project, {name: hash}."""
    have = models.decl.constants
    return {n: have.digest(n) for n in have}


def settings_of(decl: ProjectDecl, given: Collection[str] = ()) -> dict[str, str | None]:
    """The settings that decide a whole run, as the project's files give them (project.yaml, local.yaml, the scenario).
    `given`: those that the command gave instead (--seed, --option), None here: the run keeps them. Left out is where
    this machine has the files and what a run keeps. What is long, and the Python that reads the data in, is a hash."""
    machine = {INPUTS_OPTION, SKIMS_OPTION, KERNELS_OPTION, REASONS_OPTION, STATE_OPTION, MARGIN_OPTION}
    out: dict[str, str | None] = {"method": decl.method, "seed": str(decl.seed), "data": str(decl.data)}
    out[SKIP_OPTION] = str(decl.skip_failed_households)
    out |= {k: str(v) for k, v in decl.options.items() if k not in machine}
    out |= {k: None for k in given if k not in machine}
    out |= {f"inputs: {table}": _hash(str(_in_order(asdict(entry))).encode()) for table, entry in decl.inputs.items()}
    for code in filter(None, (decl.data, *(entry.python for entry in decl.inputs.values()))):
        path = decl.adapter_root(code) / code.partition(":")[0]
        if path.is_file():
            out[path.name] = f"{HASH}{sha256_of(path)}"
    return {**out, **times_of(decl, decl.options), "skims:": _hash(str(decl.skims).encode())}


TIMES = "skims: times:"


def times_of(decl: ProjectDecl, options: dict) -> dict[str, str | None]:
    """The setting that says what the run's skims are read times, by the skims' names and not by the patterns that a file
    has for them: two files may say the same in other words. None while their store is not made, as nobody can say then."""
    if decl.scaling is None:
        return {}
    folders = store_folders(decl.skims, decl.root, options)
    if not all(map(is_store, folders)):
        return {TIMES: None}
    said = decl.scaling.said(held_skims(folders))
    return {TIMES: said} if said else {}


def _in_order(value: object) -> object:
    """A setting with the keys of its mappings in one order, whichever a file has them in."""
    if isinstance(value, dict):
        return {k: _in_order(value[k]) for k in sorted(value, key=str)}
    return [_in_order(v) for v in value] if isinstance(value, list) else value


def _hash(content: bytes) -> str:
    return f"{HASH}{hashlib.sha256(content).hexdigest()}"


def settings_changed(saved: dict[str, str | None] | None, decl: ProjectDecl) -> list[str]:
    """What the project's files say otherwise now for a whole run, in words, as `seed 0, now 7`. saved: None for a run
    from before these were kept."""
    if saved is None:
        return []
    now = settings_of(decl)
    out = []
    for k in {**saved, **now}:
        was, is_ = saved.get(k, NOT_SET), now.get(k, NOT_SET)
        if was is not None and is_ is not None and was != is_:  # None: the command gave it, or nobody can say
            out.append(k if HASH in f"{was}{is_}" else f"{k} {was}, now {is_}")
    return out


def constants_changed(saved: dict[str, str], now: dict[str, str]) -> str:
    """`c.name` of the first constant whose value is not the one a step ran with, or a constant it read that the
    project no longer has; empty when none."""
    for name, digest in saved.items():
        if now.get(name) != digest:
            return f"{CONSTANT_PREFIX}{name}"
    return ""


def hashes(files: dict[str, tuple[str, str]]) -> dict[str, str]:
    """{table: the hash of its file} of what `model_files` finds."""
    return {table: sha256_of(Path(path)) for table, (path, _) in files.items()}


def file_tables_changed(saved: dict, steps: Iterable[StepDecl]) -> dict[str, Path]:
    """{table: its file} of the tables that a spec names under files: and whose file is not as the run read it. steps: those
    of the run now. A step may read such a table and not name the file, as a python step does."""
    models = [(Path(s.target).name, s.load()) for s in steps if isinstance(s, ModelStep)]
    was, files = saved.get("files", {}), model_files(models)
    return {t: Path(files[t][0]) for t, digest in hashes(files).items() if was.get(t, digest) != digest}


def tables_changed(saved: dict[str, str] | None, now: dict[str, str]) -> list[str]:
    """The tables of which something else is declared than what a step ran with (`declared`), or that it did not read.
    saved: None for a run from before this was kept."""
    return [] if saved is None else [t for t in sorted({*saved, *now}) if saved.get(t) != now.get(t)]


class ByFile(NamedTuple):
    """What a run of choicegraph 0.2.0 kept of the declarations, where one of today keeps what each step read of them."""

    files: dict[str, str]  # each entities.yaml: its hash
    constants: dict[str, str]  # those that the formulas of any table read: a hash of the value

    def edited(self, models: Models) -> set[str]:
        """The packages of which an entities.yaml is not one that the run read, or is gone. By content: a project that
        this one extends may lie in another folder now."""
        packages = models.declarations.packages
        now = {(name, f): sha256_of(f) for name, pkg in packages.items() for f in pkg.entity_files()}
        read, left = set(self.files.values()), set(now.values())
        shown = {shown_as(models, f.resolve()) for _, f in now}
        gone = {Path(f).parent.name for f, digest in self.files.items() if digest not in left and f not in shown}
        return {name for (name, _), digest in now.items() if digest not in read} | (gone & packages.keys())

    def changed(self, edited: set[str], models: Models, step: StepDecl, touched: Touched) -> str:
        """The first of the `edited` entities.yaml that the step may read something of: its package's own, or one that
        declares a table it reads."""
        tables, packages = declared(models, touched)[0].keys(), models.declarations.packages
        may = [name for name in sorted(edited) if step.package == name or packages[name].entities.keys() & tables]
        return f"{may[0]}/entities.yaml" if may else ""

    def same(self, models: Models) -> bool:
        """Whether nothing that the run kept of the declarations is edited."""
        return not self.edited(models) and not constants_changed(self.constants, constants_now(models))


def in_package_yaml(models: Models) -> list[str]:
    """Each package.yaml that declares tables under its own entities:, of which 0.2.0 kept nothing, as <package>/package.yaml."""
    files = {name: pkg.find("package.yaml") for name, pkg in models.declarations.packages.items()}
    return [f"{name}/package.yaml" for name, f in files.items() if f and "entities" in (read_yaml(f) or {})]


def by_file(saved: dict) -> ByFile | None:
    """None for a run that keeps what each step read (state.tables), and for one from before either was kept."""
    if "tables" in saved or "declared" not in saved:
        return None
    return ByFile(saved["declared"], (saved.get("constants") or {}).get("declared", {}))


def files_changed(saved: dict[str, str], now: dict[str, str]) -> tuple[str, str]:
    """The first file, as it is named now, that is not what a step ran with, and what happened to it: CHANGED, GONE or
    NEW; two empty strings when the files are the same. A file that is read from another folder now, as after
    `choicegraph copy`, is compared with the one of its name that the step no longer reads."""
    new = [f for f in now if f not in saved]
    for f, digest in saved.items():
        at = f
        if f not in now:
            moved = [g for g in new if Path(g).name == Path(f).name]
            if not moved:
                return f, GONE
            at = min(moved, key=lambda g: now[g] != digest)  # the one with the same content first
            new.remove(at)
        if now[at] != digest:
            return at, CHANGED
    return (new[0], NEW) if new else ("", "")


class Made(NamedTuple):
    """What a step is made of, by hash, and what it wrote."""

    reads: dict[str, str]  # its files
    settings: str
    constants: dict[str, str]
    # what is declared of the columns it reads, by table, and the columns it writes: known when a run is saved (`_complete`)
    tables: dict[str, str] | None = None
    writes: tuple[str, ...] = ()
    # choicegraph 0.2.0 ran it, which kept its own files, settings and constants, and no tables (`as_kept`): so it stays in
    # a run that carries on from a checkpoint of 0.2.0, unless today's are known to be the same (`_now_known`)
    early: bool = False


def made_of(models: Models, step: StepDecl, others: Iterable[StepDecl] | None = None) -> Made:
    """What the step is made of as its files are now, with the models of other steps that its code runs (`others`)."""
    others = models_run(models, step) if others is None else others
    files = dict.fromkeys(p for s in (step, *others) for p in s.files(models))
    numbers = {p for s in (step, *others) for p in s.coefficients(models)}
    constants = {name: digest for s in (step, *others) for name, digest in s.constants(models).items()}
    # who chooses in those models, which project.yaml's steps: may change too
    settings = "\n".join([step.settings(), *(str(s.options["filter"]) for s in others if "filter" in s.options)])
    return Made({shown_as(models, p): digest_of(p, p in numbers) for p in files if p.exists()}, settings, constants)


def as_kept(models: Models, step: StepDecl, ran: dict[str, Made]) -> tuple[Made, Made, bool]:
    """What the step was made of when it ran and what it is made of now, each as far as the run kept it (`ran`, of
    `noted`), and whether it runs a model that nothing was kept of.

    A run of choicegraph 0.2.0 kept the files of a model for the model's own step alone. A step that runs the model is
    compared on those too, unless the model's step had not run yet."""
    was = ran[run_order.step_id(step)]
    if not was.early:
        return was, made_of(models, step), False
    others = [s for s in models_run(models, step) if s is not step]
    kept = [s for s in others if run_order.step_id(s) in ran and ran[run_order.step_id(s)].early]
    before = [was, *(ran[run_order.step_id(s)] for s in kept)]
    after = [made_of(models, s, ()) for s in (step, *kept)]
    return _together(before), _together(after), len(kept) < len(others)


def unkept_constants(models: Models, step: StepDecl, was: Made, formulas: Iterable[str] = ()) -> set[str]:
    """The constants that a step reads and that a run of 0.2.0 kept nothing of: those that its Python reads.
    formulas: those in the formulas of the tables, where the run kept them (`ByFile`)."""
    return step.constants(models).keys() - {*was.constants, *formulas}


def _now_known(models: Models, saved: dict, ran: dict[str, Made]) -> dict[str, Made]:
    """What the steps before a checkpoint of 0.2.0 are made of now, for a run that carries on from it to keep: of those that
    `check` has found as they were, when nothing else that they read is edited, as far as the checkpoint can show all of it."""
    kept = by_file(saved)
    if kept is None or in_package_yaml(models) or not kept.same(models):
        return {}
    steps = {run_order.step_id(s): s for pkg in models.declarations.packages.values() for s in pkg.steps}
    return {
        key: made_of(models, steps[key])
        for key, was in ran.items()
        if key in steps
        and not unkept_constants(models, steps[key], was, kept.constants)
        and not as_kept(models, steps[key], ran)[2]
    }


def _together(steps: list[Made]) -> Made:
    reads = {f: digest for m in steps for f, digest in m.reads.items()}
    constants = {name: digest for m in steps for name, digest in m.constants.items()}
    return Made(reads, "\n".join(m.settings for m in steps), constants, early=True)


def note(project: Project, step: StepDecl) -> None:
    """Keep what the step is made of when it first runs, for every save after it (`record`)."""
    key = f"{step.package}.{step.label}"
    if key in project._made:
        return
    made = made_of(project._models, step)
    for before in project._made.values():  # a package keeps the Python file it read first (PackageDecl.module)
        made.reads.update({f: was for f, was in before.reads.items() if f in made.reads and f.endswith(".py")})
    project._made[key] = made


def _complete(project: Project) -> None:
    """Add to what `note` kept of each step what is declared of the columns it reads, with the constants of their
    formulas, and what it writes. A step that ran before the checkpoint that this run carries on from has them already."""
    packages = project.declarations.packages
    keys = {node_id(name, i): run_order.step_id(s) for name, pkg in packages.items() for i, s in enumerate(pkg.steps)}
    graph = project._described()
    for touched in () if graph is None else graph.touched:
        key = keys.get(touched.step, "")
        made = project._made.get(key)
        if made is not None and made.tables is None and not made.early:
            tables, constants = declared(project._models, touched)
            writes = tuple(sorted(f"{where}.{name}" for where, name in touched.writes))
            project._made[key] = made._replace(constants={**made.constants, **constants}, tables=tables, writes=writes)


def noted(saved: dict) -> dict[str, Made]:
    """What `note` and `_complete` kept of the steps of a saved run."""
    settings, constants = saved.get("settings", {}), saved.get("constants", {}).get("steps", {})
    tables, writes = saved.get("tables", {}), saved.get("writes", {})
    return {
        k: Made(
            files, settings.get(k, ""), constants.get(k, {}), tables.get(k), tuple(writes.get(k, ())), k not in tables
        )
        for k, files in saved.get("reads", {}).items()
    }


def _steps_run(project: Project) -> list[str]:
    """Every step the project has run before its stop, as "<package>.<label>".
    A project that is not stopped (a finished run) has run every step of the packages it ran."""
    packages = project.declarations.packages
    if project._upto is None:
        steps = [(name, i) for name, i in project.plan.steps if name in project._ran]
    else:
        steps = project.plan.steps[: project._upto[0]]
    return [f"{name}.{packages[name].steps[i].label}" for name, i in steps]


def record(project: Project) -> dict:
    """What a checkpoint keeps of the files its steps read (see the module's note)."""
    if project._upto is None and not any(name in project._ran for name in project.plan.packages):
        return {}  # nothing has run
    _complete(project)
    tables, constants = declared(project._models)
    made = {key: project._made[key] for key in _steps_run(project) if key in project._made}
    return {
        "reads": {key: m.reads for key, m in made.items()},
        "settings": {key: m.settings for key, m in made.items()},
        "project": _settings(project),
        "constants": {"steps": {key: m.constants for key, m in made.items()}, "declared": constants},
        "tables": {key: m.tables for key, m in made.items() if not m.early},
        "writes": {key: m.writes for key, m in made.items() if not m.early},
        "plan": run_order.saved(project.declarations, project.plan),
        "declared": tables,
        "files": project._files,
        "draws": _draws(project),
        "changed": changed_by_scenario(project.decl, project.declarations.packages),
        "own_settings": _own_settings(project, made),
        "methods": {
            key: method
            for key, step in (
                (f"{p.name}.{s.label}", s) for p in project.declarations.packages.values() for s in p.steps
            )
            if key in made and (method := price_method(step)) != ""
        },
        "summaries": summaries_digest(project.declarations.packages.values()),
    }


def _settings(project: Project) -> dict[str, str | None]:
    """The settings that decided the run, with what the skims were read times: their store may be made during the run."""
    times = times_of(project.decl, project.options)
    if times.get(TIMES, "") is None:  # the store is gone since: as it was
        return project.settings
    return {**{k: v for k, v in project.settings.items() if k != TIMES}, **times}


def price_method(step: StepDecl) -> str | None:
    """How the step finds the shadow prices of its zones: its method, or None for a spec that says what they fit while the
    step finds none. "" for a step that has nothing to do with them."""
    block = getattr(step.load(), "shadow_pricing", None) if isinstance(step, ModelStep) else None
    if block is None or isinstance(block, EntityShadowPrice):
        return ""
    return (step.options.get(PRICES) or {}).get("method")


def _own_settings(project: Project, made: Mapping[str, Made]) -> dict[str, str]:
    """state.own_settings of a run."""
    scenario, out = project.decl.scenario, {}
    for key in scenario.steps if scenario is not None else ():
        if key in made:
            package, label = package_of(key), label_in(key)
            own = next(s for s in project.decl.without_scenario().load_package(package).steps if s.label == label)
            out[key] = "\n".join([own.settings(), *made[key].settings.split("\n")[1:]])
    return out


def changed_by_scenario(decl: ProjectDecl, packages: Mapping[str, PackageDecl]) -> list[str]:
    """The coefficients files whose rows the scenario changes, one of another model too when it changes its logsum, and the specs
    and CSVs that it has of its own: state.changed of a run of it."""
    if decl.scenario is None or not decl.scenario.changes_models:
        return []
    its = [Path(rel) for rel in scenario_specs.files_of(decl.scenario)]
    out = []
    for name, pkg in packages.items():
        own = decl.without_scenario().load_package(name)
        mine = [f.relative_to(name) for f in its if f.parts[0] == name]
        for rel in dict.fromkeys([*pkg.changed, *mine]):
            before, now = (p.changed.get(rel) or p.find(rel) for p in (own, pkg))
            numbers = rel.suffix == ".csv"
            if before is None or now is None or digest_of(before, numbers) != digest_of(now, numbers):
                out.append(f"{name}/{rel.as_posix()}")
    return out


def summaries_digest(packages: Iterable[PackageDecl]) -> str:
    """What the packages' summaries say, and the Python files of those that are functions: `choicegraph status` tells what
    changes a choice, and a summary changes none."""
    said = hashlib.sha256()
    for pkg in packages:
        for summary in pkg.summaries.values():
            said.update(repr(summary).encode())
            if summary.function is not None:
                file = pkg.find(f"{summary.function.rpartition('.')[0]}.py")
                said.update(b"" if file is None else file.read_bytes())
    return said.hexdigest()[:12]


def shown_as(models: Models, path: Path) -> str:
    """A file as the messages and the record name it: relative to the project folder when it is in it. A coefficients
    file with rows changed by project.yaml's coefficients: is named as the package file it stands for, which it is in a
    saved run's config/."""
    for pkg in models.declarations.packages.values():
        for rel, file in pkg.changed.items():
            if file == path:
                return f"packages/{pkg.name}/{rel.as_posix()}"
    try:
        return path.relative_to(models.decl.config.resolve()).as_posix()
    except ValueError:
        return str(path)


def check(project: Project, saved: dict, folder: Path) -> None:
    """Refuse to carry on when what a saved step read has changed, or the steps before the stop
    are not those the checkpoint holds. Raises SpecError naming each file and step; other skims are a warning."""
    if not saved or "plan" not in saved:
        raise SpecError(f"cannot resume {folder}: it was saved before runs recorded their plan; run it again")
    upto = project._upto[0] if project._upto is not None else len(project.plan)
    why = run_order.compare(saved["plan"], run_order.saved(project.declarations, project.plan), upto)
    if why:
        raise SpecError(
            f"cannot resume {folder}: the steps before the checkpoint changed: {why}. "
            "Run from the start, or put the steps back"
        )
    problems: dict[str, list[tuple[str, str]]] = {}
    models = project._models
    changed_rows = {shown_as(models, f): f for p in project.declarations.packages.values() for f in p.changed.values()}
    for step_key, files in saved["reads"].items():
        for shown, digest in files.items():
            path = changed_rows.get(shown) or (
                Path(shown) if Path(shown).is_absolute() else project.decl.config.resolve() / shown
            )
            if not path.exists():
                problems.setdefault(shown, []).append((step_key, GONE))
            elif digest_of(path, digest.startswith(NUMBERS)) != digest:
                problems.setdefault(shown, []).append((step_key, CHANGED))
    ran, constants_as_now = noted(saved), constants_now(models)
    packages = project.declarations.packages
    tables = {} if problems else file_tables_changed(saved, [packages[p].steps[i] for p, i in project.plan.steps])
    for step_key in saved["reads"] if not problems else ():
        # (only when the files are as they were: a changed file may no longer compile)
        package, label = package_of(step_key), label_in(step_key)
        pkg = project.declarations.packages.get(package)
        step = next((s for s in pkg.steps if s.label == label), None) if pkg is not None else None
        if step is None:
            continue
        # the files are as they were, but the step may read others now: the project's own copy, or changed rows
        was, now, _ = as_kept(models, step, ran)
        shown, what = files_changed(was.reads, now.reads)
        if what:
            problems.setdefault(shown, []).append((step_key, what))
        changed = constants_changed(was.constants, constants_as_now)
        if changed:
            problems.setdefault(f"constants.yaml {changed}", []).append((step_key, CHANGED))
        for table in tables.keys() & (was.tables or {}).keys():
            problems.setdefault(shown_as(models, tables[table]), []).append((step_key, CHANGED))
        if not what and "settings" in saved and was.settings != now.settings:
            problems.setdefault(f"steps: {step.label} (its settings)", []).append((step_key, CHANGED))
    scenario = project.decl.scenario.ref if project.decl.scenario else None
    now_decl = type(project.decl).load(project.decl.root, project.decl.config, project.decl.flow, scenario)
    settings = settings_changed(saved.get("project"), now_decl)  # (project.decl has the checkpoint's own seed)
    if problems or settings:
        lines = [f"for the whole run: {told}" for told in settings]
        for shown, hits in problems.items():
            what = hits[0][1]
            steps = ", ".join(k for k, _ in hits[:3])
            more = f" and {len(hits) - 3} more" if len(hits) > 3 else ""
            lines.append(f"{shown} {what}, read by {steps}{more}")
        raise SpecError(
            f"cannot resume {folder}: what steps the checkpoint already ran read has changed:\n  "
            + "\n  ".join(lines)
            + "\nRun from an earlier checkpoint, or put it back. Files only later steps read may change."
        )
    if saved.get("skims") not in (None, project.world.skim_catalog.digest()):
        warnings.warn(
            f"{folder}: the skim store is not the one that the steps before the checkpoint read (it was changed or made "
            "again), so the steps after it may read other skims",
            stacklevel=4,  # who called resume
        )
    project._made.update(_now_known(models, saved, ran))


def check_tables(project: Project, had: Collection[str], saved: dict, folder: Path) -> None:
    """Refuse to carry on when the project declares a table, a column or a random draw that the tables of the checkpoint do
    not have so: they are read from the inputs, and drawn, as a run starts. Of a package that the project's run: has got
    since, all that it declares; of the others, what a step reads before one writes it. had: the packages the run had."""
    new = [project.declarations.packages[name] for name in project.packages if name not in had]
    rows, links = project.world._rows, project.world._links
    made = {table for t in project.graph.touched for table, column in t.writes if column == ALL}
    lacks = []
    for pkg in new:
        lacks += [table for table in pkg.entities if table not in rows and table not in made]
        lacks += [f"{t}.{c}" for t, e in pkg.entities.items() if t in rows for c in e.attrs if c not in rows[t].columns]
        for link in pkg.links.values():
            if link.source in rows and link.id not in links and link.name not in rows[link.source].columns:
                lacks.append(link.id)
    if lacks:
        raise SpecError(
            f"cannot resume {folder}: it has no {', '.join(dict.fromkeys(lacks))}, which "
            f"{and_([pkg.name for pkg in new])}, new in the project's run:, declare{'s' * (len(new) == 1)}. {FROM_START}"
        )
    needs = [n for n in project.graph.needs if n.entity in rows and n.column not in rows[n.entity].columns]
    if needs:
        raise SpecError(
            f"cannot resume {folder}: it has no {', '.join(n.name for n in needs)}, new in the project, which "
            f"{needs[0].first} reads. {FROM_START}"
        )
    was, now = saved.get("draws"), _draws(project)
    if was is None:  # a run from before these were kept
        return
    filled = [table for table, df in rows.items() if df.height]
    changed = [n for n in sorted({*was, *now}) if n.partition(".")[0] in filled and was.get(n) != now.get(n)]
    if changed:
        raise SpecError(f"cannot resume {folder}: the draw: of {and_(changed)} changed. {FROM_START}")


def _draws(project: Project) -> dict[str, str]:
    """{"<table>.<column>": what its draw: says}."""
    tables = project.declarations.entities.items()
    return {f"{t}.{name}": " ".join(c.draw) for t, e in tables for name, c in e.attrs.items() if c.draw is not None}


def read_files_again(project: Project, saved: dict) -> None:
    """Read the tables that the models' specs name under files: as those files are now, for the steps still to run: a change
    to one that a step before the checkpoint read is refused (`check`). Not one that a step has written to."""
    written = {name.partition(".")[0] for names in saved.get("writes", {}).values() for name in names}
    files = {table: file for table, file in model_files(project._specs()).items() if table not in written}
    for table in files:
        project.world._rows.pop(table, None)
    read_model_files(project.world, files, whole=set(project.packages) == set(project.decl.packages))
    project._files = {**project._files, **hashes(files)}
