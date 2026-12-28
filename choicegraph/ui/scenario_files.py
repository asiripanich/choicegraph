"""What the files that a project and its scenarios read hold, in a few words, and the folders of the inputs folder that a
scenario can be made from: 2050/, with a file for each table of that year and the skims of its networks.

    of_table      65,000 rows, 30% more        beside the file that the project reads
    of_skims      826 matrices, 12 replaced    beside the skims of the project
    folders       the folders that have a file for some table of the project
    matched       what a scenario made from one of them says: a file for each table, and the skims

A file of a folder is the one for a table when it is called as the project's file is, or as the table: households.csv,
households_2050.parquet and Households.csv of 2050/ are all for the households. Only the rows are counted, so nothing here
says that a file has the columns that the models need: a scenario's own check does (scenario_sheet.problems).
"""

from __future__ import annotations

import functools
import itertools
import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

from ..core.world.catalog import inputs_folder, parse_catalog, skims_folder
from ..core.world.inputs import InputDecl, table_file
from ..errors import ChoicegraphError, SpecError

if TYPE_CHECKING:
    from ..core.settings.project_decl import ProjectDecl
    from ..core.world.catalog import Entry

TABLES, OMX, MANIFEST = (".parquet", ".csv"), ".omx", "manifest.json"  # what makes a folder a skim store
LARGE = 500_000_000  # bytes of a CSV whose rows are not counted, as it would take a second
DEEP = 2  # folders below the inputs folder that a year may be in
MOST = 40  # folders that the form offers
VISITED = 200  # folders looked into for them, so that a large inputs folder doesn't hold up the sheet
_YEAR = re.compile(r"(19|20)\d\d")


# ---------------------------------------------------------------------- what a file holds
def of_table(decl: "ProjectDecl", table: str, file: str) -> str:
    """How many rows the file of a table has, and how many more than the project's; "" when nobody can say."""
    own = decl.inputs.get(table) or InputDecl(table)
    rows = _rows(decl, replace(own, file=file))
    if rows is None:
        return ""
    before = _rows(decl, own) if own.file and own.file != file else None
    return f"{rows:,} row{'' if rows == 1 else 's'}{_more(rows, before)}"


def _more(now: int, before: int | None) -> str:
    if not before or before == now:
        return ""
    if now >= 3 * before:
        return f", {now / before:.3g} times as many"
    change = abs(100 * (now / before - 1))
    return f", {change:.0f}% {'more' if now > before else 'fewer'}" if change >= 0.5 else ""


def _rows(decl: "ProjectDecl", entry: InputDecl) -> int | None:
    try:
        path = table_file(entry, decl.root, decl.options)
        seen = path.stat()
    except (SpecError, OSError):
        return None
    return _counted(path, entry.comment, seen.st_mtime_ns, seen.st_size)


@functools.lru_cache(maxsize=256)
def _counted(path: Path, comment: str | None, _changed: int, size: int) -> int | None:
    if path.suffix not in TABLES or path.suffix == ".csv" and size > LARGE:
        return None
    try:
        scan = pl.scan_parquet(path) if path.suffix == ".parquet" else pl.scan_csv(path, comment_prefix=comment)
        return int(scan.select(pl.len()).collect().item())
    except (OSError, pl.exceptions.PolarsError):
        return None


def of_skims(decl: "ProjectDecl", stores: Sequence[object]) -> str:
    """How many matrices these entries of skims: hold together, and how many of the project's they replace; "" when nobody
    can say, as before the files are there."""
    own = matrices(decl, decl.skims)
    try:
        held = matrices(decl, parse_catalog(list(stores), "skims")) if stores else own
    except SpecError:
        held = None
    if not held:
        return ""
    said = [f"{len(held):,} matri{'x' if len(held) == 1 else 'ces'}"]
    if own and held != own:
        other = sum(own.get(m, at) != at for m, at in held.items())
        new, gone = len(held.keys() - own.keys()), len(own.keys() - held.keys())
        said += [f"{'all' if other == len(held) else f'{other:,}'} replaced"] if other else []
        said += [f"{n:,} {word}" for n, word in ((new, "new"), (gone, "gone")) if n]
    return ", ".join(said)


def matrices(decl: "ProjectDecl", entries: "Sequence[Entry]") -> dict[tuple[str, str], str] | None:
    """Each matrix, a skim and its period -> the store that a run reads it from, the last that has it."""
    out: dict[tuple[str, str], str] = {}
    for store, omx, _ in entries:
        made = skims_folder(decl.root, decl.options) / store / MANIFEST
        files = [made] if made.is_file() else [inputs_folder(decl.root, decl.options) / f for f in omx]
        if not files:
            return None
        for file in files:
            try:
                seen = file.stat()
            except OSError:
                return None
            names = _names(file, seen.st_mtime_ns, seen.st_size)
            if names is None:
                return None
            out |= dict.fromkeys(names, store)
    return out


@functools.lru_cache(maxsize=64)
def _names(file: Path, _changed: int, _size: int) -> tuple[tuple[str, str], ...] | None:
    """The matrices of a store, by its manifest, or of an OMX file that no run has converted yet."""
    try:
        if file.name == MANIFEST:
            return tuple((m["name"], m["period"]) for m in json.loads(file.read_bytes())["matrices"])
        from ..omx import matrices_of

        return tuple(matrices_of(file))
    except (OSError, ValueError, KeyError, ImportError):  # no such file is an OMX file, or it is being written
        return None


# ---------------------------------------------------------------------- a scenario from a folder
def folders(decl: "ProjectDecl") -> list[str]:
    """The folders below the inputs folder that a scenario can be made from, by their path there: each has a file that is called
    as one that the project reads, or an OMX file, and that is not the project's own."""
    top = inputs_folder(decl.root, decl.options)
    ours = {e.file for e in decl.inputs.values()} | {file for _, omx, _ in decl.skims for file in omx}
    found = []
    for at in itertools.islice(_below(top, DEEP), VISITED):
        name = at.relative_to(top).as_posix()
        said = matched(decl, name, [])
        if {*said["inputs"].values(), *(said["skims"] or [])} - ours:
            found.append(name)
    return found[:MOST]


def _below(folder: Path, deep: int) -> Iterator[Path]:
    """The folders of a folder and theirs, but for skim stores and what is hidden."""
    try:
        its = sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        return
    for one in its:
        if not (one / MANIFEST).is_file():
            yield one
            if deep > 1:
                yield from _below(one, deep - 1)


def matched(decl: "ProjectDecl", folder: str, stores: Sequence[object]) -> dict[str, Any]:
    """What a scenario made from a folder says: {folder; inputs: {table: file}; skims: its entries, None for no skims there;
    lacks: the tables that the folder has no file for}. stores: the entries of skims: that the new ones lie over."""
    top = inputs_folder(decl.root, decl.options)
    if not (top / folder).resolve().is_relative_to(top.resolve()) or not (top / folder).is_dir():
        raise ChoicegraphError(f"the inputs folder has no folder {folder}")
    here = _files(top / folder)
    of: dict[str, list[Path]] = {}
    for path in here:
        if path.suffix in TABLES and (name := _bare(path.stem, folder)):
            of.setdefault(name, []).append(path)
    inputs, lacks = {}, []
    for table, entry in decl.inputs.items():
        if not entry.file:
            continue
        own = Path(entry.file)
        ending = own.suffix if own.suffix in TABLES else ""
        its = of.get(_bare(own.name.removesuffix(ending), folder)) or of.get(_bare(table, folder)) or []
        if not its:
            lacks.append(table)
            continue
        one = min(its, key=lambda p: (len(p.parts), p.suffix != (ending or TABLES[0])))  # the nearest, then of its kind
        inputs[table] = (one if ending else one.with_suffix("")).relative_to(top).as_posix()
    networks = [p.relative_to(top).as_posix() for p in here if p.suffix == OMX]
    return {"folder": folder, "inputs": inputs, "lacks": lacks, "skims": _laid_over(stores, networks, folder)}


def _files(folder: Path) -> list[Path]:
    """The files of a folder, and of those in it that are no skim stores."""
    its = [folder, *_below(folder, 1)]
    return [p for at in its for p in sorted(at.iterdir()) if p.is_file() and p.suffix in (*TABLES, OMX)]


def _bare(name: str, folder: str) -> str:
    """The name of a file without what says of which year it is, or in which folder: households, for Households_2050."""
    words = lambda text: re.findall(r"[a-z]+|\d+", text.lower())
    of_folder = set(words(folder))
    return " ".join(w for w in words(name) if w not in of_folder and not _YEAR.fullmatch(w))


def _laid_over(stores: Sequence[object], files: Sequence[str], folder: str) -> list[object] | None:
    """The entries of skims: with these OMX files: one that is called as a file of theirs stands in its place, and any other
    lies over them, so that a run reads the rest as it did."""
    out = list(stores)
    for file in files:
        name = _bare(Path(file).stem, folder)
        same = next(
            (i for i, e in enumerate(out) if name and [_bare(Path(f).stem, folder) for f in _omx(e)] == [name]), None
        )
        if same is None:
            out.append(file)
        else:
            old = out[same]
            out[same] = (
                {**old, "store": file.removesuffix(OMX), "omx": file}
                if isinstance(old, Mapping) and "small_zones" in old
                else file
            )
    return out if files else None


def _omx(entry: object) -> list[str]:
    """The OMX files of an entry of skims:."""
    given = entry.get("omx") if isinstance(entry, Mapping) else entry
    return [f for f in (given if isinstance(given, list) else [given]) if isinstance(f, str) and f.endswith(OMX)]
