"""Declarations: what a package says exists, before any data is loaded.

A package is a folder with a package.yaml, which lists its steps in the order they run, by stage
and by name (and optionally an entities.yaml that holds its entity and link declarations):

    reads: [travel.logsum]
    steps:
      firms: [firm_location, update_vacancy]

    # models/firm_location.yaml: the step's settings, then its spec
    link: building
    model: firm_location
    ...

    # models/update_vacancy.yaml: a step with no spec has its settings only
    python: steps.update_vacancy
    reads: [buildings.floorspace]
    writes: [buildings.vacant]

    # entities.yaml
    entities:
      buildings:
        key: bldg_id
        attrs: {floorspace: {type: float, min: 0}, use: }   # or just [floorspace, use]
        derived: {zone: parcel.zone_id}
        links: {parcel: {to: parcels}}
      firms:
        key: firm_id
        attrs: [sector, employees]
        weight: true
        links: {building: {to: buildings}}

A link is declared under the entity that holds it and named after the thing it
points to (building, home_zone, participants for a link to many rows), so paths
read as nouns: firm.building.parcel.zone_id. A name only has to be unique within
its own entity: persons and vehicles can each have a household link. Elsewhere a
link is called by its entity and name, persons.household (LinkDecl.id).

The core knows nothing about households or tours. Several packages may
declare the same entity: the keys must agree and the attributes are united,
so travel can declare the persons it needs and another package can add attributes.
"""

from __future__ import annotations

import ast
import functools
import hashlib
import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, ClassVar

from .._near import near
from .._yaml import SOLVE_KEYS, STEP_KEYS, read_yaml, split_step
from ..spec import SpecError, file_names
from ..yaml_lines import at_file, key_lines, shown
from . import expr as cexpr
from .columns import CheckDecl, ColumnDecl, merge, parse_attrs, parse_checks
from .entity_files import merge_files
from . import step_changes
from .extensions import extension_model, find_step, installed, offers
from .own_code import load_file
from .phases import InBlocks
from .runplan import STAGE_ID, check_labels
from .summaries import Summary, merge_files as merge_summaries, parse_summaries
from .targets import Target, parse_targets

if TYPE_CHECKING:
    from .choice import ChoiceResult
    from .constants import Constants
    from .contract import Contract
    from .project import Project
    from .step_checks import StepChecks
    from .step_context import StepContext
    from .steps import ModelStep

WEIGHT = "weight"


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

    @property
    def id(self) -> str:
        """The link's full name, unique in a project: persons.household."""
        return f"{self.source}.{self.name}"


@dataclass
class StepDecl:
    """A step a package lists: what its types (core.steps) have in common."""

    writes_skims: ClassVar[bool] = False  # whether skims.NAME may be under its writes:

    package: str
    target: str  # spec path (model), module.function (python) or the matrices' name (od_matrices)
    options: dict = field(default_factory=dict)
    file: str | None = None  # the file that holds its settings: models/<step>.yaml, or package.yaml
    line: int | None = None  # its line there
    stage: str = ""  # the stage it belongs to
    folder: str = ""  # the package's folder its settings' file names start from: "models/" for models/<step>.yaml
    folders: tuple[Path, ...] = ()  # where the package's files are looked up, nearest first: its spec's files too

    @property
    def at(self) -> str:
        """file:line of the step's settings, for messages."""
        return f"{shown(self.file)}:{self.line}" if self.file and self.line else ""

    @property
    def label(self) -> str:
        """What the step goes by in its package."""
        return self.target.split(".")[-1]

    def files(self, project: Project) -> list[Path]:
        """The files that make the step what it is, as absolute paths: a change to one makes its results stale."""
        own = Path(self.file) if self.folder and self.file else None  # listed by name: its settings are in its own file
        find = project.declarations.packages[self.package].find
        named = [find(f"{self.folder}{name}") for name in file_names(self.options)]
        return [f.resolve() for f in (self.module(project, self.options.get("then")), own, *named) if f]

    def settings(self) -> str:
        """A hash of what the step is told besides its files: its settings, with the changes project.yaml makes."""
        told = {k: v for k, v in self.options.items() if k not in ("description", "chunk_mb")}
        return hashlib.sha256(json.dumps(told, sort_keys=True, default=str).encode()).hexdigest()

    def constants(self, project: Project) -> dict[str, str]:
        """The constants the step reads, {name: a hash of its value}."""
        return {}

    def adds(self, decl: Declarations) -> frozenset[str]:
        """The tables it may add rows to."""
        return frozenset()

    # a run in blocks (core.blocks)
    def meets(self, partitioned: frozenset[str]) -> str:
        """Why households meet inside the step, so that every one of them has to be there; "" when they do not."""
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
        from .contract import parse  # here to avoid an import cycle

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

    def module(self, project: Project, function: str | None) -> Path | None:
        """The package's Python file that holds `module.function`."""
        name = (function or "").rpartition(".")[0]
        return project.declarations.packages[self.package].find(f"{name}.py") if name else None


OD_MATRICES = "od_matrices"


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
    targets: dict[str, Target] = field(default_factory=dict)  # its targets:, by the summary's name (core.targets)
    # of those, the ones a project takes from the projects it extends, unchanged (summaries, targets), and its own
    # summaries that replace one of theirs of the same name (core.graph leaves out a parent's it cannot work out)
    inherited: frozenset[str] = frozenset()
    inherited_targets: frozenset[str] = frozenset()
    redefined: frozenset[str] = frozenset()
    # a coefficients file, by its path in the package -> the file read in its place (core.coefficient_rows)
    changed: dict[Path, Path] = field(default_factory=dict)
    modules: dict[str, ModuleType] = field(default_factory=dict, repr=False)  # its Python files read so far, by name

    @property
    def models(self) -> list[ModelStep]:
        """Its model steps, in order."""
        from .steps import ModelStep  # here to avoid an import cycle

        return [s for s in self.steps if isinstance(s, ModelStep)]

    @property
    def matrices(self) -> dict[str, StepDecl]:
        """Its od_matrices steps, by the name of the matrices each sums."""
        from .steps import MatricesStep  # here to avoid an import cycle

        return {s.target: s for s in self.steps if isinstance(s, MatricesStep)}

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


DEFAULT_CHUNK_MB = 256.0  # the memory budget of a model step where project.yaml gives none


def chunk_mb(value, where: str) -> float | None:
    """A memory budget in megabytes: a number above 0, or null for no chunking."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise SpecError(f"{where}: chunk_mb: is a memory budget in megabytes, a number above 0 (or null)")
    return float(value)


def _as_list(v) -> list:
    if v is None:
        return []
    return [v] if isinstance(v, str) else list(v)


def _entity(name: str, body: dict, pkg: str) -> EntityDecl:
    where = f"{pkg}.entities.{name}"
    if not isinstance(body, dict) or "key" not in body:
        raise SpecError(f"{where}: needs a mapping with at least 'key'")
    unknown = set(body) - {"key", "attrs", "derived", "weight", "as", "links", "checks"}
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(unknown)}")
    derived = {str(k): str(v) for k, v in (body.get("derived") or {}).items()}
    for k, v in derived.items():
        cexpr.parse(v, f"{where}.derived.{k}")
    return EntityDecl(
        name,
        body["key"],
        parse_attrs(body.get("attrs"), f"{where}.attrs"),
        derived,
        bool(body.get("weight", False)),
        body.get("as"),
        [pkg],
        parse_checks(body.get("checks"), f"{where}.checks"),
    )


def _links(entity: str, body: dict, pkg: str) -> list[LinkDecl]:
    """The links an entity declares under links:, each {to:, many:, back:}."""
    raw = body.get("links") or {}
    if not isinstance(raw, dict):
        raise SpecError(f"{pkg}.entities.{entity}.links: must map each link's name to {{to: entity, ...}}")
    out = []
    for name, b in raw.items():
        where = f"{pkg}.entities.{entity}.links.{name}"
        if not isinstance(b, dict) or "to" not in b:
            raise SpecError(f"{where}: needs 'to' (the entity it points to)")
        unknown = set(b) - {"to", "many", "back"}
        if unknown:
            raise SpecError(f"{where}: unknown keys {sorted(unknown)}")
        back = b.get("back")
        if back is not None and (not str(back).isidentifier() or b.get("many")):
            raise SpecError(f"{where}: back: names the rows that point here, as one word, on a link to one row")
        out.append(
            LinkDecl(
                str(name),
                entity,
                b["to"],
                bool(b.get("many", False)),
                [pkg],
                str(back) if back is not None else None,
            )
        )
    return out


def load_package(
    roots: str | Path | list,
    changes: dict[str, dict | None] | None = None,
    added: dict[str, tuple[str, int | None]] | None = None,
    own: Path | None = None,
) -> PackageDecl:
    """A package from one folder, or from several where the first folder that
    has a file wins (a project's files over an installed extension). A spec error
    names the file and line it points at. changes: {step label: change} from project.yaml's
    steps: (core.step_changes), which take steps out, move and add them and change their settings
    before they are read. added: {label: (file, line)} of the project.yaml that adds a step.
    own: the project's own folder of the package; a summary in a file outside it is a parent's (inherited)."""
    roots = [Path(r) for r in (roots if isinstance(roots, (list, tuple)) else [roots])]

    def find(rel):
        return next((r / rel for r in roots if (r / rel).exists()), None)

    path = find("package.yaml")
    if path is None:
        raise SpecError(f"{roots[0]}: no package.yaml")
    # entities.yaml is not looked up first-wins like the other files: every folder's file is united
    # (core/entity_files.py), so a project adds its region's columns without repeating the extension's file
    entity_files = [r / "entities.yaml" for r in roots if (r / "entities.yaml").exists()]
    with at_file(path, *entity_files):
        return _load_package(roots, path, find, entity_files, dict(changes or {}), added or {}, own)


def _load_package(
    roots: list[Path],
    path: Path,
    find,
    entity_files: list[Path],
    changes: dict[str, dict | None],
    added: dict[str, tuple[str, int | None]],
    own_folder: Path | None = None,
) -> PackageDecl:
    from .steps import ModelStep, PythonStep, ShippedStep  # here to avoid an import cycle

    text = path.read_text()
    raw = read_yaml(path, text) or {}
    lines = key_lines(text)
    name = raw.get("package") or path.parent.name
    decl_raw = dict(raw)
    loaded = [read_yaml(p) or {} for p in entity_files]
    if entity_files:
        extra = merge_files([f.get("entities") or {} for f in loaded], name)
        clash = set(extra) & set(decl_raw.get("entities") or {})
        if clash:
            raise SpecError(f"{name}: entities {sorted(clash)} are declared in both package.yaml and entities.yaml")
        decl_raw["entities"] = {**(decl_raw.get("entities") or {}), **extra}
    if "links" in decl_raw or any("links" in f for f in loaded):
        raise SpecError(
            f"{name}: links are declared under the entity that holds them "
            f"(entities: {{persons: {{links: {{household: {{to: households}}}}}}}}), not in a links: list"
        )
    raw_entities = decl_raw.get("entities") or {}
    entities = {n: _entity(n, b, name) for n, b in raw_entities.items()}
    links = {link.id: link for n, b in raw_entities.items() for link in _links(n, b, name)}

    def parse(s, where: str, folder: str = "", solve: object = _AS_WRITTEN) -> StepDecl:
        """A step as written (a mapping) checked and read. folder: where its file names start from in the package.
        solve: what project.yaml's steps: changes in how the spec's shadow prices are found (None: no shadow prices)."""

        def beside(rel):
            return find(f"{folder}{rel}")

        if isinstance(s, str):
            s = {"use": s}  # the bare form of a use: step, `- activitysim.school_location`
        if not isinstance(s, dict) or len({"model", "python", "use", OD_MATRICES} & set(s)) != 1:
            raise SpecError(f"{where}: each step needs exactly one of 'model', 'python', 'use', or 'od_matrices'")
        if OD_MATRICES in s:
            if solve is not _AS_WRITTEN:
                raise SpecError(f"{where}: shadow_pricing: is for a model step")
            return replace(_od_step(name, s, where, beside), folder=folder)
        if "use" in s:
            s = _use_step(s, where, find, beside)
        kind = "model" if "model" in s else "python"
        target = s[kind]
        if kind == "model":
            found = find(target)
            if found is None:
                raise SpecError(f"{where}: model spec {s['model']!r} not found")
            target = str(found.resolve())
            prices = _solve(found, solve, where)
        elif solve is not _AS_WRITTEN:
            raise SpecError(f"{where}: shadow_pricing: is for a model step")
        unknown = set(s) - {
            kind,
            "as",
            "link",
            "then",
            "description",
            "skims",
            "kind",
            "with",
            "use",
            "choosers",
            "filter",
            "reads",
            "writes",
            "chunk_mb",
        }
        if unknown:
            raise SpecError(f"{where}: unknown keys {sorted(unknown)}")
        if "filter" in s and "use" not in s:
            raise SpecError(f"{where}: filter: belongs in the model's spec")
        if "kind" in s and kind != "model":
            raise SpecError(f"{where}: kind: is for model steps")
        if "chunk_mb" in s:
            if kind != "model":
                raise SpecError(f"{where}: chunk_mb: is for model steps")
            s = {**s, "chunk_mb": chunk_mb(s["chunk_mb"], where)}
        if "with" in s and not isinstance(s["with"], dict):
            raise SpecError(f"{where}: with: must be a mapping of the step's options")
        if "shadow_pricing" in (s.get("with") or {}):
            raise SpecError(
                f"{where}: with: shadow_pricing: how the prices are found goes in the spec's shadow_pricing: block, "
                f"beside supply: (shadow_pricing: {{method: simulation, supply: dest.jobs}}); to change it in "
                f"project.yaml, give the step shadow_pricing: there"
            )
        if s.get("with") and kind == "model" and "kind" not in s:
            raise SpecError(f"{where}: with: gives a kind's options; name the kind with kind:")
        if "skims" in s:
            if kind != "python":
                raise SpecError(
                    f"{where}: skims: is for python steps; a model names its skims with od./do. terms in its spec"
                )
            s = {**s, "skims": [str(x) for x in _as_list(s["skims"])]}
        if kind == "python" or "then" in s:
            what = "a python step" if kind == "python" else "a then: hook"
            for k in ("reads", "writes"):
                if k not in s:
                    raise SpecError(
                        f"{where}: {what} names what it touches under reads: and writes: "
                        f"(tables, table.column, links, measures, log); {k}: is missing"
                    )
                s = {**s, k: [str(x) for x in _as_list(s[k])]}
        elif "reads" in s or "writes" in s:
            raise SpecError(
                f"{where}: reads: and writes: are for python steps and then: hooks; a model's spec says what it reads"
            )
        settings = {k: v for k, v in s.items() if k != kind}
        if kind == "model" and prices:
            settings["shadow_pricing"] = prices
        made = ModelStep if kind == "model" else ShippedStep if "use" in s else PythonStep
        return made(name, target, settings, folder=folder, folders=tuple(roots))

    def named(label: str, where: str, stage: str = "", *, added: bool = False) -> step_changes.Item:
        """The step package.yaml lists by its name, as the step it stands for."""
        s, file, line = _named_step(label, name, where, find)
        got = parse(s, where, MODELS).label
        if got not in (label, f"{OD_MATRICES}.{label}"):
            raise SpecError(
                f"{where}: the step listed as {label!r} is the step {got!r} (a model step goes by its spec's file "
                f"name, a python step by its function's); list it as {got}, with its settings in models/{got}.yaml"
            )
        if file is not None:
            own.add(file.resolve())
        return step_changes.Item(got, stage, s, where, str(file or path), line, MODELS, added)

    def adds(label: str) -> step_changes.Item | None:
        """The step project.yaml's steps: adds by its name alone; None when the package has nothing of that name."""
        label = label.removeprefix(f"{OD_MATRICES}.")
        if find(f"{MODELS}{label}.yaml") is None and not offers(name, label):
            return None
        return named(label, f"project.yaml: steps: {name}.{label}", added=True)

    own: set[Path] = set()  # the files of the steps listed by name, whose settings are read

    items: list[step_changes.Item] = []
    stage = name  # steps before the first stage: go by the package's name
    stages: set[str] = set()

    def start(new: object, where: str) -> str:
        if not isinstance(new, str) or not STAGE_ID.match(new):
            raise SpecError(
                f"{where}: a stage's name is made of lowercase letters, digits and underscores, "
                f"such as long_term; got {new!r}"
            )
        if new in stages:
            raise SpecError(f"{where}: two stages are named {new!r}; a stage's steps follow one another")
        stages.add(new)
        return new

    for where, s, listed, line in _listed(raw.get("steps"), name, lines):
        if isinstance(s, dict) and "loop" in s:
            raise SpecError(
                f"{where}: loop: is not part of a package; put it in project.yaml, under run:, "
                f"over the packages and stages it repeats (docs/models/loops.md)"
            )
        if listed is not None:  # steps: {stage: [steps]}
            if isinstance(s, dict) and "stage" in s:
                raise SpecError(f"{where}: the step is under the stage {listed!r} already; take stage: out")
            if listed != stage or stage not in stages:
                stage = start(listed, where)
        elif isinstance(s, dict) and "stage" in s:
            stage = start(s["stage"], where)
            s = {k: v for k, v in s.items() if k != "stage"}
        elif stage not in stages:
            start(stage, where)
        if isinstance(s, str) and "." not in s:
            items.append(named(s, where, stage))
        else:
            items.append(step_changes.Item(parse(s, where).label, stage, s, where, str(path), line))
    # project.yaml's steps: takes steps out, moves and adds them, then changes their settings
    items, settings = step_changes.arrange(name, items, changes, adds) if changes else (items, {})
    steps: list[StepDecl] = []
    for item in items:
        st = parse(item.raw, item.where, item.folder)
        if item.added and st.label != item.label:
            raise SpecError(f"{item.where}: the step it adds goes by {st.label!r}; name it {name}.{st.label}")
        if item.label in settings:  # project.yaml's steps: changes this step; read it as changed
            change = dict(settings[item.label])
            solve = change.pop("shadow_pricing", _AS_WRITTEN)
            where = item.where if item.added else f"{item.where} (with project.yaml steps: {name}.{item.label})"
            if isinstance(change.get("spec"), str):  # a file name, from the step's own folder as its with: has them
                change["spec"] = item.folder + change["spec"]
            st = parse(step_changes.apply(item.raw, change), where, item.folder, solve)
        st.file, st.line = (item.file, item.line) if item.file else added.get(item.label, (None, None))
        st.stage = item.stage
        steps.append(st)
    _check_read(name, steps, own, find)
    check_labels(name, steps)
    publishes = {}
    for m, body in (raw.get("publishes") or {}).items():
        publishes[m] = MeasureDecl(name, m, body["key"], _as_list(body.get("by")))
    summaries = {}
    stray = find("summaries.yaml")
    if stray is not None:  # it would be read by nothing
        raise SpecError(f"{stray}: summaries.yaml belongs in the package's models/: move it to models/summaries.yaml")
    targets: dict = {}
    files = [r / "models" / "summaries.yaml" for r in roots if (r / "models" / "summaries.yaml").exists()]
    origins: dict = {}
    if files:  # every folder's file, merged by name: a project adds a summary or a target to the extension's
        with at_file(*files):
            merged = merge_summaries([(f, read_yaml(f) or {}) for f in files], origins)
            summaries = parse_summaries(merged, f"{name}/models/summaries.yaml")
            targets = parse_targets(merged["targets"], summaries, find, f"{name}/models/summaries.yaml")

    def mine(path: Path) -> bool:
        return own_folder is None or path.resolve().is_relative_to(own_folder.resolve())

    inherited = frozenset(n for (k, n), at in origins.items() if k == "summaries" and not mine(at[-1]))
    inherited_targets = frozenset(n for (k, n), at in origins.items() if k == "targets" and not mine(at[-1]))
    redefined = frozenset(
        n for (k, n), at in origins.items() if k == "summaries" and mine(at[-1]) and not all(map(mine, at))
    )
    return PackageDecl(
        name,
        roots,
        entities,
        links,
        steps,
        _as_list(raw.get("reads")),
        publishes,
        raw.get("description", ""),
        summaries,
        targets,
        inherited=inherited,
        inherited_targets=inherited_targets,
        redefined=redefined,
    )


MODELS = "models/"  # the folder of a package's specs and of the files of the steps it lists by name
_AS_WRITTEN = object()  # project.yaml's steps: says nothing of the step's shadow prices


def _listed(raw: object, name: str, lines: dict[tuple, int]):
    """Each entry of steps:, in order: (where, the entry, its stage when steps: is by stage, its line). steps: is
    a mapping of each stage to the list of its steps, or one list in which stage: starts a stage."""
    if raw is None:
        return
    if isinstance(raw, dict):
        for stage, items in raw.items():
            if not isinstance(items, list) or not items:
                raise SpecError(f"{name}.steps.{stage}: a stage is a list of its steps, in the order they run")
            for j, s in enumerate(items):
                yield f"{name}.steps.{stage}[{j}]", s, stage, lines.get(("steps", str(stage), j))
    elif isinstance(raw, list):
        for i, s in enumerate(raw):
            yield f"{name}.steps[{i}]", s, None, lines.get(("steps", i))
    else:
        raise SpecError(f"{name}.steps: is a mapping of each stage to the list of its steps, or a list of steps")


def step_names(package: str, roots: list[Path]) -> step_changes.Names:
    """The names of a package's steps, for project.yaml's steps:."""
    path = next(r / "package.yaml" for r in roots if (r / "package.yaml").exists())
    with at_file(path):
        listed = [s for _, s, _, _ in _listed((read_yaml(path) or {}).get("steps"), package, {})]
    if not all(
        isinstance(s, str) and "." not in s for s in listed
    ):  # written out: a step's name comes from its settings
        listed = [s.label for s in load_package(roots).steps]
    return step_changes.Names(
        listed, lambda name: any((r / MODELS / f"{name}.yaml").exists() for r in roots) or offers(package, name)
    )


@functools.lru_cache(maxsize=512)
def _parts(path: Path, stamp: tuple[int, int]) -> tuple[dict, dict, dict]:
    raw = read_yaml(path) or {}
    if not isinstance(raw, dict):
        raise SpecError(f"{shown(path)}: is not a mapping")
    return split_step(raw)


def _model_file(path: Path) -> tuple[dict, dict, dict]:
    """A models/ file: the step's settings, the spec, and how the spec's shadow prices are found. Not to be changed:
    the file is parsed once for as long as it stays as it is."""
    stat = path.stat()
    return _parts(path, (stat.st_mtime_ns, stat.st_size))


def _solve(path: Path, change: object, where: str) -> dict:
    """How a model step finds its spec's shadow prices: the method and its settings, which the spec's shadow_pricing:
    block holds beside what the prices fit, with project.yaml's change merged in. Empty: the step has none to find
    (a choice among entities then takes the core's defaults)."""
    _, spec, solve = _model_file(path)
    block = spec.get("shadow_pricing")
    if change is not _AS_WRITTEN:
        if not isinstance(block, dict):
            raise SpecError(f"{where}: shadow_pricing: {path.name} has no shadow_pricing: block to change")
        if change is None:
            if "alternatives_from" not in spec:  # a choice among entities: the block alone makes it fit its supply
                raise SpecError(
                    f"{where}: shadow_pricing: null is for a model with alternatives_from:; to let this one overfill, "
                    f"give the project its own copy of {MODELS}{path.name} without the block"
                )
            return {}
        if not isinstance(change, dict):
            raise SpecError(f"{where}: shadow_pricing: is a mapping of its settings, or null for no shadow prices")
        unknown = sorted(set(change) - set(SOLVE_KEYS))
        if unknown:
            raise SpecError(
                f"{where}: shadow_pricing: project.yaml changes how the prices are found ({', '.join(SOLVE_KEYS)}), "
                f"not {', '.join(unknown)}; for that, give the project its own copy of {MODELS}{path.name}"
            )
        solve = step_changes.apply(solve, change)  # type: ignore[assignment]
    if solve and "method" not in solve and "alternatives_from" in spec:
        raise SpecError(
            f"{where}: shadow_pricing: {', '.join(sorted(solve))} need method: (expected, or with the "
            f"activitysim.location kind ctramp, daysim or simulation); shadow_pricing: null in project.yaml's steps: "
            f"runs the step without shadow prices"
        )
    return dict(solve)


def _named_step(label: str, package: str, where: str, find) -> tuple[dict, Path | None, int | None]:
    """A step listed by its name alone, as the step it stands for, with the file and line that hold its settings.
    models/<name>.yaml holds the settings as top-level keys, beside the model's spec. What the step is, in this order:
    what the file says (use:, python: or od_matrices:); the model or step of that name in the extension the package is
    named after; the spec the file holds."""
    rel = f"{MODELS}{label}.yaml"
    path = find(rel)
    settings, spec, _ = _model_file(path) if path is not None else ({}, {}, {})
    s = dict(settings)
    says = [k for k in ("use", "python", OD_MATRICES) if k in s]
    if len(says) > 1:
        raise SpecError(f"{where}: {rel}: a step is one of {' or '.join(f'{k}:' for k in says)}, not both")
    if "like" in s:
        s["with"] = _with_like(s.pop("like"), s.get("with"), (label,), where, find)
    ours = package if package in installed() else None  # the extension the package is named after
    if not says:
        if offers(package, label):
            s["use"] = f"{package}.{label}"
        elif spec:
            if "spec" in s:
                raise SpecError(f"{where}: {rel} holds a spec, so spec: has nothing to name")
            s["model"] = rel
        else:
            raise SpecError(
                f"{where}: {label!r}: "
                + (f"there is no {rel}" if path is None else f"{rel} does not say what the step is")
                + (f", and the extension {ours} has no model or step of that name" if ours else "")
                + f"; {rel} holds the model's spec, or says python: <module>.<function>, use: <extension>.<step> "
                f"or od_matrices:"
            )
    if "use" in s:
        if "." not in str(s["use"]):
            if ours is None:
                raise SpecError(
                    f"{where}: {rel}: use: {s['use']}: write <extension>.<model>, for example activitysim.accessibility"
                )
            s["use"] = f"{ours}.{s['use']}"
        step = find_step(s["use"])
        if step is None:  # one of the extension's models
            if spec and "spec" in s:
                raise SpecError(f"{where}: {rel} holds a spec and names another with spec:; keep one")
            if spec or "spec" in s:
                s["spec"] = rel if spec else f"{MODELS}{s['spec']}"
            spec = {}
        elif spec and step.rest:  # the rest of the file is one of the step's settings
            if step.rest in (s.get("with") or {}):
                raise SpecError(f"{where}: {rel} holds the {step.rest} and gives them under with: too; keep one")
            s["with"] = {**(s.get("with") or {}), step.rest: spec}
            spec = {}
    elif "model" in s:
        spec = {}
    elif OD_MATRICES in s and isinstance(s[OD_MATRICES], dict):
        s[OD_MATRICES] = {
            "name": label,
            **({"classes": spec["classes"]} if "classes" in spec else {}),
            **s[OD_MATRICES],
        }
        spec = {k: v for k, v in spec.items() if k != "classes"}
    if spec:  # a file with no spec holds nothing but settings
        raise SpecError(f"{where}: {rel}: unknown keys {sorted(map(str, spec))}; {_takes(s)}")
    line = min(key_lines(path.read_text()).get((k,), 1) for k in settings) if path is not None and settings else None
    return s, path, line if line is not None or path is None else 1


def _takes(s: dict) -> str:
    what = "a python step" if "python" in s else "an od_matrices step" if OD_MATRICES in s else f"the step {s['use']}"
    return f"{what} has no spec, so its file holds {', '.join(f'{k}:' for k in STEP_KEYS)} only"


def _with_like(other: object, mine: object, seen: tuple[str, ...], where: str, find) -> dict:
    """with: of the step named by like:, with this step's own with: merged in (null takes a setting out)."""
    if other in seen:
        raise SpecError(f"{where}: like: {' -> '.join([*seen, str(other)])} goes round in a circle")
    path = find(f"{MODELS}{other}.yaml")
    if path is None:
        raise SpecError(f"{where}: like: {other}: there is no {MODELS}{other}.yaml in the package")
    theirs = _model_file(path)[0]
    start = theirs.get("with")
    if "like" in theirs:
        start = _with_like(theirs["like"], start, (*seen, str(other)), where, find)
    if not isinstance(start, dict):
        raise SpecError(f"{where}: like: {other}: {MODELS}{other}.yaml has no with: to start from")
    return step_changes.merge(start, mine or {})  # type: ignore[return-value]


def _check_read(package: str, steps: list[StepDecl], own: set[Path], find) -> None:
    """A step written out in package.yaml has its settings there: settings in its models/ file would be read by nothing."""
    from .steps import ModelStep  # here to avoid an import cycle

    for st in steps:
        for path in (Path(st.target) if isinstance(st, ModelStep) else None, find(f"{MODELS}{st.label}.yaml")):
            if path is None or path.resolve() in own:
                continue
            unread = sorted(_model_file(path)[0])
            if unread:
                raise SpecError(
                    f"{package}: {st.label}: nothing reads {', '.join(f'{k}:' for k in unread)} in {shown(path)}, since "
                    f"package.yaml writes the step out; list the step by its name alone, {path.stem}, or move them there"
                )


OD_KEYS = {
    "name",
    "from",
    "mode",
    "mode_column",
    "origin",
    "destination",
    "period",
    "weight",
    "expand",
    "classes",
    "description",
}


CLASS_KEYS = ("modes", "occupancy", "where", "from")


def _class_keys(where: str, name: str, c: dict, shared: bool) -> None:
    """Refuse a key that od_matrices doesn't know. shared: the classes are in a file that an assignment step reads
    too, with keys of its own (its step refuses the ones it doesn't know), so only a misspelt key is refused here."""
    for k in c:
        if k in CLASS_KEYS:
            continue
        meant = near(k, CLASS_KEYS)
        if meant or not shared:
            raise SpecError(
                f"{where}: od_matrices class {name} has an unknown key {k!r}{meant or f'; it takes {sorted(CLASS_KEYS)}'}"
            )


def _od_step(package: str, s: dict, where: str, find) -> StepDecl:
    """od_matrices: sums the rows of a table into origin-destination matrices by class and period."""
    from .steps import MatricesStep  # here to avoid an import cycle

    extra = set(s) - {OD_MATRICES, "description"}
    if extra:
        raise SpecError(f"{where}: an od_matrices step holds its settings inside od_matrices:, not {sorted(extra)}")
    body = s[OD_MATRICES]
    if not isinstance(body, dict):
        raise SpecError(f"{where}: od_matrices: must be a mapping (from, origin, destination, classes)")
    unknown = set(body) - OD_KEYS
    if unknown:
        raise SpecError(f"{where}: od_matrices has unknown keys {sorted(unknown)}; it takes {sorted(OD_KEYS)}")
    for k in ("from", "origin", "destination", "classes"):
        if k not in body:
            raise SpecError(f"{where}: od_matrices needs {k}:")
    for k in ("from", "origin", "destination", "mode", "mode_column", "weight"):
        if k in body and not isinstance(body[k], str):
            raise SpecError(f"{where}: od_matrices {k}: names one table, column or model")
    if "mode" in body and "mode_column" in body:
        raise SpecError(f"{where}: od_matrices takes mode: (a model) or mode_column: (a column), not both")
    expand = body.get("expand", True)
    if not isinstance(expand, bool):
        raise SpecError(f"{where}: od_matrices expand: is true or false, not {expand!r}")
    name = str(body.get("name", "demand"))
    if not name.isidentifier():
        raise SpecError(f"{where}: od_matrices name {name!r} must be a plain name such as demand")
    period = body.get("period")
    origin, destination = body["origin"], body["destination"]
    if period is None or isinstance(period, str):  # one leg
        legs = [(origin, destination, period)]
    elif isinstance(period, dict) and set(period) == {"outbound", "return"}:
        legs = [(origin, destination, str(period["outbound"])), (destination, origin, str(period["return"]))]
    else:
        raise SpecError(
            f"{where}: od_matrices period: is a column, or {{outbound: column, return: column}} for a "
            f"tour's two legs (the return leg runs destination to origin)"
        )
    classes = body["classes"]
    shared = isinstance(classes, str)
    if isinstance(classes, str):  # supply.yaml#classes
        file, _, key = classes.partition("#")
        path = find(file)
        if path is None or not key:
            raise SpecError(f"{where}: od_matrices classes: {classes!r} should name file.yaml#key in the package")
        classes = (read_yaml(path) or {}).get(key)
        if classes is None:
            raise SpecError(f"{where}: od_matrices classes: {file} has no {key}:")
    if not isinstance(classes, dict) or not classes:
        raise SpecError(f"{where}: od_matrices classes: maps each class to its modes, {{car: {{modes: [DRIVE]}}}}")
    table = body["from"]
    mine = {}
    for cls, c in classes.items():
        if not isinstance(c, dict):
            raise SpecError(f"{where}: od_matrices class {cls}: must be a mapping (modes, occupancy)")
        _class_keys(where, cls, c, shared)
        if c.get("from", table) != table:  # summed by the od_matrices step that reads its own table
            continue
        modes = [str(m) for m in _as_list(c.get("modes"))]
        if modes and "mode" not in body and "mode_column" not in body:
            raise SpecError(
                f"{where}: od_matrices class {cls} lists modes; name the mode model with mode:, or the column with mode_column:"
            )
        occupancy = c.get("occupancy") or {}
        if not isinstance(occupancy, dict) or not all(
            str(m) in modes and isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
            for m, v in occupancy.items()
        ):
            raise SpecError(
                f"{where}: od_matrices class {cls}: occupancy: maps some of its modes to people per vehicle above 0"
            )
        only = c.get("where")
        if only is not None and not isinstance(only, str):
            raise SpecError(f"{where}: od_matrices class {cls}: where: names a true or false column of {table}")
        mine[str(cls)] = {"modes": modes, "occupancy": {str(m): float(v) for m, v in occupancy.items()}}
        if only is not None:
            mine[str(cls)]["where"] = only
    if not mine:
        raise SpecError(f"{where}: od_matrices: no class is summed from {table}")
    options = {
        "from": table,
        "mode": body.get("mode"),
        "mode_column": body.get("mode_column"),
        "weight": body.get("weight"),
        "expand": expand,
        "legs": legs,
        "classes": mine,
        "description": body.get("description", s.get("description", "")),
    }
    return MatricesStep(package, name, options)


def _extension_step(s: dict, where: str, find, ext_step) -> dict:
    """A step an extension ships (`use: aequilibrae.assign`), as the python step it stands for: its
    target is the name used, its reads: and writes: come from its settings, and a run calls the
    extension's code, not a function of the package."""
    unknown = set(s) - {"use", "description", "with"}
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(unknown)}; {s['use']} takes with: and description:")
    extra = s.get("with") or {}
    if not isinstance(extra, dict):
        raise SpecError(f"{where}: with: must be a mapping of the step's settings")
    options = ext_step.options(extra, find, where)
    step = {
        "python": str(s["use"]),
        "use": str(s["use"]),
        "description": s.get("description") or ext_step.description,
        "reads": ext_step.reads(options),
        "writes": ext_step.writes(options),
        "with": options,
    }
    if ext_step.skims is not None:
        step["skims"] = [str(x) for x in ext_step.skims(options)]
    return step


def _use_step(s: dict, where: str, find, beside) -> dict:
    """A step that uses an extension's model, as the model step it stands for: the
    project's spec with the extension's choosers, as:, link:, kind: and with:. Without
    spec:, the spec is models/<model>.yaml of the package, or the one the extension says the
    model shares. find looks a file up in the package, beside from the folder of the step's file."""
    ext_step = find_step(s["use"])
    if ext_step is not None:
        return _extension_step(s, where, beside, ext_step)
    unknown = set(s) - {"use", "spec", "description", "with", "chunk_mb"}
    if unknown:
        raise SpecError(
            f"{where}: unknown keys {sorted(unknown)}; a use: step takes spec:, with:, "
            f"description: and chunk_mb:, and the extension's model says the rest"
        )
    try:
        model = extension_model(s["use"])
    except SpecError as exc:
        raise SpecError(f"{where}: {exc}") from None
    spec = s.get("spec")
    if spec is None:
        spec = f"{MODELS}{str(s['use']).partition('.')[2]}.yaml"
        if find(spec) is None and "spec" in model:
            spec = f"{MODELS}{model['spec']}.yaml"
        if find(spec) is None:
            raise SpecError(
                f"{where}: use: {s['use']} has no spec: and no default {spec}; name the spec file with spec:"
            )
    step = {"model": spec, "use": str(s["use"]), "choosers": model["choosers"]}
    step.update({k: model[k] for k in ("as", "link", "kind", "filter") if k in model})
    step["description"] = s.get("description") or model.get("description", "")
    if "chunk_mb" in s:
        step["chunk_mb"] = s["chunk_mb"]
    extra = s.get("with") or {}
    if not isinstance(extra, dict):
        raise SpecError(f"{where}: with: must be a mapping of the kind's options")
    if extra and "kind" not in model:
        raise SpecError(f"{where}: with: gives a kind's options, and {s['use']} has no kind")
    clash = sorted(set(extra) & set(model.get("with") or {}))
    if clash:
        raise SpecError(f"{where}: with: {clash} are set by {s['use']} in the extension")
    if "kind" in model:
        step["with"] = {**(model.get("with") or {}), **extra}
    return step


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
            have.derived.update(e.derived)
            have.weight = have.weight or e.weight
            have.alias = have.alias or e.alias
            have.packages.append(pkg.name)
        for link in pkg.links.values():
            lhave = self.links.get(link.id)
            if lhave is None:
                self.links[link.id] = LinkDecl(
                    link.name, link.source, link.target, link.many, list(link.packages), link.back
                )
            elif (lhave.target, lhave.many) != (link.target, link.many):
                raise SpecError(f"link {link.id!r} is declared differently in {pkg.name} and {lhave.packages}")
            elif link.back and lhave.back and link.back != lhave.back:
                raise SpecError(f"link {link.id!r}: back: is {link.back!r} in {pkg.name} but {lhave.back!r} elsewhere")
            else:
                lhave.back = lhave.back or link.back
                lhave.packages.append(pkg.name)
        for m in pkg.publishes.values():
            self.measures[m.qualified] = m

    def check(self, constants=None) -> list[str]:
        """Problems that need no data: dangling links, name clashes, bad derived inputs, and (given the project's
        constants, core.constants.Constants) a formula that reads a constant it does not have. The names of
        the constants the formulas read are left in `constants_read`."""
        problems = []
        self.constants_read = set()
        backs: dict[tuple[str, str], str] = {}
        for link in self.links.values():
            if link.target not in self.entities:
                problems.append(f"link {link.id}: entity {link.target!r} is not declared by any loaded package")
            source = self.entities.get(link.source, EntityDecl("", ""))
            if link.name in source.attrs or link.name in source.derived or link.name == source.key:
                problems.append(
                    f"link {link.id}: clashes with an attribute of {link.source}; "
                    f"name a link after the thing it points to, in a word {link.source} doesn't use"
                )
            if link.back:
                other = backs.setdefault((link.target, link.back), link.id)
                if other != link.id:
                    problems.append(
                        f"links {other} and {link.id} both name their rows {link.back!r} "
                        f"on {link.target}; give each its own back: name"
                    )
        aliases: dict[str, str] = {}
        for e in self.entities.values():
            if e.alias:
                if e.alias in aliases:
                    problems.append(f"alias {e.alias!r} is used by {aliases[e.alias]} and {e.name}")
                aliases[e.alias] = e.name
            known = set(e.columns) | set(e.derived) | {link.name for link in self.one_links(e.name)}
            formulas = [(d, src) for d, src in e.derived.items()]
            formulas += [(f"checks[{i}]", c.that) for i, c in enumerate(e.checks)]
            for d, src in formulas:
                tree = cexpr.parse(src)
                for name in sorted(cexpr.constants_read(tree)):
                    self.constants_read.add(name)
                    if constants is not None and name not in constants:
                        problems.append(
                            f"{e.name}.{d}: reads c.{name}, which constants.yaml does not have{constants.near(name)}"
                        )
                problems += [f"{e.name}.{d}: {p}" for p in self.unknown_codes(e.name, tree)]
                for agg in cexpr.aggregates(tree):
                    rows = agg.args[0]
                    assert isinstance(rows, ast.Name)
                    try:
                        _, related = self.rows_of(e.name, rows.id)
                    except SpecError as exc:
                        problems.append(f"{e.name}.{d}: {exc}")
                        continue
                    r = self.entities.get(related)
                    if r is None:
                        continue
                    r_known = set(r.columns) | set(r.derived) | {link.name for link in self.one_links(related)}
                    for arg in agg.args[1:]:
                        for n in cexpr.names(arg):
                            if n not in r_known:
                                problems.append(
                                    f"{e.name}.{d}: {rows.id} rows read {n!r}, which {related} does not declare"
                                )
                for n in cexpr.names(tree):
                    if n not in known:
                        problems.append(f"{e.name}.{d}: reads {n!r}, which {e.name} does not declare")
                for p in cexpr.paths(tree):
                    if self.resolve_path(e.name, p) is None:
                        problems.append(f"{e.name}.{d}: link path {p!r} does not resolve")
        for pkg in self.packages.values():
            for read in pkg.reads:
                if read not in self.measures:
                    problems.append(f"package {pkg.name} reads {read!r}, which no loaded package publishes")
        return problems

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

    def code_problem(self, entity: str, column: str, value: object, written: str) -> list[str]:
        """One line when `column` of `entity` has codes and `value` is not one of them."""
        e = self.entities.get(entity)
        codes = list(e.attrs[column].codes) if e is not None and column in e.attrs else []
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
