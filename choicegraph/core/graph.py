"""The model system as a graph, read from a project folder without its data.

    g = describe("examples/mtc_small")
    g.problems                 # what `choicegraph lint` reports
    to_mermaid(g), to_dot(g), to_json(g), to_svg(g), to_html(g)

Nodes are entities, models, python steps, published measures and the skims.
Edges are the links between entities, who chooses (chooser) from what
(alternatives), what a step writes (a view column, a moved link, an update),
what a package publishes and who reads it, and the run order inside each
package. A python step's edges are what it names under reads: and writes: in
package.yaml; its code is read with `ast`, not run, and calls such as
step.table("firms") or world.update("buildings", ...) that touch something it does
not name are problems.

The SVG is laid out here (lanes per package in run order, entities on the
right, inputs on the left), so drawing needs no Graphviz and no network. The HTML page
(graph_page/) draws `g.depends` instead: which steps feed which, stage by stage.
"""

from __future__ import annotations

import ast
import html
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..spec import (
    CONSTANT_PREFIX,
    SKIM_NS,
    ChoiceModel,
    Ref,
    SpecError,
    is_constant_name,
    load_sample_spec,
    load_spec,
    reuse_loaded_specs,
)
from ..yaml_lines import at_file
from . import expr as cexpr
from .constants import Constants
from .choice import EntityChoice, ExtensionModel, compile_any, load_model, overlay_constants
from .contract import LOG, Contract, contract
from .decl import OD_MATRICES, Declarations, PackageDecl, StepDecl, load_package, step_model
from .store import relations_of
from .runplan import DEFAULT_FLOW, RunPlan, make_run_plan
from .depends import ALL, Dependency, Need, Touched, dependencies, label, needed_from_inputs, read_by
from .extensions import find_kind, package_roots
from .inputs import InputDecl, input_problems, need_notes, need_problems
from .model_files import model_files

ZONE_NS = {"orig", "dest"}
_WRITES = {"attach": "attach", "update": "update", "add": "add", "remove": "remove", "new_keys": "add"}
_LINKS = {"link": "link", "unlink": "unlink"}


@dataclass
class Node:
    id: str
    kind: str  # entity | model | python | measure | skims
    label: str
    package: str | None = None
    order: int | None = None  # step number inside its package
    detail: list[str] = field(default_factory=list)
    stage: str | None = None  # the stage a step belongs to (stage: in package.yaml)
    writes: list[str] = field(default_factory=list)  # what a step writes, column by column
    position: int | None = None  # where the step runs in the whole run (the plan's order, then the rest)


@dataclass
class Edge:
    src: str
    dst: str
    kind: str  # link | chooser | alternatives | writes | publishes | reads | uses | skims | next
    label: str = ""
    dashed: bool = False


@dataclass
class SystemGraph:
    name: str
    run: list[str]
    packages: list[str]
    plan: RunPlan = field(default_factory=RunPlan)  # the steps a run runs, in order (core.runplan)
    order_text: str = ""  # the plan on one line
    flow: str = DEFAULT_FLOW  # the flow of run: drawn (project.yaml's run:)
    descriptions: dict[str, str] = field(default_factory=dict)
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)
    depends: list[Dependency] = field(default_factory=list)  # step to step, worked out in depends.py
    touched: list[Touched] = field(default_factory=list)  # what each step reads and writes, in run order
    needs: list[Need] = field(default_factory=list)  # what the inputs must fill, in the order steps first read it
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # lint prints these; they don't fail it
    constants: Constants = field(default_factory=Constants)  # constants.yaml of the project and its parents
    constants_read: set[str] = field(default_factory=set)  # names of the constants (c.name) something reads

    def add(self, node: Node) -> Node:
        self.nodes.setdefault(node.id, node)
        return self.nodes[node.id]

    def edge(self, *args, **kw) -> None:
        e = Edge(*args, **kw)
        if e.src in self.nodes and e.dst in self.nodes and e not in self.edges:
            self.edges.append(e)

    @property
    def packages_in_order(self) -> list[str]:
        """The packages as a run runs them: those of the plan first, then the others."""
        return list(dict.fromkeys([*self.run, *self.packages]))

    @property
    def run_order(self) -> str:
        return self.order_text or " → ".join(self.run)


def _eid(name: str) -> str:
    return f"e:{name}"


def _sid(pkg: str, i: int) -> str:
    return f"s:{pkg}:{i}"


# ===================================================================== python steps
@dataclass
class _Scan:
    found: bool = False
    writes: list[tuple[str, str]] = field(default_factory=list)  # (entity, verb)
    links: list[tuple[str, str]] = field(default_factory=list)  # (link, verb)
    publishes: list[str] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)
    skims: list[str] = field(default_factory=list)  # names passed to .matrix / .lookup
    skim_writes: list[str] = field(default_factory=list)  # names added to a step.write_skims() writer
    world_skims: bool = False  # touches world.skims, current_skims or skim_catalog
    strings: set[str] = field(default_factory=set)
    doc: str = ""
    params: list[str] = field(default_factory=list)  # the function's arguments
    log_reads: bool = False  # step.log other than step.log.record
    log_records: bool = False  # step.log.record


def _kind(g: SystemGraph, where: str, step: StepDecl) -> dict[str, dict[str, list[str]]]:
    """What a model kind reads and writes besides its spec and its choice (side -> entity ->
    columns and links, or ALL for new rows), when the kind says: its `reads` and `writes`,
    given the spec and the step's with: options. A kind that fails is a problem of the graph,
    so lint shows it; a spec that does not load is reported where the step is drawn."""
    says: dict[str, dict[str, list[str]]] = {"reads": {}, "writes": {}}
    try:
        kind = find_kind(step.options["kind"])
        model = load_model(step.target, *step_model(step.options))
    except (SpecError, OSError, KeyError, TypeError, ValueError):
        return says  # an unknown kind or a spec that does not load: reported where the step is drawn
    for side in says:
        try:
            says[side] = kind.touches(side, model, step.options.get("with") or {})
        except SpecError as exc:
            g.problems.append(f"{where}: kind {step.options['kind']}: {exc}")
    return says


def _note_constants(g: SystemGraph, where: str, model, parts: list) -> None:
    """What the model reads of constants.yaml: the names its specs and its formulas (prepare:, filters) read,
    kept for the note about constants nothing reads, and a formula's unknown name is a problem here (a spec's
    is raised when it compiles, with the nearest name)."""
    formulas: list[str] = (
        [f for f in (model.chooser_filter, model.alt_filter) if f] if isinstance(model, EntityChoice) else []
    )
    for part in parts:
        if isinstance(part, ChoiceModel):
            g.constants_read |= {n[len(CONSTANT_PREFIX) :] for n in part.parameter_names() if is_constant_name(n)}
            if part.prepare is not None:
                formulas += [str(src) for src in part.prepare.derived.values()]
    for src in formulas:
        if not src:
            continue
        for name in sorted(cexpr.constants_read(cexpr.parse(src, where))):
            g.constants_read.add(name)
            if name not in g.constants:
                g.problems.append(
                    f"{where}: {src!r} reads c.{name}, which constants.yaml does not have{g.constants.near(name)}"
                )


def _chooses(step: StepDecl) -> bool:
    """False for a kind that works out columns and makes no choice (`chooses=False` on it)."""
    try:
        return find_kind(step.options["kind"]).chooses
    except SpecError:
        return True  # an unknown kind is reported where the step is drawn


def _scan_function(pkg: PackageDecl, dotted: str) -> _Scan:
    """What a python step does, read from its source with ast (it is not run)."""
    mod, _, fn = dotted.rpartition(".")
    path = pkg.find(f"{mod}.py") if mod else None
    out = _Scan()
    if path is None:
        return out
    tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
    func = next((n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == fn), None)
    if func is None:
        return out
    out.found = True
    out.doc = (ast.get_docstring(func) or "").split("\n\n")[0].replace("\n", " ")
    out.params = [a.arg for a in func.args.args]
    logs = records = 0
    writers = {  # names bound by `with step.write_skims() as w`
        item.optional_vars.id
        for node in ast.walk(func)
        if isinstance(node, ast.With)
        for item in node.items
        if isinstance(item.context_expr, ast.Call)
        and isinstance(item.context_expr.func, ast.Attribute)
        and item.context_expr.func.attr == "write_skims"
        and isinstance(item.optional_vars, ast.Name)
    }
    for node in ast.walk(func):
        if isinstance(node, ast.Attribute) and node.attr == "log" and isinstance(node.value, ast.Name):
            logs += 1
        if isinstance(node, ast.Attribute) and node.attr == "record" and isinstance(node.value, ast.Attribute):
            records += node.value.attr == "log"
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.strings.add(node.value)
        if (
            isinstance(node, ast.Attribute)
            and node.attr in ("skims", "current_skims", "skim_catalog")
            and isinstance(node.value, ast.Attribute)
            and node.value.attr == "world"
        ):
            out.world_skims = True
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args):
            continue
        first = node.args[0]
        if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
            continue
        verb, arg = node.func.attr, first.value
        if verb == "add" and isinstance(node.func.value, ast.Name) and node.func.value.id in writers:
            out.skim_writes.append(arg)
        elif verb in _WRITES:
            out.writes.append((arg, _WRITES[verb]))
        elif verb in _LINKS:
            out.links.append((arg, _LINKS[verb]))
        elif verb == "publish":
            out.publishes.append(arg)
        elif verb in ("table", "view", "raw", "measure"):
            out.reads.append(arg)
        elif verb in ("matrix", "lookup"):
            out.skims.append(arg)
    out.log_records, out.log_reads = records > 0, logs > records
    return out


# ===================================================================== describe
def _schema_problems(folders: list[Path], decl: Declarations, names: list[str]) -> list[str]:
    """Unknown keys and wrong shapes in project.yaml and constants.yaml (and those of each project it extends), each
    package's package.yaml and entities.yaml, and the spec of every model step, by file and line."""
    from ..schema import check

    files: list[tuple[Path, str]] = [(Path(f) / "project.yaml", "project") for f in folders]
    files += [(Path(f) / "constants.yaml", "constants") for f in folders]
    for name in names:
        try:
            roots = package_roots(folders, name)
        except SpecError:
            continue  # reported when the package is loaded
        for fname, kind in (
            ("package.yaml", "package"),
            ("entities.yaml", "entities"),
            ("models/summaries.yaml", "summaries"),
        ):
            # entities.yaml of every folder (each adds to the one below); any other file, the first
            found = [r / fname for r in roots if (r / fname).exists()]
            files += [(f, kind) for f in (found if kind == "entities" else found[:1])]
    for pkg in decl.packages.values():
        files += [(Path(st.target), "model") for st in pkg.steps if st.kind == "model"]
    seen: set[Path] = set()
    out: list[str] = []
    for f, kind in files:
        if f.resolve() not in seen and f.exists():
            seen.add(f.resolve())
            out += check(f, kind)
    return out


def describe(
    root: str | Path,
    packages: list[str] | None = None,
    options: dict | None = None,
    config: str | Path | None = None,
    flow: str | None = None,
    scenario: str | None = None,
) -> SystemGraph:
    """Read project.yaml, the packages and their models into a graph. Problems
    that need no data are collected in .problems rather than raised, so a broken
    project still draws. flow: which of project.yaml's flows of run: to draw (None: the first).
    scenario: a file of scenarios/ to apply (core.scenarios); its coefficient changes are checked too."""
    with reuse_loaded_specs():
        return _describe(root, packages, options, config, flow, scenario)


def _spec_files(decl: Declarations, names, problems: list[str]) -> dict[str, InputDecl]:
    """An inputs: entry for each table that a model spec names under files: (core.model_files)."""
    specs = []
    for name in names:
        for step in decl.packages[name].steps if name in decl.packages else []:
            if step.kind == "model":
                try:
                    specs.append((Path(step.target).name, load_model(step.target, *step_model(step.options))))
                except (SpecError, OSError, KeyError, TypeError, ValueError):
                    continue  # the step's own node reports it
    try:
        found = model_files(specs)
    except SpecError as exc:
        problems.append(str(exc))
        return {}
    return {t: InputDecl(t, file=path, comment="#", number_rows=True) for t, (path, _) in found.items()}


def _describe(
    root: str | Path,
    packages: list[str] | None,
    options: dict | None,
    config: str | Path | None = None,
    flow: str | None = None,
    scenario: str | None = None,
) -> SystemGraph:
    from .project import ProjectDecl, check_scenario  # here to avoid an import cycle

    pdecl = ProjectDecl.load(root, config, flow, scenario)
    names = packages or pdecl.packages
    title = pdecl.name if set(names) == set(pdecl.packages) else f"{pdecl.name}: {', '.join(names)}"
    g = SystemGraph(title, [], list(names))
    g.constants = pdecl.constants
    decl = Declarations()
    for name in names:
        try:
            decl.add(load_package(package_roots(pdecl.folders, name)))
        except (SpecError, OSError) as exc:
            g.problems.append(f"package {name}: {exc}")
    g.problems = _schema_problems(pdecl.folders, decl, names) + g.problems + decl.check(pdecl.constants)
    g.problems += check_scenario(pdecl, decl, list(names))
    g.constants_read |= decl.constants_read
    try:
        plan = make_run_plan(decl, pdecl.run, names, packages=pdecl.packages)
    except SpecError as exc:
        g.problems.append(str(exc))
        plan = make_run_plan(decl, None, names, packages=pdecl.packages)  # so that the rest is still checked
    g.plan, g.run, g.order_text = plan, plan.packages, plan.order(decl)
    g.flow = pdecl.flow
    g.descriptions = {n: p.description for n, p in decl.packages.items()}

    for e in decl.entities.values():
        detail = [f"key {e.key}"]
        if e.attrs:
            detail.append("attrs: " + ", ".join(e.attrs))
        if e.derived:
            detail.append("derived: " + ", ".join(e.derived))
        if e.weight:
            detail.append("weighted rows")
        if e.alias:
            detail.append(f"in specs: {e.alias}")
        used = sorted({f"{n}@{p}" for src in e.derived.values() for n, p in cexpr.skims_used(cexpr.parse(src))})
        if used:
            detail.append("derived from skims: " + ", ".join(used))
        g.add(Node(_eid(e.name), "entity", e.name, detail=detail))
        if used:  # derived columns that read skims (skim(...))
            g.add(Node("skims", "skims", "skims", detail=["level of service by origin, destination and period"]))
            g.edge("skims", _eid(e.name), "skims", ", ".join(used))
    for link in decl.links.values():
        g.edge(
            _eid(link.source),
            _eid(link.target),
            "link",
            link.name + (" (many)" if link.many else ""),
        )
    for m in decl.measures.values():
        g.add(
            Node(
                f"m:{m.qualified}",
                "measure",
                m.qualified,
                m.package,
                detail=[f"by {m.key}" + (f" and {', '.join(m.by)}" if m.by else ""), f"published by {m.package}"],
            )
        )

    aliases = {e.alias: e.name for e in decl.entities.values() if e.alias}
    made: dict[str, set[str]] = {}  # columns earlier steps make: entity -> names (as:, attach)
    scans: dict[tuple[str, str], _Scan] = {}
    kinds: dict[tuple[str, int], dict[str, dict[str, list[str]]]] = {}  # what each model kind says it touches
    for name in names:
        pkg = decl.packages.get(name)
        if pkg is None:
            continue
        for i, step in enumerate(pkg.steps):
            for fn in (
                [step.target] if step.kind == "python" else ([step.options["then"]] if "then" in step.options else [])
            ):
                if "use" in step.options:  # an extension's own step: its reads and writes come from its settings
                    scans[(name, fn)] = s = _Scan(found=True, doc=step.options.get("description") or "")
                else:
                    scans[(name, fn)] = s = _scan_function(pkg, fn)
                if not s.found:
                    g.problems.append(f"{name}.steps[{i}]: python function {fn!r} not found in the package folder")
                for ent, verb in s.writes:
                    if verb == "attach":
                        made.setdefault(ent, set()).update(s.strings)
            if "reads" in step.options:  # a python step or a then: hook: the columns it names
                for col in step.options.get("writes") or []:
                    ent, dot, rest = col.partition(".")
                    if dot and ent in decl.entities:
                        made.setdefault(ent, set()).add(rest)
            if step.kind == "model" and "as" in step.options:
                spec = step.options["as"]
                column = spec if isinstance(spec, str) else next(iter(spec))
                made.setdefault("*", set()).add(column)
            if step.kind == "model" and "kind" in step.options:  # columns a kind writes
                kinds[(name, i)] = _kind(g, f"{name}.steps[{i}]", step)
                for ent, cols in kinds[(name, i)]["writes"].items():
                    made.setdefault(ent, set()).update(c for c in cols if c != ALL)

    touched: dict[str, Touched] = {}
    for name in names:
        pkg = decl.packages.get(name)
        if pkg is None:
            continue
        for i, step in enumerate(pkg.steps):
            lp = plan.loop_of_step(name, i)
            t = touched[_sid(name, i)] = Touched(
                _sid(name, i), name, lp.name if lp else None, plan.position(name, i) is not None
            )
            _add_step(g, decl, t, pkg, i, step, scans, kinds, made, aliases)
            loop = lp
            if loop is not None and _sid(name, i) in g.nodes:
                until = f" until demand changes under {loop.demand_change:g}" if loop.demand_change else ""
                g.nodes[_sid(name, i)].detail.append(
                    f"in loop {loop.name}: repeats up to {loop.max_iterations} times{until}"
                )
        for r in pkg.reads:
            if f"m:{r}" not in g.nodes:
                continue
            readers = [e for e in g.edges if e.kind == "reads" and e.src == f"m:{r}" and e.dst.startswith(f"s:{name}:")]
            if not readers:
                g.problems.append(f"package {name} lists {r} under reads but no model in it reads it")
    for name in names:
        pkg = decl.packages.get(name)
        if pkg is not None:
            _check_summaries(g, decl, pkg, made)
    if set(names) == set(pdecl.packages):  # some of the packages may not have every table
        g.problems += _step_problems(decl, names, made)
    for m in decl.measures.values():
        if not any(e.kind == "publishes" and e.dst == f"m:{m.qualified}" for e in g.edges):
            g.problems.append(f"measure {m.qualified}: no step of {m.package} publishes it")
    g.problems += _skim_problems(g, {**pdecl.options, **(options or {})}, pdecl, touched.values())
    if set(names) == set(pdecl.packages):  # some of the packages may not have every table
        g.problems += input_problems(pdecl.inputs, decl, pdecl.folders, {**pdecl.options, **(options or {})})
    if set(names) == set(pdecl.packages):  # some of the packages may not read every constant
        g.notes += [
            f"constants.yaml ({pdecl.constants.origins[n]}): c.{n} is read by nothing"
            for n in pdecl.constants
            if n not in g.constants_read
        ]
    g.problems = [_at_step(p, decl, names) for p in g.problems]
    in_order = [_sid(p, i) for p, i in plan.steps]  # the run's steps in the order they run, then the rest
    rest = [t.step for p in g.packages_in_order for t in touched.values() if t.package == p and t.step not in in_order]
    ran = [touched[sid] for sid in [*in_order, *rest] if sid in touched and sid in g.nodes]
    unplanned = [n.id for p in g.packages_in_order for n in g.nodes.values() if n.package == p and n.order]
    for k, sid in enumerate(dict.fromkeys([*in_order, *rest, *unplanned])):  # the page draws boxes in this order
        if sid in g.nodes:
            g.nodes[sid].position = k
    for one in (in_order, rest):  # the order the steps of one package run in
        for a, b in zip(one, one[1:]):
            if a.rpartition(":")[0] == b.rpartition(":")[0]:
                g.edge(a, b, "next")
    for t in ran:
        g.nodes[t.step].stage = decl.packages[t.package].steps[int(t.step.rpartition(":")[2])].stage
        g.nodes[t.step].writes = sorted(label(*w) for w in t.writes if w[0] != "log")
    g.touched = ran
    g.depends = dependencies(decl, ran)
    for lp in plan.loops:  # what a loop needs to be worth repeating
        inside = {_sid(*plan.steps[k]) for k in range(lp.first, lp.last + 1)}
        if lp.demand_change is not None and not any(
            decl.packages[plan.steps[k][0]].steps[plan.steps[k][1]].kind == OD_MATRICES
            for k in range(lp.first, lp.last + 1)
        ):
            g.problems.append(
                f"run: loop {lp.name}: until: demand_change measures the trips an od_matrices step sums, and no step "
                f"in the loop is one; add one inside the loop, or take until: out"
            )
        if not any(d.feedback and d.src in inside and d.dst in inside for d in g.depends):
            g.notes.append(
                f"loop {lp.name}: no step in it writes skims or a measure that an earlier step of it reads, "
                f"so nothing feeds back from one pass to the next"
            )
    g.needs = needed_from_inputs(decl, ran)
    if set(names) == set(pdecl.packages):
        g.notes += need_notes(g.needs) if pdecl.inputs else []
        entries = dict(pdecl.inputs)
        if entries:  # the files the specs name (files:) fill their tables too
            entries.update(_spec_files(decl, names, g.problems))
        g.problems += [
            _at_step(p, decl, names)
            for p in need_problems(
                g.needs,
                g.nodes,
                entries,
                decl,
                pdecl.root,
                {**pdecl.options, **(options or {})},
                bool(pdecl.data),
            )
        ]
    return g


def _skim_problems(g: SystemGraph, options: dict, pdecl, touched) -> list[str]:
    """Skims that steps read and no store holds. Only the stores' manifests are read,
    and only when every store project.yaml names is there."""
    try:
        store, _, small = pdecl.skims or (None, [], None)
        folders = [f for f in (store, small) if f is not None]
        stores = [pdecl.root / f.format(**options) for f in folders]
    except (KeyError, IndexError):
        return []  # an option the store's path needs is not set: run reports it
    manifests = [store / "manifest.json" for store in stores]
    if not manifests or not all(m.exists() for m in manifests):
        return []
    have = {e["name"] for m in manifests for e in json.loads(m.read_text())["matrices"]}
    have |= {name for t in touched for where, name in t.writes if where == "skims"}
    out = []
    for t in touched:
        missing = sorted(name for where, name in t.reads if where == "skims" and name not in have and name != ALL)
        if missing and t.step in g.nodes:
            i = t.step.rpartition(":")[2]
            out.append(
                f"{t.package}.steps[{i}] {g.nodes[t.step].label}: reads skims that no store holds: {', '.join(missing)}"
            )
    return out


_LOCATED = re.compile(r"(\S+\.(ya?ml|csv|py)(:\d+)?): ")


def _step_problems(decl, names: list[str], made: dict[str, set[str]]) -> list[str]:
    """What the extension steps of the run say about the names in their settings (find_step(...).check)."""
    from .extensions import find_step

    found: list[str] = []
    for n in names:
        pkg = decl.packages.get(n)
        for step in pkg.steps if pkg is not None else ():
            ext = find_step(step.options["use"]) if step.kind == "python" and "use" in step.options else None
            if ext is None or ext.check is None:
                continue

            def known(table: str) -> set[str]:
                return _known(decl, table) | made.get(table, set()) | made.get("*", set())

            found += [f"{step.package}.{step.label}: {p}" for p in ext.check(step.options["with"], decl, known, None)]
    return found


def _at_step(problem: str, decl: Declarations, names) -> str:
    """A problem about a step, with the step's file and line in front (package.yaml:12:),
    unless it already points into a file of its own (a model spec's line), which then
    goes first, where editors and terminals look for it."""
    m = _LOCATED.search(problem)
    if m:
        return problem if m.start() == 0 else f"{m.group(1)}: {problem[: m.start()]}{problem[m.end() :]}"
    for name in names:
        pkg = decl.packages.get(name)
        if pkg is None or not problem.startswith(f"{name}.steps["):
            continue
        for i, step in enumerate(pkg.steps):
            prefix = f"{name}.steps[{i}]"
            if problem.startswith(prefix) and problem[len(prefix) : len(prefix) + 1] in (" ", ":") and step.at:
                return f"{step.at}: {problem}"
    return problem


def _add_step(
    g: SystemGraph,
    decl: Declarations,
    t: Touched,
    pkg: PackageDecl,
    i: int,
    step: StepDecl,
    scans: dict,
    kinds: dict,
    made: dict,
    aliases: dict,
) -> None:
    where = f"{pkg.name}.steps[{i}]"
    sid = _sid(pkg.name, i)
    if step.kind == OD_MATRICES:
        _add_od_step(g, decl, t, pkg, i, step, made)
        return
    if step.kind == "python":
        s = scans[(pkg.name, step.target)]
        detail = [step.options.get("description") or s.doc or "python step"]
        node = g.add(Node(sid, "python", step.label, pkg.name, i + 1, detail))
        named = _python_edges(g, decl, t, sid, step, s, where, made)
        if named:
            node.detail.append("reads " + ", ".join(named))
        declared = step.options.get("skims") or []
        t.read("skims", declared)
        if s.world_skims:
            g.problems.append(
                f"{where} {step.label}: reads skims through the world; name them under skims: "
                f"in package.yaml and read them through step.skims"
            )
        for name in dict.fromkeys(s.skims):
            if name not in declared:
                g.problems.append(
                    f"{where} {step.label}: reads skim {name!r}, which is not under skims: "
                    f"for this step in package.yaml"
                )
        if declared:
            node.detail.append("skims " + ", ".join(declared))
            g.add(Node("skims", "skims", "skims", detail=["level of service by origin, destination and period"]))
            g.edge("skims", sid, "skims", ", ".join(declared))
        return

    try:
        model = load_model(step.target, *step_model(step.options))
    except (SpecError, OSError, KeyError, TypeError, ValueError) as exc:
        g.add(Node(sid, "model", step.label, pkg.name, i + 1, [f"cannot load: {exc}"]))
        g.problems.append(f"{where}: {exc}")
        return
    made.setdefault(MODELS, set()).add(getattr(model, "name", None) or model.spec.name)  # for od_matrices mode:
    overlay_constants(model, g.constants)
    try:
        with at_file(step.target):
            compile_any(model)
    except (SpecError, OSError, KeyError, ValueError) as exc:
        g.problems.append(f"{where} {step.label}: {exc}")

    parts = [model, getattr(model, "spec", None)]
    parts += model.parts() if isinstance(model, ExtensionModel) else []
    _note_constants(g, where, model, parts)
    g.notes += [n for p in parts for n in getattr(p, "notes", ()) if n not in g.notes]
    for part in parts:
        if isinstance(part, ChoiceModel):
            _note_unavailable_coefficients(g, where, part)

    spec: ExtensionModel | ChoiceModel
    own: set[str] = set()  # columns the model's prepare: makes for itself
    prepared = Touched(sid, pkg.name)
    if isinstance(model, ExtensionModel):  # a model the extension runs through a kind
        spec, chooser, alts, measures = model, model.choosers, None, []
        known = None
        if chooser in decl.entities:
            known = _known(decl, chooser) | made.get(chooser, set()) | made.get("*", set())
        detail, found, wanted = model.check(known, decl.entities[chooser].key if chooser in decl.entities else None)
        g.problems += [f"{where} {model.name}: {p}" for p in found]
        if "kind" not in step.options:
            g.problems.append(f"{where} {model.name}: this type of spec is run by a model kind; name one with kind:")
        filled = model.filled_by_kind()  # the kind fills these in before the model runs
        t.read(chooser, wanted - filled)
        refs = set().union(*(m.requires() for m in model.parts()))
        ranked = {**made, chooser: made.get(chooser, set()) | filled}
        for part in model.parts():  # a member model may read what the kind fills
            _check_named_refs(g, decl, t, where, part, part.requires(), ranked, aliases)
    elif isinstance(model, EntityChoice):
        spec = model.spec
        chooser, alts = model.chooser, model.alternatives
        detail = [
            f"{chooser}{f'[{model.chooser_filter}]' if model.chooser_filter else ''} choose "
            f"{alts}{f'[{model.alt_filter}]' if model.alt_filter else ''}"
        ]
        if model.shadow_pricing:
            c = model.shadow_pricing
            detail.append(f"shadow_pricing: {c.supply}" + (f" for {c.demand}" if c.demand else "") + f", {c.balance}")
        reads = model.reads()
        if alts not in decl.entities:
            g.problems.append(f"{where} {spec.name}: alternatives {alts!r} is not a declared entity")
        else:
            _check_attrs(g, decl, t, where, spec.name, alts, reads["alternatives"], made, "alternatives")
        if chooser in decl.entities:
            _check_attrs(g, decl, t, where, spec.name, chooser, reads["chooser"], made, "chooser")
        for ref in model.measures:
            if ref.measure not in decl.measures:
                g.problems.append(f"{where} {spec.name}: reads {ref.measure}, which no loaded package publishes")
            elif ref.measure not in pkg.reads:
                g.problems.append(f"{where} {spec.name}: reads {ref.measure}; list it under reads: in package.yaml")
        measures = [ref.measure for ref in model.measures]
        t.read("measures", measures)
        refs = spec.requires()
        t.read("skims", [r.skim for r in refs if r.ns in SKIM_NS])
    else:
        spec = model
        chooser, alts = model.choosers, model.alternatives_from
        names = [a.name for a in model.alternatives]
        shown = ", ".join(names[:4]) + (f" +{len(names) - 4}" if len(names) > 4 else "")
        detail = [f"{chooser} choose " + (alts if alts else f"{shown}") + f" ({model.kind.replace('_', ' ')})"]
        refs = model.requires()
        measures = []
        uses = sorted({r.ns for r in refs} - {"chooser", "p"})
        if uses:
            detail.append("reads " + ", ".join(uses))
        prep = model.prepare
        if prep is not None:  # columns this model makes, for itself only
            own = set(prep.columns)
            made = {**made, chooser: made.get(chooser, set()) | own}
            shown_own = [c for c in prep.columns if not prep.lookup or c not in prep.lookup.columns]
            if shown_own:
                detail.append("prepares " + ", ".join(shown_own))
            if prep.lookup:
                detail.append(f"draws from {Path(prep.lookup.table).name} by " + ", ".join(prep.lookup.keys))
            _check_prepare(g, decl, prepared, pkg, where, model, made)
        _check_logsums(g, decl, t, where, model, made, aliases, detail)
        _check_sample(g, decl, t, where, model, made, aliases, detail)
        seq = model.sequence
        if seq is not None:  # rounds fill <carry>_previous on the choosers
            made = {**made, chooser: made.get(chooser, set()) | set(seq.previous_columns)}
            detail.append(
                f"in rounds by {seq.rounds}, filling {seq.timetable} windows"
                if seq.timetable
                else f"in rounds by {seq.rounds}, each seeing the rounds before"
            )
            if seq.inside:
                detail.append(f"inside the {seq.timetable}'s {seq.inside[0]}..{seq.inside[1]}")
            if seq.keep:  # later steps read the kept times
                made.setdefault(chooser, set()).update(seq.keep)
                detail.append("keeps " + ", ".join(seq.keep))
                t.write(chooser, seq.keep)
            known = _known(decl, chooser) | made[chooser] | made.get("*", set()) if chooser in decl.entities else None
            for col in {seq.rounds, seq.previous_by} - {seq.timetable, None}:
                if known is not None and col not in known:
                    g.problems.append(
                        f"{where} {model.name}: sequence reads {chooser}.{col}, which {chooser} does not declare"
                    )
            t.read(chooser, {seq.rounds, seq.previous_by, seq.timetable} - {None})
            if alts in decl.entities:  # the alternatives' windows, what the next round sees and what is kept
                t.read(alts, {*(("start", "end") if seq.timetable else ()), *seq.carry, *seq.keep})
            if seq.timetable:
                link = decl.link(chooser, seq.timetable)
                if link is not None and seq.inside and link.target in decl.entities:
                    t.read(link.target, seq.inside)  # the owner's own span
                if link is None:
                    g.problems.append(
                        f"{where} {model.name}: sequence.timetable {seq.timetable!r} is not a link from {chooser}"
                    )
                elif not seq.inside:  # the windows, which every such model reads and fills
                    t.read("timetable", [link.target])
                    t.write("timetable", [link.target])
        _check_named_refs(g, decl, t, where, model, refs, made, aliases)
    t.reads = {r for r in t.reads if r[0] != chooser or r[1] not in own} | prepared.reads
    t.write("log", [spec.name])
    for used in (chooser, alts):
        if used in decl.entities:  # reading a table's rows
            t.read(used, [decl.entities[used].key])
    if chooser not in decl.entities:
        g.problems.append(f"{where} {spec.name}: chooser {chooser!r} is not a declared entity")

    opts = step.options
    if "use" in opts:
        detail.insert(1, f"use: {opts['use']}")
        if opts["choosers"] != chooser:
            g.problems.append(
                f"{where} {spec.name}: {opts['use']} is chosen by {opts['choosers']}, "
                f"but the spec has {chooser} choosing"
            )
    if "as" in opts:
        a = opts["as"]
        t.write(chooser, [a] if isinstance(a, str) else a)
        detail.append(f"as: {a}" if isinstance(a, str) else "as: " + ", ".join(f"{k} = {v}" for k, v in a.items()))
    if "link" in opts:
        detail.append(f"link: {opts['link']}")
    if "then" in opts:
        detail.append(f"then: {opts['then']}")
    if "kind" in opts:
        detail.insert(1, f"kind: {opts['kind']}")
        try:
            find_kind(opts["kind"])
        except SpecError as exc:
            g.problems.append(f"{where} {spec.name}: {exc}")
    g.add(Node(sid, "model", spec.name, pkg.name, i + 1, detail))

    g.edge(_eid(chooser), sid, "chooser", "chooses")
    if alts:
        g.edge(sid, _eid(alts), "alternatives", "from")
    for m in measures:
        g.edge(f"m:{m}", sid, "reads", m.split(".")[-1])
    if any(r.ns in SKIM_NS for r in refs):
        g.add(Node("skims", "skims", "skims", detail=["level of service by origin, destination and period"]))
        g.edge("skims", sid, "skims")
    if "as" in opts:
        a = opts["as"]
        g.edge(sid, _eid(chooser), "writes", a if isinstance(a, str) else next(iter(a)), dashed=True)
    if "kind" in opts:
        if not _chooses(step):
            detail[0] = f"works out {chooser} columns; nothing is chosen"
            t.writes.discard(("log", spec.name))
        for ent, cols in kinds.get((pkg.name, i), {}).get("reads", {}).items():
            t.read(ent, cols)
        for ent, cols in kinds.get((pkg.name, i), {}).get("writes", {}).items():
            t.write(ent, cols)
            detail.append("writes " + ", ".join(label(ent, c) for c in cols))
            g.edge(sid, _eid(ent), "writes", ", ".join("rows" if c == ALL else c for c in cols), dashed=True)
    if "link" in opts:
        link = decl.link(chooser, opts["link"])
        if link is None:
            g.problems.append(f"{where} {spec.name}: link {opts['link']!r} is not declared on {chooser}")
        else:
            if link.target != alts:
                g.problems.append(
                    f"{where} {spec.name}: link {link.name} goes {link.source} → {link.target}, "
                    f"but the model has {chooser} choosing {alts}"
                )
            g.edge(sid, _eid(link.source), "writes", link.name, dashed=True)
            t.write(link.source, [link.name])
    if "then" in opts:
        named = _python_edges(g, decl, t, sid, step, scans[(pkg.name, opts["then"])], where, made)
        if named:
            detail.append(f"then {opts['then']} reads " + ", ".join(named))


MODELS = "@models"  # made[MODELS]: names of the models that run before a step


def _add_od_step(
    g: SystemGraph, decl: Declarations, t: Touched, pkg: PackageDecl, i: int, step: StepDecl, made: dict
) -> None:
    """An od_matrices step: a box like a python step's, its table's edge, and checks on its columns."""
    where, sid, o = f"{pkg.name}.steps[{i}] {step.label}", _sid(pkg.name, i), step.options
    table = o["from"]
    legs = o["legs"]
    periods = [p for _, _, p in legs if p]
    detail = [
        o.get("description") or f"sums {table} into origin-destination matrices by class and period",
        "classes " + ", ".join(o["classes"]),
    ]
    if o.get("mode"):
        detail.append(f"modes from {o['mode']}")
    elif o.get("mode_column"):
        detail.append(f"modes from {table}.{o['mode_column']}")
    g.add(Node(sid, "python", step.label, pkg.name, i + 1, detail))
    t.write(OD_MATRICES, [step.target])
    if o.get("mode"):
        t.read("log", [o["mode"]])
    if table not in decl.entities:
        g.problems.append(f"{where}: from: {table!r} is not a declared table")
        return
    g.edge(_eid(table), sid, "uses", "reads")
    known = _known(decl, table) | made.get(table, set()) | made.get("*", set())
    named = [o.get("mode_column"), o.get("weight"), *(c.get("where") for c in o["classes"].values())]
    cols = list(dict.fromkeys([legs[0][0], legs[0][1], *periods, *filter(None, named)]))
    t.read(table, [decl.entities[table].key, *cols])
    for col in cols:
        if col not in known:
            g.problems.append(f"{where}: reads {table}.{col}, which {table} does not declare and no earlier step makes")
    if o.get("mode") and o["mode"] not in made.get(MODELS, set()):
        g.problems.append(f"{where}: mode: {o['mode']!r} is not a model that runs before it")


def _check_summaries(g: SystemGraph, decl: Declarations, pkg: PackageDecl, made: dict[str, set[str]]) -> None:
    """models/summaries.yaml: its tables are declared, its columns are there after the run
    and its Python functions exist."""
    for s in pkg.summaries.values():
        where = f"{pkg.name}/models/summaries.yaml: summaries.{s.name}"
        for table in s.tables() if s.kind == "python" else [s.table]:
            if table not in decl.entities:
                g.problems.append(f"{where}: {table!r} is not a declared table")
        for table in s.tables():  # a python summary that names columns (trips.auto_distance)
            if table in decl.entities:
                known = _known(decl, table) | made.get(table, set()) | made.get("*", set())
                for col in sorted(s.wanted(table) or ()):
                    if col not in known:
                        g.problems.append(
                            f"{where}: reads {table}.{col}, which {table} does not declare and no step makes"
                        )
        for other in s.summaries:
            if other not in pkg.summaries:
                g.problems.append(
                    f"{where}: summaries: names {other!r}, which {pkg.name}'s summaries.yaml does not have"
                )
            elif s.name in _summaries_under(pkg, other):
                g.problems.append(f"{where}: summaries: {other} takes {s.name}, so neither can be worked out first")
        if s.function is not None:
            if not _scan_function(pkg, s.function).found:
                g.problems.append(f"{where}: python function {s.function!r} not found in the package folder")
        elif s.table in decl.entities:
            known = _known(decl, s.table) | made.get(s.table, set()) | made.get("*", set())
            for col in s.columns():
                if col not in known:
                    g.problems.append(
                        f"{where}: reads {s.table}.{col}, which {s.table} does not declare and no step makes"
                    )


def _summaries_under(pkg: PackageDecl, name: str) -> set[str]:
    """The summaries that summary `name` takes, and the ones those take, and so on."""
    out: set[str] = set()
    todo = [name]
    while todo:
        s = pkg.summaries.get(todo.pop())
        for other in s.summaries if s is not None else ():
            if other not in out:
                out.add(other)
                todo.append(other)
    return out


def _python_edges(
    g: SystemGraph, decl: Declarations, t: Touched, sid: str, step: StepDecl, s: _Scan, where: str, made: dict
) -> list[str]:
    """Edges for what a python step or a then: hook names under reads: and writes:, and
    problems where its names don't fit the declarations or its code touches more. The
    names it reads, for the step's box."""
    c, problems = contract(decl, step, where)
    g.problems.extend(problems)
    _python_touches(t, decl, step, c, s, made)
    for name in sorted(c.reads):
        if name in decl.entities:
            g.edge(_eid(name), sid, "uses", "reads")
        elif name in decl.measures:
            g.edge(f"m:{name}", sid, "reads", name.split(".")[-1])
        elif name.startswith(f"{OD_MATRICES}."):
            maker = next((n.id for n in g.nodes.values() if n.kind == "python" and n.label == name), None)
            if maker is not None:
                g.edge(maker, sid, "uses", "matrices")
    for ent, cols in sorted(c.read_columns.items()):  # a column read by name is declared or made before the step
        known = _known(decl, ent) | made.get(ent, set()) | made.get("*", set())
        for col in sorted(cols - known):
            g.problems.append(f"{c.where}: reads {ent}.{col}, which {ent} does not declare and no earlier step makes")
    for ent in sorted(c.rows):
        g.edge(sid, _eid(ent), "writes", "rows", dashed=True)
    for ent, cols in sorted(c.columns.items()):
        g.edge(sid, _eid(ent), "writes", ", ".join(sorted(cols)), dashed=True)
    for name in sorted(c.links):
        link = decl.links[name]
        g.edge(sid, _eid(link.source), "writes", link.name, dashed=True)
    for m in sorted(c.measures):
        g.edge(sid, f"m:{m}", "publishes", "publishes")
    if c.skims:  # a skim version: the models after it read these
        if "skims" not in g.nodes:
            g.add(Node("skims", "skims", "skims", detail=["level of service by origin, destination and period"]))
        g.edge(sid, "skims", "writes", ", ".join(sorted(c.skims)), dashed=True)

    # what the code touches (read with ast), against what the step names
    def miss(what: str) -> None:
        g.problems.append(f"{c.where}: its code {what}, which is not under {'reads' if 'reads' in what else 'writes'}:")

    for ent, verb in dict.fromkeys(s.writes):
        if verb in ("add", "remove") and ent not in c.rows:
            miss(f"{'adds' if verb == 'add' else 'removes'} rows of {ent}")
        elif verb in ("update", "attach") and ent not in c.rows and ent not in c.columns:
            miss(f"writes columns of {ent}")
    for name, _verb in dict.fromkeys(s.links):
        if not c.may_link(name):
            miss(f"sets link {name}")
    for m in dict.fromkeys(s.publishes):
        if m not in c.measures:
            miss(f"publishes {m}")
    for name in dict.fromkeys(s.reads):
        if name not in c.reads:
            miss(f"reads {name}")
    for name in dict.fromkeys(s.skim_writes):
        if name not in c.skims:
            miss(f"writes skim {name} (skims.{name})")
    if s.log_reads and LOG not in c.reads:
        miss("reads the choice log (log)")
    if s.log_records and not c.log:
        miss("records choices (log)")
    if step.kind == "python" and s.params and s.params[0] in decl.entities:  # a table step
        for p in s.params:
            if p not in c.reads:
                miss(f"reads {p}, an argument of the table step")
    return sorted(c.reads)


def _python_touches(t: Touched, decl: Declarations, step: StepDecl, c: Contract, s: _Scan, made: dict) -> None:
    """What a contract says the step reads and writes. A step that reads the choice log
    reads the models its code or its with: options name, or every one when they name none."""
    for name in c.reads:
        head, _, rest = name.partition(".")
        if name in decl.entities:
            t.read(name, c.columns_read(name) or [ALL])
        elif name in decl.measures:
            t.read("measures", [name])
        elif head == OD_MATRICES:
            t.read(OD_MATRICES, [rest])
        elif name == LOG:
            named = {str(v) for v in _leaves(step.options.get("with"))} | s.strings
            t.read("log", named & made.get(MODELS, set()) or [ALL])
    for ent in c.rows:
        t.write(ent, [ALL])
    for ent, cols in c.columns.items():
        t.write(ent, cols)
    for link_id in c.links:
        t.write(decl.links[link_id].source, [decl.links[link_id].name])
    t.write("measures", c.measures)
    t.write("skims", c.skims)
    if c.log:
        t.write("log", [ALL])


def _leaves(value) -> list:
    """Every plain value in nested lists and mappings."""
    if isinstance(value, dict):
        return [x for v in value.values() for x in _leaves(v)]
    return [x for v in value for x in _leaves(v)] if isinstance(value, list) else [value]


def _check_logsums(g, decl, t: Touched, where, model: ChoiceModel, made, aliases, detail, seen=()) -> None:
    """Each logsum.<name> a spec reads names its spec under logsums:; that model computes utilities for
    the same choosers, so its chooser columns are checked on them too."""
    wanted = {r.name for r in model.requires() if r.ns == "logsum"}
    _note_utilities_without_kernel(g, where, model)
    for name in sorted(wanted - set(model.logsums)):
        g.problems.append(f"{where} {model.name}: reads logsum.{name}; name its spec under logsums:")
    for name, path in model.logsums.items():
        if name in seen:
            g.problems.append(f"{where} {model.name}: logsums go round in a loop through {name}")
            continue
        try:
            sub = load_spec(path, name=name)
        except (SpecError, OSError, KeyError, TypeError, ValueError) as exc:
            g.problems.append(f"{where} {model.name}: logsums: {name}: {exc}")
            continue
        detail.append(f"logsum of {name}")
        _note_without_kernel(g, where, model, name, sub)
        as_chooser = ChoiceModel(sub.name, model.choosers, sub.alternatives)
        dest = sub.od.get("dest")  # filled with each candidate destination
        given = set(model.logsum_inputs.get(name, {}))  # filled from each alternative's columns
        inputs = {
            r for r in model.logsum_inputs.get(name, {}).values() if isinstance(r, Ref)
        }  # the alternatives' columns it reads
        if inputs:
            _check_named_refs(g, decl, t, f"{where} {model.name} logsum_inputs", model, inputs, made, aliases)
        refs = {
            r
            for r in sub.requires()
            if not (model.alternatives_from and r == dest) and not (r.ns == "chooser" and r.name in given)
        }
        _check_named_refs(g, decl, t, f"{where} {model.name} logsum", as_chooser, refs, made, aliases)
        if name not in wanted:
            g.problems.append(f"{where} {model.name}: logsums: names {name}, but no utility reads logsum.{name}")
        _check_logsums(g, decl, t, where, sub, made, aliases, [], (*seen, model.name))


def _note_utilities_without_kernel(g, where, model: ChoiceModel) -> None:
    """Say, from the spec alone, what a model over an alternatives table does not give its
    kernel: no plan at all (a run computes its utilities in NumPy and stops under kernels=require), or the
    expressions NumPy works out for the kernel (a sub-model's logsum, a timetable feature, a
    comparison of text), which a spec author may want to know are not compiled."""
    if not model.alternatives_from:
        return
    from ..logsum_plan import NotPlanned
    from ..utility_plan import plan_utilities

    try:
        plan = plan_utilities(model)
    except NotPlanned as exc:
        note = f"{where} {model.name}: no utility kernel plan, so NumPy computes its utilities: {exc}"
    else:
        if not plan.givens:
            return
        note = f"{where} {model.name}: its kernel is given from NumPy: {', '.join(ast.unparse(t) for t in plan.givens)}"
    if note not in g.notes:
        g.notes.append(note)


UNAVAILABLE_AT = -999.0  # a coefficient at or below this reads as ActivitySim's way to mark an alternative unavailable


def _note_unavailable_coefficients(g, where, model: ChoiceModel) -> None:
    """Warn, from the specs alone, about a coefficient the spec uses whose value is -999 or lower: such a term
    computes utilities for an alternative that can never win. availability: skips them instead, and
    makes a chooser with nothing available stop, where -999 terms pick one silently. A calibrated value that is
    meant to be that low stays as it is; the note only points."""
    if not model.coefficients:
        return
    import polars as pl

    from ..engine import load_coefficients

    try:
        table = load_coefficients(model.coefficients)
    except (SpecError, OSError, KeyError, TypeError, ValueError, pl.exceptions.PolarsError):
        return  # reported where the model is compiled
    used = model.parameter_names()
    low = table.filter(pl.col("name").is_in(used) & (pl.col("value") <= UNAVAILABLE_AT))
    for name, rows in low.group_by("name", maintain_order=True):
        note = (
            f"{where} {model.name}: coefficient {name[0]} is at or below {UNAVAILABLE_AT:g} in {rows.height} "
            f"rows of {Path(model.coefficients).name}; if it marks an alternative unavailable, write "
            f"availability: for it instead (a calibrated value that low is fine)"
        )
        if note not in g.notes:
            g.notes.append(note)


def _note_without_kernel(g, where, model: ChoiceModel, name: str, sub: ChoiceModel) -> None:
    """Say, from the specs alone, when a sub-model whose logsum a model reads has no
    kernel plan: a run then computes its utilities in NumPy, shows engine numpy in steps.csv with this
    reason, and stops under --option kernels=require."""
    from ..logsum_plan import NotPlanned, plan_logsums

    try:
        plan_logsums(sub)
    except NotPlanned as exc:
        note = f"{where} {model.name}: logsum.{name} has no kernel plan, so NumPy computes its utilities: {exc}"
        if note not in g.notes:
            g.notes.append(note)


def _check_sample(g, decl, t: Touched, where, model: ChoiceModel, made, aliases, detail) -> None:
    """A sample model computes utilities for the same choosers, so its columns are checked on them too."""
    if not model.sample:
        return
    try:
        sub = load_sample_spec(model)
    except (SpecError, OSError, KeyError, TypeError, ValueError) as exc:
        g.problems.append(f"{where} {model.name}: sample: {exc}")
        return
    detail.append(f"draws {model.sample.size} {model.alternatives_from} from {sub.name}")
    _check_named_refs(g, decl, t, f"{where} {model.name} sample", sub, set(sub.requires()), made, aliases)
    _check_logsums(g, decl, t, where, sub, made, aliases, [], (model.name,))


def _check_prepare(g, decl, t: Touched, pkg: PackageDecl, where, model: ChoiceModel, made) -> None:
    """A prepare: block reads the chooser's columns, link paths and its own columns."""
    chooser, prep = model.choosers, model.prepare
    assert prep is not None
    if chooser not in decl.entities:
        return
    known = _known(decl, chooser) | made.get(chooser, set()) | made.get("*", set())
    for n, src in prep.derived.items():
        tree = cexpr.parse(src)
        mine = {(chooser, c) for c in prep.columns if c != n}  # n may redefine a column it reads
        t.reads |= read_by(decl, chooser, tree) - mine
        t.read("skims", [name for name, _ in cexpr.skims_used(tree)])
        g.problems += [f"{where} {model.name}: prepare {n} {p}" for p in decl.unknown_codes(chooser, tree)]
        for name in sorted(cexpr.names(tree) - known):
            g.problems.append(f"{where} {model.name}: prepare {n} reads {name!r}, which {chooser} does not declare")
        for path in sorted(cexpr.paths(tree)):
            if decl.resolve_path(chooser, path, made) is None:
                g.problems.append(f"{where} {model.name}: prepare {n}: link path {path!r} does not resolve")
    t.read(chooser, set(prep.lookup.keys if prep.lookup else ()) - set(prep.columns))
    for col in prep.lookup.keys if prep.lookup else ():
        if col not in known:
            g.problems.append(f"{where} {model.name}: probabilities match on {col!r}, which {chooser} does not declare")
    if prep.python and not _scan_function(pkg, prep.python).found:
        g.problems.append(
            f"{where} {model.name}: prepare python function {prep.python!r} not found in the package folder"
        )


def _known(decl: Declarations, entity: str) -> set[str]:
    e = decl.entities[entity]
    return set(e.columns) | set(e.derived) | {link.name for link in decl.one_links(entity)}


def _check_attrs(g, decl, t: Touched, where, model, entity, names, made, role) -> None:
    t.read(entity, names)
    known = _known(decl, entity) | made.get(entity, set()) | made.get("*", set())
    for n in sorted(names - known):
        g.problems.append(
            f"{where} {model}: reads {role} attribute {n!r}, which {entity} does not declare and no earlier step makes"
        )


def _ns_entity(model: ChoiceModel, ns: str, aliases: dict[str, str], decl: Declarations | None = None) -> str | None:
    """The entity a spec's namespace stands for: person.age -> persons; household.income from
    a vehicle, by the link vehicles.household (through any number of one-target links)."""
    if ns == "chooser":
        return model.choosers
    if ns in aliases:
        return aliases[ns]
    if ns in ZONE_NS:
        return "zones"
    if ns == "alt":
        return model.alternatives_from
    if decl is not None and model.choosers in decl.entities:
        reached = relations_of(decl, model.choosers).get(ns)
        return None if reached is None else reached[0]
    return None


def _check_codes(g, decl: Declarations, where, model: ChoiceModel, aliases) -> None:
    """Comparisons in a spec with a value the column never holds (person.ptype == 9)."""
    exprs = [e for a in model.alternatives for e in (a.available, *(t.expr for t in a.terms))]
    exprs += [model.filter, *model.effective.values()]
    for source, tree in {e.source: e.tree for e in exprs if e is not None}.items():
        for node, value in cexpr.compared(tree):
            if not (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)):
                continue
            entity = _ns_entity(model, node.value.id, aliases, decl)
            for problem in decl.code_problem(entity or "", node.attr, value, ast.unparse(node)):
                line = f"{where} {model.name}: {source!r} {problem}"
                if line not in g.problems:
                    g.problems.append(line)


def _check_named_refs(g, decl, t: Touched, where, model: ChoiceModel, refs, made, aliases) -> None:
    for r in sorted(refs, key=lambda r: (r.ns, r.name)):
        entity = _ns_entity(model, r.ns, aliases, decl)
        if entity is None and r.ns in SKIM_NS:
            t.read("skims", [r.skim])
        if entity is None or entity not in decl.entities:
            continue
        t.read(entity, [r.name])
        if r.name not in _known(decl, entity) | made.get(entity, set()) | made.get("*", set()):
            g.problems.append(f"{where} {model.name}: reads {r.ns}.{r.name}, which {entity} does not declare")
    _check_codes(g, decl, where, model, aliases)


# ===================================================================== text formats
def to_json(g: SystemGraph) -> str:
    return json.dumps(
        {
            "name": g.name,
            "run_order": g.run_order,
            "packages": g.packages_in_order,
            "nodes": [asdict(n) for n in g.nodes.values()],
            "edges": [asdict(e) for e in g.edges],
            "depends": [asdict(d) for d in g.depends],
            "problems": g.problems,
        },
        indent=1,
    )


def _mid(node_id: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in node_id)


def _mq(text: str) -> str:
    return text.replace('"', "'")


def to_mermaid(g: SystemGraph) -> str:
    out = ["flowchart LR", f"  %% {g.name}: {g.run_order}"]
    shape = {
        "entity": ('[("', '")]'),
        "model": ('(["', '"])'),
        "python": ('["', '"]'),
        "measure": ('{{"', '"}}'),
        "skims": ('[/"', '"/]'),
    }

    def node(n: Node) -> str:
        a, b = shape[n.kind]
        title = f"{n.order}. {n.label}" if n.order else n.label
        lines = [f"<b>{_mq(title)}</b>"] + [_mq(d) for d in n.detail[:2]]
        return f"    {_mid(n.id)}{a}{'<br/>'.join(lines)}{b}"

    out.append('  subgraph entities ["Entities"]')
    out += [node(n) for n in g.nodes.values() if n.kind == "entity"]
    out.append("  end")
    for k, pkg in enumerate(g.packages, 1):
        out.append(f'  subgraph pkg_{_mid(pkg)} ["{k}. {pkg}"]')
        out.append("    direction LR")
        out += [node(n) for n in g.nodes.values() if n.package == pkg and n.kind in ("model", "python")]
        out.append("  end")
    out += [node(n).strip().join(["  ", ""]) for n in g.nodes.values() if n.kind in ("measure", "skims")]
    arrows = {
        "link": "-->",
        "chooser": "-->",
        "alternatives": "-->",
        "writes": "-.->",
        "publishes": "==>",
        "reads": "-->",
        "uses": "-->",
        "skims": "-->",
        "next": "-->",
    }
    for e in g.edges:
        arrow = "-.->" if e.dashed else arrows[e.kind]
        label = f"|{_mq(e.label)}|" if e.label else ""
        out.append(f"  {_mid(e.src)} {arrow}{label} {_mid(e.dst)}")
    out += [
        "  classDef entity fill:#fdf3e1,stroke:#b7791f",
        "  classDef model fill:#e6f0fb,stroke:#2b6cb0",
        "  classDef python fill:#f1f1f1,stroke:#777",
        "  classDef measure fill:#f1e9fb,stroke:#6b46c1",
    ]
    for kind in ("entity", "model", "python", "measure"):
        ids = [_mid(n.id) for n in g.nodes.values() if n.kind == kind]
        if ids:
            out.append(f"  class {','.join(ids)} {kind}")
    return "\n".join(out) + "\n"


def _dq(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def to_dot(g: SystemGraph) -> str:
    out = [
        f'digraph "{_dq(g.name)}" {{',
        "  rankdir=LR; compound=true; fontname=Helvetica;",
        '  node [fontname=Helvetica fontsize=10 style="rounded,filled"];',
        "  edge [fontname=Helvetica fontsize=9];",
        f'  label="{_dq(g.name)}: {_dq(g.run_order)}"; labelloc=t;',
    ]
    style = {
        "entity": 'shape=box fillcolor="#fdf3e1" color="#b7791f"',
        "model": 'shape=box fillcolor="#e6f0fb" color="#2b6cb0"',
        "python": 'shape=box fillcolor="#f1f1f1" color="#777777"',
        "measure": 'shape=hexagon fillcolor="#f1e9fb" color="#6b46c1"',
        "skims": 'shape=parallelogram fillcolor="#eeeeee" color="#777777"',
    }

    def node(n: Node) -> str:
        title = f"{n.order}. {n.label}" if n.order else n.label
        label = "\\n".join([_dq(title)] + [_dq(d) for d in n.detail[:2]])
        return f'    "{_dq(n.id)}" [label="{label}" {style[n.kind]}];'

    out.append('  subgraph cluster_entities { label="Entities"; color="#cccccc";')
    out += [node(n) for n in g.nodes.values() if n.kind == "entity"]
    out.append("  }")
    for k, pkg in enumerate(g.packages, 1):
        out.append(f'  subgraph "cluster_{_dq(pkg)}" {{ label="{k}. {_dq(pkg)}"; color="#cccccc";')
        out += [node(n) for n in g.nodes.values() if n.package == pkg and n.kind in ("model", "python")]
        out.append("  }")
    out += [node(n).strip().join(["  ", ""]) for n in g.nodes.values() if n.kind in ("measure", "skims")]
    colour = {
        "link": "#b7791f",
        "chooser": "#2b6cb0",
        "alternatives": "#c05621",
        "writes": "#2f855a",
        "publishes": "#6b46c1",
        "reads": "#6b46c1",
        "uses": "#4a5568",
        "skims": "#777777",
        "next": "#333333",
    }
    for e in g.edges:
        attrs = [f'color="{colour[e.kind]}"']
        if e.label and e.kind != "next":
            attrs.append(f'label="{_dq(e.label)}"')
        if e.dashed:
            attrs.append("style=dashed")
        out.append(f'  "{_dq(e.src)}" -> "{_dq(e.dst)}" [{" ".join(attrs)}];')
    out.append("}")
    return "\n".join(out) + "\n"


# ===================================================================== SVG layout
_COLOURS = {  # (fill, stroke) light; dark mode swaps via CSS
    "entity": ("#fdf3e1", "#b7791f"),
    "model": ("#e6f0fb", "#2b6cb0"),
    "python": ("#f3f3f3", "#888888"),
    "measure": ("#f1e9fb", "#6b46c1"),
    "skims": ("#eeeeee", "#777777"),
}
_EDGE = {
    "link": "#b7791f",
    "chooser": "#2b6cb0",
    "alternatives": "#c05621",
    "writes": "#2f855a",
    "publishes": "#6b46c1",
    "reads": "#6b46c1",
    "uses": "#4a5568",
    "skims": "#888888",
    "next": "#555555",
}
_CHAR = 6.0  # average px per character at 11px
_BOLD = 7.4  # at 12.5px bold


def _fit(text: str, width: float) -> str:
    n = int(width / _CHAR)
    return text if len(text) <= n else text[: max(n - 1, 1)] + "…"


def _wrap(lines: list[str], width: float, most: int) -> list[str]:
    """Word-wrap detail lines into at most `most` lines of the box width."""
    n, out = int(width / _CHAR), []
    for line in lines:
        cur = ""
        for word in line.split(" "):
            if cur and len(cur) + 1 + len(word) > n:
                out.append(cur)
                cur = "  " + word
            else:
                cur = f"{cur} {word}" if cur else word
        out.append(cur)
    if len(out) > most:
        out = out[:most]
        last = out[-1].rstrip(" .…")
        out[-1] = last + " …" if len(last) + 2 <= n else _fit(last, width - 2 * _CHAR).rstrip(" .…") + " …"
    return [_fit(x, width) for x in out]


def to_svg(g: SystemGraph, io: bool = False) -> str:
    """Draw the system: inputs on the left, one lane per package with its steps
    in run order, entities and their links on the right.

    Lines between steps and the entities they choose, choose from or write
    cross the whole drawing, so by default each box lists them as text and only
    the run order, the inputs and the links are drawn. io=True draws them too.
    Lines to inputs run in right angles through the gaps below the lanes."""
    SW, SH, GAP = 236, 122, 34  # step box
    LANE_HEAD, PAD, CH = 26, 12, 34  # lane header, padding, channel below each lane
    LANE_H = LANE_HEAD + 8 + SH + PAD
    TOP = 70
    IN_X, IN_W, IN_H = 20, 200, 70  # inputs column
    in_lane = {n.id for n in g.nodes.values() if n.kind in ("model", "python")}
    # a skims line can also end at an entity (derived columns that read skims); its box says so instead
    feeds = [e for e in g.edges if e.kind in ("reads", "skims", "publishes") and in_lane & {e.src, e.dst}]
    LANE_X = IN_X + IN_W + 40 + 9 * max(len(feeds), 1)
    steps = {p: [n for n in g.nodes.values() if n.package == p and n.kind in ("model", "python")] for p in g.packages}
    n_max = max([len(v) for v in steps.values()] + [1])
    lane_w = 24 + n_max * (SW + GAP) - GAP + 24
    EW, EH, EGAP = 236, 66, 18
    ENT_X = LANE_X + lane_w + (130 if io else 60)
    pos: dict[str, tuple[float, float, float, float]] = {}
    lane_y: dict[str, float] = {}

    for k, p in enumerate(g.packages):
        y0: float = TOP + k * (LANE_H + CH)
        lane_y[p] = y0
        for j, n in enumerate(steps[p]):
            pos[n.id] = (LANE_X + 24 + j * (SW + GAP), y0 + LANE_HEAD + 8, SW, SH)
    lanes_bottom = TOP + len(g.packages) * (LANE_H + CH)

    ents = [n for n in g.nodes.values() if n.kind == "entity"]

    def touch(n: Node) -> float:  # entities sit level with the steps that use them, so lines cross less
        ys = [
            pos[e.src][1] if e.dst == n.id else pos[e.dst][1]
            for e in g.edges
            if n.id in (e.src, e.dst) and (e.src in pos or e.dst in pos)
        ]
        return sum(ys) / len(ys) if ys else 1e9

    ents.sort(key=touch)
    for j, n in enumerate(ents):
        pos[n.id] = (ENT_X, TOP + j * (EH + EGAP), EW, EH)

    # inputs sit level with the first lane that uses them
    ins = [n for n in g.nodes.values() if n.kind in ("measure", "skims")]

    def first_lane(n: Node) -> float:
        ys = [
            pos[e.dst if e.src == n.id else e.src][1]
            for e in feeds
            if n.id in (e.src, e.dst) and (e.dst if e.src == n.id else e.src) in pos
        ]
        return min(ys) if ys else lanes_bottom

    ins.sort(key=first_lane)
    y_free: float = TOP
    for n in ins:
        y = max(first_lane(n) - 8, y_free)
        pos[n.id] = (IN_X, y, IN_W, IN_H)
        y_free = y + IN_H + 16

    link_edges = [e for e in g.edges if e.kind == "link"]
    width = ENT_X + EW + 60 + 30 * max(len(link_edges), 1) + 30
    height = max(lanes_bottom, TOP + len(ents) * (EH + EGAP), y_free) + 80

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {height:.0f}" '
        f'width="{width:.0f}" height="{height:.0f}" font-family="system-ui, -apple-system, Segoe UI, sans-serif">',
        "<style>",
        ".t{font-size:12.5px;font-weight:600;fill:var(--fg,#1a1a1a)} .d{font-size:11px;fill:var(--muted,#555)}",
        ".h{font-size:13px;font-weight:600;fill:var(--fg,#1a1a1a)} .el{font-size:10.5px}",
        ".lane{fill:var(--lane,#fafafa);stroke:var(--line,#dddddd)}",
        "@media (prefers-color-scheme: dark){svg{--fg:#eee;--muted:#bbb;--lane:#1f1f1f;--line:#444}"
        ".box{filter:brightness(.45) saturate(1.3)}}",
        "</style>",
        "<defs>"
        + "".join(
            f'<marker id="a-{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>'
            for k, c in _EDGE.items()
        )
        + "</defs>",
        f'<text x="20" y="28" class="h">{html.escape(g.name)}</text>',
        f'<text x="20" y="46" class="d">Run order {html.escape(g.run_order)}</text>',
    ]

    for k, p in enumerate(g.packages):
        y0 = lane_y[p]
        head = f"{k + 1}. {p}"
        desc = g.descriptions.get(p, "")
        out.append(f'<rect class="lane" x="{LANE_X}" y="{y0}" width="{lane_w}" height="{LANE_H}" rx="8"/>')
        out.append(f'<text x="{LANE_X + 12}" y="{y0 + 18}" class="t">{html.escape(head)}</text>')
        if desc:
            dx = LANE_X + 12 + _BOLD * len(head) + 14
            out.append(
                f'<text x="{dx:.0f}" y="{y0 + 18}" class="d">'
                f"{html.escape(_fit(desc, LANE_X + lane_w - 12 - dx))}</text>"
            )

    def anchor(nid: str, side: str, k: int = 0, n: int = 1):
        x, y, w, h = pos[nid]
        f = (k + 1) / (n + 1)
        return {"l": (x, y + h * f), "r": (x + w, y + h * f), "t": (x + w * f, y), "b": (x + w * f, y + h)}[side]

    def path(d: str, kind: str, dashed: bool, label: str = "", opacity: float = 0.85):
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        out.append(
            f'<path d="{d}" fill="none" stroke="{_EDGE[kind]}" stroke-width="1.3" opacity="{opacity}"{dash} '
            f'marker-end="url(#a-{kind})"><title>{html.escape(kind + (": " + label if label else ""))}</title></path>'
        )

    def curve(p, q, kind, dashed, label="", bend=0.5):
        (x1, y1), (x2, y2) = p, q
        dx = max(abs(x2 - x1) * bend, 40)
        s1 = 1 if x2 >= x1 else -1
        path(
            f"M{x1:.1f},{y1:.1f} C{x1 + s1 * dx:.1f},{y1:.1f} {x2 - s1 * dx:.1f},{y2:.1f} {x2:.1f},{y2:.1f}",
            kind,
            dashed,
            label,
            0.7,
        )

    def elbow(points, kind, label=""):
        """A right-angled line through the points, with rounded corners."""
        r, d = 6.0, [f"M{points[0][0]:.1f},{points[0][1]:.1f}"]
        for (ax, ay), (bx, by), (cx, cy) in zip(points, points[1:], points[2:]):
            r1 = min(r, abs(bx - ax) / 2 + abs(by - ay) / 2, abs(cx - bx) / 2 + abs(cy - by) / 2)
            ux, uy = (bx - ax, by - ay)
            vx, vy = (cx - bx, cy - by)
            lu, lv = max(abs(ux) + abs(uy), 1e-9), max(abs(vx) + abs(vy), 1e-9)
            d.append(
                f"L{bx - ux / lu * r1:.1f},{by - uy / lu * r1:.1f} Q{bx:.1f},{by:.1f} "
                f"{bx + vx / lv * r1:.1f},{by + vy / lv * r1:.1f}"
            )
        d.append(f"L{points[-1][0]:.1f},{points[-1][1]:.1f}")
        path(" ".join(d), kind, False, label)

    # inputs: from the step's bottom down into the channel below its lane, left to
    # the gutter beside the inputs, then along to the input; one track per line
    by_lane: dict[str, int] = {}
    gutter = 0
    for e in sorted(feeds, key=lambda e: pos.get(e.dst if e.kind != "publishes" else e.src, (0, 0))[0], reverse=True):
        step, inp = (e.src, e.dst) if e.kind == "publishes" else (e.dst, e.src)
        if step not in pos or inp not in pos:
            continue
        pkg = g.nodes[step].package
        assert pkg is not None
        t = by_lane.get(pkg, 0)
        by_lane[pkg] = t + 1
        sx, sy, sw, sh = pos[step]
        x0 = sx + sw * (0.3 + 0.12 * (t % 4))
        cy = lane_y[pkg] + LANE_H + 10 + 6 * t
        gx = LANE_X - 18 - 9 * gutter
        gutter += 1
        ix, iy, iw, ih = pos[inp]
        ty = iy + ih * (0.3 + 0.13 * (gutter % 4))
        pts = [(x0, sy + sh), (x0, cy), (gx, cy), (gx, ty), (ix + iw, ty)]
        elbow(pts if e.kind == "publishes" else pts[::-1], e.kind, e.label)

    for e in g.edges:
        if e.kind == "next":
            (x1, y1), (x2, y2) = anchor(e.src, "r"), anchor(e.dst, "l")
            path(f"M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}", "next", False)

    if io:  # steps to entities, spread along the entity's left side
        per_ent: dict[str, list[Edge]] = {}
        for e in g.edges:
            if e.kind in ("chooser", "uses", "alternatives", "writes") and e.src in pos and e.dst in pos:
                per_ent.setdefault(e.src if e.kind in ("chooser", "uses") else e.dst, []).append(e)
        for ent, es in per_ent.items():
            es.sort(key=lambda e: pos[e.dst if e.kind in ("chooser", "uses") else e.src][1])
            for k, e in enumerate(es):
                if e.kind in ("chooser", "uses"):
                    curve(anchor(ent, "l", k, len(es)), anchor(e.dst, "r", 0, 3), e.kind, False, e.label)
                else:
                    slot = 1 if e.kind == "alternatives" else 2
                    curve(anchor(e.src, "r", slot, 3), anchor(ent, "l", k, len(es)), e.kind, e.dashed, e.label)

    # links between entities: arcs on the right of the entity column
    # short links inside, long ones outside, so arcs nest instead of crossing;
    # each label sits just outside its own arc
    link_edges.sort(key=lambda e: abs(pos[e.src][1] - pos[e.dst][1]))
    ends: dict[str, int] = {}
    for k, e in enumerate(link_edges):
        (x1, y1), (x2, y2) = anchor(e.src, "r"), anchor(e.dst, "r")
        y1 += 7 * ends.get(e.src, 0) - 10
        y2 += 7 * ends.get(e.dst, 0) - 10
        ends[e.src], ends[e.dst] = ends.get(e.src, 0) + 1, ends.get(e.dst, 0) + 1
        reach = 34 + 30 * k
        bx = x1 + reach / 0.75
        dash = ' stroke-dasharray="5 4"' if e.dashed else ""
        out.append(
            f'<path d="M{x1:.1f},{y1:.1f} C{bx:.1f},{y1:.1f} {bx:.1f},{y2:.1f} {x2:.1f},{y2:.1f}" fill="none" '
            f'stroke="{_EDGE["link"]}" stroke-width="1.3"{dash} marker-end="url(#a-link)">'
            f"<title>{html.escape(e.label)}</title></path>"
        )
        lx, my = x1 + reach + 13, (y1 + y2) / 2
        out.append(
            f'<text x="{lx:.1f}" y="{my:.1f}" class="el" fill="{_EDGE["link"]}" '
            f'transform="rotate(-90 {lx:.1f} {my:.1f})" text-anchor="middle">{html.escape(e.label)}</text>'
        )

    writes: dict[str, list[str]] = {}
    for e in g.edges:
        if e.kind == "writes" and e.dst in g.nodes:
            writes.setdefault(e.src, [])
            if g.nodes[e.dst].label not in writes[e.src]:
                writes[e.src].append(g.nodes[e.dst].label)
    for n in g.nodes.values():
        if n.id not in pos:
            continue
        x, y, w, h = pos[n.id]
        fill, stroke = _COLOURS[n.kind]
        rx = 14 if n.kind == "model" else 6
        detail = list(n.detail)
        if n.id in writes:
            detail.append("writes " + ", ".join(writes[n.id]))
        tip = html.escape("\n".join([n.label] + detail))
        out.append(
            f'<g><title>{tip}</title><rect class="box" x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>'
        )
        title = f"{n.order}. {n.label}" if n.order else n.label
        out.append(f'<text x="{x + 10}" y="{y + 18}" class="t">{html.escape(_fit(title, w - 16))}</text>')
        most = 7 if n.kind in ("model", "python") else 3
        for j, d in enumerate(_wrap(detail, w - 18, most)):
            out.append(
                f'<text x="{x + 10}" y="{y + 34 + 13 * j}" class="d" xml:space="preserve">{html.escape(d)}</text>'
            )
        out.append("</g>")

    # legend
    ly = height - 34
    items = (
        [("chooser", "chooses", False), ("uses", "step reads", False), ("alternatives", "from", False)]
        + [("writes", "writes", True)]
        if io
        else []
    )
    items += [
        ("reads", "reads / publishes", False),
        ("next", "next step", False),
        ("link", "link", False),
    ]
    x = 20
    for kind, text, dashed in items:
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        out.append(
            f'<path d="M{x},{ly} L{x + 30},{ly}" stroke="{_EDGE[kind]}" stroke-width="1.5"{dash} '
            f'marker-end="url(#a-{kind})"/>'
        )
        out.append(f'<text x="{x + 38}" y="{ly + 4}" class="d">{text}</text>')
        x += 50 + _CHAR * len(text) + 20
    for kind, text in (("model", "model"), ("python", "python step"), ("entity", "entity"), ("measure", "measure")):
        fill, stroke = _COLOURS[kind]
        out.append(
            f'<rect class="box" x="{x}" y="{ly - 8}" width="16" height="16" rx="3" fill="{fill}" stroke="{stroke}"/>'
        )
        out.append(f'<text x="{x + 22}" y="{ly + 4}" class="d">{text}</text>')
        x += 40 + _CHAR * len(text)
    if not io:
        out.append(
            f'<text x="{x + 10}" y="{ly + 4}" class="d">Boxes list what each step chooses, reads and writes; '
            f"--io draws those lines too.</text>"
        )
    out.append("</svg>")
    return "\n".join(out) + "\n"


_PAGE = Path(__file__).parent / "graph_page"


def to_html(g: SystemGraph) -> str:
    """One self-contained page to explore: stages that open into steps, what each step
    reads from and feeds, the problems lint found and the Mermaid text (GitHub renders
    it in a ```mermaid block)."""
    kinds = [("entity", "table"), ("model", "model"), ("python", "python step"), ("measure", "published measure")]
    found = [(sum(n.kind == kind for n in g.nodes.values()), name) for kind, name in kinds]
    read = {name: (_PAGE / name).read_text(encoding="utf-8") for name in ("page.html", "page.js", "vis-network.min.js")}
    slots = {
        "name": html.escape(g.name),
        "counts": ", ".join(f"{n} {name}{'' if n == 1 else 's'}" for n, name in found if n),
        "run_order": html.escape(g.run_order),
        "lint_count": f"{len(g.problems) or 'No'} lint problem{'' if len(g.problems) == 1 else 's'}",
        "problems": "".join(f"<li>{html.escape(p)}</li>" for p in g.problems) or "<li>none</li>",
        "mermaid": html.escape(to_mermaid(g)),
        "data": to_json(g).replace("<", "\\u003c"),  # so no text in it can end the script
        "vis": read["vis-network.min.js"].replace("//# sourceMappingURL=vis-network.min.js.map", ""),
        "page": read["page.js"],
    }
    return re.sub(r"\{\{(\w+)\}\}", lambda m: slots[m[1]], read["page.html"])


FORMATS = {"mermaid": to_mermaid, "dot": to_dot, "json": to_json, "svg": to_svg, "html": to_html}
SUFFIX = {
    ".mmd": "mermaid",
    ".md": "mermaid",
    ".dot": "dot",
    ".gv": "dot",
    ".json": "json",
    ".svg": "svg",
    ".html": "html",
    ".htm": "html",
}
