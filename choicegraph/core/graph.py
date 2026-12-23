"""The model system as a graph, read from a project folder without its data.

    g = describe("examples/mtc_small")
    g.problems                 # what `choicegraph lint` reports
    core.render: to_mermaid(g), to_dot(g), to_json(g), to_svg(g), to_html(g)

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

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..spec import (
    SKIM_NS,
    SpecError,
    reuse_loaded_specs,
    with_named_specs,
)
from .._near import near
from .._yaml import NOT_YAML
from ..schema import NO_FORM
from ..yaml_lines import shown
from . import expr as cexpr
from .constants import Constants
from .catalog import store_folders
from .decl import OD_MATRICES, Declarations, PackageDecl
from .step_checks import StepChecks, known, read_at, read_code, step_id, table_id, these
from .runplan import DEFAULT_FLOW, RunPlan, make_run_plan
from .depends import ALL, Dependency, Need, Touched, dependencies, label, needed_from_inputs
from .extensions import package_roots
from .inputs import InputDecl, input_problems, need_notes, need_problems
from .model_files import model_files
from .summaries import Summary
from .problems import Problem
from .unread import missing_files, packages_never_run, unread_rows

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
    problems: list[Problem] = field(default_factory=list)  # each is its text, and says its step, file and line
    notes: list[str] = field(default_factory=list)  # lint prints these; they don't fail it
    details: list[str] = field(default_factory=list)  # how the engine will compute it: `lint --verbose` prints these
    constants: Constants = field(default_factory=Constants)  # constants.yaml of the project and its parents
    made: dict[str, set[str]] = field(default_factory=dict)  # table -> the columns its steps make ("*": any table's)
    # a parent's summaries this run cannot work out, left out of it: {package: {summary: why}} (_check_summaries)
    dropped: dict[str, dict[str, str]] = field(default_factory=dict)
    constants_read: set[str] = field(default_factory=set)  # names of the constants (c.name) something reads
    spec_files: dict[str, list[Path]] = field(default_factory=dict)  # model step's id -> the spec files it reads
    not_loaded: list[str] = field(default_factory=list)  # model steps whose spec does not load
    # id of a logsum sub-model -> (the model, why it has no kernel plan or None): many steps read one logsum
    logsum_plans: dict[int, tuple] = field(default_factory=dict, repr=False)
    _about: str | None = field(default=None, repr=False)  # the step being read (about)

    def add(self, *args, **kw) -> None:
        node = Node(*args, **kw)
        self.nodes.setdefault(node.id, node)

    def add_skims(self) -> None:
        self.add("skims", "skims", "skims", detail=["level of service by origin, destination and period"])

    def edge(self, *args, **kw) -> None:
        e = Edge(*args, **kw)
        if e.src in self.nodes and e.dst in self.nodes and e not in self.edges:
            self.edges.append(e)

    @contextmanager
    def about(self, step: str) -> Iterator[None]:
        """What is reported inside is about this step (its node's id)."""
        before, self._about = self._about, step
        try:
            yield
        finally:
            self._about = before

    def report(self, *problems: str) -> None:
        """Add problems, each about the step being read unless it says another."""
        for p in problems:
            said = p if isinstance(p, Problem) else Problem(p)
            self.problems.append(said if said.step or not self._about else said.of(step=self._about))

    def problems_of(self, step: str) -> list[Problem]:
        """The problems of one step (its node's id): those about it, and those in the spec files it reads."""
        specs = {shown(f) for f in self.spec_files.get(step, ())}
        return [p for p in self.problems if p.step == step or p.file in specs]

    @property
    def packages_in_order(self) -> list[str]:
        """The packages as a run runs them: those of the plan first, then the others."""
        return list(dict.fromkeys([*self.run, *self.packages]))

    @property
    def run_order(self) -> str:
        return self.order_text or " → ".join(self.run)


# ===================================================================== describe
def _schema_problems(folders: list[Path], decl: Declarations, names: list[str]) -> list[str]:
    """Unknown keys and wrong shapes in project.yaml and constants.yaml (and those of each project it extends), each
    package's package.yaml and entities.yaml, and the spec of every model step with the specs it names, by file and
    line."""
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
            # entities.yaml and summaries.yaml of every folder (each adds to the one below); package.yaml, the first
            found = [r / fname for r in roots if (r / fname).exists()]
            files += [(f, kind) for f in (found[:1] if kind == "package" else found)]
    for pkg in decl.packages.values():
        files += [(f, "model") for st in pkg.models for f in with_named_specs(st.target, st.folders)]
        # a step listed by name keeps its settings in its own file, which may hold something else than a spec
        files += [(Path(st.file), "step") for st in pkg.steps if st.folder and st.file]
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


def _models(decl: Declarations, names) -> list[tuple[Path, Any]]:
    """(spec file, model) of every model step whose spec loads; the step's own node reports one that does not."""
    out = []
    for name in names:
        for step in decl.packages[name].models if name in decl.packages else []:
            try:
                out.append((Path(step.target), step.load()))
            except (SpecError, OSError, KeyError, TypeError, ValueError):
                continue
    return out


def _spec_files(g: SystemGraph, decl: Declarations, names) -> dict[str, InputDecl]:
    """An inputs: entry for each table that a model spec names under files: (core.model_files)."""
    try:
        found = model_files([(path.name, model) for path, model in _models(decl, names)])
    except SpecError as exc:
        g.report(str(exc))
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
    from . import coefficient_rows
    from .options import problems as option_problems
    from .project_decl import ProjectDecl

    pdecl = ProjectDecl.load(root, config, flow, scenario)
    names = packages or pdecl.packages
    title = pdecl.name if set(names) == set(pdecl.packages) else f"{pdecl.name}: {', '.join(names)}"
    g = SystemGraph(title, [], list(names))
    g.report(*option_problems(options or {}, pdecl))
    g.constants = pdecl.constants
    decl = Declarations(constants=pdecl.constants)
    failed: dict[str, str] = {}  # the packages that do not load, and why
    for name in names:
        try:
            decl.add(pdecl.load_package(name))
        except (SpecError, OSError) as exc:
            failed[name] = str(exc)
    if set(decl.packages) == set(pdecl.packages):
        g.report(*coefficient_rows.unknown(pdecl.coefficient_rows, decl.packages))
    wrong = _schema_problems(pdecl.folders, decl, names)
    for name, why in failed.items():  # the schema and the loader find the same slip: keep the one that says more
        file = Problem(why).located().file
        same = [p for p in wrong if file and p.startswith(f"{file}:")]
        if all(NO_FORM in p for p in same):
            wrong = [p for p in wrong if p not in same]
            wrong.append(f"package {name}: {why}")
    g.report(*wrong)
    first = [p.located() for p in g.problems]
    g.report(*decl.check(pdecl.constants))
    g.constants_read |= decl.constants_read
    try:
        plan = make_run_plan(decl, pdecl.run, names, packages=pdecl.packages)
    except SpecError as exc:
        g.report(str(exc))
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
        g.add(table_id(e.name), "entity", e.name, detail=detail)
        if used:  # derived columns that read skims (skim(...))
            g.add_skims()
            g.edge("skims", table_id(e.name), "skims", ", ".join(used))
    for link in decl.links.values():
        g.edge(
            table_id(link.source),
            table_id(link.target),
            "link",
            link.name + (" (many)" if link.many else ""),
        )
    for m in decl.measures.values():
        g.add(
            f"m:{m.qualified}",
            "measure",
            m.qualified,
            m.package,
            detail=[f"by {m.key}" + (f" and {', '.join(m.by)}" if m.by else ""), f"published by {m.package}"],
        )

    aliases = {e.alias: e.name for e in decl.entities.values() if e.alias}
    made = g.made  # columns that steps make: table -> names (as:, attach)
    checks: dict[str, StepChecks] = {}  # by step, in the packages' order
    for pkg in decl.packages.values():
        for i, step in enumerate(pkg.steps):
            sid, lp = step_id(pkg.name, i), plan.loop_of_step(pkg.name, i)
            t = Touched(sid, pkg.name, lp.name if lp else None, plan.position(pkg.name, i) is not None)
            checks[sid] = StepChecks(g, decl, pkg, i, t, aliases, made)
            with g.about(sid):
                step.before(checks[sid])
    touched = {sid: c.touched for sid, c in checks.items()}  # filled in as each step is described
    for pkg in decl.packages.values():
        for i, step in enumerate(pkg.steps):
            sid = step_id(pkg.name, i)
            with g.about(sid):
                step.describe(checks[sid])
            loop = plan.loop_of_step(pkg.name, i)
            if loop is not None and sid in g.nodes:
                until = f" until demand changes under {loop.demand_change:g}" if loop.demand_change else ""
                g.nodes[sid].detail.append(f"in loop {loop.name}: repeats up to {loop.max_iterations} times{until}")
        for r in pkg.reads:
            if f"m:{r}" not in g.nodes:
                continue
            readers = [
                e for e in g.edges if e.kind == "reads" and e.src == f"m:{r}" and e.dst.startswith(f"s:{pkg.name}:")
            ]
            if not readers:
                g.report(f"package {pkg.name} lists {r} under reads but no model in it reads it")
    for pkg in decl.packages.values():
        _check_summaries(g, decl, pkg, made)
        _check_targets(g, pkg)
    if set(names) == set(pdecl.packages):  # some of the packages may not have every table
        _check_settings(checks)
    for m in decl.measures.values():
        if not any(e.kind == "publishes" and e.dst == f"m:{m.qualified}" for e in g.edges):
            g.report(f"measure {m.qualified}: no step of {m.package} publishes it")
    g.report(*_skim_problems(g, {**pdecl.options, **(options or {})}, pdecl, touched.values()))
    if set(names) == set(pdecl.packages):  # some of the packages may not have every table
        g.report(*input_problems(pdecl.inputs, decl, pdecl.folders, {**pdecl.options, **(options or {})}))
        g.report(*packages_never_run(pdecl.config, names))
        g.notes += missing_files(pdecl.inputs, pdecl.skims, pdecl.root, {**pdecl.options, **(options or {})})
        g.notes += unread_rows((model for _, model in _models(decl, names)), pdecl.root)
    if set(names) == set(pdecl.packages):  # some of the packages may not read every constant
        g.notes += [
            f"constants.yaml ({pdecl.constants.origins[n]}): c.{n} is read by nothing"
            for n in pdecl.constants
            if n not in g.constants_read
        ]
    g.problems = [_at_step(p, decl) for p in g.problems]
    in_order = [step_id(p, i) for p, i in plan.steps]  # the run's steps in the order they run, then the rest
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
    if failed:  # what is left would complain of tables, columns and constants that the package has
        g.problems = _once(first)
        g.notes = [f"nothing else was checked, since {these('package', failed)} did not load"]
        g.touched, g.depends = ran, dependencies(decl, ran)
        return g
    g.touched = ran
    g.depends = dependencies(decl, ran)
    for lp in plan.loops:  # what a loop needs to be worth repeating
        inside = {step_id(*plan.steps[k]) for k in range(lp.first, lp.last + 1)}
        if lp.demand_change is not None and not any(
            table == OD_MATRICES for sid in inside for table, _ in checks[sid].touched.writes
        ):
            g.report(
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
        g.details += need_notes(g.needs) if pdecl.inputs else []
        entries = dict(pdecl.inputs)
        if entries:  # the files the specs name (files:) fill their tables too
            entries.update(_spec_files(g, decl, names))
        missing = need_problems(
            g.needs, g.nodes, entries, decl, pdecl.root, {**pdecl.options, **(options or {})}, bool(pdecl.data)
        )
        if g.not_loaded and missing:  # a column such a step writes would look like one the inputs lack
            g.notes.append(
                f"inputs: their columns were not checked, since the spec of {these('step', g.not_loaded)} did not load"
            )
        else:
            g.problems += [Problem(p).located() for p in missing]
    g.problems = _once(g.problems)
    return g


def _once(problems: list[Problem]) -> list[Problem]:
    """Each problem once. A file that is not valid YAML is found by its schema check and again by every step that
    reads it: the plain line, `file:line: not valid YAML: ...`, stands for them all."""
    out = []
    for p in problems:
        at, bad, what = p.partition(NOT_YAML)
        out.append(p.of(f"{at.split(': ')[0]}: {NOT_YAML}{what}") if bad else p)
    return list(dict.fromkeys(out))


def _skim_problems(g: SystemGraph, options: dict, pdecl, touched) -> list[Problem]:
    """Skims that steps read and no store holds. Only the stores' manifests are read,
    and only when every store project.yaml names is there."""
    manifests = [store / "manifest.json" for store in store_folders(pdecl.skims, pdecl.root, options)]
    if not manifests or not all(m.exists() for m in manifests):
        return []
    have = {e["name"] for m in manifests for e in json.loads(m.read_text())["matrices"]}
    have |= {name for t in touched for where, name in t.writes if where == "skims"}
    readers: dict[str, list[Touched]] = {}  # skim -> the steps that read it
    for t in touched:
        for where, name in t.reads:
            if where == "skims" and name not in have and name != ALL and t.step in g.nodes:
                readers.setdefault(name, []).append(t)
    # a slip in a spec that nine steps read is one problem, at the spec's line, not nine
    found: dict[tuple[str, str | None, tuple[str, ...]], list[str]] = {}  # (file:line, step, labels) -> skims
    for name, steps in sorted(readers.items()):
        places: dict[tuple[str, str | None], list[str]] = {}  # a spec's line, or a step whose spec does not name it
        for t in steps:
            files = g.spec_files.get(t.step, ())
            texts = [*(f"{side}.{name}" for side in SKIM_NS), name]
            at = next((at for text in texts if (at := read_at(text, files))), "")
            place = (at, None) if at else (f"{t.package}.steps[{t.step.rpartition(':')[2]}]", t.step)
            places.setdefault(place, []).append(g.nodes[t.step].label)
        for (at, step), labels in places.items():
            found.setdefault((at, step, tuple(labels)), []).append(name)
    return [
        Problem(
            f"{at}: reads skims that no store holds: {', '.join(names)}"
            f"{near(names[0], have) if len(names) == 1 else ''} (read by {these('step', labels)})",
            step=step,
        )
        for (at, step, labels), names in found.items()
    ]


def _check_settings(checks: dict[str, StepChecks]) -> None:
    """What the extension steps of the run say about the names in their settings."""
    for sid, c in checks.items():
        with c.g.about(sid):
            step = c.pkg.steps[c.i]
            c.report(*(f"{c.pkg.name}.{step.label}: {p}" for p in step.check_settings(c)))


def _at_step(problem: Problem, decl: Declarations) -> Problem:
    """The problem with its file and line in front: those its text names (a line of a model spec), else those of the
    step it is about."""
    if problem.step is None:
        return problem.located()
    _, name, i = problem.step.split(":")
    return problem.located(decl.packages[name].steps[int(i)].at)


def _check_summaries(g: SystemGraph, decl: Declarations, pkg: PackageDecl, made: dict[str, set[str]]) -> None:
    """models/summaries.yaml: its tables are declared, its columns are there after the run
    and its Python functions exist. A summary the project takes from a project it extends, which this run cannot
    work out (it reads a column no step of the run makes, say, as a project that runs fewer steps), is left out
    of the run with a note (g.dropped) instead of stopping it."""
    file = f"{pkg.name}/models/summaries.yaml"
    unmade: dict[str, list[str]] = {}  # summary -> what it reads that the run does not have
    for s in pkg.summaries.values():
        for table in s.tables() if s.kind == "python" else [s.table]:
            if table not in decl.entities:
                unmade.setdefault(s.name, []).append(f"{table!r} is not a declared table")
        for table in s.tables():  # a python summary that names columns (trips.auto_distance)
            if table in decl.entities:
                have = known(decl, made, table)
                for col in sorted(s.wanted(table) or ()):
                    if col not in have:
                        unmade.setdefault(s.name, []).append(
                            f"reads {table}.{col}, which {table} does not declare and no step makes"
                        )
        if s.function is None and s.table in decl.entities:
            have = known(decl, made, str(s.table))
            for col in s.columns():
                if col not in have:
                    unmade.setdefault(s.name, []).append(
                        f"reads {s.table}.{col}, which {s.table} does not declare and no step makes"
                    )
    dropped = {
        n: why[0] if why[0].startswith("reads") else f"reads {why[0].replace(' is ', ', which is ', 1)}"
        for n, why in unmade.items()
        if n in pkg.inherited
    }
    for n, why in unmade.items():
        if n not in dropped:
            g.report(*(f"{file}: summaries.{n}: {w}" for w in why))
    more = True
    while more:  # a parent's python summary that takes one left out goes with it
        more = False
        for s in pkg.summaries.values():
            gone = [o for o in s.summaries if o in dropped]
            if gone and s.name in pkg.inherited and s.name not in dropped:
                dropped[s.name] = f"takes summary {gone[0]}, which is left out too"
                more = True
    for s in pkg.summaries.values():
        where = f"{file}: summaries.{s.name}"
        if s.name in dropped:
            continue
        for other in s.summaries:
            if other in dropped:
                g.report(
                    f"{where}: summaries: names {other}, a summary of the project this one extends that this run "
                    f"cannot work out: it {dropped[other]}"
                )
            elif other not in pkg.summaries:
                g.report(f"{where}: summaries: names {other!r}, which {pkg.name}'s summaries.yaml does not have")
            elif s.name in _summaries_under(pkg, other):
                g.report(f"{where}: summaries: {other} takes {s.name}, so neither can be worked out first")
            elif other in pkg.redefined and s.name in pkg.inherited:
                g.notes.append(
                    f"{where}: this summary, from the project this one extends, takes {other}, which this project's "
                    f"summaries.yaml writes again in its own way; check that {s.name} still means what it should"
                )
        if s.function is not None and not read_code(pkg, s.function).found:
            g.report(f"{where}: python function {s.function!r} not found in the package folder")
    for n in sorted(dropped):
        if n in pkg.targets and n not in pkg.inherited_targets:
            g.report(
                f"{file}: targets.{n}: its summary, from the project this one extends, cannot be worked out by this "
                f"run: it {dropped[n]}"
            )
    if dropped:
        g.dropped[pkg.name] = dropped
        g.notes += [
            f"{file}: summaries.{n}, from the project this one extends, is left out of this run: it {why}"
            for n, why in dropped.items()
        ]
        g.notes.append(
            f"{file}: to leave {'these' if len(dropped) > 1 else 'it'} out without a note, write NAME: null under "
            "summaries: in this project's summaries.yaml, or summaries: {} to take none of the parent's"
        )


def columns_missing(decl: Declarations, s: Summary, made: dict[str, set[str]], where: str) -> list[str]:
    """The columns a YAML summary reads that its table does not have after the run, a problem each."""
    have = known(decl, made, str(s.table))
    return [
        f"{where}: reads {s.table}.{col}, which {s.table} does not declare and no step makes"
        for col in s.columns()
        if col not in have
    ]


def _check_targets(g: SystemGraph, pkg: PackageDecl) -> None:
    """targets: of models/summaries.yaml: each CSV has its summary's group columns, a target on every row and
    shares that fit in their group."""
    for name, target in pkg.targets.items():
        if name in g.dropped.get(pkg.name, {}):
            continue
        try:
            target.column(pkg.summaries[name])
            target.rows(pkg.summaries[name])
        except SpecError as exc:
            g.report(str(exc))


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
