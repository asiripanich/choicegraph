"""The input tables: settings.yaml's input_table_list as project.yaml's `inputs:`, and which
columns each table has, so a spec's plain column names find their table."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .annotate import LINKS, MAY_BE_BLANK, Annotated, Annotator, State, translate_file, translate_rows, write_out
from .configs import Configs, expression_rows, extension_yaml, header
from .report import ModelLine, Report
from .translator import ImportError_
from .vehicles import Fleet

TABLES = {"land_use": "zones"}  # ActivitySim's table name -> choicegraph's
KEYS = {"zones": "zone_id", "households": "household_id", "persons": "person_id", "tours": "tour_id"}
PERSONS_MERGED = ("persons", "households")  # the tables of ActivitySim's persons_merged that models add columns to
CHOOSER_PARENTS = {  # a chooser's table -> the tables it reads through links: LINKS, and the home zone's columns
    "households": {"zones": "home_zone_id"},
    **{table: {**links, "zones": f"{links['households']}.home_zone_id"} for table, links in LINKS.items()},
}


@dataclass(frozen=True)
class After:
    """What the models do that run after an annotate file."""

    writes: dict[str, list[str]]  # table -> the columns they write
    maker: str = ""  # the first of them that makes tours


@dataclass
class Tables:
    """What the import knows of every table's columns so far. read_tables starts it from the settings, the annotate files
    and then each model add to it, and `entities` writes it all down."""

    inputs: dict = field(default_factory=dict)  # project.yaml's inputs: block
    columns: dict[str, list[str]] = field(default_factory=dict)  # table -> its files' columns, the key first
    input_columns: dict[str, set[str]] = field(default_factory=dict)  # the ones the input file has
    open: set[str] = field(default_factory=set)  # input tables with no keep_columns in settings: any column may be read
    discovered: dict[str, list[str]] = field(default_factory=dict)  # table -> columns an expression read from those
    attached: dict[str, set[str]] = field(default_factory=dict)  # columns a step attaches (accessibility), no attrs
    annotate: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # table -> [(csv name, its path)]
    after: dict[str, After] = field(default_factory=dict)  # such a path -> the models after it; without: all models
    assigned: set[tuple[str, str]] = field(default_factory=set)  # (table, column) of the annotate files run so far
    derived: dict[str, dict[str, str]] = field(default_factory=dict)  # table -> what the annotate files make of it
    draws: dict[str, str] = field(default_factory=dict)  # households column -> the name of its standard normal draw
    written: dict[str, list[str]] = field(default_factory=dict)  # table -> the columns the project's models write
    done: dict[str, set[str]] = field(default_factory=dict)  # table -> the columns the models imported so far write
    needed: dict[str, dict[str, str]] = field(default_factory=dict)  # table -> the derived columns models read of it
    unconverted: dict[str, list[str]] = field(default_factory=dict)  # table -> the rows of its files left to write
    emptied: dict[str, ast.expr] = field(default_factory=dict)  # a persons column -> for whom a model sets it to -1
    absent: dict[str, str] = field(default_factory=dict)  # a column no step makes -> the left out model that would
    stored: dict[str, list[str]] = field(default_factory=dict)  # table -> its columns that no file and no `as:` gives
    fleet: Fleet | None = None  # the households' vehicles, when the project has the models that make them
    # what the expressions of every file share (annotate.State)
    constants: dict = field(default_factory=dict)  # constants.yaml and settings as setting:name
    kinds: dict[str, str] = field(
        default_factory=dict
    )  # a column's name -> what is known of its values (translator.kind_of)
    blanks: set[str] = field(default_factory=set)  # columns that may be a blank for some rows
    known: dict[str, set[str]] = field(default_factory=dict)  # table -> the columns an expression can name
    renames: dict[str, dict[str, str]] = field(default_factory=dict)  # input columns read as <name>_input
    aliases: dict[tuple[str, str], str] = field(default_factory=dict)  # (table, column) -> the column it copies

    # ---- which columns a table has
    def all_columns(self, table: str) -> set[str]:
        """Every column that the table is known to have by now, wherever it comes from. One that is only `discovered` is
        not: a spec may read a parent's column by its plain name."""
        entity = entity_of(table)
        return set().union(
            *(entity.get(part) or () for part in ("attrs", "links", "derived")),
            *(have.get(table, ()) for have in (self.known, self.columns, self.done, self.needed, self.stored)),
        )

    def names_for(self, unit: str, merged: list[str] | None = None) -> dict[str, str]:
        """Plain column name -> `namespace.column`, for the columns a chooser of this table does not hold
        itself: its parent tables by link name (household.income, tour.tour_type) and the zones (orig.TOTHH).
        merged: the only parents that ActivitySim merges onto the model's choosers, where it leaves some out."""

        def have(table: str) -> set[str]:  # with what the models before this one wrote to it
            made = (self.columns, self.stored, self.done)
            return {
                *(entity_of(table).get("attrs") or ()),
                *(column for names in made for column in names.get(table, ())),
            }

        own = have(unit)
        names = {column: f"orig.{column}" for column in self.columns.get("zones", ()) if column not in own}
        names |= {column: f"chooser.{given}" for column, given in self._before(unit).items()}
        for table, link in reversed(LINKS.get(unit, {}).items()):  # of two parents' columns, the nearest one's
            # a participant's person and tour are merged onto it: a spec reads their columns as its own
            if "." not in link and unit != "joint_tour_participants" and table in (merged or LINKS[unit]):
                names |= {column: f"{link}.{column}" for column in sorted(have(table) - own)}
                names |= {
                    column: f"{link}.{given}" for column, given in self._before(table).items() if column not in own
                }
        return names

    def through(self, unit: str, column: str) -> str | None:
        """A parent's column as a chooser of `unit` reads it (person.household.hhsize); None: no parent has it."""
        for parent, link in CHOOSER_PARENTS.get(unit, {}).items():
            if column in self.all_columns(parent) or column in self.discovered.get(parent, ()):
                return f"{link}.{column}"
        return None

    def as_read(self, table: str, column: str) -> str:
        """The column's name for a model that runs now: <column>_input, until a model has written it."""
        return self._before(table).get(column, column)

    def _before(self, table: str, writes: dict[str, list[str]] | None = None) -> dict[str, str]:
        """The columns that a model after this one writes -> what holds the values from before: the input file's column, or
        the number that annotate starts it at. writes: what the models after an annotate file write."""
        have = {*self.columns.get(table, ()), *self.needed.get(table, ())}
        later = set((self.written if writes is None else writes).get(table, ())) - set(self.done.get(table, ()))
        return {column: f"{column}_input" for column in sorted(later) if f"{column}_input" in have}

    def later(self, table: str) -> set[str]:
        """The columns that only a model after this one makes, or its annotate file: ActivitySim's table has none yet."""
        written = set(self.written.get(table, ())) - set(self.done.get(table, ()))
        return written | {column for column in self._annotated(table) if (table, column) not in self.assigned}

    # ---- what adds to them
    def leave_out(self, table: str, what: str, why: object, report: Report) -> None:
        """Say in the report, and on the table for lint, that a whole file or model of the configs is not converted."""
        report.models.append(ModelLine(what, "", 0, 0, f"not imported: {why}"))
        report.add_rows(what, what, [("all of it", "", why)])
        self.unconverted.setdefault(table, []).append(f"{what}: {why}")

    def add_annotate(
        self, table: str, name: str | None, cfgs: Configs, report: Report, after: After | None = None
    ) -> set[tuple[str, str]]:
        """Another annotate file for a table, `name` in a yaml. Returns what it assigns: `assigned`, once it ran."""
        try:
            csv = cfgs.file(name)
            made = targets(csv) if csv else []
        except ImportError_ as exc:
            self.leave_out(table, str(name), exc, report)
            return set()
        if csv is None:
            return set()
        self.annotate.setdefault(table, []).append((str(name), str(csv)))
        if after:
            self.after[str(csv)] = after
        have = self.columns.setdefault(table, [])
        have += [t for t in made if t not in have]
        return {(table, t) for t in made}

    def models_write(self, written: dict[str, list[str]]) -> None:
        """The columns that the project's models write. An input column of the same name is a model's input."""
        self.written = written
        for table, columns in written.items():
            for column in columns:
                if table not in self.inputs or column not in self.columns.get(table, []):
                    continue
                if table not in self.open and column not in self.input_columns.get(table, set()):
                    continue  # the settings keep a list of columns and this one is not in it: the file's is never read
                self._read_as_input(table, column)
                self.columns[table] = [c if c != column else f"{column}_input" for c in self.columns[table]]

    def _read_as_input(self, table: str, column: str) -> None:
        """The input file's column gets the name <column>_input."""
        rename = self.inputs[table].setdefault("rename", {})
        original = next((a for a, b in rename.items() if b == column), column)
        rename[original] = f"{column}_input"

    def run_annotate_files(self, cfgs: Configs, settings: dict, report: Report) -> None:
        """Every annotate file as derived columns of its table.

        An input column that an annotate file assigns (ActivitySim's pstudent) is read as `<column>_input`."""
        self.constants = {**cfgs.yaml("constants"), **{f"setting:{k}": v for k, v in settings.items()}}
        self.kinds, self.blanks = dict(cfgs.kinds), {*MAY_BE_BLANK, *cfgs.blanks}
        self.known = {t: {*columns, *self.written.get(t, ())} for t, columns in self.columns.items()}
        for table, entity in extension_yaml("entities.yaml")["entities"].items():  # tours, trips ...: the extension's
            self.known.setdefault(table, set()).update(entity.get("attrs") or (), entity.get("links") or ())
            self.known[table].update(self.stored.get(table, ()))
        for table, csvs in self.annotate.items():
            if table in self.open:  # a column the file has and its annotate file changes: the file's is `<name>_input`
                for _name, path in csvs:
                    for column in self_reads(path, {v: k for k, v in TABLES.items()}.get(table, table)):
                        self.input_columns.setdefault(table, set()).add(column)
                        if column not in self.columns.setdefault(table, []):
                            self.columns[table].append(column)
            for column in sorted(self._annotated(table) & self.input_columns.get(table, set())):
                self.renames.setdefault(table, {})[column] = f"{column}_input"
                if f"{column}_input" not in self.inputs[table].get("rename", {}).values():  # not already read so
                    self._read_as_input(table, column)
                    self.columns[table] = [c for c in self.columns[table] if c != column] + [f"{column}_input"]
                self.known[table].add(f"{column}_input")
        state = State(
            constants=self.constants,
            kinds=self.kinds,
            blanks=self.blanks,
            columns=self.known,
            renames=self.renames,
            open=self.open,
            discovered=self.discovered,
            aliases=self.aliases,
            fleet=self.fleet,
        )
        for table, csvs in self.annotate.items():
            result = Annotated()
            for csv_name, path in csvs:
                rows, skipped = result.rows, len(result.skipped)
                after = self.after.get(path, After(self.written))
                state.maker = after.maker
                state.given = {*self.input_columns.get(table, ()), *result.derived} if path in self.after else set()
                state.renames = {t: {**self.renames.get(t, {}), **self._before(t, after.writes)} for t in self.known}
                translate_file(path, table, state, into=result)
                bad = result.skipped[skipped:]
                report.models.append(ModelLine(csv_name, "", result.rows - rows, len(bad), f"annotate of {table}"))
                report.add_rows(csv_name, csv_name, bad)
                self.unconverted.setdefault(table, []).extend(reasons(bad, csv_name))
                report.remark(csv_name, result.remarks)
                result.remarks = []
                for column in after.writes.get(table, ()):
                    if column in result.derived:
                        self._starts_as(column, table, state, result)
            if self.fleet is not None and table == "tours":
                self.fleet.learn(state.defs)
            self.derived[table] = result.columns
            for parent, aggs in result.aggregates.items():
                self.derived.setdefault(parent, {}).update(aggs)
            for column, stream in result.draws.items():
                self.draws[column] = stream
                self.columns.setdefault("households", []).append(column)

    def _starts_as(self, column: str, table: str, state: State, result: Annotated) -> None:
        """An annotate file gives a column that a model writes later: what it gives is <column>_input until then."""
        start, own = f"{column}_input", f"{column}_data"
        state.assigned.discard((table, column))
        if result.derived[column] == start:  # x = households.x
            del result.derived[column]
            return
        if start in self.columns.get(table, ()):  # the data file has the column too, for the rows before that one
            write_out(start, ast.Name(own), table, state, result)
            self.columns[table] = [own if c == start else c for c in self.columns[table]]
            given = self.inputs[table]["rename"]
            given |= {file: own for file, name in given.items() if name == start}
        write_out(column, ast.Name(start), table, state, result)
        self.need(table, {start: result.derived.pop(column)})
        self.known[table] |= {start, own}

    def _annotated(self, table: str) -> set[str]:
        """Columns the annotate files make (not read from the input file)."""
        made: set[str] = set()
        for _name, path in self.annotate.get(table, []):
            made |= set(targets(path)) - identity_targets(path)
        return made

    def preprocess(
        self,
        rows: list[tuple[str, str]],
        unit: str,
        constants: dict | None,
        adds: Iterable[str] = (),
        lacks: Iterable[str] = (),
        links: Mapping[str, str] | None = None,
        **more: Any,
    ) -> Annotated:
        """The columns that a model's preprocessor (its rows of target and expression) makes of its choosers (`unit`), from
        every table as the annotate files run so far leave it. What it counts for a tour's person or household becomes a
        column of that table. constants: the model's own CONSTANTS; adds: the columns its python hook makes; lacks: the
        ones that these choosers do not have; links: the ones that hold ids, for which the project has a link; more:
        other fields of State."""
        state = self._state(constants, **more)
        state.columns[unit] = state.columns.get(unit, set()).union(adds).difference(lacks)
        state.temps |= {column: ast.Name(link, ast.Load()) for column, link in (links or {}).items()}
        made = translate_rows(rows, unit, state)
        for parent, aggs in made.aggregates.items():
            self.need(parent, aggs)
        return made

    def _state(self, constants: dict | None, **more: Any) -> State:
        """What an expression of a model can name, as the models and the annotate files before it leave the tables."""
        before = {table: self._before(table) for table in self.written}
        return State(
            constants={**self.constants, **(constants or {})},
            kinds=dict(self.kinds),
            blanks=set(self.blanks),
            columns={t: set(c) for t, c in self.known.items()},
            renames={t: {**self.renames.get(t, {}), **before.get(t, {})} for t in {*self.renames, *before}},
            assigned=self.assigned - {(table, column) for table, given in before.items() for column in given},
            open=self.open,
            discovered=self.discovered,
            aliases=self.aliases,
            fleet=self.fleet,
            temps=dict.fromkeys(self.absent, Annotator.BLANK),
            taken=self.needed,
            **more,
        )

    def count_members(self, cond: ast.expr, constants: dict | None, choosers: str) -> str:
        """The households column that counts the persons for whom a condition of a persons' spec holds. choosers: the
        test that picks the spec's."""
        state = self._state(constants, choosers=choosers)
        column = state.count_choosers(Annotator("persons", state).visit(cond))
        self.need("households", state.aggregates["households"])
        return column

    def missing(self, unit: str) -> dict[str, ast.expr]:
        """The columns of a chooser of `unit` that ActivitySim has as a blank or -1 where the project does not, and when."""
        return {
            **(self.fleet.missing() if self.fleet else {}),
            **{f"chooser.{column}": test for column, test in self.emptied.items() if unit == "persons"},
        }

    def lookups(self) -> set[str]:
        """The columns that look up a row which not every row of the table has: the start of a person's school tour. They
        are a blank for the others."""
        return {c for made in self.needed.values() for c, text in made.items() if str(text).endswith(", None)")}

    def discover(self, table: str, column: str) -> None:
        """A spec reads this column. One that a table with no list of columns in the settings is not known to have is
        the input file's."""
        if table in self.open and column not in self.all_columns(table) and not column.startswith("_"):
            self.discovered.setdefault(table, []).append(column)

    def need(self, table: str, columns: dict[str, str]) -> None:
        """A model reads these columns of a table, which each expression gives."""
        have = self.needed.setdefault(table, {}) if columns else {}
        for column, text in columns.items():
            if have.setdefault(column, text) != text:
                raise ImportError_(f"two models make {table}.{column}: one as {have[column]}, the other as {text}")

    # ---- what they come to
    def entities(self) -> dict[str, dict]:
        """The tables of the project's entities.yaml: the columns of the input files and what the annotate files and the
        models add to them."""
        out: dict[str, dict] = {}
        for table in dict.fromkeys([*self.columns, *self.stored]):
            columns, entity = self.columns.get(table, []), entity_of(table)
            links = set(entity.get("links") or ())
            links |= {f"{link}_id" for link in links} - {entity.get("key")}
            links |= set((self.inputs.get(table) or {}).get("links", {}).values())
            elsewhere = links | self._annotated(table) | self.attached.get(table, set())
            declared = [c for c in dict.fromkeys([*columns, *self.discovered.get(table, ())]) if c not in elsewhere]
            key = declared.pop(0) if declared and table in self.inputs else entity.get("key")
            stored = (*self.stored.get(table, ()), *(self.written.get(table, ()) if table in self.inputs else ()))
            attrs: list | dict = declared + [c for c in stored if c not in declared]
            if table == "households" and self.draws:
                attrs = {c: {"draw": {"normal": self.draws[c]}} if c in self.draws else None for c in attrs}
            out[table] = {"key": key, "attrs": attrs}
            if self.derived.get(table):
                out[table]["derived"] = dict(self.derived[table])
        for table in sorted(self.needed, key=lambda t: t.endswith("_alts")):  # the alternatives' tables last
            entry = out.setdefault(table, {"key": entity_of(table).get("key")})
            entry.setdefault("derived", {}).update(self.needed[table])
        for table, left in self.unconverted.items():
            if left:
                out.setdefault(table, {"key": entity_of(table).get("key")})["not_imported"] = left
        return out


def reasons(skipped: list[tuple[str, str, str]], file: str = "") -> list[str]:
    """The rows that were not converted, for not_imported: in a spec or on a table, on which lint fails. file: where they
    are, if not in the spec that says so."""
    return [f"{label}{f' of {file}' if file else ''}: {why}" for label, _expr, why in skipped]


def entity_of(table: str) -> dict:
    """The table in the extension's entities.yaml."""
    return extension_yaml("entities.yaml")["entities"].get(table) or {}


def targets(csv: str | Path) -> list[str]:
    """The columns an annotate or preprocessor CSV makes (its Target column; `_name` are temporaries)."""
    return list(dict.fromkeys(target for target, _ in expression_rows(csv) if not target.startswith("_")))


def identity_targets(csv: str | Path) -> set[str]:
    """Targets of an annotate CSV that copy the column of the same name (`home_zone_id = households.home_zone_id`,
    `sex = persons['sex']`): they change nothing, and the input column keeps its name."""
    return {
        target
        for target, expr in expression_rows(csv)
        if re.fullmatch(rf"\w+(?:\.{re.escape(target)}|\[['\"]{re.escape(target)}['\"]\])", expr)
    }


def self_reads(csv: str | Path, table: str = "") -> list[str]:
    """Targets of an annotate CSV whose expression reads the column before the file assigns it (GC_Acres =
    where(LANDAREA == 0, 0, land_use.GC_Acres)): input columns, on a table whose settings list none. `table`
    is the table's ActivitySim name: another table's column of the same name is not a read of this one's."""
    seen: set[str] = set()
    out: list[str] = []
    for target, expr in expression_rows(csv):
        identity = re.fullmatch(rf"\w+\.{re.escape(target)}", expr)  # x = households.x changes nothing
        if not target.startswith("_") and target not in seen and not identity:
            own = rf"(?:{re.escape(table)}\.)?" if table else r"(?:\w+\.)?"  # another table's column is not it
            if re.search(rf"(?<![\w.]){own}{re.escape(target)}\b", expr):
                out.append(target)
        seen.add(target)
    return out


def read_tables(cfgs: Configs, settings: dict, report: Report) -> Tables:
    """inputs: from settings.yaml's input_table_list, with each table's columns."""
    out = Tables()
    sample = settings.get("households_sample_size")
    for entry in settings.get("input_table_list") or []:
        asim = entry["tablename"]
        table = TABLES.get(asim, asim)
        rename = {str(a): str(b) for a, b in (entry.get("rename_columns") or {}).items()}
        index = entry.get("index_col")
        file = str(entry.get("filename") or f"{asim}.csv")
        stem = file.rsplit(".", 1)[0]
        decl: dict = {"file": stem}
        have = _file_columns(cfgs, settings, file)
        if used := {a: b for a, b in rename.items() if have is None or a in have}:
            decl["rename"] = used
        if unused := [a for a in rename if a not in used]:
            report.notes.append(
                f"{table}: {file} has no {', '.join(unused)}, so the project leaves out what the settings rename "
                f"{'it' if len(unused) == 1 else 'them'} to, as ActivitySim does"
            )
        if table == "persons" and rename.get("household_id", "household_id") != "household_id":
            decl["links"] = {"household": rename["household_id"]}
        if table == "households" and isinstance(sample, int) and sample > 0:
            report.notes.append(
                f"households_sample_size is {sample}: `choicegraph run --sample {sample}` draws a sample, or sample: in "
                "project.yaml; without it a run has every household"
            )
        out.inputs[table] = decl
        key = rename.get(index, index) if index else KEYS.get(table)
        keep = [rename.get(str(c), str(c)) for c in entry.get("keep_columns") or []]
        if not keep:  # no list of columns: the ones the settings rename are the ones they name
            keep = [str(b) for b in rename.values() if b != index and b != rename.get(index)]
        out.columns[table] = [c for c in dict.fromkeys([key, *keep]) if c]
        out.input_columns[table] = set(out.columns[table])
        if not entry.get("keep_columns"):
            out.open.add(table)  # no keep_columns: every column of the file is there
            if rename and have is None:
                report.notes.append(
                    f"{table}: ActivitySim skips a rename_columns entry whose column the file lacks; choicegraph's "
                    f"run stops on it, so delete the line under inputs.{table}.rename if the file has the new name already"
                )
        renamed = {b: a for a, b in used.items()}  # new name -> the file's
        if dropped := sorted(set(entry.get("drop_columns") or []) & set(renamed)):
            report.notes.append(
                f"{file}: the settings drop its {', '.join(dropped)} and give that name to another column. choicegraph "
                "drops no column, so delete it from the file"
            )
        lacks = [str(c) for c in entry.get("keep_columns") or [] if have and renamed.get(str(c), str(c)) not in have]
        if lacks:
            report.notes.append(
                f"{file}: settings keep_columns lists {', '.join(lacks)}, which the file lacks: "
                "add the column to the file, or delete it from the settings if a model makes it"
            )
        for column, how in (entry.get("recode_columns") or {}).items():
            report.notes.append(
                f"{table}.{column}: recode_columns {how!r} is not applied; the ids are read as they are in the file"
            )
    for init in ("initialize_landuse", "initialize_households"):
        for entry in cfgs.yaml(init).get("annotate_tables") or []:
            spec = entry.get("annotate") or {}
            table = TABLES.get(entry.get("tablename"), entry.get("tablename"))
            out.assigned |= out.add_annotate(table, spec.get("SPEC"), cfgs, report)
    acc = cfgs.path(cfgs.yaml("accessibility").get("SPEC", "accessibility"))
    if acc is not None:
        try:
            made = targets(acc)
        except ImportError_:  # the model says so in the report, if the configs run it
            made = []
        zones = out.columns.setdefault("zones", [])
        zones += [t for t in made if t not in zones]
        out.attached.setdefault("zones", set()).update(made)
    return out


def _file_columns(cfgs: Configs, settings: dict, name: str) -> list[str] | None:
    """The columns of a data file that sits beside the configs (the examples' data/ folder), None when it does not."""
    path = cfgs.dirs[0].parent / str(settings.get("data_dir") or "data") / name
    return header(path) if path.is_file() and path.suffix == ".csv" else None
