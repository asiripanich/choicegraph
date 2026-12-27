"""The tables a run writes for other tools.

The tables a run writes for other tools are a step of the run, as ActivitySim's write_tables is, so a run
writes them only when its `run:` includes the step (`use: activitysim.write_tables`). Its settings name a file of
tables:

    persons:
      file: final_persons        # outputs/<package>/final_persons.parquet (default: the table's name)
      table: persons            # which table, when the name above is another (a table can go to several files)
      columns:                   # these first, in this order: a column, or {written name: what it is}
        - person_id
        - household_id: person.household    # a link hop; logsum(model) is a model's logsum
        - age_16_p                       # a derived column, by name
      only: true                 # write just the columns listed (default false: every other column follows)

A column may be an attribute, a link, a derived column or one that a step made. A link is written under its
name with `_id` after it (a person's `household` as `household_id`), unless the name ends in `_id` already
(`home_zone_id`) or the file says another name. `fill(column, -1)` is a column with its empty values replaced by
the number, as ActivitySim writes -1 for a person with no workplace.

A table writes every column it holds, as ActivitySim does: the stored ones (attributes, links, a weight, what a step made),
then the derived ones, which are formulas over the others. `columns:` only says which come first, and `only: true`
writes just those.

The households go through in chunks (`chunk_mb`): one copy of the world holds a chunk's households (their persons,
tours and trips), every table's rows for them are worked out from it (derived columns, link hops, logsums read from the
log for those rows alone) and appended to each file, and the copy is let go before the next chunk. So no table is ever
held widened whole, and the step holds one chunk above the world, whatever the number of households. A table that reads
through a link to a row of another chunk (a friend's age) is the exception: it is written whole. In a run in blocks, each block
writes its own households' file and the combine phase puts them one after another.
"""

from __future__ import annotations

import re
import shutil
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from ...errors import SpecError
from ...narrow import wide_type
from ..packages.decl import HOUSEHOLDS, STREAM_CHUNK_MB
from ..packages.depends import followed, stored
from ..reporting.progress import counted
from ..tables.stack import stack_files
from ..world.layout import Layout
from ..world.links import household_links

if TYPE_CHECKING:
    from ..project import Project

FORMATS = ("parquet", "csv")
LOGSUM = re.compile(r"^logsum\(\s*(\w+(?:\s*,\s*\w+)*)\s*\)$")
FILL = re.compile(r"^fill\(\s*(\w+)\s*,\s*(-?\d+)\s*\)$")
WORK = 8  # a chunk's working memory in bytes for every byte it holds as stored: derived columns, joins, widening
SUFFIX = "_id"


# ===================================================================== the tables file
def parse_tables(raw: object, where: str) -> dict[str, dict[str, Any]]:
    """A file of tables as plain data: {name: {"table": entity, "file": name, "columns": [[written, what], ...] | None,
    "only": bool}}. `written` is "" for a column written under its own name (a link then gets `_id`). A name is the
    table's own, unless table: names it, so one table can go to several files (zones: land use and accessibility)."""
    if not isinstance(raw, dict) or not raw:
        raise SpecError(f"{where}: tables: names each table to write, with its columns:")
    out: dict[str, dict[str, Any]] = {}
    for table, body in raw.items():
        here = f"{where}: {table}"
        body = {} if body is None else body
        if body == "all":
            body = {}
        if not isinstance(body, dict) or set(body) - {"table", "file", "columns", "only"}:
            raise SpecError(f"{here}: takes table:, file:, columns: and only:")
        entity = body.get("table", str(table))
        if not isinstance(entity, str):
            raise SpecError(f"{here}: table: is a table's name, not {entity!r}")
        file = body.get("file", str(table))
        if not isinstance(file, str) or not file or "/" in file or file.startswith("."):
            raise SpecError(f"{here}: file: is a name such as final_{table}, not {file!r}")
        given = body.get("columns")
        columns: list[list[str]] | None = None
        if given is not None:
            if not isinstance(given, list) or not given:
                raise SpecError(f"{here}: columns: is a list of columns, not {given!r}")
            columns = []
            for item in given:
                if isinstance(item, str):
                    columns.append(["", item])
                elif isinstance(item, dict) and len(item) == 1 and all(isinstance(v, str) for v in item.values()):
                    ((name, what),) = item.items()
                    columns.append([str(name), what])
                else:
                    raise SpecError(f"{here}: a column is a name, or {{written name: what it is}}, not {item!r}")
            written = [out_name or what for out_name, what in columns]
            if len(set(written)) != len(written):
                dup = sorted({w for w in written if written.count(w) > 1})
                raise SpecError(f"{here}: columns: {', '.join(dup)} is written twice")
        only = body.get("only", False)
        if not isinstance(only, bool):
            raise SpecError(f"{here}: only: is true or false, not {only!r}")
        if only and columns is None:
            raise SpecError(f"{here}: only: true writes just the columns listed, so it needs columns:")
        out[str(table)] = {"table": entity, "file": file, "columns": columns, "only": only}
    files = [t["file"] for t in out.values()]
    if len(set(files)) != len(files):
        raise SpecError(f"{where}: two tables are written to the same file")
    return out


def path_of(what: str) -> list[str] | None:
    """The hops of `what` when it is a link path (person.household), else None."""
    parts = what.split(".")
    return parts if len(parts) > 1 and all(p.isidentifier() for p in parts) else None


def logsum_of(what: str) -> tuple[str, ...] | None:
    """The models of `logsum(model, ...)`, else None."""
    found = LOGSUM.match(what)
    return tuple(m.strip() for m in found.group(1).split(",")) if found else None


def fill_of(what: str) -> tuple[str, int] | None:
    """The column and the whole number of `fill(column, -1)`, a column with its empty values replaced, else None."""
    found = FILL.match(what)
    return (found.group(1), int(found.group(2))) if found else None


def column_of(what: str) -> str:
    """The stored or derived column that `what` is, or is made of: `fill(c, -1)` is column c."""
    return filled[0] if (filled := fill_of(what)) else what


def reads_of(tables: dict[str, dict[str, Any]]) -> list[str]:
    """What the tables read, as a python step lists it: a table whole, or with only: true its columns, and of a link path the
    first link (`StepChecks.touch` finds the others); log for a logsum."""
    reads: list[str] = []
    for t in tables.values():
        table, columns = t["table"], t["columns"] or []
        named = [f"{table}.{column_of(w).partition('.')[0]}" for _, w in columns if logsum_of(w) is None]
        reads += named if t["only"] and named else [table]
        reads += ["log"] if len(named) < len(columns) and "log" not in reads else []
    return reads


def problems_of(
    tables: dict[str, dict[str, Any]], decl: Any, known: Callable[[str], set[str]], models: set[str] | None = None
) -> list[str]:
    """What is wrong with the names in a file of tables, for lint: a table that is not declared, a column
    the table does not have, a link path that does not follow the links, a logsum of a model not in the run."""
    found: list[str] = []
    for t in tables.values():
        table = t["table"]
        if table not in decl.entities:
            found.append(f"tables: {table!r} is not a declared table")
            continue
        have = known(table)
        for _, what in t["columns"] or ():
            if (named := logsum_of(what)) is not None:
                found += [
                    f"tables.{table}: logsum({m}): the run has no model {m!r}"
                    for m in named
                    if models is not None and m not in models
                ]
            elif (hops := path_of(what)) is not None:
                here = table
                for hop in hops:
                    link = decl.link(here, hop)
                    if link is None:
                        found.append(f"tables.{table}: {what}: {here} has no link {hop!r}")
                        break
                    here = link.target
            elif column_of(what) not in have:
                found.append(f"tables.{table}: no column {what!r}; {table} does not declare it and no step makes it")
    return found


# ===================================================================== writing
@dataclass
class Chunks:
    """The households of the project dealt into chunks, with each table's rows (and each many-link's) tagged by chunk."""

    n: int
    ids: dict[str, np.ndarray] = field(default_factory=dict)  # table -> chunk of each stored row
    links: dict[str, np.ndarray] = field(default_factory=dict)  # many-link -> chunk of each pair

    def project(self, project: Project, c: int) -> Project:
        """The project as it would be with chunk c's households only (their persons, tours and trips): a copy
        that shares every table of other households' rows and every table of no household's, so derived columns
        and link hops are worked out for these rows alone."""
        return project._part(
            {name: ids == c for name, ids in self.ids.items()}, {name: ids == c for name, ids in self.links.items()}
        )

    def of(self, project: Project, entity: str, keys: pl.Series) -> pl.Series:
        """The chunk of the row of `entity` that each key names; null for none."""
        rows = project.world.snapshot().columns(entity, set())
        tags = pl.DataFrame({"key": rows[project.declarations.entities[entity].key], "chunk": self.ids[entity]})
        return pl.DataFrame({"key": keys}).join(tags, on="key", how="left", maintain_order="left")["chunk"]

    def hold(self, project: Project, spec: dict[str, Any]) -> bool:
        """Whether a chunk has every row that the columns of its rows of a table are worked out from."""
        decl, table = project.declarations, spec["table"]
        written = [what for _, what in spec["columns"] or ()]
        derived = decl.entities[table].derived.keys()
        columns = {column_of(what) for what in written} & derived if spec["only"] else derived
        paths = [(table, what) for what in written if path_of(what)]
        whose = {links[0].id for links in household_links(decl).values()}  # they say whose a row is
        reads = stored(decl, {(table, c) for c in columns})
        undivided = {(t, c) for t, c in reads if t not in self.ids}  # a zone's count of its homes, which no chunk has
        if not self.ids.keys().isdisjoint(t for t, _ in stored(decl, undivided)):
            return False
        for link in (decl.links[f"{at}.{name}"] for at, name in followed(decl, paths, [(table, c) for c in columns])):
            if link.id in whose or link.target not in self.ids:
                continue
            if link.source not in self.ids:
                return False
            if link.many:
                here, ends = self.links[link.id], project.world.snapshot().links(link.id)["target"]
            else:
                here, ends = self.ids[link.source], project.world.snapshot().columns(link.source, set())[link.name]
            if (pl.Series(here) != self.of(project, link.target, ends)).any():
                return False
        return True


def household_chunks(project: Project, chunk_mb: float) -> Chunks:
    """Deal the households into chunks that fit `chunk_mb` (each stored byte of a household, with its persons,
    tours and trips, takes WORK bytes to work its derived columns out)."""
    decl = project.declarations
    if HOUSEHOLDS not in decl.entities:
        return Chunks(1)
    snap, held, links = project.world.snapshot(), project.world.memory(), household_links(decl)
    homes = snap.columns(HOUSEHOLDS, set())[decl.entities[HOUSEHOLDS].key]
    per_household = sum(held.get(f"entity:{e}", 0) for e in (HOUSEHOLDS, *links)) / max(1, homes.len())
    per = max(1, int(chunk_mb * 1e6 / (WORK * max(per_household, 1.0))))
    n = max(1, -(-homes.len() // per))
    if n == 1:
        return Chunks(1)
    chunk = np.empty(homes.len(), dtype=np.int32)
    chunk[np.argsort(homes.to_numpy(), kind="stable")] = np.arange(homes.len()) // per
    out = Chunks(n, {HOUSEHOLDS: chunk})

    for entity, whose in links.items():
        if f"entity:{entity}" in held:  # rows were added to it
            rows = snap.columns(entity, set())
            found = [out.of(project, link.target, rows[link.name]) for link in whose if link.target in out.ids]
            first = pl.repeat(0, rows.height, dtype=pl.Int32)  # for a row of no household
            out.ids[entity] = pl.select(pl.coalesce(*found, first)).to_series().to_numpy()
    for name, link in decl.links.items():
        if link.many and link.source in out.ids:
            out.links[name] = out.of(project, link.source, snap.links(name)["source"]).fill_null(0).to_numpy()
    return out


def written_name(project: Project, table: str, out_name: str, what: str) -> str:
    """The name a column is written under: the one the file gives, else its own, with `_id` after a link's."""
    if out_name:
        return out_name
    links = {link.name for link in project.declarations.one_links(table)}
    return what + SUFFIX if what in links and not what.endswith(SUFFIX) else what


def logsums(project: Project, models: tuple[str, ...]) -> pl.LazyFrame:
    """key, logsum of the choosers of these models (the rows of one table that several models choose for, such as
    tour mode choice and at-work subtour mode choice): from this run's log, and from the logs of the saves a block
    carried on from (the choices the shared phase made, which the block's own log does not hold), the oldest first.

    A scan of the two columns, not the rows themselves: each chunk of households reads only its own rows' logsums
    (chunk_frame), so the step never holds every chooser's logsum, nor the log's other columns."""
    logs = [project.log]
    if project._saved_run is not None and not project._team.alone:
        from ..world.log import ChoiceLog

        saves = [*project._earlier_saves, project._saved_run]
        logs = [*(ChoiceLog.load(Layout.of(save).log, None) for save in saves), *logs]
    found = [f for model in models for log in logs if (f := log._scan("choices", model)) is not None]
    if not found:
        raise SpecError(f"logsum({', '.join(models)}): the run has no choices of these models")
    return pl.concat([f.select(pl.col("key").cast(pl.Int64), pl.col("logsum").cast(pl.Float32)) for f in found])


def chunk_frame(
    project: Project, table: str, spec: dict[str, Any], sums: dict[tuple[str, ...], pl.LazyFrame] | None = None
) -> pl.DataFrame:
    """One chunk of a table as it is written: the columns the spec names in its order, then (unless only) every other column: stored, then derived."""
    e = project.declarations.entities[table]
    derived = set(e.derived)
    columns = spec["columns"] or []
    names = [column_of(w) for _, w in columns if path_of(w) is None and logsum_of(w) is None]
    need = {w for w in names if w in derived} if spec["only"] else derived
    df = project.view(table, derived=need, columns=None, wide=False)
    schema = df.schema
    wide = {c: (pl.col(c) if (t := wide_type(schema[c])) is None else pl.col(c).cast(t)) for c in df.columns}
    out: list[pl.Expr] = []
    used: set[str] = set()
    paths = {w: hops for _, w in columns if (hops := path_of(w)) is not None}
    for path, hops in paths.items():
        if hops[0] not in df.columns:
            raise SpecError(f"{table}: {path}: {table} has no link {hops[0]!r}")
    linked = project.world.snapshot().path_values(table, df, paths)
    for out_name, what in columns:
        if what in linked:
            out.append(pl.lit(linked[what]).alias(out_name or what))
            continue
        if (named := logsum_of(what)) is not None:
            scan = (sums or {})[named] if sums and named in sums else logsums(project, named)
            keys = df[e.key].cast(pl.Int64)
            # between first: the log keeps its rows nearly in key order, so a chunk's rows are in a few row groups
            # and the scan reads those (by their min and max), not the whole log
            keyed = scan.filter(
                pl.col("key").is_between(keys.min(), keys.max()) & pl.col("key").is_in(keys.implode())
            ).unique(subset="key", keep="last", maintain_order=True)
            joined = df.select(keys).join(
                keyed.collect(), left_on=e.key, right_on="key", how="left", maintain_order="left"
            )
            out.append(pl.lit(joined["logsum"]).alias(out_name or what))
            continue
        filled = fill_of(what)
        column = filled[0] if filled else what
        if column not in wide:
            warnings.warn(f"tables.{table}: no column {column}", stacklevel=2)
            continue
        used.add(column)
        values = wide[column].fill_null(filled[1]) if filled else wide[column]
        out.append(values.alias(written_name(project, table, out_name, column)))
    if not spec["only"]:
        links = {link.name for link in project.declarations.one_links(table)}
        taken = {_name(o) for o in out}
        # derived in the order the table declares them: what a snapshot worked out first must not move them
        for c in [*(c for c in df.columns if c not in derived), *(c for c in e.derived if c in df.columns)]:
            if c in used:
                continue
            name = c + SUFFIX if c in links and not c.endswith(SUFFIX) else c
            if name in taken:
                continue
            out.append(wide[c].alias(name))
    frame = df.select([pl.col(e.key)]).head(0) if not out else df.select(out)
    if not (frame.width and frame.height) or frame[frame.columns[0]].is_sorted():  # keys of a table: no two alike
        return frame
    return frame.sort(frame.columns[0])


def _name(expr: pl.Expr) -> str:
    return expr.meta.output_name()


def write_tables(
    project: Project,
    tables: dict[str, dict[str, Any]],
    folder: Path,
    *,
    format: str = "parquet",
    chunk_mb: float | None = None,
    joined: bool = True,
) -> None:
    """Write each table of `tables` to folder/<file>.<format>, a chunk of households at a time.
    joined False leaves the files as parquet files for join_tables to put together (a block of a run in blocks).

    The chunks are the outer loop: one copy of the world holds a chunk's households, and every table is written from
    it, so a household's derived columns are worked out once for all the tables that read them (persons and trips read
    their household's), and the copy is let go before the next chunk. What the step holds above the world is then one
    chunk's, whatever the number of households."""
    folder.mkdir(parents=True, exist_ok=True)
    chunks = household_chunks(project, chunk_mb or STREAM_CHUNK_MB)
    specs = []
    for spec in tables.values():
        if spec["table"] not in project.declarations.entities:
            warnings.warn(f"tables: {spec['table']!r} is not a declared table", stacklevel=2)
            continue
        specs.append(spec)
    sums: dict[tuple[str, ...], pl.LazyFrame] = {}
    for spec in specs:
        for _, what in spec["columns"] or ():
            if (named := logsum_of(what)) is not None and named not in sums:
                sums[named] = logsums(project, named)
    files: dict[str, list[Path]] = {}
    for spec in specs:
        scratch = folder / f".{spec['file']}"
        shutil.rmtree(scratch, ignore_errors=True)
        scratch.mkdir()
        files[spec["file"]] = []
    split = [s for s in specs if s["table"] in chunks.ids and chunks.n > 1 and chunks.hold(project, s)]
    for c in counted(range(chunks.n if split else 0)):
        part = chunks.project(project, c)
        for spec in split:
            _write_part(chunk_frame(part, spec["table"], spec, sums), folder, spec, files)
        part.world._snapshot = None  # the snapshot and the world refer to each other: let both go now, not at gc
        del part
    for spec in specs:
        if spec not in split:
            _write_part(chunk_frame(project, spec["table"], spec, sums), folder, spec, files)
    for spec in specs:
        target = folder / f"{spec['file']}.parquet"
        stack_files(files[spec["file"]], target)
        shutil.rmtree(folder / f".{spec['file']}")
        if joined and format == "csv":
            pl.scan_parquet(target).sink_csv(target.with_suffix(".csv"))
            target.unlink()


def _write_part(frame: pl.DataFrame, folder: Path, spec: dict[str, Any], files: dict[str, list[Path]]) -> None:
    """One chunk of a table, to the table's scratch folder in chunk order."""
    found = files[spec["file"]]
    found.append(folder / f".{spec['file']}" / f"{len(found):05d}.parquet")
    frame.write_parquet(found[-1])


def join_tables(
    tables: dict[str, dict[str, Any]],
    saves: list[Path],
    folder: Path,
    partitioned: frozenset[str],
    format: str,
    package: str,
) -> None:
    """The combine phase of a run in blocks: the package's files in the run's `folder`, each table's from the blocks'
    files, one block after another (a table every block holds whole, as block 0 wrote it)."""
    folder = Layout(folder).of_package(package)
    folder.mkdir(parents=True, exist_ok=True)
    for spec in tables.values():
        table = spec["table"]
        files = [Layout(p, flat=True).of_package(package) / f"{spec['file']}.parquet" for p in saves]
        files = [f for f in files if f.exists()]
        if not files:
            continue
        target = folder / f"{spec['file']}.parquet"
        stack_files(files if table in partitioned else files[:1], target)
        if format == "csv":
            pl.scan_parquet(target).sink_csv(target.with_suffix(".csv"))
            target.unlink()
