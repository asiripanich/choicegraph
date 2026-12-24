"""Which steps depend on which: the arrows of the interactive graph.

    g = describe("examples/mtc_small")
    for d in g.depends: print(d.src, "->", d.dst, d.columns)

While `describe` checks a project's names it notes what each step reads and writes as
(where, name) pairs. A step depends on every earlier step that wrote something it reads,
not only the last one: several models may each fill part of a column (the destination
of work, joint and other tours). `where` is a table, or one of:

    log             a model's choices, read by name by python steps and od_matrices
    timetable       an entity's time windows, filled by sequence: models
    measures        a published measure
    skims           a skim version's matrices
    od_matrices     summed matrices

and the name ALL stands for a whole table (a step that adds rows, or a python step that
reads the table), so it meets every name there.

A skim or measure read in a loop before it is written holds the last iteration's. Those
are feedback: the only dependencies that point back in the run order.

Not known here: what a `prepare: python:` function reads besides the columns it is given.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable
from dataclasses import dataclass, field

from ..errors import SpecError
from . import expr as cexpr
from .decl import Declarations

ALL = "*"
Names = set[tuple[str, str]]


def node_id(package: str, i: int) -> str:
    """The id of a step in the graph, i its place in the package: what names it in `Touched`, `Dependency` and
    `Problem.step`. A saved run's id of a step is another one (core.runplan.step_id)."""
    return f"s:{package}:{i}"


@dataclass
class Dependency:
    src: str  # node id of the step that writes
    dst: str  # node id of the step that reads
    columns: list[str]  # what passes between them: persons.work_zone, "tours rows"
    implied: bool = False  # a longer path through other steps joins them too
    feedback: str = ""  # iteration: dst reads what src wrote the iteration before


@dataclass
class Touched:
    """What one step reads and writes, and where it runs."""

    step: str  # node id
    package: str
    loop: str | None = None
    in_plan: bool = True  # False: a package that run: leaves out; the graph shows it, a run does not run it
    reads: Names = field(default_factory=set)
    writes: Names = field(default_factory=set)

    def read(self, where: str, names: Iterable[str]) -> None:
        self.reads |= {(where, n) for n in names}

    def write(self, where: str, names: Iterable[str]) -> None:
        self.writes |= {(where, n) for n in names}


def label(where: str, name: str) -> str:
    """A pair as the page shows it."""
    if where == "measures":
        return name
    if name == ALL:
        return "the choice log" if where == "log" else f"{where} rows"
    if where == "log":
        return f"{name} choices"
    return f"{name} time windows" if where == "timetable" else f"{where}.{name}"


def read_by(decl: Declarations, entity: str, tree: ast.AST) -> Names:
    """The columns and links an expression on `entity` reads, through its link paths
    and aggregates (derived columns are left as they are; see `stored`)."""
    out: Names = {(entity, n) for n in cexpr.names(tree)}
    for path in cexpr.paths(tree):
        at = entity
        for part in path.split("."):
            out.add((at, part))
            link = decl.link(at, part)
            if link is None:
                break
            at = link.target
    for agg in cexpr.aggregates(tree):
        rows = agg.args[0]
        if not isinstance(rows, ast.Name):
            continue
        try:
            link, related = decl.rows_of(entity, rows.id)
        except SpecError:  # lint reports it
            continue
        if related not in decl.entities:
            continue
        out |= {(link.source, link.name), (related, decl.entities[related].key)}
        for arg in agg.args[1:]:
            out |= read_by(decl, related, arg)
    return out


def stored(decl: Declarations, names: Names) -> Names:
    """`names` with every derived column followed to the columns it is worked out from."""
    out: Names = set()
    todo = list(names)
    while todo:
        pair = todo.pop()
        if pair in out:
            continue
        out.add(pair)
        entity = decl.entities.get(pair[0])
        if entity is not None and pair[1] in entity.derived:
            tree = cexpr.parse(entity.derived[pair[1]])
            todo += read_by(decl, entity.name, tree)
            todo += [("skims", name) for name, _ in cexpr.skims_used(tree)]
    return out


def later_reads(decl: Declarations, steps: list[Touched]) -> list[frozenset[tuple[str, str]]]:
    """The derived columns that steps[k:] read by name, for every k (and the empty set at
    len(steps)): (entity, column) pairs, including the derived columns a read one passes
    through. A table read whole (ALL) names none of its derived columns."""
    out = [frozenset[tuple[str, str]]()] * (len(steps) + 1)
    for k in reversed(range(len(steps))):
        found = {
            (entity, name)
            for entity, name in stored(decl, steps[k].reads)
            if entity in decl.entities and name in decl.entities[entity].derived
        }
        out[k] = out[k + 1] | found
    return out


def derived_by_entity(decl: Declarations, step: Touched) -> dict[str, frozenset[str]]:
    """The derived columns `step` reads by name, the columns they are worked out from
    included, by entity."""
    out: dict[str, set[str]] = {}
    for entity, name in stored(decl, step.reads):
        if entity in decl.entities and name in decl.entities[entity].derived:
            out.setdefault(entity, set()).add(name)
    return {e: frozenset(cols) for e, cols in out.items()}


def columns_by_entity(decl: Declarations, step: Touched) -> dict[str, frozenset[str] | None]:
    """Every column `step` reads by name, stored or derived, by entity; None for a table it reads
    whole (ALL). An entity the step does not name is not there."""
    out: dict[str, set[str] | None] = {}
    for entity, name in stored(decl, step.reads):
        if entity not in decl.entities:
            continue
        if name == ALL:
            out[entity] = None
        elif out.get(entity, set()) is not None:
            out.setdefault(entity, set()).add(name)  # type: ignore[union-attr]
    return {e: None if cols is None else frozenset(cols) for e, cols in out.items()}


def whole_reads(decl: Declarations, step: Touched) -> frozenset[tuple[str, str]]:
    """Every derived column of the tables that `step` reads whole (ALL)."""
    return frozenset(
        (entity, d)
        for entity, name in step.reads
        if name == ALL and entity in decl.entities
        for d in decl.entities[entity].derived
    )


def later_writes(decl: Declarations, steps: list[Touched], at: int) -> dict[str, list[str]]:
    """What steps[at] reads that a step after it in the run order writes: label -> the steps.
    Skims, measures, matrices and the log are left out (a loop reads the last iteration's of
    those on purpose)."""
    out: dict[str, list[str]] = {}
    reads = stored(decl, steps[at].reads)
    for later in steps[at + 1 :]:
        by_place: dict[str, set[str]] = {}
        for where, name in later.writes:
            by_place.setdefault(where, set()).add(name)
        for where, name in reads:
            if where in ("skims", "measures", "od_matrices", "log"):
                continue
            for wrote in by_place.get(where, ()):
                if ALL in (wrote, name) or wrote == name:
                    out.setdefault(label(where, wrote), []).append(later.step)
    return out


def dependencies(decl: Declarations, steps: list[Touched]) -> list[Dependency]:
    """The dependencies among `steps`, given in run order."""
    reads = [stored(decl, s.reads) for s in steps]
    found: dict[tuple[int, int], set[str]] = {}
    back: dict[tuple[int, int], str] = {}
    for i, writer in enumerate(steps):
        by_place: dict[str, set[str]] = {}
        for where, name in writer.writes:
            by_place.setdefault(where, set()).add(name)
        for j, reader in enumerate(steps):
            if i == j:
                continue
            same_loop = writer.loop is not None and writer.loop == reader.loop
            for where, name in reads[j]:
                for wrote in by_place.get(where, ()):
                    if ALL not in (wrote, name) and wrote != name:
                        continue
                    if j < i:
                        if same_loop and where in ("skims", "measures"):
                            back[i, j] = "iteration"
                        else:
                            continue
                    found.setdefault((i, j), set()).add(label(where, wrote))

    after: dict[int, set[int]] = {}  # every later step a step leads to
    ahead = {i: sorted(j for a, j in found if a == i and j > i) for i in range(len(steps))}
    for i in reversed(range(len(steps))):
        after[i] = set(ahead[i]).union(*(after[j] for j in ahead[i]))
    return [
        Dependency(
            steps[i].step,
            steps[j].step,
            sorted(columns),
            implied=j > i and any(j in after[k] for k in ahead[i]),
            feedback=back.get((i, j), ""),
        )
        for (i, j), columns in sorted(found.items())
    ]


@dataclass
class Need:
    """A stored column or link that some step reads and no earlier step writes, so an input must fill it."""

    entity: str
    column: str
    link: bool = False  # a link of the entity, not a stored column
    first: str = ""  # the first step that reads it: its node's id, or its label in SystemGraph.needs
    readers: int = 0  # how many steps read it

    @property
    def name(self) -> str:
        return f"{self.entity}.{self.column}"


def needed_from_inputs(decl: Declarations, steps: list[Touched]) -> list[Need]:
    """What the run's inputs must hold: the stored columns and links that a step reads (derived
    columns followed to the columns they are worked out from) before any step writes them, in the
    order the steps first read them. A table whose rows a step makes (tours), that step included, is left out.
    A step is read before it writes, so a loop's first pass needs what its later steps write."""
    written: Names = set()
    made: set[str] = set()  # tables an earlier step adds rows to
    need: dict[tuple[str, str], Need] = {}
    for t in steps:
        made |= {entity for entity, column in t.writes if column == ALL}  # a step reads the rows it makes
        for pair in sorted(stored(decl, t.reads)):
            entity, column = pair
            e = decl.entities.get(entity)
            if e is None or column == ALL or entity in made or pair in written:
                continue
            link = decl.link(entity, column)
            if column not in e.attrs and not (link is not None and not link.many):
                continue
            if column in e.attrs and e.attrs[column].draw is not None:
                continue  # a random draw fills it
            n = need.setdefault(pair, Need(entity, column, link is not None, t.step))
            n.readers += 1
        written |= t.writes
    return list(need.values())
