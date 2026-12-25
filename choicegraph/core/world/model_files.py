"""Tables a model's spec names under files: (an alternatives file kept beside the spec).

    alternatives_from: tdd_alts
    files: {tdd_alts: tour_departure_and_duration_alternatives.csv}   # beside this spec

Before the first step the run reads each file into the table it names. Every model that reads
a table names its file, so a model's YAML says where its alternatives come from; a file named
by several models is read once. Two models that name different files for one table stop the
run, since every step reads the same table.

A file is read as an inputs: entry with comment: "#" and number_rows: true (core.world.inputs): a
table takes its key from the file's column of that name when the file has one (school
escorting's Alt), otherwise its rows are numbered from 0 in file order (ActivitySim's tdd and
alternative numbers).
"""

from __future__ import annotations

from pathlib import Path

from ...errors import SpecError
from .inputs import InputDecl, load_inputs


def model_files(models) -> dict[str, tuple[str, str]]:
    """{table: (file, first model naming it)} over `models`, (name, model) pairs; a table
    named with two different files is an error."""
    found: dict[str, tuple[str, str]] = {}
    for name, model in models:
        for table, path in (getattr(model, "files", None) or {}).items():
            if table in found and Path(found[table][0]) != Path(path):
                first, by = found[table]
                raise SpecError(
                    f"{name}: files: reads {table} from {path}, but {by} reads it from {first}; "
                    f"every model reads one {table}, so name the same file"
                )
            found.setdefault(table, (path, name))
    return found


def read_model_files(world, files: dict[str, tuple[str, str]], whole: bool = True) -> None:
    """Each file into the table it names, read as an inputs: entry with comment: "#" and
    number_rows: true (core.world.inputs), so the table keeps its declared columns."""
    entries = {}
    for table, (path, by) in files.items():
        if table not in world.decl.entities and whole:
            raise SpecError(f"{by}: files: {table} is not a table entities.yaml declares")
        entries[table] = InputDecl(table, file=path, comment="#", number_rows=True)
    load_inputs(world, entries, Path("/"), {}, whole=whole)
