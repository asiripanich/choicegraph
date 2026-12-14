"""What a piece of Python in a package may touch: its step's `reads:` and `writes:`.

    - python: steps.make_tours
      reads: [persons]
      writes: [tours, tours.person]

A python step names every table, measure and log it reads and every table, column,
link and measure it writes; a model step with a `then:` hook names the hook's. The
names are checked against the declarations before a run (`choicegraph lint`), the
step's code is checked against the names (read with ast, not run), and the step
gets a window on the world that refuses anything else while it runs.

reads:   a table (persons), a measure (travel.logsum), log, the choice log, or
         matrices an od_matrices step sums (od_matrices.demand)
writes:  a table (tours: its rows, every column and every link it holds),
         a column (tours.tour_num), a link (tours.person), a measure of the
         step's own package (travel.logsum), log (choices recorded by the step)
         or a skim (skims.CAR_TIME: the step writes it into a skim version)

A column needs no declaration: a column the entity declares is stored, any other
lasts the year (step.attach).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import polars as pl

from ..spec import SpecError
from .decl import OD_MATRICES, Declarations, StepDecl

LOG = "log"
SKIMS = "skims"  # writes: skims.CAR_TIME


@dataclass(frozen=True)
class Contract:
    where: str
    reads: frozenset[str] = frozenset()  # tables, measures and log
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

    # ------------------------------------------------------------ runtime checks
    def read(self, name: str) -> None:
        if name not in self.reads:
            what = "the choice log" if name == LOG else repr(name)
            raise SpecError(f"{self.where}: reads {what}, which is not under reads: in package.yaml")

    def rows_of(self, table: str, verb: str) -> None:
        if table not in self.rows:
            raise SpecError(
                f"{self.where}: {verb} rows of {table!r}, which needs {table} itself under writes: in package.yaml"
            )

    def columns_of(self, table: str, df: pl.DataFrame, key: str, verb: str) -> None:
        refused = self.may_write_columns(table, [c for c in df.columns if c != key])
        if refused:
            names = ", ".join(f"{table}.{c}" for c in refused)
            raise SpecError(f"{self.where}: {verb} {names}, not under writes: in package.yaml")

    def link(self, link: str) -> None:
        if not self.may_link(link):
            raise SpecError(f"{self.where}: sets link {link}, which is not under writes: in package.yaml")

    def publish(self, measure: str) -> None:
        if measure not in self.measures:
            raise SpecError(f"{self.where}: publishes {measure}, which is not under writes: in package.yaml")

    def write_skim(self, name: str) -> None:
        if name not in self.skims:
            raise SpecError(f"{self.where}: writes skim {name!r}; add skims.{name} under writes: in package.yaml")

    def record(self) -> None:
        if not self.log:
            raise SpecError(f"{self.where}: records choices in the log; add log under writes: in package.yaml")


def has_contract(step: StepDecl) -> bool:
    """Python steps have one, and model steps with a `then:` hook (it is the hook's)."""
    return step.kind == "python" or "then" in step.options


def contract(decl: Declarations, step: StepDecl, where: str) -> tuple[Contract, list[str]]:
    """The step's contract and the problems with its names (empty when they all fit)."""
    problems: list[str] = []
    label = f"{where} {step.label}" + (f" then {step.options['then']}" if step.kind == "model" else "")
    reads: set[str] = set()
    for name in step.options.get("reads") or []:
        head, _, rest = name.partition(".")
        if name == LOG or name in decl.entities or name in decl.measures:
            reads.add(name)
        elif head == OD_MATRICES:
            if not any(st.kind == OD_MATRICES and st.target == rest for p in decl.packages.values() for st in p.steps):
                problems.append(f"{label}: reads {name}, but no od_matrices step is named {rest!r}")
            reads.add(name)
        else:
            problems.append(
                f"{label}: reads {name!r}, which is not a table, a declared measure, od_matrices.NAME or log"
            )
    rows: set[str] = set()
    columns: dict[str, set[str]] = {}
    links: set[str] = set()
    measures: set[str] = set()
    log = False
    skims: set[str] = set()
    for name in step.options.get("writes") or []:
        head, dot, rest = name.partition(".")
        if name == LOG:
            log = True
        elif head == SKIMS:
            if not rest or "." in rest:
                problems.append(f"{label}: writes {name!r}; a skim is written as skims.NAME")
            elif step.kind != "python":
                problems.append(f"{label}: writes {name}, but only a python step writes skims")
            skims.add(rest)
        elif not dot and name in decl.entities:
            rows.add(name)
        elif name in decl.measures:
            if head != step.package:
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
            frozenset(reads),
            frozenset(rows),
            {t: frozenset(c) for t, c in columns.items()},
            frozenset(links),
            frozenset(measures),
            log,
            frozenset(skims),
        ),
        problems,
    )
