"""The model system as a graph, read from a project folder without its data.

    g = describe("examples/mtc/loop")
    g.problems                 # what `choicegraph check` reports
    core.check.draw_graph: to_mermaid(g), to_dot(g), to_json(g), to_svg(g), to_html(g)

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

import functools
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ..._closest_name import near
from ..._yaml import NOT_YAML
from ...errors import DataError, SpecError
from ...machine.memory import no_garbage_collection
from ...schema import NO_FORM, check
from ...skimstore import ALL as EVERY_PERIOD, is_store
from ...spec_expressions import SKIM_NS
from ...spec_files import reuse_loaded_specs
from ...yaml_lines import located, shown
from ..packages.declarations import HOUSEHOLDS, Declarations, PackageDecl
from ..packages.extensions import package_roots
from ..packages.run_order import DEFAULT_FLOW, RunPlan, make_run_plan
from ..packages.step_dependencies import (
    ALL,
    Dependency,
    Need,
    Touched,
    dependencies,
    label,
    measure_id,
    needed_from_inputs,
    node_id,
    table_id,
)
from ..settings import coefficient_rows, extends, groups, scenario_specs, segments
from ..settings.options import problems as option_problems
from ..settings.project_settings import ProjectDecl
from ..steps.step_checks import BAD_SPEC, StepChecks, known, read_at, read_code, these
from ..tables import table_formulas as cexpr
from ..tables.constants import Constants
from ..tables.matrices import OD_MATRICES
from ..tables.summaries import Summary
from ..world.inputs import (
    SAMPLE_OPTION,
    InputDecl,
    input_problems,
    need_notes,
    need_problems,
    rename_problems,
    sample_file,
)
from ..world.run_tables import parse_sample
from ..world.skim_catalog import held_periods, held_skims, store_folders
from ..world.spec_tables import model_files
from .missing_files import ToGet, map_notes, missing_skims, other_versions, to_get
from .problems import Problem
from .unused_settings import (
    misspelt_folders,
    misspelt_keys,
    packages_never_run,
    unread_labels,
    unread_rows,
    unread_specs,
)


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
    plan: RunPlan = field(default_factory=RunPlan)  # the steps a run runs, in order (core.packages.run_order)
    order_text: str = ""  # the plan on one line
    flow: str = DEFAULT_FLOW  # the flow of run: drawn (project.yaml's run:)
    descriptions: dict[str, str] = field(default_factory=dict)
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)
    depends: list[Dependency] = field(default_factory=list)  # step to step, worked out in step_dependencies.py
    touched: list[Touched] = field(default_factory=list)  # what each step reads and writes, in run order
    needs: list[Need] = field(default_factory=list)  # what the inputs must fill, in the order steps first read it
    # of an estimation's survey: the columns read that the file of their table lacks, each with its problem, which
    # core.estimation reports with the step that makes the column; "" for one no entity declares, reported here already
    lacking: list[tuple[Need, str]] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)  # each is its text, and says its step, file and line
    notes: list[str] = field(default_factory=list)  # check prints these; they don't fail it
    # those of them that a run says too: a changed coefficient row that may be misspelt (coefficient_rows.new_keys)
    said_by_run: list[str] = field(default_factory=list)
    of_groups: list[groups.Note] = field(
        default_factory=list
    )  # what to know of the groups of the scenario, also in notes
    to_get: list[ToGet] = field(default_factory=list)  # what a run needs and does not find on this machine
    constants: Constants = field(default_factory=Constants)  # constants.yaml of the project and its parents
    made: dict[str, set[str]] = field(default_factory=dict)  # table -> the columns its steps make ("*": any table's)
    # a parent's summaries this run cannot work out, left out of it: {package: {summary: why}} (_check_summaries)
    dropped: dict[str, dict[str, str]] = field(default_factory=dict)
    constants_read: set[str] = field(default_factory=set)  # names of the constants (c.name) something reads
    spec_files: dict[str, list[Path]] = field(default_factory=dict)  # model step's id -> the spec files it reads
    benefits_by: str | None = None  # the model that says what a dollar and a minute are worth
    not_loaded: list[str] = field(default_factory=list)  # model steps whose spec does not load
    # id of a logsum sub-model -> (the model, why it has no kernel plan or None): many steps read one logsum
    logsum_plans: dict[int, tuple] = field(default_factory=dict, repr=False)
    compiled: dict[int, Any] = field(default_factory=dict, repr=False)  # the same: the sub-models that were compiled
    make_details: list[Callable[[], list[str]]] = field(
        default_factory=list, repr=False
    )  # what `details` puts together
    _about: str | None = field(default=None, repr=False)  # the step being read (about)

    @functools.cached_property
    def details(self) -> list[str]:
        """How the engine will compute it: `check --verbose` prints these. Made when first read, as it takes the plan of
        each model's kernel."""
        return list(dict.fromkeys(line for make in self.make_details for line in make()))

    def __getstate__(self) -> dict:
        """What a process of a run is handed: all but what makes `details`, which holds the models."""
        return {**vars(self), "make_details": [], "compiled": {}}

    def add(self, *args, **kw) -> None:
        node = Node(*args, **kw)
        self.nodes.setdefault(node.id, node)

    def draw_skims(self, node: str, label: str = "", writes: bool = False) -> None:
        """An edge from the skims to a node that reads them, or to the skims from a step that writes them."""
        self.add("skims", "skims", "skims", detail=["level of service by origin, destination and period"])
        if writes:
            self.edge(node, "skims", "writes", label, dashed=True)
        else:
            self.edge("skims", node, "skims", label)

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
    """Unknown keys and wrong shapes in project.yaml, constants.yaml and segments.yaml (and those of each project it extends), each
    package's package.yaml and entities.yaml, and the spec of every model step with the specs it names, by file and
    line."""
    files: list[tuple[Path, str]] = [(Path(f) / "project.yaml", "project") for f in folders]
    files += [(Path(f) / "constants.yaml", "constants") for f in folders]
    files += [(Path(f) / segments.FILE, "segments") for f in folders]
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
        files += [(f, "model") for st in pkg.models for f in st.spec_files()]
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
    scenario: str | Path | None = None,
    decl: ProjectDecl | None = None,
) -> SystemGraph:
    """Read project.yaml, the packages and their models into a graph. Problems
    that need no data are collected in .problems rather than raised, so a broken
    project still draws. flow: which of project.yaml's flows of run: to draw (None: the first).
    scenario: a scenario to apply, by name or path (core.settings.scenarios); its coefficient changes are checked too.
    decl: the project as already read, in place of config, flow and scenario."""
    with reuse_loaded_specs(), no_garbage_collection():  # it keeps nearly all it makes: the specs' trees
        return _describe(decl or ProjectDecl.load(root, config, flow, scenario), packages, options)


def _models(decl: Declarations) -> list[tuple[Path, Any]]:
    """(spec file, model) of every model step whose spec loads; the step's own node reports one that does not."""
    out = []
    for pkg in decl.packages.values():
        for step in pkg.models:
            try:
                out.append((Path(step.target), step.load()))
            except BAD_SPEC:
                continue
    return out


def _spec_files(g: SystemGraph, decl: Declarations) -> dict[str, InputDecl]:
    """An inputs: entry for each table that a model spec names under files: (core.world.spec_tables)."""
    try:
        found = model_files([(path.name, model) for path, model in _models(decl)])
    except SpecError as exc:
        g.report(str(exc))
        return {}
    return {t: InputDecl(t, file=path, comment="#", number_rows=True) for t, (path, _) in found.items()}


def _another_share(pdecl: ProjectDecl, sample: int) -> list[str]:
    """What to know of a sample that is so many households, where the scenario reads households of its own."""
    of = pdecl.scenario
    if of is None or HOUSEHOLDS not in of.layers[-1].inputs:
        return []
    before = f"{of.below[0]}'s" if of.below else "the project's"
    return [
        f"sample: {sample} is another share of {of.name}'s own households than of {before}, so `compare` refuses the two "
        "runs: a percent, such as 10%, is the same share of both"
    ]


def _describe(pdecl: ProjectDecl, packages: list[str] | None, options: dict | None) -> SystemGraph:
    estimated = pdecl.estimated  # a survey project: the models an estimation reads choose nothing in it
    names = packages or pdecl.packages
    whole = set(names) == set(pdecl.packages)  # some of them alone may lack a table, or leave a constant unread
    all_options = {**pdecl.options, **(options or {})}
    g = SystemGraph(pdecl.name if whole else f"{pdecl.name}: {', '.join(names)}", [], list(names))
    g.report(*option_problems(options or {}, pdecl))
    sample = None
    if sample_file(all_options, pdecl.root) is None:  # else its ids are read when the run starts
        try:
            sample = parse_sample(all_options.get(SAMPLE_OPTION), SAMPLE_OPTION)
        except DataError as exc:
            given = SAMPLE_OPTION in (options or {})  # else project.yaml says it
            g.report(str(exc if given else located(SpecError(str(exc)), _project_files(pdecl))))
    g.constants = pdecl.constants
    decl, failed = _load(g, pdecl, names)
    in_files = [p.located() for p in g.problems]  # all there is to say when a package does not load
    g.report(*decl.check(pdecl.constants))
    g.constants_read |= decl.constants_read
    try:
        plan = make_run_plan(decl, pdecl.run, names, packages=pdecl.packages)
    except SpecError as exc:
        g.report(str(located(exc, _project_files(pdecl))))
        plan = make_run_plan(decl, None, names, packages=pdecl.packages)  # so that the rest is still checked
    g.plan, g.run, g.order_text = plan, plan.packages, plan.order(decl)
    g.flow = pdecl.flow
    g.descriptions = {n: p.description for n, p in decl.packages.items()}

    _draw_tables(g, decl)
    checks, made = _describe_steps(g, decl, whole_run=estimated is None)
    for pkg in decl.packages.values() if estimated is None else ():  # an estimation makes no summaries
        _check_summaries(g, decl, pkg, made)
        _check_targets(g, pkg)
    if whole:
        _check_settings(checks)
    for m in decl.measures.values():
        there = {e.kind for e in g.edges if measure_id(m.qualified) in (e.src, e.dst)}
        if "publishes" not in there and estimated is None:
            g.report(f"measure {m.qualified}: no step of {m.package} publishes it")
        elif "publishes" not in there and "reads" in there:  # what no model of the survey reads may be missing
            g.report(
                f"measure {m.qualified}: no step of {m.package} publishes it; list the one that does in the survey "
                f"project's packages/{m.package}/package.yaml"
            )
    g.report(
        *_skim_problems(g, all_options, pdecl, checks.values()),
        *_derived_skim_problems(decl, pdecl, all_options, checks.values()),
    )
    if whole:
        g.report(*input_problems(pdecl.inputs, decl, pdecl.folders, all_options, pdecl.input_places))
        wrong = groups.wrong_segments(decl, pdecl, made)
        g.report(*(wrong.get(p, p) for p in segments.check(pdecl.chain, decl, made)))
        g.constants_read |= segments.constants_read(pdecl.chain)
        g.report(*packages_never_run(pdecl.config, names))
        g.notes += missing_skims(pdecl, all_options)[1]
        g.notes += map_notes(pdecl, all_options)
        g.notes += other_versions(pdecl, all_options)
        files = {name: {step.label: step.file for step in pkg.steps} for name, pkg in decl.packages.items()}
        g.notes += extends.over_own_files(pdecl.chain[0].folder, files, pdecl.step_changes, pdecl.step_places)
        if rows := pdecl.coefficient_rows:
            g.notes += pdecl.idle_rows(decl.packages) if estimated is None else []
            for pkg in map(pdecl.with_named, decl.packages.values()):
                g.notes += coefficient_rows.notes(rows, pkg)
                g.said_by_run += coefficient_rows.left_out(rows, pkg)
                g.said_by_run += coefficient_rows.new_keys(rows, pkg)
        if isinstance(sample, int):
            g.said_by_run += _another_share(pdecl, sample)
        g.notes += g.said_by_run
        g.notes += misspelt_folders(pdecl.folders, names)
        g.notes += misspelt_keys(pdecl.chain)
        g.notes += unread_specs(pdecl.folders, decl.packages.values())
        models = _models(decl)
        g.notes += unread_rows((model for _, model in models), pdecl.root)
        g.notes += unread_labels(models, pdecl.root)
        g.notes += [
            f"constants.yaml ({pdecl.constants.origins[n]}): c.{n} is read by nothing"
            for n in pdecl.constants
            if n not in g.constants_read
        ]
    g.problems = [_at_step(p, checks) for p in g.problems]
    g.touched = _put_in_order(g, checks)
    if estimated is not None:
        g.touched = _estimated_last(g.touched, checks, estimated)
    g.depends = dependencies(decl, g.touched)
    if failed:  # what is left would complain of tables, columns and constants that the package has
        g.problems = _once(in_files)
        g.notes = [f"nothing else was checked, since {these('package', failed)} did not load"]
        return g
    if estimated is not None:
        for t in g.touched:
            undeclared = [(e, c) for e, c in t.reads if e in decl.entities and c not in (ALL, *known(decl, made, e))]
            here = g.nodes[t.step].label
            g.lacking += [(Need(e, c, first=here, readers=[t.step]), "") for e, c in sorted(undeclared)]
    _check_loops(g)
    _check_order(g, decl, checks)
    _check_logsums(g, pdecl, checks)
    if decl.own is not None:
        problems, notes = groups.check(
            decl, pdecl, [t for t in g.touched if t.in_plan], lambda t: g.nodes[t.step].label
        )
        g.report(*problems)
        g.of_groups = notes
        g.said_by_run += map(str, notes)
        g.notes += map(str, notes)
    g.to_get = to_get(g, decl, pdecl, all_options)
    g.needs = [replace(n, first=g.nodes[n.first].label) for n in needed_from_inputs(decl, g.touched)]
    if whole:
        _check_needs(g, decl, pdecl, all_options)
    g.problems = _once(g.problems)
    return g


def _project_files(pdecl: ProjectDecl) -> list[Path]:
    """The project's project.yaml, and those of the projects it extends."""
    return [f for folder in pdecl.folders if (f := folder / "project.yaml").exists()]


def _load(g: SystemGraph, pdecl: ProjectDecl, names: list[str]) -> tuple[Declarations, list[str]]:
    """What the packages declare, and the packages that do not load. Reports what is wrong with their files."""
    decl = Declarations(constants=pdecl.constants, method=pdecl.method)
    failed: dict[str, str] = {}  # the packages that do not load, and why
    for name in names:
        try:
            package_roots(pdecl.folders, name)
        except SpecError as exc:  # there is no such package: run: names it
            failed[name] = str(located(SpecError(f"run: {exc}"), _project_files(pdecl)))
            continue
        try:
            decl.add(pdecl.load_package(name))
        except (SpecError, OSError) as exc:
            failed[name] = str(exc)
    if set(decl.packages) == set(pdecl.packages):
        g.report(*pdecl.unknown_rows(decl.packages))
    wrong = _schema_problems(pdecl.folders, decl, names)
    for layer in pdecl.scenario.layers if pdecl.scenario is not None else ():
        if layer.specs is None or layer.specs.what == scenario_specs.SCENARIO:  # not a specification of an estimation
            wrong += check(layer.file, "scenario")
    for name, why in failed.items():  # the schema and the loader find the same slip: keep the one that says more
        file = Problem(why).located().file
        same = [p for p in wrong if file and p.startswith(f"{file}:")]
        if all(NO_FORM in p for p in same):
            wrong = [p for p in wrong if p not in same]
            wrong.append(f"package {name}: {why}")
    g.report(*wrong)
    try:
        groups.apply(decl, pdecl)
    except SpecError as exc:
        g.report(str(exc))
    return decl, list(failed)


def _draw_tables(g: SystemGraph, decl: Declarations) -> None:
    """The tables, the links between them, and the measures that packages publish."""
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
            g.draw_skims(table_id(e.name), ", ".join(used))
    for link in decl.links.values():
        g.edge(
            table_id(link.source),
            table_id(link.target),
            "link",
            link.name + (" (many)" if link.many else ""),
        )
    for m in decl.measures.values():
        g.add(
            measure_id(m.qualified),
            "measure",
            m.qualified,
            m.package,
            detail=[f"by {m.key}" + (f" and {', '.join(m.by)}" if m.by else ""), f"published by {m.package}"],
        )


def _describe_steps(
    g: SystemGraph, decl: Declarations, whole_run: bool = True
) -> tuple[dict[str, StepChecks], dict[str, set[str]]]:
    """Draw every step, and report what does not fit in it and in its package's reads:. What each step was checked
    with, by its node's id, and the columns that steps make, by table. whole_run: False for an estimation's survey,
    which has few of a package's steps."""
    aliases = {e.alias: e.name for e in decl.entities.values() if e.alias}
    made = g.made  # columns that steps make: table -> names (as:, attach)
    checks: dict[str, StepChecks] = {}  # in the packages' order
    for pkg in decl.packages.values():
        for i, step in enumerate(pkg.steps):
            sid, lp = node_id(pkg.name, i), g.plan.loop_of_step(pkg.name, i)
            t = Touched(sid, pkg.name, lp.name if lp else None, g.plan.position(pkg.name, i) is not None)
            checks[sid] = StepChecks(g, decl, pkg, i, t, aliases, made)
            with g.about(sid):
                step.before(checks[sid])
    for pkg in decl.packages.values():
        for i, step in enumerate(pkg.steps):
            sid = node_id(pkg.name, i)
            with g.about(sid):
                step.describe(checks[sid])
            loop = g.plan.loop_of_step(pkg.name, i)
            if loop is not None:
                until = f" until demand changes under {loop.demand_change:g}" if loop.demand_change else ""
                g.nodes[sid].detail.append(f"in loop {loop.name}: repeats up to {loop.max_iterations} times{until}")
        for r in pkg.reads:
            read_by = {g.nodes[e.dst].package for e in g.edges if e.kind == "reads" and e.src == measure_id(r)}
            if whole_run and measure_id(r) in g.nodes and pkg.name not in read_by:
                g.report(f"package {pkg.name} lists {r} under reads but no model in it reads it")
    return checks, made


def _put_in_order(g: SystemGraph, checks: dict[str, StepChecks]) -> list[Touched]:
    """Give each step its place in the run, its stage and what it writes, and join it to the next one of its package.
    What the steps read and write, in that order: the run's steps, then those of packages it leaves out."""
    in_order = [node_id(p, i) for p, i in g.plan.steps]
    rest = [sid for p in g.packages_in_order for sid, c in checks.items() if c.pkg.name == p and sid not in in_order]
    ordered = [checks[sid] for sid in [*in_order, *rest]]
    for k, c in enumerate(ordered):  # the page draws the boxes in this order
        node = g.nodes[c.sid]
        node.position, node.stage = k, c.step.stage
        node.writes = sorted(label(*w) for w in c.touched.writes if w[0] != "log")
    for one in (in_order, rest):
        for a, b in zip(one, one[1:]):
            if checks[a].pkg is checks[b].pkg:
                g.edge(a, b, "next")
    return [c.touched for c in ordered]


def _check_order(g: SystemGraph, decl: Declarations, checks: dict[str, StepChecks]) -> None:
    """A step that names a column which no table declares, and which only steps after it make."""
    makers: dict[tuple[str, str], list[int]] = {}
    for k, t in enumerate(g.touched):
        for pair in t.writes:
            makers.setdefault(pair, []).append(k)
    for k, t in enumerate(g.touched):
        for entity, column in sorted(t.reads):
            made = makers.get((entity, column))
            e = decl.entities.get(entity)
            if made is None or e is None or min(made) <= k or not t.in_plan:
                continue
            if column == ALL or column in e.columns or column in e.derived or decl.link(entity, column) is not None:
                continue
            first = g.nodes[g.touched[min(made)].step].label
            said = f"{g.nodes[t.step].label}: reads {entity}.{column}, which {first} makes, a step that runs after it"
            g.problems.append(_at_step(Problem(said, step=t.step), checks))


def _check_logsums(g: SystemGraph, pdecl: ProjectDecl, checks: dict[str, StepChecks]) -> None:
    """A step that reads the logsum of a model whose own step runs later, where the model reads a column that only that step
    fills (whether a car was left for a tour). In a table that the run makes it is blank until then."""
    steps = [checks[t.step].step for t in g.touched]
    specs = [Path(step.target).resolve() if step.has_spec else None for step in steps]
    fills: dict[tuple[str, str], list[int]] = {}
    for k, t in enumerate(g.touched):
        for pair in t.writes:
            fills.setdefault(pair, []).append(k)
    for k, t in enumerate(g.touched):
        for file, table, column in sorted(t.by_logsum):
            by = fills.get((table, column), [])
            # nothing fills it, or a step before this one does, or one with another spec
            if not by or by[0] <= k or any(specs[b] != file for b in by):
                continue
            if not t.in_plan or pdecl.data or table in pdecl.inputs:
                continue
            here, maker = g.nodes[t.step].label, g.nodes[g.touched[by[0]].step].label
            said = (
                f"{here}: the logsum of {file.stem} reads {table}.{column}, which {maker} fills, a step that runs after it; "
                f"say what it is until then under prepare: derived:, as {column}: ..."
            )
            g.problems.append(_at_step(Problem(said, step=t.step), checks))


def _estimated_last(
    touched: list[Touched], checks: dict[str, StepChecks], estimated: dict[str, tuple[str, ...]]
) -> list[Touched]:
    """The steps with those whose models an estimation reads after every step that runs: they read the survey's own
    choices and write nothing."""
    read = {t.step for t in touched if checks[t.step].step.label in estimated.get(t.package, ())}
    last = [replace(t, writes=set(), in_plan=False) for t in touched if t.step in read]
    return [*(t for t in touched if t.step not in read), *last]


def _check_loops(g: SystemGraph) -> None:
    """What a loop needs to be worth repeating."""
    touched = {t.step: t for t in g.touched}
    for lp in g.plan.loops:
        inside = {node_id(*g.plan.steps[k]) for k in range(lp.first, lp.last + 1)}
        if lp.demand_change is not None and not any(
            table == OD_MATRICES for sid in inside for table, _ in touched[sid].writes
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


def _check_needs(g: SystemGraph, decl: Declarations, pdecl: ProjectDecl, options: dict) -> None:
    """Whether the inputs hold what the steps read before any step writes it (g.needs), under the names rename: gives."""
    entries = dict(pdecl.inputs)
    if entries:  # the files the specs name (files:) fill their tables too
        g.make_details.append(lambda: need_notes(g.needs))
        entries.update(_spec_files(g, decl))
    renamed = rename_problems(entries, decl, pdecl.root, options, pdecl.input_places)
    g.problems += [Problem(p).located() for p in renamed]
    at = (entries, decl, pdecl.root, options, bool(pdecl.data), pdecl.input_places)
    needs = g.needs
    if pdecl.estimated is not None and not g.not_loaded:
        g.lacking += [(n, p) for n in needs if n.entity in entries for p in need_problems([n], *at)]
        needs = [n for n in needs if n.entity not in entries]
    missing = need_problems(needs, *at)
    if g.not_loaded and missing:  # a column such a step writes would look like one the inputs lack
        g.notes.append(
            f"inputs: their columns were not checked, since the spec of {these('step', g.not_loaded)} did not load"
        )
    else:
        g.problems += [Problem(p).located() for p in missing]


def _once(problems: list[Problem]) -> list[Problem]:
    """Each problem once. A file that is not valid YAML, or holds a value of the wrong type, is found by its schema
    check and again by every step that reads it: the plain line, `file:line: ...`, stands for them all."""
    out = []
    for p in problems:
        at, bad, what = p.partition(NOT_YAML)
        out.append(p.of(f"{at.split(': ')[0]}: {NOT_YAML}{what}") if bad else p)
    said = set(out)

    def repeats(p: Problem) -> bool:
        """Whether p is another problem with more names between its place and what it says."""
        place, *rest = p.split(": ")
        return any(": ".join([place, *rest[k:]]) in said for k in range(1, len(rest)))

    return [p for p in dict.fromkeys(out) if not repeats(p)]


def _skim_problems(g: SystemGraph, options: dict, pdecl, checks: Collection[StepChecks]) -> list[Problem]:
    """Skims that steps read, or that times: names, and no store holds, and skims of times: that a step of the run
    writes. Only the stores' manifests are read, and only when every store project.yaml names is there."""
    out: list[Problem] = []
    written = {c.sid: {name for where, name in c.touched.writes if where == "skims"} for c in checks}
    for sid in (node_id(*step) for step in g.plan.steps) if pdecl.scaling is not None else ():
        out += [Problem(p, step=sid) for p in pdecl.scaling.written(written.get(sid, ()), g.nodes[sid].label)]
    stores = store_folders(pdecl.skims, pdecl.root, options)
    if not stores or not all(map(is_store, stores)):
        return out
    have = held_skims(stores).union(*written.values())
    of_groups = [] if pdecl.scenario is None else [group.scaling for group in pdecl.scenario.groups.values()]
    out += [
        Problem(p) for scaling in (pdecl.scaling, *of_groups) if scaling is not None for p in scaling.problems(have)
    ]
    readers: dict[str, list[StepChecks]] = {}  # skim -> the steps that read it
    for c in checks:
        for where, name in c.touched.reads:
            if where == "skims" and name not in have and name != ALL:
                readers.setdefault(name, []).append(c)
    # a slip in a spec that nine steps read is one problem, at the spec's line, not nine
    found: dict[tuple[str, str | None, tuple[str, ...]], list[str]] = {}  # (file:line, step, labels) -> skims
    for name, steps in sorted(readers.items()):
        places: dict[tuple[str, str | None], list[str]] = {}  # a spec's line, or a step whose spec does not name it
        for c in steps:
            files = g.spec_files.get(c.sid, ())
            texts = [*(f"{side}.{name}" for side in SKIM_NS), name]
            at = next((at for text in texts if (at := read_at(text, files))), "")
            place = (at, None) if at else (c.where, c.sid)
            places.setdefault(place, []).append(g.nodes[c.sid].label)
        for (at, step), labels in places.items():
            found.setdefault((at, step, tuple(labels)), []).append(name)
    return out + [
        Problem(
            f"{at}: reads skims that no store holds: {', '.join(names)}"
            f"{near(names[0], have) if len(names) == 1 else ''} (read by {these('step', labels)})",
            step=step,
        )
        for (at, step, labels), names in found.items()
    ]


def _derived_skim_problems(
    decl: Declarations, pdecl: ProjectDecl, options: dict, checks: Collection[StepChecks]
) -> list[Problem]:
    """The derived columns of entities.yaml that read a skim, or a period of one, that no store holds."""
    stores = store_folders(pdecl.skims, pdecl.root, options)
    if not stores or not all(map(is_store, stores)):
        return []
    written = {name for c in checks for where, name in c.touched.writes if where == "skims"}
    periods = held_periods(stores)
    out = []
    for e in decl.entities.values():
        for column, src in e.derived.items():
            for name, period in sorted(cexpr.skims_used(cexpr.parse(src))):
                have = periods.get(name)
                if name in written or (have is not None and (period in have or EVERY_PERIOD in have)):
                    continue
                if have is None:
                    wrong = f"skim {name!r}, which no store holds{near(name, periods)}"
                else:
                    wrong = (
                        f"skim {name!r} in the period {period!r}, which the store holds for {', '.join(sorted(have))}"
                    )
                at = decl.place_of(e.name, "derived", column)
                out.append(Problem(f"{at}{e.name}.{column}: a derived column reads {wrong}").located())
    return out


def _check_settings(checks: dict[str, StepChecks]) -> None:
    """What the extension steps of the run say about the names in their settings."""
    for sid, c in checks.items():
        with c.g.about(sid):
            c.report(*(c.step.mistake(f"{c.pkg.name}.{c.step.label}: {p}") for p in c.step.check_settings(c)))


def _at_step(problem: Problem, checks: dict[str, StepChecks]) -> Problem:
    """The problem with its file and line in front: those its text names (a line of a model spec), else those of the
    step it is about."""
    return problem.located(checks[problem.step].step.at) if problem.step else problem.located()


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
