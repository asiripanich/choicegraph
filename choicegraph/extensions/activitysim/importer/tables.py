"""The input tables: settings.yaml's input_table_list as project.yaml's `inputs:`, and which
columns each table has, so a spec's plain column names find their table."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import re

import polars as pl

from .annotate import Annotated, State, translate_file
from .configs import Configs
from .report import Report

TABLES = {"land_use": "zones"}  # ActivitySim's table name -> choicegraph's
KEYS = {"zones": "zone_id", "households": "household_id", "persons": "person_id"}


@dataclass
class Tables:
    inputs: dict = field(default_factory=dict)  # project.yaml's inputs: block
    draws: dict[str, str] = field(default_factory=dict)  # households column -> the name of its standard normal draw
    columns: dict[str, list[str]] = field(default_factory=dict)  # table -> its columns, the key first
    input_columns: dict[str, set[str]] = field(default_factory=dict)  # the ones the input file has
    annotate: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # table -> [(csv name, its path)]
    constants: dict = field(default_factory=dict)  # constants.yaml and settings as setting:name, for expressions
    known: dict[str, set[str]] = field(default_factory=dict)  # every table's columns, with the extension's and models'
    renames: dict[str, dict[str, str]] = field(default_factory=dict)  # input columns read as <name>_input
    assigned: set[tuple[str, str]] = field(default_factory=set)  # (table, column) of the annotate files run so far
    attached: dict[str, set[str]] = field(default_factory=dict)  # columns a step attaches (accessibility), no attrs
    done: dict[str, set[str]] = field(default_factory=dict)  # table -> the columns the models imported so far write
    agg_derived: dict[str, dict[str, str]] = field(default_factory=dict)  # table -> counts a model's preprocessor adds
    alt_derived: dict[str, dict[str, str]] = field(default_factory=dict)  # alternatives table -> columns models need
    not_tour: dict[str, float] = field(
        default_factory=dict
    )  # a mode choice column that a logsum's person has as a fixed number
    open: set[str] = field(default_factory=set)  # input tables with no keep_columns in settings: any column may be read
    aliases: dict[tuple[str, str], str] = field(default_factory=dict)  # (table, column) -> the column it copies
    dest_logsum: dict[str, str] = field(default_factory=dict)  # location model -> DEST_CHOICE_LOGSUM_COLUMN_NAME
    discovered: dict[str, list[str]] = field(default_factory=dict)  # table -> columns an expression read from those

    def preprocess(
        self, csv: Path, unit: str, constants: dict | None, adds: Iterable[str] = (), **more: Any
    ) -> Annotated:
        """The columns a model's preprocessor CSV makes of its choosers (`unit`), from every table as the annotate files
        run so far leave it. What it counts for a tour's person or household becomes a column of that table.
        constants: the model's own CONSTANTS; adds: the columns its python hook makes; more: other fields of State."""
        columns = {t: set(c) for t, c in self.known.items()}
        columns.setdefault(unit, set()).update(adds)
        state = State(
            constants={**self.constants, **(constants or {})},
            columns=columns,
            renames=self.renames,
            assigned=set(self.assigned),
            open=self.open,
            discovered=self.discovered,
            aliases=self.aliases,
            **more,
        )
        made = translate_file(str(csv), unit, state)
        for parent, aggs in made.aggregates.items():
            self.agg_derived.setdefault(parent, {}).update(aggs)
        return made


def targets(csv: str | None) -> list[str]:
    """The columns an annotate or preprocessor CSV makes (its Target column; `_name` are temporaries)."""
    if csv is None:
        return []
    df = pl.read_csv(csv, infer_schema=False, comment_prefix=None, truncate_ragged_lines=True)
    df = df.rename({c: c.strip() for c in df.columns})
    if "Target" not in df.columns:
        return []
    out: list[str] = []
    for row in df.iter_rows(named=True):
        target = (row.get("Target") or "").strip()
        desc = (row.get("Description") or "").strip()
        if target and not target.startswith("_") and not desc.startswith("#") and target not in out:
            out.append(target)
    return out


def identity_targets(csv: str | None) -> set[str]:
    """Targets of an annotate CSV that copy the column of the same name (`home_zone_id = households.home_zone_id`,
    `sex = persons['sex']`): they change nothing, and the input column keeps its name."""
    if csv is None:
        return set()
    df = pl.read_csv(csv, infer_schema=False, comment_prefix=None, truncate_ragged_lines=True)
    df = df.rename({c: c.strip() for c in df.columns})
    if "Target" not in df.columns or "Expression" not in df.columns:
        return set()
    out = set()
    for row in df.iter_rows(named=True):
        target = (row.get("Target") or "").strip()
        expr = row.get("Expression") or ""
        if target and re.fullmatch(rf"\s*\w+(?:\.{re.escape(target)}|\[['\"]{re.escape(target)}['\"]\])\s*", expr):
            out.add(target)
    return out


def self_reads(csv: str | None, table: str = "") -> list[str]:
    """Targets of an annotate CSV whose expression reads the column before the file assigns it (GC_Acres =
    where(LANDAREA == 0, 0, land_use.GC_Acres)): input columns, on a table whose settings list none. `table`
    is the table's ActivitySim name: another table's column of the same name is not a read of this one's."""
    if csv is None:
        return []
    df = pl.read_csv(csv, infer_schema=False, comment_prefix=None, truncate_ragged_lines=True)
    df = df.rename({c: c.strip() for c in df.columns})
    if "Target" not in df.columns or "Expression" not in df.columns:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for row in df.iter_rows(named=True):
        target = (row.get("Target") or "").strip()
        expr = row.get("Expression") or ""
        identity = re.fullmatch(rf"\s*\w+\.{re.escape(target)}\s*", expr)  # x = households.x changes nothing
        if target and not target.startswith("_") and target not in seen and not identity:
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
        if rename:
            decl["rename"] = rename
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
            if rename:
                report.notes.append(
                    f"{table}: ActivitySim skips a rename_columns entry whose column the file lacks; choicegraph's "
                    f"run stops on it, so delete the line under inputs.{table}.rename if the file has the new name already"
                )
        for column, how in (entry.get("recode_columns") or {}).items():
            report.notes.append(
                f"{table}.{column}: recode_columns {how!r} is not applied; the ids are read as they are in the file"
            )
    _check_files(cfgs, settings, out, report)
    for init in ("initialize_landuse", "initialize_households"):
        for entry in cfgs.yaml(init).get("annotate_tables") or []:
            spec = entry.get("annotate") or {}
            table = TABLES.get(entry.get("tablename"), entry.get("tablename"))
            csv = cfgs.path(spec.get("SPEC"))
            if csv is not None:
                out.annotate.setdefault(table, []).append((str(spec["SPEC"]), str(csv)))
                have = out.columns.setdefault(table, [])
                have += [t for t in targets(str(csv)) if t not in have]
                out.assigned |= {(table, t) for t in targets(str(csv))}
    acc = cfgs.path(cfgs.yaml("accessibility").get("SPEC", "accessibility"))
    if acc is not None:
        have = out.columns.setdefault("zones", [])
        have += [t for t in targets(str(acc)) if t not in have]
        out.attached.setdefault("zones", set()).update(targets(str(acc)))
    return out


def _check_files(cfgs: Configs, settings: dict, tables: Tables, report: Report) -> None:
    """The data files that sit beside the configs (the examples' data/ folder), against the columns the settings keep:
    ActivitySim stops on a keep_columns entry its file lacks, and so does choicegraph's run."""
    folder = cfgs.dirs[0].parent / str(settings.get("data_dir") or "data")
    if not folder.is_dir():
        return
    for entry in settings.get("input_table_list") or []:
        path = folder / str(entry.get("filename") or f"{entry['tablename']}.csv")
        if not path.is_file() or path.suffix != ".csv" or not entry.get("keep_columns"):
            continue
        with path.open() as f:
            header = {c.strip() for c in f.readline().split(",")}
        renamed = {str(b): str(a) for a, b in (entry.get("rename_columns") or {}).items()}  # new name -> the file's
        lacks = [str(c) for c in entry["keep_columns"] if renamed.get(str(c), str(c)) not in header]
        if lacks:
            report.notes.append(
                f"{path.name}: settings keep_columns lists {', '.join(lacks)}, which the file lacks: "
                "add the column to the file, or delete it from the settings if a model makes it"
            )
