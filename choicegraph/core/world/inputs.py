"""inputs: of project.yaml: which file fills which table.

    inputs:
      zones:      {file: land_use, rename: {TAZ: zone_id}}
      households: {file: households, rename: {HHID: household_id, TAZ: home_zone}}
      persons:    {file: persons, rename: {PERID: person_id}}

Files are looked up in the project's inputs/ folder, or in the one that `inputs_dir:` in local.yaml or
--inputs-dir names. Each entry is a table that entities.yaml declares. The keys, the links and the columns of random draws
(draw:) come from entities.yaml, so an entry says only where the rows are and what differs from the file:

    file        the table's file, in the inputs folder. Without .parquet or .csv, the .parquet file
                when there is one, else the .csv
    rename      columns of the file, by their name there: {file's name: the table's name}
    comment     a CSV's comment prefix, as "#": lines that start with it are not rows
    number_rows true: a file with no key column gets one, its row numbers from 0 (alternatives files)
    links       {link: column}: the column that holds the link's target key. The default is
                the column named like the link, or like it with _id. A row's null needs missing: ok at the link
    python      file.py:function, one function for one table: function(world, table, **args)
                gets the table as read (renamed) and returns the table to use. Arguments it calls
                project, inputs_dir and skims_dir are the project folder, the inputs folder and the folder of
                the skim stores
    args        its other keyword arguments; {option} is filled from the project's options:

An entry that is only a file may be its name alone, `households: households`. A project that extends another, and a
scenario, write only what changes (`changed`): the keys of an entry that they leave out stay, and null takes a key out, or
a whole table.

    inputs:
      zones: land_use_2030              # another file, renamed as before
      persons: {rename: {AGE: age}}     # one more column
      vehicles: null                    # no file for this table

Tables load in the order written, so list the tables others link to first. The households are those `sample:`
picks (all of them without it), and a table that links to households, or to a table with `python:`, keeps only
the rows that point to a row that was kept. Where a row has several links to households, or to what belongs to one, the
row is kept when what all of them point to is. A person is kept with the household: another link of a person that leads to
a row that was not kept is unset, as is any link from a table to itself.
Declared columns the file lacks start empty (the columns models choose); a column the file
has and the table does not declare is left out.
"""

from __future__ import annotations

import contextlib
import difflib
import inspect
import re
import string
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from ..._closest_name import near
from ...errors import BlocksError, DataError, SpecError
from ..packages.declarations import HOUSEHOLDS, PERSONS
from ..packages.project_python import load_file
from ..packages.step_changes import merge, null_paths
from .homes_kept_aside import ASIDE, kept_aside
from .links import household_links, of_households, partitioned_entities
from .skim_catalog import INPUTS_OPTION, SKIMS_OPTION, inputs_folder, skims_folder

if TYPE_CHECKING:
    from .run_tables import World

SAMPLE_OPTION = "sample"  # the option that says which households a run uses, as sample: of the project does

KEYS = ("file", "rename", "comment", "number_rows", "links", "python", "args")
# what an entry held once, and where it is now
MOVED = {
    "sample": "the households a run uses are set once, at the top of project.yaml: sample: 10%",
    "draw": "a column of random draws says so where it is declared, in entities.yaml: "
    "vot_draw: {type: float, draw: {normal: vot}}",
}
_WHOLE = re.compile(r"^\{(\w+)\}$")


@dataclass(frozen=True)
class InputDecl:
    """One table's entry under inputs:."""

    table: str
    file: str | None = None
    rename: dict[str, str] = field(default_factory=dict)
    comment: str | None = None
    number_rows: bool = False
    links: dict[str, str] = field(default_factory=dict)
    python: str | None = None
    args: dict[str, Any] = field(default_factory=dict)


def changed(below: object, change: dict) -> dict:
    """`inputs:` with those of a project that extends it, or of a scenario, over them: merged key by key, as steps: is
    (core.packages.step_changes.merge). A text is the table's file. A null for what is not there is refused, as in
    steps:, since it is misspelt or does nothing."""
    entries = {table: {"file": entry} if isinstance(entry, str) else entry for table, entry in change.items()}
    for path in null_paths(entries):
        held = below
        for key in path[:-1]:
            held = held.get(key) if isinstance(held, dict) else None
        have = [str(k) for k in held] if isinstance(held, dict) else []
        if str(path[-1]) not in have:
            raise SpecError(
                f"inputs.{'.'.join(map(str, path))}: null takes out what the project has, and it has no "
                f"{path[-1]} there{near(str(path[-1]), have)}"
            )
    return dict(merge(below, entries))  # type: ignore[call-overload]  # a mapping over anything is a mapping


def change_to(below: Mapping, wanted: Mapping) -> dict:
    """The smallest change that `changed` makes `wanted` of `below` with: what is new or other, and null for what goes."""
    out: dict = {key: None for key in below if key not in wanted}
    for key, value in wanted.items():
        was = below.get(key)
        if isinstance(value, dict) and isinstance(was, dict):
            out |= {key: more} if (more := change_to(was, value)) else {}
        elif key not in below or (type(value), value) != (type(was), was):
            out[key] = value
    return out


def parse_inputs(raw: object, where: str, places: Mapping[str, str] | None = None) -> dict[str, InputDecl]:
    """The inputs: block of project.yaml. places: the file that messages name for a table's entry, where it is not
    `where`."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SpecError(f"{where}: inputs: maps each table to its entry, as households: {{file: households}}")
    out: dict[str, InputDecl] = {}
    for table, entry in raw.items():
        at = f"{(places or {}).get(str(table), where)}: inputs.{table}"
        if not isinstance(entry, dict):
            raise SpecError(f"{at}: is a file, or a mapping with {', '.join(KEYS[:3])}, ..., not {entry!r}")
        unknown = sorted(set(entry) - set(KEYS))
        if unknown and unknown[0] in MOVED:
            raise SpecError(f"{at}: no {unknown[0]}: here; {MOVED[unknown[0]]}")
        if unknown:
            raise SpecError(
                f"{at}: no key {unknown[0]!r}" + near(unknown[0], KEYS, f"; the keys are {', '.join(KEYS)}")
            )
        if "file" not in entry and "python" not in entry:
            others = [str(t) for t in raw if t != table]
            raise SpecError(
                f"{at}: needs a file: (or a python: function that makes the table){near(str(table), others)}"
            )
        for key in ("file", "comment", "python"):
            if key in entry and not isinstance(entry[key], str):
                raise SpecError(f"{at}.{key}: is text, not {entry[key]!r}")
        for key in ("rename", "links", "args"):
            if key in entry and not isinstance(entry[key], dict):
                raise SpecError(f"{at}.{key}: is a mapping, not {entry[key]!r}")
        rename = {str(a): str(b) for a, b in (entry.get("rename") or {}).items()}
        links = {str(a): str(b) for a, b in (entry.get("links") or {}).items()}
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


def table_file(d: InputDecl, root: Path, options: dict, where: str = "") -> Path:
    """Where the entry's file is: in the inputs folder, unless it names a whole path."""
    return input_file(inputs_folder(root, options) / fill(d.file, options, where or f"inputs.{d.table}"))


def sample_file(options: dict, root: Path) -> Path | None:
    """The file of ids that `sample:` names (a CSV or parquet file in the inputs folder), None when it names none."""
    which = options.get(SAMPLE_OPTION)
    named = isinstance(which, str) and which.endswith((".csv", ".parquet"))
    return inputs_folder(root, options) / str(which) if named else None


def sample_after(world: World, fill: Callable[[], object], options: dict, root: Path, left: LeftOut) -> None:
    """Run `fill`, which makes the households and knows nothing of the run's `sample:`, and leave out those that it does
    not pick; what belongs to them goes with `keep_share`. In the shared phase on several processes the households are
    drawn from all of them, before each process keeps its share."""
    share, world._slice = world._slice, None
    try:
        fill()
        if HOUSEHOLDS not in world._rows:
            raise SpecError("sample: picks households, and the project's data: function makes none")
        have, rate = world._rows[HOUSEHOLDS], world.sample_rates.get(HOUSEHOLDS, 1.0)  # what it drew by itself
        key = world.decl.entities[HOUSEHOLDS].key
        kept = world.sample(HOUSEHOLDS, have, read_sample(options, root, key))
        if (rate := rate * world.sample_rates.get(HOUSEHOLDS, 1.0)) < 1:
            world.sample_rates[HOUSEHOLDS] = rate
        left.dropped[HOUSEHOLDS] = have.join(kept, on=key, how="anti")[key]
        left.unsampled[HOUSEHOLDS] = left.dropped[HOUSEHOLDS]
        world._remove(HOUSEHOLDS, left.dropped[HOUSEHOLDS], unlink=False)
    finally:
        world._slice = share


def read_sample(options: dict, root: Path, key: str) -> Any:
    """The run's `sample:`: a file as the list of its ids, in the column named like the households' key, anything
    else as it is written."""
    path = sample_file(options, root)
    if path is None:
        return options.get(SAMPLE_OPTION)
    ids = read_input(path)
    if key not in ids.columns:
        raise DataError(f"sample: {path} has no column {key!r}; it has {', '.join(ids.columns)}")
    return _ids(ids[key], f"sample: {path}").drop_nulls().to_list()


def adapter(folders: Sequence[Path], ref: str, key: str = "python"):
    """The function that python: (or `key`, data:) names, `file.py:function`, from the first of the project's folders (the project,
    then the projects it extends) that has the file."""
    file, _, fn = ref.partition(":")
    root = next((f for f in folders if (f / file).exists()), None)
    if root is None:
        raise SpecError(f"{key}: {ref}: no file {Path(folders[0]) / file}")
    module = load_file(root / file, Path(file).stem)
    if not hasattr(module, fn):
        raise SpecError(f"{key}: {ref}: {file} has no function {fn!r}")
    return getattr(module, fn)


@dataclass(frozen=True)
class LeftOut:
    """The rows that the files have and the world was not given, by table: their keys."""

    dropped: dict[str, pl.Series] = field(default_factory=dict)  # not in the run: out of the sample, or by an adapter
    unsampled: dict[str, pl.Series] = field(default_factory=dict)  # of these, those that the sample alone leaves out
    elsewhere: dict[str, pl.Series] = field(default_factory=dict)  # of the households that another process holds


def load_inputs(
    world,
    entries: dict[str, InputDecl],
    root: Path,
    options: dict,
    whole: bool = True,
    folders: Sequence[Path] | None = None,
    repeated: list[str] | None = None,
    homes: tuple[float, str] | None = None,
) -> LeftOut:
    """Read every table inputs: names into the world, with its links, and say what it left out. A run of some of the
    project's packages (whole is False) leaves out the tables those do not declare. The data files are read from
    the inputs folder of the project at `root`; the adapters named by python: from `folders` (default root): the
    project's config, a saved run's config/, and the projects it extends. homes: (share, part) of a survey that keeps
    homes aside (core.world.homes_kept_aside): the households are the part's alone, and world.homes_in_part says how many of the
    survey's each of them stands for."""
    places = {"project": root, INPUTS_OPTION: inputs_folder(root, options), SKIMS_OPTION: skims_folder(root, options)}
    # the households, the tables with python: and those that link to them, whose rows may be fewer than the file's: the
    # keys the file has, and those kept. Rows that belong to a dropped one go with it; a row that names a key the file
    # never had stays, for the input checks to report.
    listed: dict[str, pl.Series] = {}
    kept: dict[str, pl.Series] = {}
    left = LeftOut()
    for table, d in entries.items():
        at = f"inputs.{table}"
        entity = world.decl.entities.get(table)
        if entity is None and not whole:
            continue
        if entity is None:
            raise SpecError(f"{at}: {table} is not a table that the project's packages declare")
        df = None
        if d.file is not None:
            path = table_file(d, root, options)
            df = read_input(path, d.comment)
        if df is not None and d.rename:
            names, wrong = renames(d, df.columns, world.decl, path)
            if wrong:
                raise DataError("\n".join(f"{at}.rename: {what}" for what in wrong))
            df = df.rename(names)
        if df is not None and d.number_rows and entity.key not in df.columns:
            df = df.with_row_index(entity.key)
        if df is not None and entity.key in df.columns:
            with contextlib.suppress(DataError):  # python: may yet make ids of texts
                listed[table] = _ids(df[entity.key], at)
        if d.python is not None:
            function = adapter(folders or [root], d.python)
            args = {k: fill(v, options, f"{at}.args") for k, v in d.args.items()}
            takes = inspect.signature(function).parameters
            args.update({name: folder for name, folder in places.items() if name in takes and name not in args})
            df = function(world, df, **args)
            if not isinstance(df, pl.DataFrame):
                raise DataError(f"{at}: {d.python} returned {type(df).__name__}, not a table (a polars DataFrame)")
        assert df is not None
        if entity.key not in df.columns:
            raise DataError(f"{at}: key column {entity.key!r} missing")
        df = df.with_columns(_ids(df[entity.key], at))
        if repeated is not None:
            df = _first_of_each(table, df, entity.key, repeated)
        had = df[entity.key]
        if table == HOUSEHOLDS:
            if homes is not None:
                part, which = homes
                chosen = kept_aside(df[entity.key], part)
                everyone, df = df.height, df.filter(chosen if which == ASIDE else ~chosen)
                if not df.height:
                    raise DataError(f"keep_aside: none of the {everyone:,} households of the survey is left ({which})")
                world.homes_in_part = everyone / df.height
            df = world._sampled(table, df, read_sample(options, root, entity.key))  # whole: `_mine` takes the share
            left.unsampled[table] = had.filter(~had.is_in(df[entity.key].implode()))
        links = {link: _ids(df[column], at) for link, column in _links(world, table, d, df, at).items()}
        before = df.height
        whose = [link.name for link in household_links(world.decl).get(table, ()) if link.name in links]
        gone, apart, unowned = (pl.repeat(x, before, eager=True) for x in (False, False, True))
        for link in [*whose, *(link for link in links if link not in whose)]:
            ids, target = links[link], world.decl.links[f"{table}.{link}"].target
            if target in kept:
                away = ids.is_not_null() & ~ids.is_in(kept[target].implode())
                if target in listed:
                    away &= ids.is_in(listed[target].implode())
                of_sample = away & ids.is_in(left.unsampled[target].implode())
                gone |= away & ~of_sample
                apart |= of_sample & unowned if table == PERSONS else of_sample
            if link in whose:
                unowned &= ids.is_null()  # the first of them says whose member a person is
        left.unsampled.setdefault(table, df[entity.key].filter(apart & ~gone))
        gone |= apart
        df, links = df.filter(~gone), {link: ids.filter(~gone) for link, ids in links.items()}
        if table == HOUSEHOLDS or d.python is not None or df.height < before:
            kept[table] = df[entity.key]
            had = pl.concat([had, listed.get(table, had.clear())])
            left.dropped[table] = had.filter(~had.is_in(kept[table].implode()))
        if world._slice is not None:
            world._check_keys(table, df[entity.key])  # its rows of one key may be in two processes
            if df.height:  # new_keys counts on from the last key of the table, whoever holds it
                world._max_key[table] = max(world._max_key.get(table, 0), int(df[entity.key].max()))
            mine = _mine(world, table, df[entity.key], links, left.elsewhere)
            df, links = df.filter(mine), {name: ids.filter(mine) for name, ids in links.items()}
        world.add_rows(table, df.select(c for c in df.columns if c in entity.columns), links)
    return left


def _first_of_each(table: str, df: pl.DataFrame, key: str, repeated: list[str]) -> pl.DataFrame:
    """The rows of a table whose key no row before has, and a line in `repeated` for the rest."""
    again = df[key].filter(~df[key].is_first_distinct())
    if not again.len():
        return df
    twice = again.unique().sort()
    shown = ", ".join(str(k) for k in twice.head(5).to_list()) + (", ..." if twice.len() > 5 else "")
    repeated.append(
        f"{table}: {again.len():,} row{'s' * (again.len() != 1)} with a {key} that a row before has, e.g. {key} {shown}"
    )
    return df.filter(df[key].is_first_distinct())


def keep_share(world: World, left: LeftOut) -> dict[str, pl.Series]:
    """Once every table is filled: end the rows that a data: function, which may know nothing of the sample and of the
    share of the households that this process holds, made for the others. They go as the rows of a file do
    (`load_inputs`). The rows of no household are left to the first process. A link that leads to a row out of the sample
    from one that stays is unset; one that leads to a row of another process, or to one that
    an adapter left out, stays for the input checks to report. The keys of the rows that the other processes hold, by table."""
    if HOUSEHOLDS not in world._rows or (world._slice is None and not any(k.len() for k in left.dropped.values())):
        return {}
    decl, first = world.decl, world._slice is None or world._slice[0] == 0
    held: dict[str, pl.Series] = {}  # the keys that stay, by table
    others: dict[str, pl.Series] = {}  # those in other processes
    ends: dict[str, pl.Series] = {}
    dropped = {  # those of the files that are not in the run, less those that the function made again
        table: keys.filter(~keys.is_in(world._rows[table][keys.name].implode())) for table, keys in left.dropped.items()
    }
    unsampled = {t: keys.filter(keys.is_in(dropped[t].implode())) for t, keys in left.unsampled.items() if t in dropped}
    for table, whose in {HOUSEHOLDS: [], **household_links(decl)}.items():
        if table not in world._rows:
            continue
        rows, keys = world._rows[table], world._rows[table][decl.entities[table].key]
        gone, apart = pl.repeat(False, len(keys), eager=True), pl.repeat(True, len(keys), eager=True)
        for links in [whose] if table == PERSONS else [[link] for link in whose]:
            out, by_sample = (rows.select(of_households(links, held)).to_series() for held in (dropped, unsampled))
            gone, apart = gone | out, apart & (by_sample | ~out)
        if table == HOUSEHOLDS:
            mine = pl.Series(world._in_slice(keys))
        else:  # the first process: all but the rows of the others' households
            belongs = rows.select(of_households(whose, others if first else held)).to_series()
            mine = ~belongs if first else belongs
        dropped[table] = pl.concat([dropped.get(table, keys.clear()), keys.filter(gone)])
        unsampled[table] = pl.concat([unsampled.get(table, keys.clear()), keys.filter(gone & apart)])
        others[table] = pl.concat([left.elsewhere.get(table, keys.clear()), keys.filter(~gone & ~mine)])
        held[table], ends[table] = keys.filter(~gone & mine), keys.filter(gone | ~mine)
    for table, keys in ends.items():  # last, as the links say whose a row is
        world._remove(table, keys, unlink=False)
        world._unlink_from(table, unsampled[table])
    return others


def check_numbered(world: World, data: str, gather: Callable[[str, dict], list[dict]]) -> None:
    """Raise BlocksError when new rows of two processes have one key: the data: function took it from world.new_keys for the
    households that its process holds, and not for all of the run's. gather: every process's keys, by table (`Team.gather`)."""
    mine, numbered = {}, world._numbered or {}
    for table in partitioned_entities(world.decl) & world._rows.keys() & numbered.keys():
        keys, given = world._rows[table][world.decl.entities[table].key], np.concatenate(numbered[table])
        mine[table] = keys.filter(keys.is_in(pl.Series(given).implode())).to_numpy()
    each = gather("the keys that data: took from world.new_keys", mine)
    for table in sorted({table for keys in each for table in keys}):
        found = pl.Series(np.concatenate([keys[table] for keys in each if table in keys]))
        twice = found.filter(found.is_duplicated()).unique().sort()
        if twice.len():
            raise BlocksError(
                f"data: {data} gives new {table} of two processes one {world.decl.entities[table].key}, in {twice.len():,} "
                f"rows, e.g. {', '.join(map(str, twice.head(5)))}: each process of a run with --workers holds a share of the "
                "households, and world.new_keys counts on from the last key of the file in all of them. Make each key from "
                f"the row it is for, above every key of the file, as 10**9 + {world.decl.entities[HOUSEHOLDS].key}, or run "
                "the project in one piece, with --blocks 1"
            )


def _mine(
    world: World,
    table: str,
    keys: pl.Series,
    links: dict[str, pl.Series],
    elsewhere: dict[str, pl.Series],
) -> pl.Series:
    """Which rows go with this process's share of the households, by the links through which a block takes its rows from
    a save (`block_rows.share_keys`). The keys of the others are kept in `elsewhere`. (A row of no household is in every
    process here: `keep_share` leaves it to the first.)"""
    whose = [link for link in household_links(world.decl).get(table, ()) if link.name in links]
    if table == HOUSEHOLDS:
        mine = pl.Series(world._in_slice(keys))
    elif whose:
        mine = ~pl.DataFrame(links).select(of_households(whose, elsewhere)).to_series()
    else:
        mine = pl.repeat(True, keys.len(), eager=True)
    elsewhere[table] = pl.concat([elsewhere.get(table, keys.clear()), keys.filter(~mine)])
    return mine


def _ids(column: pl.Series, at: str) -> pl.Series:
    """A column of keys as the whole numbers they are. A file may hold them as floats: pandas does when one is missing."""
    ids = column.cast(pl.Int64, strict=False)
    wrong = ids.is_null() & column.is_not_null()
    if column.dtype.is_float():
        wrong = column.is_not_nan() & (wrong | (column % 1 != 0))
    if wrong.any():
        off = column.filter(wrong)
        raise DataError(f"{at}: {column.name} has {off[0]} ({off.len():,} of its rows); an id is a whole number")
    return ids


def lost_renames(d: InputDecl, columns: Collection[str], decl) -> dict[str, str]:
    """Those of an entry's renames for a column that the file does not have, where nothing else of it fills the table's
    column (or its link)."""
    names = {d.rename.get(c, c) for c in columns}
    links = {link.name for link in decl.one_links(d.table)}

    def filled(column: str) -> bool:
        return column in names or any(
            link_column(d, link, names) in names for link in (column, column.removesuffix("_id")) if link in links
        )

    return {a: b for a, b in d.rename.items() if a not in columns and not filled(b)}


def renames(d: InputDecl, columns: Collection[str], decl, file: Path | str) -> tuple[dict[str, str], list[str]]:
    """Those of an entry's renames that a file with these columns takes, and what is wrong with the rest. One for a
    column that the file does not have is left out when the file fills the table's column (or its link) otherwise: a
    project that extends another, or a scenario, may name a file with other names than the one the rename was written
    for."""
    takes = {a: b for a, b in d.rename.items() if a in columns}
    names = [takes.get(c, c) for c in columns]
    has = ", ".join([*list(columns)[:12], *(["..."] if len(columns) > 12 else [])])
    wrong = [
        f"{file} has no {a!r}"
        + near(
            a,
            columns,
            f"; it has {has}. Name the column that is {b} under rename:, or take that rename out ({a}: null, when "
            f"another project.yaml gives it)",
        )
        for a, b in lost_renames(d, columns, decl).items()
    ]
    for b in dict.fromkeys(takes.values()):
        if names.count(b) > 1:
            a = next(a for a in takes if takes[a] == b)
            other = next(c for c in columns if c != a and takes.get(c, c) == b)
            wrong.append(
                f"{file} has two columns for {b}, {a} and {other}; take one rename out ({a}: null, when another "
                f"project.yaml gives it), or that column out of the file"
            )
    return takes, wrong


def _links(world, table: str, d: InputDecl, df: pl.DataFrame, at: str) -> dict[str, str]:
    """link name -> the column that fills it, for the links this table's rows set."""
    one = {link.name for link in world.decl.one_links(table)}
    for name in d.links:
        if name not in one:
            raise SpecError(
                f"{at}.links: {table} has no one-target link {name!r}"
                + near(name, one, f"; its links are {', '.join(sorted(one)) or 'none'}")
            )
    out = {}
    for name in sorted(one):
        column = link_column(d, name, df.columns)
        if column in df.columns:
            out[name] = column
        elif name in d.links:
            raise DataError(f"{at}: links.{name} names column {column!r}, which the table does not have")
    return out


def link_column(d: InputDecl, link: str, columns: Collection[str]) -> str:
    """The column that fills a link: the one links: names, else the link's own name, or that with _id."""
    return d.links.get(link) or (f"{link}_id" if link not in columns and f"{link}_id" in columns else link)


def input_problems(
    entries: dict[str, InputDecl], decl, folders: Sequence[Path], options: dict, places: Mapping[str, str]
) -> list[str]:
    """What check can say of inputs: without reading any file, the names that cannot be right. places: as in
    `parse_inputs`."""
    out = []
    for table, d in entries.items():
        at = f"{places.get(table, 'project.yaml')}: inputs.{table}"
        entity = decl.entities.get(table)
        if entity is None:
            out.append(f"{at}: {table} is not a table that the packages declare")
            continue
        one = sorted(link.name for link in decl.one_links(table))
        for name in d.links:
            if name not in one:
                out.append(f"{at}.links: {table} has no one-target link {name!r}{near(name, one)}")
        fills = {*entity.columns, *one, *(f"{link}_id" for link in one), *d.links.values()}  # as link_column has it
        for column in d.rename.values():
            if column not in fills and not d.python:
                out.append(
                    f"{at}.rename: {column} is not a column that {table} declares (a column the table lacks is left out)"
                )
        if d.python is not None and not any((f / d.python.partition(":")[0]).exists() for f in folders):
            out.append(f"{at}.python: no file {d.python.partition(':')[0]}")
        for where, value in (("file", d.file), ("args", d.args)):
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


def file_columns(path: Path, comment: str | None) -> list[str] | None:
    try:
        if path.suffix == ".parquet":
            return list(pl.read_parquet_schema(path))
        return pl.read_csv(path, n_rows=0, comment_prefix=comment).columns
    except (OSError, pl.exceptions.PolarsError):
        return None  # a file check cannot read is for the run to report


def _there(d: InputDecl | None, root: Path, options: dict) -> tuple[Path, list[str]] | None:
    """An entry's file and its columns, None when check cannot see them."""
    if d is None or d.file is None:
        return None
    try:
        path = table_file(d, root, options)
    except SpecError:
        return None  # an option that is not set is reported with the entry
    columns = file_columns(path, d.comment) if path.exists() else None
    return None if columns is None else (path, columns)


def rename_problems(
    entries: dict[str, InputDecl], decl, root: Path, options: dict, places: Mapping[str, str] | None = None
) -> list[str]:
    """What the run would say of the rename: of the entries whose file is there. places: as in `parse_inputs`."""
    out = []
    for table, d in entries.items():
        there = _there(d, root, options) if d.rename and table in decl.entities else None
        if there is not None:
            at = f"{(places or {}).get(table, 'project.yaml')}: inputs.{table}"
            out += [f"{at}.rename: {what}" for what in renames(d, there[1], decl, there[0].name)[1]]
    return out


def need_problems(
    needs,
    entries: dict[str, InputDecl],
    decl,
    root: Path,
    options: dict,
    data: bool,
    places: Mapping[str, str] | None = None,
) -> list[str]:
    """Columns the steps read that no `inputs:` entry can fill: a table with no entry, and, for an entry whose
    file is there and that has no adapter, the columns the file lacks once renamed. places: as in `parse_inputs`."""
    if not entries or data:  # no entries, or a data: function that fills the rest, says nothing here
        return []
    out = []
    for table, found in needs_by_table(needs).items():
        at = f"{(places or {}).get(table, 'project.yaml')}: inputs.{table}"
        d = entries.get(table)
        if d is None:
            names = ", ".join(n.column for n in found[:5])
            out.append(
                f"project.yaml: inputs: no entry fills {table}, whose {names} are read first by {found[0].first}"
            )
            continue
        there = _there(d, root, options) if d.python is None else None  # an adapter makes columns check cannot see
        if there is None:
            continue
        path, columns = there
        have = {d.rename.get(c, c) for c in columns}
        entity = decl.entities[table]
        if d.number_rows:
            have.add(entity.key)
        for n in found:
            column = link_column(d, n.column, have) if n.link else n.column
            if column not in have and column not in d.rename.values():  # rename_problems says why that one is missing
                close = difflib.get_close_matches(column, sorted(have), n=1)
                out.append(
                    f"{at}: {path.name} has no {column!r}, which {n.first} reads"
                    + (
                        f"; did you mean {close[0]!r}? Rename it under rename:"
                        if close
                        else f"; its columns are {', '.join(columns[:8])}"
                    )
                )
    return out


def missing_columns(world, needs) -> list[str | None]:
    """For each needed column: the line that says that the loaded tables lack it or hold nothing in it, "" when a row has
    a value, None when its table has no rows."""
    out: list[str | None] = []
    snap = world.snapshot()
    for n in needs:
        what = f"link {n.name}" if n.link else n.name
        try:
            df = snap.raw(n.entity)
        except (DataError, KeyError):
            out.append(f"{what}: no input fills table {n.entity}; {n.first} reads it")
            continue
        if not n.link and n.column not in df.columns:
            out.append(f"{what}: no input fills it; {n.first} reads it")
        elif not df.height:
            out.append(None)
        elif n.link:
            filled = snap.links(f"{n.entity}.{n.column}").height
            out.append("" if filled else f"{what}: no row has one; {n.first} reads it")
        else:
            filled = df[n.column].null_count() < df.height
            out.append("" if filled else f"{what}: no row has a value; {n.first} reads it")
    return out
