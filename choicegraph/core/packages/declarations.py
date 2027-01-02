"""Declarations: what a package says exists, before any data is loaded.

`core.steps.package_files.load_package` makes a `PackageDecl` of a package's files, and `Declarations` holds those of a
project as one: its tables (`EntityDecl`), their links, its steps (`StepDecl`, whose types are in core.steps.steps) and
the measures that its packages publish.

A link is named after the thing it points to (building, home_zone, participants for a link to many rows), so paths
read as nouns: firm.building.parcel.zone_id. A name only has to be unique within
its own entity: persons and vehicles can each have a household link. Elsewhere a
link is called by its entity and name, persons.household (LinkDecl.id).

The core knows nothing about households or tours. Several packages may
declare the same entity: the keys must agree and the attributes are united,
so travel can declare the persons it needs and another package can add attributes.
"""

from __future__ import annotations

import ast
import hashlib
import json
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, ClassVar, cast

from ..._closest_name import near
from ...compact_columns import WEIGHT
from ...errors import SpecError, not_imported
from ...group_values import OwnNumbers
from ...spec import ChoiceModel
from ...spec_files import file_names
from ...yaml_lines import key_lines, shown
from ..tables import table_formulas as cexpr
from ..tables.matrices import OD_MATRICES
from ..tables.summaries import Summary
from ..tables.targets import Target
from .block_phases import InBlocks, Meets
from .columns import CheckDecl, ColumnDecl, merge
from .project_python import constants_read, leaves, load_file
from .reads_and_writes import Contract, parse
from .step_changes import Place, also

if TYPE_CHECKING:
    from ..choices.choice import ChoiceResult
    from ..choices.models import Models
    from ..project import Project
    from ..steps.step_checks import StepChecks
    from ..steps.step_context import StepContext
    from ..steps.steps import ModelStep
    from ..tables.constants import Constants

HOUSEHOLDS = "households"  # the entity a run in blocks divides, and a skipped household ends
PERSONS = "persons"  # its members, whom a sample of households never leaves out


@dataclass
class EntityDecl:
    name: str
    key: str
    attrs: dict[str, ColumnDecl] = field(default_factory=dict)  # stored columns -> what they hold
    derived: dict[str, str] = field(default_factory=dict)  # name -> expression or link path
    weight: bool = False  # True: inputs must carry a weight; otherwise weight = 1
    alias: str | None = None  # namespace in specs (persons -> person)
    packages: list[str] = field(default_factory=list)
    checks: list[CheckDecl] = field(default_factory=list)  # formulas every loaded row should meet
    not_imported: list[str] = field(default_factory=list)  # rows of ActivitySim's annotate files that are left to write
    # the derived columns that hold the numbers of the scenario's groups (core.settings.groups): no table written has them
    of_groups: set[str] = field(default_factory=set)

    @property
    def columns(self) -> list[str]:
        return [self.key, *self.attrs, WEIGHT]


@dataclass
class LinkDecl:
    name: str
    source: str  # from entity
    target: str  # to entity
    many: bool = False  # a source can hold several targets at once
    packages: list[str] = field(default_factory=list)
    back: str | None = None  # name of the reverse rows, seen from the target (members)
    missing: bool = False  # rows of the inputs may leave it empty

    @property
    def id(self) -> str:
        """The link's full name, unique in a project: persons.household."""
        return f"{self.source}.{self.name}"


@dataclass
class StepDecl:
    """A step a package lists: what its types (core.steps.steps) have in common."""

    has_spec: ClassVar[bool] = False  # whether it runs a spec, its target (core.steps.steps.ModelStep)
    writes_skims: ClassVar[bool] = False  # whether skims.NAME may be under its writes:

    package: str
    target: str  # spec path (model), module.function (python) or the matrices' name (od_matrices)
    options: dict = field(default_factory=dict)
    file: str | None = None  # the file that holds its settings: models/<step>.yaml, or package.yaml
    line: int | None = None  # its line there
    # where its with: and shadow_pricing: are written, nearest first, when steps: of a project.yaml changes them
    changed: tuple[Place, ...] = ()
    stage: str = ""  # the stage it belongs to
    folder: str = ""  # the package's folder its settings' file names start from: "models/" for models/<step>.yaml
    folders: tuple[Path, ...] = ()  # where the package's files are looked up, nearest first: its spec's files too
    own: OwnNumbers | None = None  # what the scenario's groups read of their own (core.settings.groups)

    @property
    def at(self) -> str:
        """file:line of the step's settings, for messages."""
        return f"{shown(self.file)}:{self.line}" if self.file and self.line else ""

    def mistake(self, text: str) -> str:
        """What is wrong with its settings, with the place in front that a message then shows in place of `at`."""
        return f"{self.changed[0]}: {text}{also(self.changed)}" if self.changed else text

    @property
    def label(self) -> str:
        """What the step goes by in its package."""
        return self.target.split(".")[-1]

    @property
    def as_column(self) -> tuple[str, str | None] | None:
        """The column that a model step's as: makes of the choice, and the label of the alternative it says yes to where
        as: gives one (as: {no_cars: 0}); None without as:."""
        says = self.options.get("as")
        if says is None:
            return None
        column, label = (says, None) if isinstance(says, str) else next(iter(says.items()))
        return column, None if label is None else str(label)

    def files(self, models: Models) -> list[Path]:
        """The files that make the step what it is, as absolute paths: a change to one makes its results stale."""
        own = Path(self.file) if self.folder and self.file else None  # listed by name: its settings are in its own file
        find = models.declarations.packages[self.package].find
        named = [find(f"{self.folder}{name}") for name in file_names(self.options)]
        return [f.resolve() for f in (self.module(models, self.options.get("then")), own, *named) if f]

    def coefficients(self, models: Models) -> set[Path]:
        """The coefficients CSVs among its `files`: what makes them what they are is their numbers."""
        return set()

    def functions(self) -> list[tuple[str, str]]:
        """The Python functions its file names that are given rows, as module.function, each with the table whose rows its
        second argument holds ('' for one that takes tables by their names, or the step)."""
        return []

    def settings(self) -> str:
        """A hash of what the step is told besides its files: its settings, with the changes project.yaml makes."""
        told = {k: v for k, v in self.options.items() if k not in ("description", "chunk_mb", "blocks")}
        return hashlib.sha256(json.dumps(told, sort_keys=True, default=str).encode()).hexdigest()

    def own_options(self, decl: Declarations) -> dict[str, Any]:
        """The settings under its with:, as its code is given them (step.options)."""
        return self.options.get("with") or {}

    def constants(self, models: Models) -> dict[str, str]:
        """The constants the step reads, {name: a hash of its value}: here, those its own Python reads."""
        have, told = models.decl.constants, {str(v) for v in leaves(self.options)}
        read = [constants_read(f, have.names(), told) for f in self.own_code(models)]
        return {n: have.digest(n) for n in sorted(set().union(*read))}

    def own_code(self, models: Models) -> list[Path]:
        """The package's Python files that hold the step's functions."""
        return [f for f in [self.module(models, self.options.get("then"))] if f is not None]

    def adds(self, decl: Declarations) -> frozenset[str]:
        """The tables it may add rows to."""
        return frozenset()

    def micro_only(self, decl: Declarations) -> str:
        """Why the step needs one choice for each chooser, which a fractional run doesn't make; "" when it does not."""
        return ""

    # a run in blocks (core.parallel.blocks)
    def meets(self, decl: Declarations, partitioned: frozenset[str]) -> Meets:
        """Whether households meet inside the step."""
        return Meets()

    @property
    def blocks(self) -> int | None:
        """How many blocks its blocks: asks for, 1 for every household together; None: as many as the run's."""
        return self.options.get("blocks")

    def in_order(self, project: Project, partitioned: frozenset[str]) -> str:
        """What the step does that depends on the order of the rows, which blocks change ("numbers new rows of tours, ...");
        "" when it does nothing of the kind."""
        return ""

    def in_blocks(self, project: Project, partitioned: frozenset[str], loop: bool) -> InBlocks:
        """What the step does when it comes after the last where households meet. partitioned: the tables that blocks
        divide between them. loop: it is in the loop that runs in passes."""
        return InBlocks()

    def alone(self, project: Project, partitioned: frozenset[str]) -> str:
        """Why the step cannot run on several processes that each hold a share of the households ("reads x, which ...");
        "" when it can."""
        return ""

    def joins(self) -> bool:
        """Whether each block writes a part of the step's files, which the combine phase joins (join_blocks)."""
        return False

    def sum_blocks(self, project: Project, saves: list[Path]) -> None:
        """Add up what the blocks left in their saves, for the steps after them."""

    def join_blocks(self, saves: list[Path], folder: Path, partitioned: frozenset[str]) -> None:
        """Make the run's files of the parts that each block wrote."""

    def contract(self, decl: Declarations, where: str = "") -> tuple[Contract, list[str]]:
        """What its reads: and writes: name, and the problems with the names (empty when they all fit)."""
        reads, writes = (self.options.get(side) or [] for side in ("reads", "writes"))
        return parse(decl, self.package, f"{where} {self.title}", reads, writes, skims=self.writes_skims)

    @property
    def title(self) -> str:
        """The step in a message about what it names."""
        return self.label

    def before(self, checks: StepChecks) -> None:
        """Note the columns the step makes, before any step is described: the others may read them."""
        if "reads" in self.options:  # a python step or a then: hook: the columns it names
            for name in self.options.get("writes") or []:
                table, dot, column = name.partition(".")
                if dot and table in checks.decl.entities:
                    checks.made.setdefault(table, set()).add(column)

    def describe(self, checks: StepChecks) -> None:
        """Draw the step in the graph: its box and its edges, what it reads and writes, and what does not fit."""
        raise NotImplementedError

    def check_settings(self, checks: StepChecks) -> list[str]:
        """What is wrong with the names in its settings, once every step has been described."""
        return []

    def run(self, ctx: StepContext) -> ChoiceResult | None:
        """Do the step: what was chosen, or None when it chooses nothing."""
        raise NotImplementedError

    def module(self, models: Models, function: str | None) -> Path | None:
        """The package's Python file that holds `module.function`."""
        name = (function or "").rpartition(".")[0]
        return models.declarations.packages[self.package].find(f"{name}.py") if name else None


@dataclass
class MeasureDecl:
    package: str
    name: str  # published as package.name
    key: str  # entity the measure is keyed by (zones)
    by: list[str] = field(default_factory=list)  # extra index columns (purpose)

    @property
    def qualified(self) -> str:
        return f"{self.package}.{self.name}"


@dataclass
class PackageDecl:
    name: str
    roots: list[Path]  # folders files are looked up in, first match wins
    entities: dict[str, EntityDecl]
    links: dict[str, LinkDecl]  # by id: persons.household
    steps: list[StepDecl]
    reads: list[str] = field(default_factory=list)
    publishes: dict[str, MeasureDecl] = field(default_factory=dict)
    description: str = ""
    summaries: dict[str, Summary] = field(default_factory=dict)  # models/summaries.yaml, by name
    targets: dict[str, Target] = field(
        default_factory=dict
    )  # its targets:, by the summary's name (core.tables.targets)
    # of those, the ones a project takes from the projects it extends, unchanged (summaries, targets), and its own
    # summaries that replace one of theirs of the same name (core.check.graph leaves out a parent's it cannot work out)
    inherited: frozenset[str] = frozenset()
    inherited_targets: frozenset[str] = frozenset()
    redefined: frozenset[str] = frozenset()
    # a coefficients file, by its path in the package -> the file read in its place (core.settings.coefficient_rows)
    changed: dict[Path, Path] = field(default_factory=dict)
    # a coefficients file that a scenario brings -> the settings files whose changed rows still go over it (its own and those
    # of the scenarios that start from it): the others' were for the file that it stands for
    whole: dict[Path, frozenset[str]] = field(default_factory=dict)
    modules: dict[str, ModuleType] = field(default_factory=dict, repr=False)  # its Python files read so far, by name

    def without(self, names) -> PackageDecl:
        """The package without these summaries and their targets (core.check.graph finds the ones a run cannot work
        out)."""
        if not names or not set(names) & set(self.summaries):
            return self
        return replace(
            self,
            summaries={n: s for n, s in self.summaries.items() if n not in names},
            targets={n: t for n, t in self.targets.items() if n not in names},
        )

    @property
    def models(self) -> list[ModelStep]:
        """Its model steps, in order."""
        return cast("list[ModelStep]", [s for s in self.steps if s.has_spec])

    @property
    def stage_ids(self) -> dict[str, list[int]]:
        """The package's stages in order: stage id -> the indexes of its steps."""
        out: dict[str, list[int]] = {}
        for i, s in enumerate(self.steps):
            out.setdefault(s.stage, []).append(i)
        return out

    @property
    def root(self) -> Path:
        """The first folder: the project's own when it overlays an extension."""
        return self.roots[0]

    def find(self, rel: str | Path) -> Path | None:
        """A file of the package, from the first folder that has it."""
        for r in self.roots:
            p = r / rel
            if p.exists():
                return p
        return None

    def changed_files(self) -> dict[Path, Path]:
        """`changed` by the whole path of the coefficients file."""
        found = {self.find(rel): read for rel, read in self.changed.items()}
        return {own.resolve(): read for own, read in found.items() if own is not None}

    def entity_files(self) -> list[Path]:
        """Every entities.yaml of the package, nearest folder first: each adds to the one below it."""
        return [r / "entities.yaml" for r in self.roots if (r / "entities.yaml").exists()]

    def relative(self, path: str | Path) -> Path:
        """`path` relative to whichever of the package's folders holds it."""
        path = Path(path).resolve()
        for r in self.roots:
            try:
                return path.relative_to(r.resolve())
            except ValueError:
                continue
        raise SpecError(f"package {self.name}: {path} is not in any of its folders")

    def module(self, name: str) -> ModuleType:
        """The Python module of that name in the package's folder. A project keeps the one it read first, so that an edit
        while it runs changes the next run and not half of this one."""
        if name not in self.modules:
            path = self.find(f"{name}.py")
            if path is None:
                raise SpecError(f"package {self.name}: no module {name}.py")
            self.modules[name] = load_file(path, f"{self.name}_{name}")
        return self.modules[name]

    def function(self, dotted: str):
        mod, _, fn = dotted.rpartition(".")
        if not mod:
            raise SpecError(f"package {self.name}: python step {dotted!r} must be module.function")
        module = self.module(mod)
        if not hasattr(module, fn):
            raise SpecError(f"package {self.name}: {mod}.py has no function {fn!r}")
        return getattr(module, fn)


DEFAULT_CHUNK_MB = 512.0  # the memory budget of a model step where project.yaml gives none
# that of a call and of write_tables where chunk_mb: is null, which gives a step one chunk: these are always cut
STREAM_CHUNK_MB = 256.0


def chunk_mb(value, where: str) -> float | None:
    """A memory budget in megabytes: a number above 0, or null for no chunking."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise SpecError(f"{where}: chunk_mb: is a memory budget in megabytes, a number above 0 (or null)")
    return float(value)


def blocks(value, where: str) -> int:
    """How many blocks of households a step runs in: a whole number, 1 for every household together."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise SpecError(
            f"{where}: blocks: is how many blocks of households the step runs in, a whole number from 1 (1: every "
            f"household together), not {value!r}"
        )
    return value


@dataclass
class Declarations:
    """Everything every loaded package declared, merged."""

    packages: dict[str, PackageDecl] = field(default_factory=dict)
    entities: dict[str, EntityDecl] = field(default_factory=dict)
    links: dict[str, LinkDecl] = field(default_factory=dict)  # by id: persons.household
    measures: dict[str, MeasureDecl] = field(default_factory=dict)
    constants: "Constants | None" = None  # the project's (constants.yaml), which c.name reads in every formula
    constants_read: set[str] = field(
        default_factory=set
    )  # names of the constants (c.name) the formulas read, after `check`
    method: str = "eet"  # the project's: how choices are drawn, with explicit error terms or monte_carlo
    own: OwnNumbers | None = (
        None  # what the scenario's groups read of their own, None without groups (core.settings.groups)
    )

    def add(self, pkg: PackageDecl) -> None:
        if pkg.name in self.packages:
            raise SpecError(f"package {pkg.name!r} is loaded twice")
        for other in self.packages.values():
            clash = sorted(set(other.summaries) & set(pkg.summaries))
            if clash:
                raise SpecError(f"summaries {clash} are in both {other.name} and {pkg.name}; names must differ")
        self.packages[pkg.name] = pkg
        for e in pkg.entities.values():
            have = self.entities.get(e.name)
            if have is None:
                self.entities[e.name] = EntityDecl(
                    e.name, e.key, dict(e.attrs), dict(e.derived), e.weight, e.alias, list(e.packages), list(e.checks)
                )
                self.entities[e.name].not_imported += e.not_imported
                continue
            if have.key != e.key:
                raise SpecError(f"entity {e.name!r}: key {e.key!r} in {pkg.name} but {have.key!r} in {have.packages}")
            if e.alias and have.alias and e.alias != have.alias:
                raise SpecError(f"entity {e.name!r}: alias {e.alias!r} in {pkg.name} but {have.alias!r} elsewhere")
            for k, v in e.derived.items():
                if k in have.derived and have.derived[k] != v:
                    raise SpecError(f"entity {e.name!r}: derived {k!r} differs between packages")
            for a, column in e.attrs.items():
                mine = have.attrs.get(a, column)
                have.attrs[a] = merge(mine, column, f"entity {e.name!r}: {a} in {pkg.name} and {have.packages}")
            have.checks += [c for c in e.checks if c not in have.checks]
            have.not_imported += e.not_imported
            have.derived.update(e.derived)
            have.weight = have.weight or e.weight
            have.alias = have.alias or e.alias
            have.packages.append(pkg.name)
        for link in pkg.links.values():
            lhave = self.links.get(link.id)
            if lhave is None:
                self.links[link.id] = LinkDecl(
                    link.name, link.source, link.target, link.many, list(link.packages), link.back, link.missing
                )
            elif (lhave.target, lhave.many) != (link.target, link.many):
                raise SpecError(f"link {link.id!r} is declared differently in {pkg.name} and {lhave.packages}")
            elif link.back and lhave.back and link.back != lhave.back:
                raise SpecError(f"link {link.id!r}: back: is {link.back!r} in {pkg.name} but {lhave.back!r} elsewhere")
            else:
                lhave.back = lhave.back or link.back
                lhave.missing = lhave.missing or link.missing
                lhave.packages.append(pkg.name)
        for m in pkg.publishes.values():
            self.measures[m.qualified] = m

    def labels_of(self, table: str, column: str) -> list[str] | None:
        """The alternatives of the models whose as: writes a column, which are all it can hold; None when it can hold
        others: no model writes it, or a step of the project's own code does."""
        out: dict[str, None] = {}
        for step in (s for p in self.packages.values() for s in p.steps):
            if "then" in step.options or not step.has_spec and "use" not in step.options:
                says = step.contract(self)[0]
                if table in says.rows or column in says.columns.get(table, ()):
                    return None
        for step in (s for p in self.packages.values() for s in p.models):
            if step.as_column == (column, None):
                try:
                    model = step.load()
                except (SpecError, OSError, KeyError, ValueError):
                    return None  # reported where the step is described
                if getattr(model, "choosers", table) != table:
                    continue  # a column of this name in another table
                if not isinstance(model, ChoiceModel) or model.alternatives_from:
                    return None
                out.update(dict.fromkeys(model.alternative_names))
        return list(out) or None

    def check(self, constants=None) -> list[str]:
        """Problems that need no data: dangling links, name clashes, bad derived inputs, and (given the project's
        constants, core.tables.constants.Constants) a formula that reads a constant it does not have. The names of
        the constants the formulas read are left in `constants_read`."""
        from .step_dependencies import loops  # here to avoid an import cycle

        problems = []
        self.constants_read = set()
        backs: dict[tuple[str, str], str] = {}
        for link in self.links.values():
            at = partial(self.place_of, link.source, "links", link.name)  # read when there is a problem
            if link.target not in self.entities:
                problems.append(
                    f"{at()}link {link.id}: entity {link.target!r} is not declared by any loaded package"
                    + near(link.target, self.entities)
                )
            source = self.entities.get(link.source, EntityDecl("", ""))
            if link.name in source.attrs or link.name in source.derived or link.name == source.key:
                problems.append(
                    f"{at()}link {link.id}: clashes with an attribute of {link.source}; "
                    f"name a link after the thing it points to, in a word {link.source} doesn't use"
                )
            if link.back:
                other = backs.setdefault((link.target, link.back), link.id)
                if other != link.id:
                    problems.append(
                        f"{at()}links {other} and {link.id} both name their rows {link.back!r} "
                        f"on {link.target}; give each its own back: name"
                    )
        aliases: dict[str, str] = {}
        for e in self.entities.values():
            if e.alias:
                if e.alias in aliases:
                    problems.append(
                        f"{self.place_of(e.name, 'as')}alias {e.alias!r} is used by {aliases[e.alias]} and {e.name}"
                    )
                aliases[e.alias] = e.name
            if e.not_imported:
                problems.append(
                    f"entities.yaml: {e.name}: {not_imported(e.not_imported)}; write them under derived: there and "
                    "delete not_imported:"
                )
            known = set(e.columns) | set(e.derived) | {link.name for link in self.one_links(e.name)}
            for (
                d
            ) in e.of_groups:  # what is wrong with these is said at the scenario's line (core.settings.groups.check)
                self.constants_read |= cexpr.constants_read(cexpr.parse(e.derived[d]))
            formulas = [(d, src) for d, src in e.derived.items() if d not in e.of_groups]
            formulas += [(f"checks[{i}]", c.that) for i, c in enumerate(e.checks)]
            for d, src in formulas:
                at = partial(
                    self.place_of, e.name, *(("checks", int(d[7:-1])) if d.startswith("checks[") else ("derived", d))
                )
                tree = cexpr.parse(src)
                for name in sorted(cexpr.constants_read(tree)):
                    self.constants_read.add(name)
                    if constants is not None and name not in constants:
                        problems.append(
                            f"{at()}{e.name}.{d}: reads c.{name}, which constants.yaml does not have{constants.near(name)}"
                        )
                if constants is not None and (misused := cexpr.list_misused(tree, constants)):
                    problems.append(f"{at()}{e.name}.{d}: {misused}")
                problems += [f"{at()}{e.name}.{d}: {p}" for p in self.unknown_codes(e.name, tree)]
                problems += [f"{at()}{e.name}.{d}: {p}" for p in self.count_problems(e.name, tree)]
                for n in sorted(cexpr.names(tree)):
                    if n not in known:
                        problems.append(
                            f"{at()}{e.name}.{d}: reads {n!r}, which {e.name} does not declare{near(n, known)}"
                        )
                for p in sorted(cexpr.paths(tree)):
                    if self.resolve_path(e.name, p) is None:
                        problems.append(
                            f"{at()}{e.name}.{d}: link path {p!r} does not resolve{self._broken_at(e.name, p)}"
                        )
        for pkg in self.packages.values():
            for read in pkg.reads:
                if read not in self.measures:
                    problems.append(f"package {pkg.name} reads {read!r}, which no loaded package publishes")
        return problems + loops(self)

    def place_of(self, table: str, *path: str | int) -> str:
        """The start of a message about a key of a table: `entities.yaml:12: `, "" when no file has it (a table of the
        project's code). The project's own file comes first."""
        for pkg in self.packages.values():
            for file in pkg.entity_files():
                line = key_lines(file.read_text(encoding="utf-8")).get(("entities", table, *path))
                if line is not None:
                    return f"{shown(file)}:{line}: "
        return ""

    def _broken_at(self, table: str, path: str) -> str:
        """Which part of a path of links is not there, and the nearest that is."""
        parts = path.split(".")
        for i, part in enumerate(parts):
            if self.resolve_path(table, ".".join(parts[: i + 1])) is None:
                before = parts[:i]
                there = table if not before else (self._link_target(table, before) or table)
                e = self.entities.get(there)
                have = {link.name for link in self.one_links(there)}
                have |= set(e.columns) | set(e.derived) if e is not None and i == len(parts) - 1 else set()
                return f": {there} has no {'link ' if i < len(parts) - 1 else ''}{part!r}{near(part, have)}"
        return ""

    def _link_target(self, table: str, hops: list[str]) -> str | None:
        """The table that a path of links leads to from a table; None where one is not there."""
        for name in hops:
            link = self.link(table, name)
            if link is None or link.many:
                return None
            table = link.target
        return table

    def unknown_codes(self, entity: str, tree: ast.AST) -> list[str]:
        """Comparisons in a formula on `entity` of a column that has codes: with a value
        that is not one of them (ptype == 9)."""
        out = []
        for node, value in cexpr.compared(tree):
            path = ast.unparse(node)
            hops = self.resolve_path(entity, path)
            if hops is not None:
                out += self.code_problem(hops[0][-1].target if hops[0] else entity, hops[1], value, path)
        for agg in cexpr.aggregates(tree):
            assert isinstance(agg.args[0], ast.Name)
            try:
                _, related = self.rows_of(entity, agg.args[0].id)
            except SpecError:  # reported where the rows are looked up
                continue
            for arg in agg.args[1:]:
                out += self.unknown_codes(related, arg)
        return out

    def count_problems(self, entity: str, tree: ast.AST, made: dict[str, set[str]] | None = None) -> list[str]:
        """What is wrong with the counts and sums of other rows in a formula on `entity`: rows that no link leads to, and
        columns those rows do not have. made: columns that steps make, by table."""
        out = []
        for agg in cexpr.aggregates(tree):
            rows = agg.args[0]
            assert isinstance(rows, ast.Name)
            try:
                _, related = self.rows_of(entity, rows.id)
            except SpecError as exc:
                out.append(str(exc))
                continue
            r = self.entities.get(related)
            if r is None:
                continue
            known = set(r.columns) | set(r.derived) | {link.name for link in self.one_links(related)}
            known |= (made or {}).get(related, set())
            for arg in agg.args[1:]:
                for n in sorted(cexpr.names(arg) - known):
                    out.append(f"{rows.id} rows read {n!r}, which {related} does not declare{near(n, known)}")
                for p in sorted(cexpr.paths(arg)):
                    if self.resolve_path(related, p, made) is None:
                        out.append(
                            f"{rows.id} rows read {p!r}: link path does not resolve{self._broken_at(related, p)}"
                        )
        return out

    def codes_of(self, entity: str, column: str) -> list:
        """The codes a table's column is declared with, if any."""
        e = self.entities.get(entity)
        return list(e.attrs[column].codes) if e is not None and column in e.attrs else []

    def code_problem(self, entity: str, column: str, value: object, written: str) -> list[str]:
        """One line when `column` of `entity` has codes and `value` is not one of them."""
        codes = self.codes_of(entity, column)
        if not codes or value in codes:
            return []
        known = ", ".join(map(str, codes[:12])) + (", ..." if len(codes) > 12 else "")
        return [f"compares {written} with {value!r}, which is not one of the codes of {entity}.{column} ({known})"]

    def rows_of(self, entity: str, name: str) -> tuple[LinkDecl, str]:
        """The link behind `name` used as related rows of `entity`, and the related entity:
        a link to many rows from `entity`, or the back: name of a link that points at it."""
        link = self.link(entity, name)
        if link is not None and link.many:
            return link, link.target
        for link in self.links.values():
            if link.back == name and link.target == entity:
                return link, link.source
        raise SpecError(
            f"{name!r} is neither a link to many rows from {entity} nor the back: name of a link to {entity}"
        )

    def link(self, entity: str, name: str) -> LinkDecl | None:
        """The link `name` declared on `entity` (persons, household), or None."""
        return self.links.get(f"{entity}.{name}")

    def matrix_classes(self, name: str) -> dict[str, Any] | None:
        """The classes of the od_matrices step that sums `name`, with their settings, or None when no step does."""
        label = f"{OD_MATRICES}.{name}"
        step = next((s for p in self.packages.values() for s in p.steps if s.label == label), None)
        return None if step is None else step.options.get("classes")

    def one_links(self, entity: str) -> list[LinkDecl]:
        return [link for link in self.links.values() if link.source == entity and not link.many]

    def resolve_path(
        self, entity: str, path: str, made: dict[str, set[str]] | None = None
    ) -> tuple[list[LinkDecl], str] | None:
        """parcel.zone_id from buildings -> ([parcel], 'zone_id'); None if it does not resolve.

        `made` names columns that earlier steps write on each entity, which count too."""
        parts = path.split(".")
        hops, current = [], entity
        for p in parts[:-1]:
            link = self.link(current, p)
            if link is None or link.many:
                return None
            hops.append(link)
            current = link.target
        last = parts[-1]
        e = self.entities.get(current)
        if e is None:
            return None
        if last in e.columns or last in e.derived or last in (made or {}).get(current, ()):
            return hops, last
        link = self.link(current, last)
        if link is not None and not link.many:
            return hops, last
        return None
