"""What a run keeps on disk, and the tables it writes.

`outputs:` in project.yaml decides whether a saved run keeps the world and the choice log:

    outputs:
      saved_run: false         # leave out the world and the choice log

The world and the choice log are what `choicegraph explain` and Project.load read. They are
also most of a run's disk use, so a project that compares many scenarios can drop them.
Summaries, matrices, the loop's record and shadow prices are always kept.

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
held widened whole, and the step holds one chunk above the world, whatever the number of households. In a run in blocks, each block writes its own households' file and the combine phase puts them one after another.
"""

from __future__ import annotations

import copy
import re
import shutil
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from ..narrow import wide_type
from ..spec import SpecError
from .layout import Layout
from .reasons import ROOT, link_path, partitioned_entities

if TYPE_CHECKING:
    from .project import Project

KEYS = ("saved_run",)
FORMATS = ("parquet", "csv")
LOGSUM = re.compile(r"^logsum\(\s*(\w+(?:\s*,\s*\w+)*)\s*\)$")
FILL = re.compile(r"^fill\(\s*(\w+)\s*,\s*(-?\d+)\s*\)$")
WORK = 8  # a chunk's working memory in bytes for every byte it holds as stored: derived columns, joins, widening
SUFFIX = "_id"


@dataclass(frozen=True)
class Outputs:
    saved_run: bool = True


def parse_outputs(raw: object, where: str) -> Outputs:
    if raw is None:
        return Outputs()
    if isinstance(raw, dict) and {"tables", "format"} & set(raw):
        raise SpecError(
            f"{where}: outputs: no longer takes tables: or format:; a run writes tables with the step "
            f"`use: activitysim.write_tables` in its run (with: {{tables: file.yaml, format: csv}})"
        )
    if not isinstance(raw, dict) or set(raw) - set(KEYS):
        raise SpecError(f"{where}: outputs: takes saved_run:")
    return Outputs(parse_saved_run(raw.get("saved_run", True), f"{where}: outputs.saved_run:"))


def parse_saved_run(value: object, where: str) -> bool:
    if not isinstance(value, bool):
        raise SpecError(f"{where} is true or false, not {value!r}")
    return value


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
    """What the tables read, as a python step lists it: a table whole unless it has only: true, or when it has a link path or
    a logsum (the others it hops to are read as the tables they are), else its columns; log for a logsum."""
    reads: list[str] = []
    for t in tables.values():
        table, columns = t["table"], t["columns"]
        if not t["only"] or columns is None or any(path_of(w) or logsum_of(w) for _, w in columns):
            reads.append(table)
        else:
            reads += [f"{table}.{column_of(w)}" for _, w in columns]
        if columns and any(logsum_of(w) for _, w in columns) and "log" not in reads:
            reads.append("log")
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
        world = copy.copy(project.world)
        world._rows = {
            name: rows.filter(pl.Series(self.ids[name] == c)) if name in self.ids else rows
            for name, rows in project.world._rows.items()
        }
        world._links = {
            name: pairs.filter(pl.Series(self.links[name] == c)) if name in self.links else pairs
            for name, pairs in project.world._links.items()
        }
        world._snapshot = None
        world._derived = {}
        world._versions = dict(project.world._versions)
        world._wanted = frozenset()  # keep no derived column: this world is gone with the chunk
        sliced = copy.copy(project)
        sliced.world = world
        extra = {}
        for name, frame in project._extra.items():
            key = project.declarations.entities[name].key
            if name in self.ids:
                keep = world._rows[name][key] if name in world._rows else pl.Series(key, [], pl.Int64)
                frame = frame.filter(pl.col(key).is_in(keep.cast(frame.schema[key]).implode()))
            extra[name] = frame
        sliced._extra = extra
        return sliced


def household_chunks(project: Project, chunk_mb: float) -> Chunks:
    """Deal the households into chunks that fit `chunk_mb` (each stored byte of a household, with its persons,
    tours and trips, takes WORK bytes to work its derived columns out)."""
    world, decl = project.world, project.declarations
    held = partitioned_entities(decl)
    if ROOT not in decl.entities or ROOT not in world._rows or not held:
        return Chunks(1)
    homes = world._rows[ROOT]
    per_household = sum(world._rows[e].estimated_size() for e in held if e in world._rows) / max(1, homes.height)
    per = max(1, int(chunk_mb * 1e6 / (WORK * max(per_household, 1.0))))
    n = max(1, -(-homes.height // per))
    if n == 1:
        return Chunks(1)
    key = decl.entities[ROOT].key
    order = np.argsort(homes[key].to_numpy(), kind="stable")
    chunk = np.empty(homes.height, dtype=np.int32)
    chunk[order] = np.arange(homes.height) // per
    tagged = {ROOT: pl.DataFrame({key: homes[key], "_chunk": pl.Series(chunk)})}
    out = Chunks(n, {ROOT: chunk})
    for entity in sorted((e for e in held if e != ROOT), key=lambda e: len(link_path(decl, e, ROOT) or ())):
        rows = world._rows.get(entity)
        if rows is None:
            continue
        hops = link_path(decl, entity, ROOT)
        assert hops is not None
        parent = decl.link(entity, hops[0]).target  # type: ignore[union-attr]
        found = rows.select(pl.col(hops[0]).alias("_p")).join(
            tagged[parent].rename({decl.entities[parent].key: "_p"}), on="_p", how="left", maintain_order="left"
        )["_chunk"]
        ids = found.fill_null(0).to_numpy().astype(np.int32)
        out.ids[entity] = ids
        tagged[entity] = pl.DataFrame(
            {decl.entities[entity].key: rows[decl.entities[entity].key], "_chunk": pl.Series(ids)}
        )
    for name, link in decl.links.items():
        if link.many and name in world._links and link.source in tagged:
            source_key = decl.entities[link.source].key
            pairs = world._links[name].select(pl.col("source").alias(source_key))
            joined = pairs.join(tagged[link.source], on=source_key, how="left", maintain_order="left")
            out.links[name] = joined["_chunk"].fill_null(0).to_numpy().astype(np.int32)
    return out


def written_name(project: Project, table: str, out_name: str, what: str) -> str:
    """The name a column is written under: the one the file gives, else its own, with `_id` after a link's."""
    if out_name:
        return out_name
    links = {link.name for link in project.declarations.one_links(table)}
    return what + SUFFIX if what in links and not what.endswith(SUFFIX) else what


def logsums(project: Project, models: tuple[str, ...]) -> pl.LazyFrame:
    """key, logsum of the choosers of these models (the rows of one table that several models choose for, such as
    tour mode choice and at-work subtour mode choice): from this run's log, and from the log of the save a block
    carried on from (the choices the shared phase made, which the block's own log does not hold).

    A scan of the two columns, not the rows themselves: each chunk of households reads only its own rows' logsums
    (chunk_frame), so the step never holds every chooser's logsum, nor the log's other columns."""
    found: list[pl.LazyFrame] = []
    logs = [project.log]
    saved = getattr(project, "_saved_run", None)
    if saved is not None and not project.team.alone:
        from .log import ChoiceLog

        logs.append(ChoiceLog.load(Layout.of(saved).log, None))
    for model in models:
        for log in logs:
            found += log.scan_choices(model, ("key", "logsum"))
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
    snap = project.world.snapshot()
    extras: dict[str, pl.Series] = {}
    for out_name, what in columns:
        if (hops := path_of(what)) is not None:
            if hops[0] not in df.columns:
                raise SpecError(f"{table}: {what}: {table} has no link {hops[0]!r}")
            extras[what] = snap.path_values(table, df, what)
            out.append(pl.lit(extras[what]).alias(out_name or what))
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
        taken = {x for x in (_name(o) for o in out)}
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
    from .call import DEFAULT_CHUNK_MB

    folder.mkdir(parents=True, exist_ok=True)
    chunks = household_chunks(project, chunk_mb or DEFAULT_CHUNK_MB)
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
    split = [s for s in specs if s["table"] in chunks.ids and chunks.n > 1]
    for c in range(chunks.n if split else 0):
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
        _stack(files[spec["file"]], target)
        shutil.rmtree(folder / f".{spec['file']}")
        if joined and format == "csv":
            pl.scan_parquet(target).sink_csv(target.with_suffix(".csv"))
            target.unlink()


def _write_part(frame: pl.DataFrame, folder: Path, spec: dict[str, Any], files: dict[str, list[Path]]) -> None:
    """One chunk of a table, to the table's scratch folder in chunk order."""
    found = files[spec["file"]]
    found.append(folder / f".{spec['file']}" / f"{len(found):05d}.parquet")
    frame.write_parquet(found[-1])


def _stack(files: list[Path], target: Path) -> None:
    from .merge import stack_files

    stack_files(files, target)


def join_tables(
    tables: dict[str, dict[str, Any]],
    saves: list[Path],
    folder: Path,
    partitioned: frozenset[str],
    format: str,
    package: str,
) -> None:
    """The combine phase of a run in blocks: each table's file from the blocks' files, one block after another (a table
    every block holds whole, as block 0 wrote it)."""
    folder.mkdir(parents=True, exist_ok=True)
    for spec in tables.values():
        table = spec["table"]
        files = [Layout(p, flat=True).of_package(package) / f"{spec['file']}.parquet" for p in saves]
        files = [f for f in files if f.exists()]
        if not files:
            continue
        target = folder / f"{spec['file']}.parquet"
        _stack(files if table in partitioned else files[:1], target)
        if format == "csv":
            pl.scan_parquet(target).sink_csv(target.with_suffix(".csv"))
            target.unlink()
