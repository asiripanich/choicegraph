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
from dataclasses import dataclass, field
from pathlib import Path

from .._yaml import load_yaml
from ..spec import SpecError
from ..yaml_lines import at_file, key_lines, shown
from . import expr as cexpr
from .columns import CheckDecl, ColumnDecl, merge, parse_attrs, parse_checks
from .runplan import check_labels
from .summaries import Summary, parse_summaries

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
class LoopDecl:
    """A `loop:` block: steps[first..last] of its package run again and again until
    the demand they sum (od_matrices) stops changing, or max_iterations. first and last count
    in the package; the run plan (core.runplan) holds the loop's place in the run."""

    name: str
    first: int  # index of its first step in PackageDecl.steps
    last: int  # index of its last step
    max_iterations: int
    demand_change: float | None = None  # until: {demand_change: 0.01}; None runs every iteration
    keep_versions: int | None = 2  # skim versions kept; None keeps every one
    average: str = "msa"  # how od_matrices inside it are averaged between iterations
    description: str = ""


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
    loops: list[LoopDecl] = field(default_factory=list)
    summaries: dict[str, Summary] = field(default_factory=dict)  # summaries.yaml, by name

    def loop_at(self, index: int) -> LoopDecl | None:
        """The loop whose first step is steps[index]."""
        return next((lp for lp in self.loops if lp.first == index), None)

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


def load_package(roots: str | Path | list) -> PackageDecl:
    """A package from one folder, or from several where the first folder that
    has a file wins (a project's files over an installed extension). A spec error
    names the file and line it points at."""
    roots = [Path(r) for r in (roots if isinstance(roots, (list, tuple)) else [roots])]

    def find(rel):
        return next((r / rel for r in roots if (r / rel).exists()), None)

    path = find("package.yaml")
    if path is None:
        raise SpecError(f"{roots[0]}: no package.yaml")
    with at_file(path, find("entities.yaml")):
        return _load_package(roots, path, find)


def _load_package(roots: list[Path], path: Path, find) -> PackageDecl:
    text = path.read_text()
    raw = load_yaml(text) or {}
    lines = key_lines(text)
    name = raw.get("package") or path.parent.name
    decl_raw = dict(raw)
    ent_path = find("entities.yaml")
    if ent_path is not None:
        extra = load_yaml(ent_path.read_text()) or {}
        for k in ("entities",):
            clash = set(extra.get(k) or {}) & set(decl_raw.get(k) or {})
            if clash:
                raise SpecError(f"{name}: {k} {sorted(clash)} are declared in both package.yaml and entities.yaml")
            decl_raw[k] = {**(decl_raw.get(k) or {}), **(extra.get(k) or {})}
    if "links" in decl_raw or (ent_path is not None and "links" in (load_yaml(ent_path.read_text()) or {})):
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
            raise SpecError(
                f"{where}: each step needs exactly one of 'model', 'python', 'use', 'od_matrices' or 'loop'"
            )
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
        if "with" in s and kind == "model" and "kind" not in s:
            raise SpecError(f"{where}: with: gives a kind's options; name the kind with kind:")
        if "with" in s and not isinstance(s["with"], dict):
            raise SpecError(f"{where}: with: must be a mapping of the step's options")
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

    steps: list[StepDecl] = []
    loops: list[LoopDecl] = []
    stage = name  # steps before the first stage: go by the package's name
    stages: set[str] = set()

    def start(new: str, where: str) -> str:
        if new in stages:
            raise SpecError(f"{where}: two stages are named {new!r}; a stage's steps follow one another")
        stages.add(new)
        return new

    for i, s in enumerate(raw.get("steps") or []):
        if isinstance(s, dict) and "loop" in s:
            loop = _loop(s, f"{name}.steps[{i}]", len(steps), loops)
            start(loop.name, f"{name}.steps[{i}]")  # a loop is a stage of its own
            stage = f"after {loop.name}"
            for j, inner in enumerate(s["loop"]["steps"]):
                where = f"{name}.steps[{i}].loop.steps[{j}]"
                if isinstance(inner, dict) and "loop" in inner:
                    raise SpecError(f"{where}: a loop cannot hold another loop")
                if isinstance(inner, dict) and "stage" in inner:
                    raise SpecError(f"{where}: a loop is one stage, named after the loop; take stage: out")
                st = parse(inner, where)
                st.stage = loop.name
                st.file, st.line = str(path), lines.get(("steps", i, "loop", "steps", j))
                steps.append(st)
            loop.last = len(steps) - 1
            loops.append(loop)
        else:
            if isinstance(s, dict) and "stage" in s:
                where = f"{name}.steps[{i}]"
                if not isinstance(s["stage"], str) or not s["stage"].strip():
                    raise SpecError(f"{where}: stage: is a name, such as Long-term choices")
                stage = start(s["stage"].strip(), where)
                s = {k: v for k, v in s.items() if k != "stage"}
            elif stage not in stages:
                start(stage, f"{name}.steps[{i}]")
            st = parse(s, f"{name}.steps[{i}]")
            st.file, st.line, st.stage = str(path), lines.get(("steps", i)), stage
            steps.append(st)
    check_labels(name, steps)
    publishes = {}
    for m, body in (raw.get("publishes") or {}).items():
        publishes[m] = MeasureDecl(name, m, body["key"], _as_list(body.get("by")))
    summaries = {}
    path = find("summaries.yaml")
    if path is not None:
        with at_file(path):
            summaries = parse_summaries(load_yaml(path.read_text()) or {}, f"{name}/summaries.yaml")
    return PackageDecl(
        name,
        roots,
        entities,
        links,
        steps,
        _as_list(raw.get("reads")),
        publishes,
        raw.get("description", ""),
        loops,
        summaries,
    )


LOOP_KEYS = {"name", "max_iterations", "average", "until", "keep_versions", "steps", "description"}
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


def _loop(s: dict, where: str, first: int, loops: list[LoopDecl]) -> LoopDecl:
    if set(s) != {"loop"}:
        raise SpecError(f"{where}: a loop step holds only loop:; put its settings inside it")
    body = s["loop"]
    if not isinstance(body, dict):
        raise SpecError(f"{where}: loop: must be a mapping (name, max_iterations, until, steps)")
    unknown = set(body) - LOOP_KEYS
    if unknown:
        raise SpecError(f"{where}: loop has unknown keys {sorted(unknown)}; it takes {sorted(LOOP_KEYS)}")
    name = body.get("name")
    if not isinstance(name, str) or not name:
        raise SpecError(f"{where}: a loop needs a name:")
    if any(lp.name == name for lp in loops):
        raise SpecError(f"{where}: two loops are named {name!r}")
    n = body.get("max_iterations")
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        raise SpecError(f"{where}: loop {name}: max_iterations: must be a whole number of 1 or more")
    average = body.get("average", {"matrices": "msa"})
    if average != {"matrices": "msa"}:
        raise SpecError(f"{where}: loop {name}: average: takes {{matrices: msa}}, the only averaging for now")
    until = body.get("until") or {}
    if not isinstance(until, dict) or set(until) - {"demand_change"}:
        raise SpecError(f"{where}: loop {name}: until: takes {{demand_change: 0.01}}")
    change = until.get("demand_change")
    if change is not None and (isinstance(change, bool) or not isinstance(change, (int, float)) or change <= 0):
        raise SpecError(f"{where}: loop {name}: demand_change: must be a number above 0, such as 0.01 for 1%")
    keep = body.get("keep_versions", 2)
    if keep != "all" and (not isinstance(keep, int) or isinstance(keep, bool) or keep < 1):
        raise SpecError(f"{where}: loop {name}: keep_versions: is a whole number of 1 or more, or all")
    inner = body.get("steps")
    if not isinstance(inner, list) or not inner:
        raise SpecError(f"{where}: loop {name}: steps: lists the steps it repeats")
    return LoopDecl(
        name,
        first,
        first,
        n,
        None if change is None else float(change),
        None if keep == "all" else keep,
        "msa",
        body.get("description", ""),
    )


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


def _use_step(s: dict, where: str, find) -> dict:
    """A step that uses an extension's model, as the model step it stands for: the
    project's spec with the extension's choosers, as:, link:, kind: and with:. Without
    spec:, the spec is models/<model>.yaml of the package."""
    from .extensions import extension_model  # here to avoid an import cycle

    unknown = set(s) - {"use", "spec", "description", "with", "chunk_mb"}
    if unknown:
        raise SpecError(
            f"{where}: unknown keys {sorted(unknown)}; a use: step takes spec:, with:, "
            f"description: and chunk_mb:, and the extension's model says the rest"
        )
    spec = s.get("spec")
    if spec is None:
        spec = f"models/{str(s['use']).partition('.')[2]}.yaml"
        if find(spec) is None:
            raise SpecError(
                f"{where}: use: {s['use']} has no spec: and no default {spec}; name the spec file with spec:"
            )
    model = extension_model(s["use"])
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

    def check(self) -> list[str]:
        """Problems that need no data: dangling links, name clashes, bad derived inputs."""
        problems = []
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
