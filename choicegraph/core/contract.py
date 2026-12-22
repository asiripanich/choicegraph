"""What a piece of Python in a package may touch: its step's `reads:` and `writes:`.

    - python: steps.make_tours
      reads: [persons]
      writes: [tours, tours.person]

A python step names every table, measure and log it reads and every table, column,
link and measure it writes; a model step with a `then:` hook names the hook's. The
names are checked against the declarations before a run (`choicegraph lint`), the
step's code is checked against the names (read with ast, not run), and the step
gets a window on the world that refuses anything else while it runs.

reads:   a table (persons), some of a table's columns (persons.age, persons.sex),
         a measure (travel.logsum), log, the choice log, or matrices an od_matrices
         step sums (od_matrices.demand). A step that names columns of a table and not
         the table is given those columns (and the ones a derived column is worked
         out from), the key, the links and the weight, and no others: a column it
         did not name is not there (it fails, naming the column).
         The whole table is the way to read every column.
writes:  a table (tours: its rows, every column and every link it holds),
         a column (tours.tour_num), a link (tours.person), a measure of the
         step's own package (travel.logsum), log (choices recorded by the step)
         or a skim (skims.CAR_TIME: the step writes it into a skim version)

A column needs no declaration: a column the entity declares is stored, any other
lasts the run (step.attach).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import polars as pl

from ..spec import SpecError
from .decl import OD_MATRICES, Declarations, StepDecl

LOG = "log"
SKIMS = "skims"  # writes: skims.CAR_TIME


@dataclass(frozen=True)
class Contract:
    where: str
    reads: frozenset[str] = frozenset()  # tables (also those read by column), measures and log
    read_columns: dict[str, frozenset[str]] = field(default_factory=dict)  # table -> the only columns it reads
    rows: frozenset[str] = frozenset()  # tables written whole: rows, columns and links
    columns: dict[str, frozenset[str]] = field(default_factory=dict)  # table -> columns
    links: frozenset[str] = frozenset()  # link ids, persons.household
    measures: frozenset[str] = frozenset()
    log: bool = False  # records choices in the log
    skims: frozenset[str] = frozenset()  # skims it writes into a skim version

    # ------------------------------------------------------------ questions
    def written(self) -> list[str]:
        """The tables it writes, whole or in part (rows, columns or links)."""
        names = [*self.rows, *self.columns, *(link.partition(".")[0] for link in self.links)]
        return list(dict.fromkeys(names))

    def may_write_columns(self, table: str, columns) -> list[str]:
        """The columns of `columns` it may not write (none when the table is written whole)."""
        if table in self.rows:
            return []
        allowed = self.columns.get(table, frozenset())
        return [c for c in columns if c not in allowed]

    def may_link(self, link: str) -> bool:
        return link in self.links or link.partition(".")[0] in self.rows

    def columns_read(self, table: str) -> frozenset[str] | None:
        """The columns of the table the step reads, or None when it reads the whole table."""
        return self.read_columns.get(table)

    # ------------------------------------------------------------ runtime checks
    def read(self, name: str) -> None:
        if name not in self.reads:
            what = "the choice log" if name == LOG else repr(name)
            raise SpecError(f"{self.where}: reads {what}, which is not under reads: in the step's settings")

    def rows_of(self, table: str, verb: str) -> None:
        if table not in self.rows:
            raise SpecError(
                f"{self.where}: {verb} rows of {table!r}, which needs {table} itself under writes: in the step's settings"
            )

    def columns_of(self, table: str, df: pl.DataFrame, key: str, verb: str) -> None:
        refused = self.may_write_columns(table, [c for c in df.columns if c != key])
        if refused:
            names = ", ".join(f"{table}.{c}" for c in refused)
            raise SpecError(f"{self.where}: {verb} {names}, not under writes: in the step's settings")

    def link(self, link: str) -> None:
        if not self.may_link(link):
            raise SpecError(f"{self.where}: sets link {link}, which is not under writes: in the step's settings")

    def publish(self, measure: str) -> None:
        if measure not in self.measures:
            raise SpecError(f"{self.where}: publishes {measure}, which is not under writes: in the step's settings")

    def write_skim(self, name: str) -> None:
        if name not in self.skims:
            raise SpecError(
                f"{self.where}: writes skim {name!r}; add skims.{name} under writes: in the step's settings"
            )

    def record(self) -> None:
        if not self.log:
            raise SpecError(f"{self.where}: records choices in the log; add log under writes: in the step's settings")


def contract(decl: Declarations, step: StepDecl, where: str) -> tuple[Contract, list[str]]:
    """The step's contract and the problems with its names (empty when they all fit)."""
    label = f"{where} {step.label}" + (f" then {step.options['then']}" if step.kind == "model" else "")
    named = (step.options.get("reads") or [], step.options.get("writes") or [])
    return parse(decl, step.package, label, *named, skims=step.kind == "python")


def parse(
    decl: Declarations, package: str, label: str, reads: Sequence[str], writes: Sequence[str], skims: bool = False
) -> tuple[Contract, list[str]]:
    """What names under reads: and writes: stand for, and the problems with them (label: whose names they are).
    skims: whether it may write skims, as a python step may."""
    problems: list[str] = []
    whole: set[str] = set()  # tables, measures, log and matrices
    named: dict[str, set[str]] = {}  # table -> the columns named under reads:
    for name in reads:
        head, _, rest = name.partition(".")
        if name == LOG or name in decl.entities or name in decl.measures:
            whole.add(name)
        elif head in decl.entities and rest and "." not in rest:
            named.setdefault(head, set()).add(rest)
        elif head == OD_MATRICES:
            if not any(st.kind == OD_MATRICES and st.target == rest for p in decl.packages.values() for st in p.steps):
                problems.append(f"{label}: reads {name}, but no od_matrices step is named {rest!r}")
            whole.add(name)
        else:
            problems.append(
                f"{label}: reads {name!r}, which is not a table, a table.column, a declared measure, "
                f"od_matrices.NAME or log"
            )
    # a table named whole is read whole, whatever columns are named besides
    read_columns = {t: frozenset(c) for t, c in named.items() if t not in whole}
    whole |= named.keys()
    rows: set[str] = set()
    columns: dict[str, set[str]] = {}
    links: set[str] = set()
    measures: set[str] = set()
    log = False
    made: set[str] = set()  # skims
    for name in writes:
        head, dot, rest = name.partition(".")
        if name == LOG:
            log = True
        elif head == SKIMS:
            if not rest or "." in rest:
                problems.append(f"{label}: writes {name!r}; a skim is written as skims.NAME")
            elif not skims:
                problems.append(f"{label}: writes {name}, but only a python step writes skims")
            made.add(rest)
        elif not dot and name in decl.entities:
            rows.add(name)
        elif name in decl.measures:
            if head != package:
                problems.append(f"{label}: writes measure {name}, but a package publishes only its own measures")
            measures.add(name)
        elif name in decl.links:
            links.add(name)
        elif dot and head in decl.entities and rest and "." not in rest:
            if rest == decl.entities[head].key:
                problems.append(f"{label}: writes {name}, the key of {head}; keys are not written")
            columns.setdefault(head, set()).add(rest)
        else:
            problems.append(
                f"{label}: writes {name!r}, which is not a table, a table.column, a declared link or a measure"
            )
    return (
        Contract(
            label,
            frozenset(whole),
            read_columns,
            frozenset(rows),
            {t: frozenset(c) for t, c in columns.items()},
            frozenset(links),
            frozenset(measures),
            log,
            frozenset(made),
        ),
        problems,
    )
