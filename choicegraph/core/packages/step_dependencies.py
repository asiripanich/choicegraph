"""Which steps depend on which: the arrows of the interactive graph.

    g = describe("examples/mtc/loop")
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

A run asks the same notes, through StepReads, which columns of a table to hand a step and which derived columns to
keep for the steps after it.

Not known here: what a `prepare: python:` function reads besides the columns it is given, and what the models read
that a step's own code runs. `Touched.any_table` says which steps have such code.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from ...errors import DataError, SpecError
from ..tables import table_formulas as cexpr
from .declarations import Declarations, StepDecl

if TYPE_CHECKING:
    from .run_order import RunPlan

ALL = "*"
Names = set[tuple[str, str]]


def node_id(package: str, i: int) -> str:
    """The id of a step in the graph, i its place in the package: what names it in `Touched`, `Dependency` and
    `Problem.step`. A saved run's id of a step is another one (core.packages.run_order.step_id)."""
    return f"s:{package}:{i}"


def node_place(node: str) -> tuple[str, int]:
    """The package of a step's node and its place there: what `node_id` was made from."""
    _, package, i = node.split(":")
    return package, int(i)


def table_id(name: str) -> str:
    """The id of a table in the graph."""
    return f"e:{name}"


def measure_id(name: str) -> str:
    """The id of a published measure (travel.logsum) in the graph."""
    return f"m:{name}"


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
    any_table: bool = False  # its code may read other tables and columns than `reads` has
    # what the link paths under its with: lead to. It may read them, or a text only looks like a path, so that status goes
    # by them and nothing has to fill them
    pointed: Names = field(default_factory=set)
    # what a model whose logsum it reads asks of its choosers, and they have stored: (the file of its spec, table, column)
    by_logsum: set[tuple[Path, str, str]] = field(default_factory=set)
    constants: set[str] = field(
        default_factory=set
    )  # those of constants.yaml that its specs and its code read as c.NAME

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
        except SpecError:  # check reports it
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


def to_load(decl: Declarations, wanted: Mapping[str, Iterable[str] | None]) -> dict[str, set[str] | None]:
    """The tables, and the columns of each, to read from a saved run (`only` of `World.load`) for these columns of its
    tables (None: every one): a derived column with all that it is worked out from, and a link path (person.home_zone_id) with
    every table on its way."""
    names: Names = set()
    for table, columns in wanted.items():
        for column in decl.entities[table].derived if columns is None else columns:
            names |= read_by(decl, table, cexpr.parse(column, table))
    out: dict[str, set[str] | None] = {table: None if columns is None else set() for table, columns in wanted.items()}
    for table, name in sorted(stored(decl, names)):
        if table in decl.entities:  # not a skim
            have = out.setdefault(table, set())
            if have is not None:
                have.add(name)
    return out


def loops(decl: Declarations) -> list[str]:
    """The derived columns that are worked out from themselves, through other derived columns, link paths or the rows
    they count or sum: a line for each such round, though of rounds that share a column it may name only the first it
    finds."""
    out: list[str] = []
    done: Names = set()

    def visit(at: tuple[str, str], way: list[tuple[str, str]]) -> None:
        if at in way:
            shown = [f"{entity}.{d}" for entity, d in [*way[way.index(at) :], at]]
            out.append(f"{shown[0]}: derived columns read each other in a loop: {' -> '.join(shown)}")
        elif at not in done:
            done.add(at)
            tree = cexpr.parse(decl.entities[at[0]].derived[at[1]])
            for entity, name in sorted(read_by(decl, at[0], tree)):
                if entity in decl.entities and name in decl.entities[entity].derived:
                    visit((entity, name), [*way, at])

    for e in decl.entities.values():
        for d in e.derived:
            visit((e.name, d), [])
    return out


class StepReads:
    """What the steps of a run read of its tables, from what describe noted of each: the columns a step is given, and
    the derived columns worth keeping while it runs and after it.

    touched: the steps in run order; none when the project does not describe cleanly. For a step that is not among
    them every answer is None: every column."""

    def __init__(self, decl: Declarations, touched: Sequence[Touched] = ()):
        self._decl, self._touched = decl, touched
        self._places = {t.step: k for k, t in enumerate(touched)}
        # of each step: entity -> the columns it names, a derived one with those it is worked out from (ALL: the table)
        self._names: list[dict[str, set[str]]] = []
        for t in touched:
            names: dict[str, set[str]] = {}
            for entity, name in stored(decl, t.reads):
                if entity in decl.entities:
                    names.setdefault(entity, set()).add(name)
            self._names.append(names)
        # (entity, derived column) of those the steps from each place on name; none after the last
        self._later = [frozenset[tuple[str, str]]()] * (len(touched) + 1)
        for k in reversed(range(len(touched))):
            named = {
                (e, d) for e, names in self._names[k].items() for d in names.intersection(decl.entities[e].derived)
            }
            self._later[k] = self._later[k + 1] | named

    def _index(self, step: StepDecl) -> int | None:
        """The step's place in its package."""
        return next((i for i, s in enumerate(self._decl.packages[step.package].steps) if s is step), None)

    def _place(self, package: str, index: int | None) -> int | None:
        """The step's place in the run order."""
        return None if index is None else self._places.get(node_id(package, index))

    def given(self, step: StepDecl, entity: str) -> tuple[set[str] | None, frozenset[str] | None]:
        """What the entity's table holds when the step is given it, as Project.view takes it: the derived columns worked
        out for it, and all its columns besides the key, the links and the weight (None: a table read whole)."""
        at = self._place(step.package, self._index(step))
        if at is None:
            return None, None
        names = self._names[at].get(entity)
        if names is None:
            return set(), frozenset()
        return names.intersection(self._decl.entities[entity].derived), None if ALL in names else frozenset(names)

    def wanted(self, step: StepDecl, plan: RunPlan, after: bool) -> frozenset[tuple[str, str]] | None:
        """The derived columns (entity, column) that the step (after: the steps after it) and every step later in the
        run order read by name; the world keeps only these between snapshots. A step in a loop of the plan counts the
        loop's steps as later until the loop ends. It also keeps every derived column of the tables that the step (after:
        the next step) reads whole, so that one that writes and reads again, or several such steps in a row, do not work
        them all out each time."""
        index = self._index(step)
        here = self._place(step.package, index)
        if here is None or index is None:
            return None
        position = plan.position(step.package, index)
        loop = None if position is None else plan.loop_of(position)
        at: int | None = here + after
        if position is not None and loop is not None and (position < loop.last or not after):
            at = self._place(*plan.steps[loop.first])
        if at is None:
            return None
        soon = self._names[here + after] if here + after < len(self._names) else {}
        whole = [e for e, names in soon.items() if ALL in names]
        return self._later[at] | {(e, d) for e in whole for d in self._decl.entities[e].derived}

    def written_again(self, step: StepDecl, entity: str) -> set[str] | None:
        """The columns of the entity that the step reads and that a later step writes: by name, or any of them where it
        writes whole rows. None for a step that is not known here."""
        at = self._place(step.package, self._index(step))
        if at is None:
            return None
        wrote = {name for later in self._touched[at + 1 :] for where, name in later.writes if where == entity}
        mine = self._names[at].get(entity, set()) - {ALL}
        return mine if ALL in wrote else mine & wrote

    def follows(self, step: StepDecl, columns: Names) -> set[str]:
        """The tables with a derived column that the step reads, itself or behind another, and that is worked out from one
        of these columns; every table for a step that is not known here."""
        at = self._place(step.package, self._index(step))
        if at is None:
            return set(self._decl.entities)
        named = ((entity, name) for entity, names in self._names[at].items() for name in names)
        return {pair[0] for pair in named if pair not in columns and stored(self._decl, {pair}) & columns}

    def left_out(self, step: StepDecl, exc: Exception) -> Exception:
        """A model step is given the columns describe lists for it (stored and derived) and no others.
        When it then lacks one, say so, naming the step, the table and the column, instead of a bare
        missing column: a column that describe does not list is a gap in what the spec or the kind declares."""
        not_given: dict[str, list[str]] = {}
        for entity, e in self._decl.entities.items():
            _, given = self.given(step, entity)
            if given is not None:
                not_given[entity] = [c for c in (*e.attrs, *e.derived) if c not in given]
        lost = lacking(exc, not_given)
        if not lost:
            return exc
        return DataError(
            f"{step.package}.{step.label}: {' or '.join(lost)} is a column the step is not given, because "
            f"nothing declares that it reads it (the spec, or the kind's reads); "
            f"declare the read so check, the run order and the tables agree ({exc})"
        )


# the words that say a column is not there: `unable to find column "x"` and `"x" not found` are Polars', the others ours.
# `trips: declared attributes ['x'] missing` is about what a step hands over, so it names the table.
_NOT_THERE = re.compile(r"\b(?:find|no) (?:column|attribute)s? [^;\n]*|^.* not found$", re.MULTILINE)
_NOT_HANDED_OVER = re.compile(r"^(\w+): (.*) missing$", re.MULTILINE)


def lacking(exc: Exception, tables: Mapping[str, Iterable[str]]) -> list[str]:
    """The table.column that an error says is missing, out of `tables`: table -> columns. An error seldom says which
    table it looked in, so there is one for each table that has such a column. It may name columns that are there
    (Polars lists the table's and shows the formula or the query it was in), or a skim of the same name."""
    said = str(exc)
    text = "\n".join(_NOT_THERE.findall(said))
    lost = []
    for table, columns in tables.items():
        its = "\n".join([text, *(line for of, line in _NOT_HANDED_OVER.findall(said) if of == table)])
        column = next((c for c in columns if re.search(rf"[\"']{re.escape(c)}[\"']", its)), None)
        if column is not None:
            lost.append(f"{table}.{column}")
    return lost


def _with_derived(decl: Declarations, names: Names) -> Names:
    """`names`, and the derived columns of every table that they hold whole: a step that is given the table gets them."""
    whole = [decl.entities[place] for place, name in names if name == ALL and place in decl.entities]
    return names | {(e.name, d) for e in whole for d in e.derived}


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
    reads = [stored(decl, _with_derived(decl, s.reads)) for s in steps]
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
    readers: list[str] = field(default_factory=list)  # the nodes of the steps that read it, in run order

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
            n.readers.append(t.step)
        written |= t.writes
    return list(need.values())
