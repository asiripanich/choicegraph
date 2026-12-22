"""Declarations: what a package says exists, before any data is loaded.

A package is a folder with a package.yaml (and optionally an entities.yaml
that holds its entity and link declarations):

    package: landuse
    reads: [travel.logsum]
    steps:
      - model: models/firm_location.yaml
        link: building
      - python: steps.update_vacancy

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
import hashlib
import importlib.util
import sys
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .._yaml import load_yaml
from ..spec import SpecError
from ..yaml_lines import at_file, key_lines, shown
from . import expr as cexpr
from .columns import CheckDecl, ColumnDecl, merge, parse_attrs, parse_checks
from .entity_files import merge_files
from . import step_changes
from .runplan import STAGE_ID, check_labels
from .summaries import Summary, merge_files as merge_summaries, parse_summaries
from .targets import Target, parse_targets

if TYPE_CHECKING:
    from .constants import Constants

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
    package: str
    kind: str  # "model" | "python" | "od_matrices"
    target: str  # spec path (model), module.function (python) or the matrices' name (od_matrices)
    options: dict = field(default_factory=dict)
    file: str | None = None  # the package.yaml that lists it
    line: int | None = None  # its line there
    stage: str = ""  # the stage it belongs to: the last stage: at or before it

    @property
    def at(self) -> str:
        """file:line of the step in its package.yaml, for messages."""
        return f"{shown(self.file)}:{self.line}" if self.file and self.line else ""

    @property
    def label(self) -> str:
        if self.kind == "model":  # a filtered extension model goes by its own name
            return step_model(self.options)[1] or Path(self.target).stem
        if self.kind == OD_MATRICES:
            return f"od_matrices.{self.target}"
        return self.target.split(".")[-1]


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

    def module(self, name: str):
        """Import a Python module that sits in the package folder."""
        path = self.find(f"{name}.py")
        if path is None:
            raise SpecError(f"package {self.name}: no module {name}.py")
        # keyed by file, so two projects with a package of the same name never share a module
        tag = hashlib.sha1(str(path.resolve()).encode()).hexdigest()[:10]
        qual = f"choicegraph_pkg_{self.name}_{name}_{tag}"
        if qual in sys.modules:
            return sys.modules[qual]
        spec = importlib.util.spec_from_file_location(qual, path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[qual] = mod
        spec.loader.exec_module(mod)
        return mod

    def function(self, dotted: str):
        mod, _, fn = dotted.rpartition(".")
        if not mod:
            raise SpecError(f"package {self.name}: python step {dotted!r} must be module.function")
        try:
            return getattr(self.module(mod), fn)
        except AttributeError:
            raise SpecError(f"package {self.name}: {mod}.py has no function {fn!r}") from None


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
) -> PackageDecl:
    """A package from one folder, or from several where the first folder that
    has a file wins (a project's files over an installed extension). A spec error
    names the file and line it points at. changes: {step label: change} from project.yaml's
    steps: (core.step_changes), which take steps out, move and add them and change their settings
    before they are read. added: {label: (file, line)} of the project.yaml that adds a step."""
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
        return _load_package(roots, path, find, entity_files, dict(changes or {}), added or {})


def _load_package(
    roots: list[Path],
    path: Path,
    find,
    entity_files: list[Path],
    changes: dict[str, dict | None],
    added: dict[str, tuple[str, int | None]],
) -> PackageDecl:
    text = path.read_text()
    raw = load_yaml(text) or {}
    lines = key_lines(text)
    name = raw.get("package") or path.parent.name
    decl_raw = dict(raw)
    loaded = [load_yaml(p.read_text()) or {} for p in entity_files]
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

    def parse(s, where: str) -> StepDecl:
        if isinstance(s, str):
            s = {"use": s}  # the bare form of a use: step, `- activitysim.school_location`
        if not isinstance(s, dict) or len({"model", "python", "use", OD_MATRICES} & set(s)) != 1:
            raise SpecError(f"{where}: each step needs exactly one of 'model', 'python', 'use', or 'od_matrices'")
        if OD_MATRICES in s:
            return _od_step(name, s, where, find)
        if "use" in s:
            s = _use_step(s, where, find)
        kind = "model" if "model" in s else "python"
        target = s[kind]
        if kind == "model":
            found = find(target)
            if found is None:
                raise SpecError(f"{where}: model spec {s['model']!r} not found")
            target = str(found.resolve())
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
        if "with" in s and kind == "model" and "kind" not in s and set(s["with"]) - {"shadow_pricing"}:
            raise SpecError(
                f"{where}: with: gives a kind's options (name the kind with kind:), or shadow_pricing: for the spec's shadow prices"
            )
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
        return StepDecl(name, kind, target, {k: v for k, v in s.items() if k != kind})

    items: list[step_changes.Item] = []
    by_name: set[str] = set()  # the steps listed by their name alone
    stage = name  # steps before the first stage: go by the package's name
    stages: set[str] = set()
    uses = raw.get("uses")
    if uses is not None and (not isinstance(uses, str) or "." in uses):
        raise SpecError(f"{name}: uses: names one extension, such as activitysim; got {uses!r}")

    def start(new: str, where: str) -> str:
        if not isinstance(new, str) or not STAGE_ID.match(new):
            raise SpecError(
                f"{where}: stage: is a name made of lowercase letters, digits and underscores, "
                f"such as long_term; got {new!r}"
            )
        if new in stages:
            raise SpecError(f"{where}: two stages are named {new!r}; a stage's steps follow one another")
        stages.add(new)
        return new

    for where, s, staged, line in _listed(raw.get("steps"), name, lines):
        if isinstance(s, dict) and "loop" in s:
            raise SpecError(
                f"{where}: loop: is not part of a package; put it in project.yaml, under run:, "
                f"over the packages and stages it repeats (docs/models/loops.md)"
            )
        if staged is not None:  # steps: {stage: [steps]}
            if isinstance(s, dict) and "stage" in s:
                raise SpecError(f"{where}: the step is under the stage {staged!r} already; take stage: out")
            if staged != stage or stage not in stages:
                stage = start(staged, where)
        elif isinstance(s, dict) and "stage" in s:
            stage = start(s["stage"], where)
            s = {k: v for k, v in s.items() if k != "stage"}
        elif stage not in stages:
            start(stage, where)
        file, named = str(path), None
        if isinstance(s, str) and "." not in s:  # a step listed by name: its settings are in models/<name>.yaml
            named = s
            s, own, own_line = _named_step(named, uses, where, roots)
            if own is not None:
                file, line = str(own), own_line
        label = parse(s, where).label
        if named is not None:
            if label not in (named, f"{OD_MATRICES}.{named}"):
                raise SpecError(
                    f"{where}: the step listed as {named!r} is the step {label!r} (a model step goes by its spec "
                    f"file's name); list it as {label}, with its settings in models/{label}.yaml"
                )
            by_name.add(label)
        items.append(step_changes.Item(label, stage, s, where, file, line))
    # project.yaml's steps: takes steps out, moves and adds them, then changes their settings
    items, settings = step_changes.arrange(name, items, changes) if changes else (items, {})
    steps: list[StepDecl] = []
    for item in items:
        st = parse(item.raw, item.where)
        if item.added:  # by project.yaml's steps:
            if st.label != item.label:
                raise SpecError(f"{item.where}: the step it adds goes by {st.label!r}; name it {name}.{st.label}")
            st.file, st.line = added.get(item.label, (None, None))
        else:
            if item.label in settings:  # project.yaml's steps: changes this step; read it as changed
                st = parse(
                    step_changes.apply(item.raw, settings[item.label]),
                    f"{item.where} (with project.yaml steps: {name}.{item.label})",
                )
            st.file, st.line = item.file, item.line
        st.stage = item.stage
        steps.append(st)
    check_labels(name, steps)
    _check_blocks(name, steps, by_name, roots)
    publishes = {}
    for m, body in (raw.get("publishes") or {}).items():
        publishes[m] = MeasureDecl(name, m, body["key"], _as_list(body.get("by")))
    summaries = {}
    stray = find("summaries.yaml")
    if stray is not None:  # it would be read by nothing
        raise SpecError(f"{stray}: summaries.yaml belongs in the package's models/: move it to models/summaries.yaml")
    targets: dict = {}
    files = [r / "models" / "summaries.yaml" for r in roots if (r / "models" / "summaries.yaml").exists()]
    if files:  # every folder's file, merged by name: a project adds a summary or a target to the extension's
        with at_file(*files):
            merged = merge_summaries([(f, load_yaml(f.read_text()) or {}) for f in files])
            summaries = parse_summaries(merged, f"{name}/models/summaries.yaml")
            targets = parse_targets(merged["targets"], summaries, find, f"{name}/models/summaries.yaml")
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
    )


STEP_BLOCK = "step"  # the key of a model's file that holds the step's settings
_HAS_BLOCK = re.compile(rf"^{STEP_BLOCK}\s*:", re.MULTILINE)


def _listed(raw: object, name: str, lines: dict[tuple, int]):
    """Each entry of steps:, in order: (where, the entry, its stage when steps: is by stage, its line). steps: is
    a list of steps (a stage starts at stage:), or a mapping of each stage to the list of its steps."""
    if raw is None:
        return
    if isinstance(raw, dict):
        for stage, items in raw.items():
            if not isinstance(items, list) or not items:
                raise SpecError(f"{name}.steps.{stage}: a stage is a list of its steps, in order")
            for j, s in enumerate(items):
                yield f"{name}.steps.{stage}[{j}]", s, stage, lines.get(("steps", str(stage), j))
    elif isinstance(raw, list):
        for i, s in enumerate(raw):
            yield f"{name}.steps[{i}]", s, None, lines.get(("steps", i))
    else:
        raise SpecError(f"{name}.steps: is a list of steps, or a mapping of each stage to the list of its steps")


def _mapping(path: Path, where: str, rel: str) -> dict:
    raw = load_yaml(path.read_text())
    if raw is not None and not isinstance(raw, dict):
        raise SpecError(f"{where}: {rel} is not a mapping")
    return raw or {}


def _step_block(files: list[Path]) -> Path | None:
    """The first of a model's files, the project's own before those it extends, that has a step: block."""
    return next((f for f in files if _HAS_BLOCK.search(f.read_text())), None)


def _check_blocks(name: str, steps: list[StepDecl], named: set[str], roots: list[Path]) -> None:
    """A step written out in full takes nothing from the step: block of its file, so a block there is an error:
    its settings would be left out with no word."""
    for st in steps:
        if st.label in named:
            continue
        spec = Path(st.target) if st.kind == "model" else None
        stems = {st.label, *([spec.stem] if spec is not None and spec.parent.name == "models" else [])} - named
        for stem in sorted(stems):
            rel = f"models/{stem}.yaml"
            held = _step_block([r / rel for r in roots if (r / rel).exists()])
            if held is not None:
                raise SpecError(
                    f"{name}: {held}: its step: block is read only for a step package.yaml lists by its name, and the "
                    f"step {st.label} is written out in full; list it as {stem}, or move the block's settings there"
                )


def _named_step(named: str, uses: str | None, where: str, roots: list[Path]) -> tuple[dict, Path | None, int | None]:
    """A step listed by its name alone, as the step it stands for, with the file and line that hold its settings.
    The settings are the step: block of models/<name>.yaml, written as package.yaml would write them; a project whose
    file has no block (it replaces the spec only) keeps the block of the nearest project it extends that has one
    (step: {} says none). A step that does not say what it is (use:, model:, python:, od_matrices:) is <uses>.<name>
    when the extension uses: names has that model or step, and otherwise the spec the file holds."""
    from .extensions import find_step, offers  # here to avoid an import cycle

    rel = f"models/{named}.yaml"
    files = [r / rel for r in roots if (r / rel).exists()]
    path = files[0] if files else None  # the file that holds the settings, once a block is found
    body: dict = {}
    line, spec_there = None, False
    if path is not None:
        spec_there = bool(set(_mapping(path, where, rel)) - {STEP_BLOCK})
        held = _step_block(files)
        if held is not None:
            path = held
            body = _mapping(held, where, rel)[STEP_BLOCK] or {}
            if not isinstance(body, dict):
                raise SpecError(f"{where}: {rel}: step: is a mapping of the step's settings, such as {{with: {{...}}}}")
            line = key_lines(held.read_text()).get((STEP_BLOCK,))
    if "stage" in body:
        raise SpecError(f"{where}: {rel}: step: can't set stage:; the step's stage is where package.yaml lists it")
    s = dict(body)
    if not {"model", "python", "use", OD_MATRICES} & set(s):
        if uses is not None and offers(uses, named):
            s["use"] = f"{uses}.{named}"
        elif spec_there:
            s["model"] = rel
        elif path is None:
            raise SpecError(
                f"{where}: {named!r} is listed by name, and there is no {rel}"
                + (f" and no model or step {uses}.{named}" if uses else "; uses: names no extension to find it in")
            )
        else:
            raise SpecError(
                f"{where}: {rel} says no step: give use:, model:, python: or od_matrices: under step:"
                + (f" ({uses} has no model or step {named!r})" if uses else "")
            )
    if "use" in s and "spec" not in s and spec_there and find_step(s["use"]) is None:
        s["spec"] = rel  # the file is the model's spec
    if OD_MATRICES in s and isinstance(s[OD_MATRICES], dict) and "name" not in s[OD_MATRICES]:
        s[OD_MATRICES] = {**s[OD_MATRICES], "name": named}
    return s, path, line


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


def _od_step(package: str, s: dict, where: str, find) -> StepDecl:
    """od_matrices: sums the rows of a table into origin-destination matrices by class and period."""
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
    if isinstance(classes, str):  # supply.yaml#classes
        file, _, key = classes.partition("#")
        path = find(file)
        if path is None or not key:
            raise SpecError(f"{where}: od_matrices classes: {classes!r} should name file.yaml#key in the package")
        classes = (load_yaml(path.read_text()) or {}).get(key)
        if classes is None:
            raise SpecError(f"{where}: od_matrices classes: {file} has no {key}:")
    if not isinstance(classes, dict) or not classes:
        raise SpecError(f"{where}: od_matrices classes: maps each class to its modes, {{car: {{modes: [DRIVE]}}}}")
    table = body["from"]
    mine = {}
    for cls, c in classes.items():
        if not isinstance(c, dict):
            raise SpecError(f"{where}: od_matrices class {cls}: must be a mapping (modes, occupancy)")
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
    return StepDecl(package, OD_MATRICES, name, options)


def step_model(options: dict) -> tuple[str | None, str | None]:
    """(filter, name) a model step adds to its spec: an extension model with filter:
    chooses some of the rows, and is named after itself, since two such models can
    share one spec (tour mode choice and at-work subtour mode choice)."""
    f = options.get("filter")
    return (f, str(options["use"]).partition(".")[2]) if f is not None else (None, None)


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


def _use_step(s: dict, where: str, find) -> dict:
    """A step that uses an extension's model, as the model step it stands for: the
    project's spec with the extension's choosers, as:, link:, kind: and with:. Without
    spec:, the spec is models/<model>.yaml of the package."""
    from .extensions import extension_model, find_step  # here to avoid an import cycle

    ext_step = find_step(s["use"])
    if ext_step is not None:
        return _extension_step(s, where, find, ext_step)
    unknown = set(s) - {"use", "spec", "description", "with", "chunk_mb"}
    if unknown:
        raise SpecError(
            f"{where}: unknown keys {sorted(unknown)}; a use: step takes spec:, with:, "
            f"description: and chunk_mb:, and the extension's model says the rest"
        )
    model = extension_model(s["use"])
    spec = s.get("spec")
    if spec is None:
        spec = f"models/{str(s['use']).partition('.')[2]}.yaml"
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
