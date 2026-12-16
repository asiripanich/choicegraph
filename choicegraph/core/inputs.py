"""inputs: of project.yaml: which file fills which table.

    inputs:
      zones:      {file: "{data_dir}/land_use", rename: {TAZ: zone_id}}
      households: {file: "{data_dir}/households", rename: {HHID: household_id, TAZ: home_zone},
                   sample: "{households}", draw: {vot_draw: {normal: vot}}}
      persons:    {file: "{data_dir}/persons", rename: {PERID: person_id}, links: {household: household_id}}

Each entry is a table that entities.yaml declares. The keys and the links come from
entities.yaml, so an entry says only where the rows are and what differs from the file:

    file        the table's file, from the project folder; {option} is filled from the options.
                Without .parquet or .csv, the .parquet file when there is one, else the .csv
    rename      columns of the file, by their name there: {file's name: the table's name}
    comment     a CSV's comment prefix, as "#": lines that start with it are not rows
    number_rows true: a file with no key column gets one, its row numbers from 0 (alternatives files)
    draw        columns of keyed random draws: {column: {normal: name}} or {column: {uniform: name}}
    sample      the rows a run uses: all, a number, a share such as 10%, or a list of keys
    links       {link: column}: the column that holds the link's target key. The default is
                the column named like the link. A row's null leaves that link unset
    python      file.py:function, one function for one table: function(world, table, **args)
                gets the table as read (renamed, with its draws) and returns the table to use
    args        keyword arguments for the function; {option} is filled from the options

Tables load in the order written, so list the tables others link to first. A table that links
to one with `sample:` or `python:` keeps only the rows that point to a row that was kept.
Declared columns the file lacks start empty (the columns models choose); a column the file
has and the table does not declare is left out.
"""

from __future__ import annotations

import difflib
import inspect
import re
import string
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from ..data import DataError
from ..spec import SpecError

KEYS = ("file", "rename", "comment", "number_rows", "draw", "sample", "links", "python", "args")
DRAWS = ("normal", "uniform")
_WHOLE = re.compile(r"^\{(\w+)\}$")


@dataclass(frozen=True)
class InputDecl:
    """One table's entry under inputs:."""

    table: str
    file: str | None = None
    rename: dict[str, str] = field(default_factory=dict)
    comment: str | None = None
    number_rows: bool = False
    draw: dict[str, tuple[str, str]] = field(default_factory=dict)  # column -> (normal or uniform, name)
    sample: Any = None  # a value, or "{option}"
    has_sample: bool = False
    links: dict[str, str] = field(default_factory=dict)
    python: str | None = None
    args: dict[str, Any] = field(default_factory=dict)


def parse_inputs(raw: object, where: str) -> dict[str, InputDecl]:
    """The inputs: block of project.yaml."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SpecError(f"{where}: inputs: maps each table to its entry, as households: {{file: inputs/households}}")
    out: dict[str, InputDecl] = {}
    for table, entry in raw.items():
        at = f"{where}: inputs.{table}"
        if not isinstance(entry, dict):
            raise SpecError(f"{at}: is a mapping with {', '.join(KEYS[:3])}, ..., not {entry!r}")
        unknown = sorted(set(entry) - set(KEYS))
        if unknown:
            close = difflib.get_close_matches(unknown[0], KEYS, n=1)
            raise SpecError(
                f"{at}: no key {unknown[0]!r}"
                + (f"; did you mean {close[0]!r}?" if close else f"; the keys are {', '.join(KEYS)}")
            )
        if "file" not in entry and "python" not in entry:
            raise SpecError(f"{at}: needs a file: (or a python: function that makes the table)")
        for key in ("file", "comment", "python"):
            if key in entry and not isinstance(entry[key], str):
                raise SpecError(f"{at}.{key}: is text, not {entry[key]!r}")
        for key in ("rename", "links", "args", "draw"):
            if key in entry and not isinstance(entry[key], dict):
                raise SpecError(f"{at}.{key}: is a mapping, not {entry[key]!r}")
        rename = {str(a): str(b) for a, b in (entry.get("rename") or {}).items()}
        links = {str(a): str(b) for a, b in (entry.get("links") or {}).items()}
        draw: dict[str, tuple[str, str]] = {}
        for column, how in (entry.get("draw") or {}).items():
            if not isinstance(how, dict) or len(how) != 1 or next(iter(how)) not in DRAWS:
                raise SpecError(f"{at}.draw.{column}: is {{normal: name}} or {{uniform: name}}, not {how!r}")
            kind, name = next(iter(how.items()))
            draw[str(column)] = (kind, str(name))
        number_rows = entry.get("number_rows", False)
        if not isinstance(number_rows, bool):
            raise SpecError(f"{at}.number_rows: is true or false, not {number_rows!r}")
        python = entry.get("python")
        if python is not None and ":" not in python:
            raise SpecError(f"{at}.python: is file.py:function, not {python!r}")
        out[str(table)] = InputDecl(
            str(table),
            entry.get("file"),
            rename,
            entry.get("comment"),
            number_rows,
            draw,
            entry.get("sample"),
            "sample" in entry,
            links,
            python,
            dict(entry.get("args") or {}),
        )
    return out


def fill(value: Any, options: dict, where: str) -> Any:
    """`value` with every {option} filled in. A text that is just {name} becomes the option's
    value as it is (a number, a list, null), not its text."""
    if isinstance(value, str):
        whole = _WHOLE.match(value)
        names = {n for _, n, _, _ in string.Formatter().parse(value) if n}
        missing = sorted(names - set(options))
        if missing:
            raise SpecError(f"{where}: {value!r} names options {missing} that the project does not set")
        if whole:
            return options[whole.group(1)]
        return value.format(**{n: options[n] for n in names}) if names else value
    if isinstance(value, list):
        return [fill(v, options, where) for v in value]
    if isinstance(value, dict):
        return {k: fill(v, options, where) for k, v in value.items()}
    return value


def input_file(path: Path) -> Path:
    """`path`, or for one with no extension its .parquet file when there is one, else its .csv."""
    if path.suffix in (".parquet", ".csv"):
        return path
    for suffix in (".parquet", ".csv"):
        found = path.with_name(path.name + suffix)
        if found.exists():
            return found
    return path.with_name(path.name + ".csv")


def read_input(path: Path, comment: str | None = None) -> pl.DataFrame:
    if not path.exists():
        raise DataError(f"{path}: the input file is not there")
    if path.suffix == ".parquet":
        return pl.read_parquet(path)
    return pl.read_csv(path, infer_schema_length=None, comment_prefix=comment)


def normal_draw(world, name: str, keys) -> pl.Series:
    """Standard normal draws, one per key, from two keyed uniform draws (Box-Muller)."""
    u1, u2 = world.draw(f"{name}_a", keys), world.draw(f"{name}_b", keys)
    return pl.Series(np.sqrt(-2 * np.log(u1)) * np.cos(2 * np.pi * u2))


def locate(rel: str, root: Path, folders: Sequence[Path] | None = None) -> Path:
    """Where an input file is. Data is under the project folder `root`; a file under packages/ is the project's
    config, so it is looked up in the project and then the projects it extends (`folders`, core.extends)."""
    if rel.startswith("packages/"):
        for folder in folders or ():
            if (folder / rel).exists():
                return folder / rel
    return root / rel


def adapter(folders: Sequence[Path], ref: str):
    """The function a python: names, `file.py:function`, from the first of the project's folders (the project,
    then the projects it extends) that has the file."""
    from .project import _load_function  # here to avoid an import cycle

    file, _, fn = ref.partition(":")
    root = next((f for f in folders if (f / file).exists()), None)
    if root is None:
        raise SpecError(f"python: {ref}: no file {Path(folders[0]) / file}")
    try:
        return _load_function(root, ref)
    except AttributeError:
        raise SpecError(f"python: {ref}: {file} has no function {fn!r}") from None


def load_inputs(
    world,
    entries: dict[str, InputDecl],
    root: Path,
    options: dict,
    whole: bool = True,
    folders: Sequence[Path] | None = None,
) -> None:
    """Read every table inputs: names into the world, with its links. A run of some of the
    project's packages (whole is False) leaves out the tables those do not declare. The data files are read from
    root, the project folder; the adapters named by python: and files under packages/ from `folders` (default
    root): the project's config, a saved run's config/, and the projects it extends."""
    kept: dict[str, pl.Series] = {}  # tables with sample: or python:, and the keys of the rows kept
    for table, d in entries.items():
        at = f"inputs.{table}"
        entity = world.decl.entities.get(table)
        if entity is None and not whole:
            continue
        if entity is None:
            raise SpecError(f"{at}: {table} is not a table that the project's packages declare")
        df = None
        if d.file is not None:
            path = input_file(locate(fill(d.file, options, at), root, folders))
            df = read_input(path, d.comment)
        if df is not None and d.rename:
            missing = [c for c in d.rename if c not in df.columns]
            if missing:
                raise DataError(f"{at}: {path} has no columns {missing} to rename; it has {', '.join(df.columns)}")
            df = df.rename(d.rename)
        if df is not None and d.number_rows and entity.key not in df.columns:
            df = df.with_row_index(entity.key)
        if df is not None:
            for column, (kind, name) in d.draw.items():
                if entity.key not in df.columns:
                    raise DataError(f"{at}: draw needs the key column {entity.key!r}, which the file lacks")
                keys = df[entity.key]
                draws = normal_draw(world, name, keys) if kind == "normal" else pl.Series(world.draw(name, keys))
                df = df.with_columns(draws.alias(column))
        if d.python is not None:
            function = adapter(folders or [root], d.python)
            args = {k: fill(v, options, f"{at}.args") for k, v in d.args.items()}
            if "project" in inspect.signature(function).parameters:
                args["project"] = root
            df = function(world, df, **args)
            if not isinstance(df, pl.DataFrame):
                raise DataError(f"{at}: {d.python} returned {type(df).__name__}, not a table (a polars DataFrame)")
        assert df is not None
        if d.has_sample:
            df = world.sample(table, df, fill(d.sample, options, f"{at}.sample"))
        links = _links(world, table, d, df, at)
        for link, column in links.items():
            target = world.decl.links[f"{table}.{link}"].target
            if target in kept:
                df = df.filter(pl.col(column).is_null() | pl.col(column).is_in(kept[target].implode()))
        world.add(table, _declared(entity, df))
        for link, column in links.items():
            linked = df.filter(pl.col(column).is_not_null())
            world.link(f"{table}.{link}", linked[entity.key], linked[column])
        if d.has_sample or d.python is not None:
            kept[table] = df[entity.key]


def _links(world, table: str, d: InputDecl, df: pl.DataFrame, at: str) -> dict[str, str]:
    """link name -> the column that fills it, for the links this table's rows set."""
    one = {link.name for link in world.decl.one_links(table)}
    for name in d.links:
        if name not in one:
            close = difflib.get_close_matches(name, sorted(one), n=1)
            raise SpecError(
                f"{at}.links: {table} has no one-target link {name!r}"
                + (f"; did you mean {close[0]!r}?" if close else f"; its links are {', '.join(sorted(one)) or 'none'}")
            )
    out = {}
    for name in sorted(one):
        column = d.links.get(name, name)
        if column in df.columns:
            out[name] = column
        elif name in d.links:
            raise DataError(f"{at}: links.{name} names column {column!r}, which the table does not have")
    return out


def _declared(entity, df: pl.DataFrame) -> pl.DataFrame:
    """The declared columns of the table; those the input lacks start empty (a model's choices)."""
    keep = df.select([c for c in df.columns if c in entity.columns])
    return keep.with_columns(pl.lit(None).alias(a) for a in entity.attrs if a not in keep.columns)


def input_problems(entries: dict[str, InputDecl], decl, folders: Sequence[Path], options: dict) -> list[str]:
    """What lint can say of inputs: without reading any file, the names that cannot be right."""
    out = []
    for table, d in entries.items():
        at = f"project.yaml: inputs.{table}"
        entity = decl.entities.get(table)
        if entity is None:
            out.append(f"{at}: {table} is not a table that the packages declare")
            continue
        one = sorted(link.name for link in decl.one_links(table))
        for name in d.links:
            if name not in one:
                close = difflib.get_close_matches(name, one, n=1)
                out.append(
                    f"{at}.links: {table} has no one-target link {name!r}"
                    + (f"; did you mean {close[0]!r}?" if close else "")
                )
        for column in d.draw:
            if column not in entity.attrs:
                out.append(f"{at}.draw: {column} is not a column that {table} declares")
        for column in d.rename.values():
            if column not in entity.columns and column not in one and not d.python and column not in d.links.values():
                out.append(
                    f"{at}.rename: {column} is not a column that {table} declares (a column the table lacks is left out)"
                )
        if d.python is not None and not any((f / d.python.partition(":")[0]).exists() for f in folders):
            out.append(f"{at}.python: no file {d.python.partition(':')[0]}")
        for where, value in (("file", d.file), ("sample", d.sample), ("args", d.args)):
            try:
                fill(value, options, f"{at}.{where}")
            except SpecError as exc:
                out.append(str(exc))
    return out


# ---------------------------------------------------------------- what the models need from inputs
def needs_by_table(needs) -> dict[str, list]:
    out: dict[str, list] = {}
    for n in needs:
        out.setdefault(n.entity, []).append(n)
    return out


def need_notes(needs) -> list[str]:
    """One line: how much the steps read that the inputs must hold, worked out from the steps."""
    tables = needs_by_table(needs)
    if not tables:
        return []
    return [
        f"inputs: {len(needs)} columns and links in {len(tables)} tables are read before any step writes them, "
        f"so an input must fill them ({', '.join(tables)}); `choicegraph tables` lists them"
    ]


def _file_columns(path: Path, comment: str | None) -> list[str] | None:
    try:
        if path.suffix == ".parquet":
            return list(pl.read_parquet_schema(path))
        return pl.read_csv(path, n_rows=0, comment_prefix=comment).columns
    except (OSError, pl.exceptions.PolarsError):
        return None  # a file lint cannot read is for the run to report


def need_problems(
    needs,
    graph_nodes,
    entries: dict[str, InputDecl],
    decl,
    root: Path,
    options: dict,
    data: bool,
    folders: Sequence[Path] | None = None,
) -> list[str]:
    """Columns the steps read that no `inputs:` entry can fill: a table with no entry, and, for an entry whose
    file is there and that has no adapter, the columns the file lacks once renamed."""
    if not entries or data:  # no entries, or a data: function that fills the rest, says nothing here
        return []
    out = []
    for table, found in needs_by_table(needs).items():
        at = f"project.yaml: inputs.{table}"
        first = lambda n: graph_nodes[n.first].label if n.first in graph_nodes else n.first  # noqa: E731
        d = entries.get(table)
        if d is None:
            names = ", ".join(n.column for n in found[:5])
            out.append(
                f"project.yaml: inputs: no entry fills {table}, whose {names} are read first by {first(found[0])}"
            )
            continue
        if d.python is not None or d.file is None:
            continue  # an adapter makes columns lint cannot see
        try:
            path = input_file(locate(fill(d.file, options, at), root, folders))
        except SpecError:
            continue  # an option that is not set is reported with the entry
        columns = _file_columns(path, d.comment) if path.exists() else None
        if columns is None:
            continue
        have = {d.rename.get(c, c) for c in columns} | set(d.draw)
        entity = decl.entities[table]
        if d.number_rows:
            have.add(entity.key)
        for n in found:
            column = d.links.get(n.column, n.column) if n.link else n.column
            if column not in have:
                close = difflib.get_close_matches(column, sorted(have), n=1)
                out.append(
                    f"{at}: {path.name} has no {column!r}, which {first(n)} reads"
                    + (
                        f"; did you mean {close[0]!r}? Rename it under rename:"
                        if close
                        else f"; its columns are {', '.join(columns[:8])}"
                    )
                )
    return out


def missing_columns(world, needs, graph_nodes) -> list[str]:
    """The needed columns the loaded tables lack, or hold nothing in: one line each."""
    out = []
    snap = world.snapshot()
    for n in needs:
        first = graph_nodes[n.first].label if n.first in graph_nodes else n.first
        what = f"link {n.name}" if n.link else n.name
        try:
            df = snap.raw(n.entity)
        except (DataError, KeyError):
            out.append(f"{what}: no input fills table {n.entity}; {first} reads it")
            continue
        if n.link:
            if df.height and not snap.links(f"{n.entity}.{n.column}").height:
                out.append(f"{what}: no row has one; {first} reads it")
        elif n.column not in df.columns:
            out.append(f"{what}: no input fills it; {first} reads it")
        elif df.height and df[n.column].null_count() == df.height:
            out.append(f"{what}: no row has a value; {first} reads it")
    return out
