"""The pages Input tables, Skims and Map layers of the Project screen: which file fills which table, which of its columns are the
ones that the models need, the skims, and what the maps draw (inputs:, skims:, map:, data: and fetch: of project.yaml).

    page          Input tables: {..., "tables", "lacks", "groups"}; its groups are rows as on the other pages
    skims_page    Skims: {..., "skims"}
    maps_page     Map layers: {..., "for_maps"}
    set_table     the edit of a table: its file, or the columns of the file that are matched, or no file at all
    set_skims     the edit of the skims: their files, and which are read times a number
    as_mapping    an entry that is only a file's name, as a mapping that takes other keys (settings.set_key)

What a table needs is what the steps of the run read before any step writes it (core.packages.step_dependencies). Of a file, only its
first rows are read. match_columns.py says which column is which.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.check import missing_files
from ..core.editing.files import plain, read
from ..core.editing.spec_edits import EditError, still_shown
from ..core.editing.step_edits import flow
from ..core.packages.step_dependencies import ALL
from ..core.reporting.text_format import and_
from ..core.settings import zone_files
from ..core.world.inputs import InputDecl, needs_by_table, table_file
from ..core.world.skim_catalog import (
    held_skims,
    inputs_folder,
    parse_catalog,
    skims_folder,
    store_folders,
    take_scaling,
)
from ..core.world.spec_tables import model_files
from ..errors import DataError, SpecError
from ..skimstore import MANIFEST, is_store
from . import fetch_files, match_columns
from .match_columns import as_entry
from .plain_names import plain_name
from .settings import GONE, change_of, held, text_of, value_at, with_key, without_key, write
from .step_description import meaning

if TYPE_CHECKING:
    from ..core.packages.step_dependencies import Need
    from .project_view import Workspace, _Loaded
    from .settings_pages import _File

FILE = "project.yaml"
TABLES, SHAPES = (".csv", ".parquet"), (".geojson", ".json", ".shp", ".gpkg", ".parquet")
MOST = 400  # files that the lists offer
_NUMBERS = frozenset({"int", "float"})


def page(ws: "Workspace", loaded: "_Loaded") -> dict:
    from .settings_pages import _group, _project, folder

    project = _project(ws, loaded)
    inputs = inputs_folder(loaded.decl.root, loaded.decl.options)
    elsewhere = folder(
        ws, loaded, "inputs_dir", "inputs/, in the project", "Such as a data disk that several projects share."
    )
    return {
        "title": "Input tables",
        "says": "Which file fills which table, and which of its columns is which.",
        "folder": ws._shown(inputs),
        "lacks": [fetch_files.said(ws, t) for t in ws._lacks(loaded)],
        "files": [f for f in _files_in(inputs) if f.endswith(TABLES)],
        "tables": list(_tables(ws, loaded, project)),
        "more": _others(loaded),
        "fetches": _fetches(project),
        "groups": [
            _group([elsewhere], "Folder", "Where the files are, when they are not in the project"),
            _group(_code(loaded, project), "Data from Python", "For what no file has as it is"),
        ],
    }


def skims_page(ws: "Workspace", loaded: "_Loaded") -> dict:
    from .settings_pages import _group, _project, folder

    there = _files_in(inputs_folder(loaded.decl.root, loaded.decl.options))
    its = {Path(f).name for store, omx, small in loaded.decl.skims for f in (store, small, *(omx or ())) if f}
    elsewhere = folder(ws, loaded, "skims_dir", "the folder of the input files", "Such as a fast disk.")
    return {
        "title": "Skims",
        "says": "Times, costs and distances between zones.",
        "lacks": [fetch_files.said(ws, t) for t in ws._lacks(loaded) if any(f.name in its for f in t.files)],
        "skims": _skims(ws, loaded, _project(ws, loaded), there),
        "groups": [_group([elsewhere], "Folder", "Where the skims are, when they are not with the input files")],
    }


def maps_page(ws: "Workspace", loaded: "_Loaded") -> dict:
    from .settings_pages import _group, _project

    return {
        "title": "Map layers",
        "says": "What the maps of the app draw. No run reads them.",
        "for_maps": _for_the_map(ws, loaded),
        "groups": [_group(_map(loaded, _project(ws, loaded)))],
    }


def _fetches(project: "_File") -> list[dict]:
    """The commands and addresses of this project's own fetch:, each with the files that it brings."""
    rows = []
    for name, entry in (project.own.get("fetch") or {}).items():
        if not isinstance(entry, dict):
            continue
        by, text = "from" if "from" in entry else "command", {"kind": "text", "wide": True}
        shown = [(by, str(name)), ("sha256", "Its checksum"), ("files", "Its files"), ("to", "Their folder")]
        rows += [
            project.row(
                "fetch", str(name), key, name=called, key="", first=key == by,
                says="The inputs folder, unless you name another" if key == "to" else "",
                control={"kind": "names"} if key == "files" else text,
            )
            for key, called in shown
            if by == "from" or key not in ("sha256", "to")
        ]  # fmt: skip
    return rows


def _files_in(folder: Path) -> list[str]:
    """The files of a folder and of those in it, by their path there; a skim store is one, with a / after it."""
    out: list[str] = []
    for at, folders, files in os.walk(folder):
        rel = Path(at).relative_to(folder)
        folders[:] = [] if len(rel.parts) > 2 else sorted(f for f in folders if not f.startswith("."))
        if MANIFEST in files:
            out += [f"{rel.as_posix()}/"] if rel.parts else []
            folders[:] = []
            continue
        out += [(rel / f).as_posix() for f in sorted(files) if not f.startswith(".")]
        if len(out) > MOST:
            break
    return out[:MOST]


# ---------------------------------------------------------------------- the tables
def _entries(project: "_File", table: str) -> tuple[dict, dict]:
    """What this project says of a table's file, and what those below it say, as mappings."""
    own, below = (as_entry(value_at(raw, ("inputs", table))) for raw in (project.own, project.below))
    return own, below


def _needed(loaded: "_Loaded") -> dict[str, list["Need"]]:
    """The columns that a file must have, by table: {} where a function loads the data, as it may fill any."""
    return {} if loaded.decl.data else needs_by_table(loaded.graph.needs)


def _from_models(loaded: "_Loaded") -> set[str]:
    """The tables whose rows come with the models that read them (files: of a spec)."""
    from ..core.check.graph import _models

    try:
        return set(model_files([(path.name, model) for path, model in _models(loaded.declarations)]))
    except SpecError:  # check says it
        return set()


def _tables(ws: "Workspace", loaded: "_Loaded", project: "_File") -> Iterator[dict]:
    needed, entries = _needed(loaded), loaded.decl.inputs
    out = [t for t, v in (project.own.get("inputs") or {}).items() if v is None]
    lacking = [t for t in needed if t not in entries and t not in out]
    with_models = _from_models(loaded) if lacking else set()
    for table in [*entries, *(t for t in lacking if t not in with_models), *out]:
        if table in loaded.declarations.entities:
            yield _table(ws, loaded, project, table, needed.get(table, []))


def _others(loaded: "_Loaded") -> list[list[str]]:
    """The tables that a file could fill and none does: [table, its name]."""
    made = {table for step in loaded.graph.touched for table, column in step.writes if column == ALL}
    has = {*loaded.decl.inputs, *made, *(n.entity for n in loaded.graph.needs), *_from_models(loaded)}
    return [[t, _name(t)] for t in loaded.declarations.entities if t not in has]


def _name(table: str) -> str:
    return plain_name(table)


def _table(ws: "Workspace", loaded: "_Loaded", project: "_File", table: str, needs: list["Need"]) -> dict:
    """A table: its file, and beside each column that the models need the one of the file that fills it."""
    d = loaded.decl.inputs.get(table) or InputDecl(table)
    own, _ = _entries(project, table)
    path = None
    try:
        path = table_file(d, loaded.decl.root, loaded.decl.options) if d.file else None
    except SpecError as exc:
        wrong = str(exc)
    else:
        wrong = ""
    first = match_columns.head(path, d.comment) if path is not None else None
    if path is not None and path.exists() and first is None:
        wrong = f"{ws._shown(path)} does not read as a table."
    columns = list(_columns(loaded, table, d, needs, first)) if needs and not (d.python and first is None) else []
    guess = _guess(loaded, table, columns, first or {}, project) if first else {}
    for c in columns:
        c["guess"] = guess.get(c["name"], "")
    return {
        "table": table,
        "name": _name(table),
        "file": d.file or "",
        "from": "" if not d.file else "this project" if "file" in own else loaded.decl.chain[1].label,
        "out": table not in loaded.decl.inputs and project.own.get("inputs", {}).get(table, GONE) is None,
        "there": first is not None,
        "path": ws._shown(path) if path is not None else "",
        "python": d.python or "",
        "wrong": wrong,
        "needed": bool(needs),
        "columns": columns,
        "has": [[c, match_columns.some(v)] for c, v in (first or {}).items()],
        "matched": sum(bool(c["column"]) or c["made"] for c in columns),
        "rows": _more_of(project, table, d, loaded) if table in loaded.decl.inputs else [],
    }


def _columns(
    loaded: "_Loaded", table: str, d: InputDecl, needs: list["Need"], first: dict[str, list] | None
) -> Iterator[dict]:
    """Each column that the file must have, with the one that fills it; the key of the table first."""
    entity = loaded.declarations.entities[table]
    links = {link.name for link in loaded.declarations.one_links(table)}
    read_by = {n.column: n for n in needs}
    names = list(dict.fromkeys([entity.key, *(n.column for n in needs)]))
    names[1:] = [*(n for n in names[1:] if n in links), *(n for n in names[1:] if n not in links)]
    got = match_columns.filled(d, first or {}, names, links)
    code = d.python.partition(":")[0] if d.python else ""
    for name in names:
        n, column = read_by.get(name), got.get(name, "")
        numbered = name == entity.key and d.number_rows
        says = meaning(loaded.declarations, loaded.words, table, name)
        held_by = entity.attrs.get(name)
        yield {
            "name": name,
            "says": "the id of each row" if name == entity.key else says,
            "unit": held_by.unit if held_by is not None else "",
            "steps": len(n.readers) if n is not None else 0,
            "column": column,
            "made": not column and (numbered or bool(code)),
            "how": "" if column else "the rows get numbers from 0" if numbered else f"{code} makes it" if code else "",
        }


def _guess(
    loaded: "_Loaded", table: str, columns: list[dict], first: dict[str, list], project: "_File"
) -> dict[str, str]:
    """The likely column of the file for each that nothing fills."""
    entity, taken = loaded.declarations.entities[table], {c["column"] for c in columns}
    links = {link.name for link in loaded.declarations.one_links(table)}
    called: dict[str, list[str]] = {}  # as the files of before call it
    for entry in _entries(project, table):
        for column, name in (entry.get("rename") or {}).items():
            called.setdefault(str(name), []).append(str(column))
    wanted = {
        c["name"]: [*called.get(c["name"], []), *called.get(f"{c['name']}_id", [])]
        for c in columns
        if not c["column"] and not c["made"]
    }
    numbers = {n for n in wanted if n in links or n == entity.key or entity.attrs[n].type in _NUMBERS}
    left = {c: v for c, v in first.items() if c not in taken}
    return match_columns.likely(table, wanted, left, numbers)


def _more_of(project: "_File", table: str, d: InputDecl, loaded: "_Loaded") -> list[dict]:
    """The rest of a table's entry, for the few files that need it."""
    at = ("inputs", table)
    links = f"{table} is read" if d.python else "No code"
    rows = [
        project.row(
            *at, "python", name="Python that reads it", control=_functions(loaded), text=d.python or "",
            says=f"{links} by this function." if d.python else "A function that gets the file's rows and gives those to use.",
        ),
        project.row(
            *at, "comment", name="Comment lines start with", control={"kind": "text", "empty": "none"},
            says="In a CSV: lines that start with this, such as #, are skipped.",
        ),
        project.row(
            *at, "number_rows", name="Number the rows", control={"kind": "switch", "on": "Yes", "off": "No"},
            says="For a file with no column of ids: its rows get numbers from 0.",
        ),
    ]  # fmt: skip
    if d.python or d.args:
        says = "Values for the function, as {name: value}."
        rows.insert(1, project.row(*at, "args", name="What it is given", control={"kind": "yaml"}, says=says))
    return rows


def _functions(loaded: "_Loaded") -> dict:
    """A box that offers the functions of the project's own Python files."""
    found = []
    for folder in loaded.decl.folders:
        for file in sorted(Path(folder).glob("*.py")):
            names = re.findall(r"^def ([a-zA-Z]\w*)\(", plain(read(file)), re.MULTILINE)
            found += [f"{file.name}:{name}" for name in names]
    return {"kind": "list", "free": True, "choices": list(dict.fromkeys(found)), "empty": "none"}


# ---------------------------------------------------------------------- the edit of a table
def as_mapping(text: str, path: Sequence) -> str:
    """The text of project.yaml with the entry of a table that is only its file (`zones: land_use`) as a mapping, for a path that goes
    into it."""
    if len(path) < 3 or path[0] != "inputs":
        return text
    said = value_at(held(text), path[:2])
    return with_key(text, path[:2], {"file": said}) if isinstance(said, str) else text


def set_table(ws: "Workspace", _step: str, _file: str, args: dict) -> dict:
    """What fills a table: {table, input, columns, out}. input: the name of a file in the inputs folder, or a whole path; null for
    the one of the project below, or none. columns: {a column or link that the models need: the file's column, or null}.
    out: true for a table of a project below that this one has no file for. was: the file that the page showed."""
    from .settings_pages import _project

    table = str(args.get("table") or "")
    with ws._at_once():
        loaded = ws._loaded()
        if table not in loaded.declarations.entities:
            raise EditError(f"no table {table!r}")
        project = _project(ws, loaded)
        own, below = _entries(project, table)
        now = {**below, **own}.get("file")
        if "was" in args and text_of(now) != text_of(args["was"]):
            still_shown(f"the file of {table}", text_of(now), text_of(args["was"]), text_of(args.get("input")))
        if "input" in args:
            file = str(args["input"] or "").strip()
            if file:
                own = {**own, "file": file}
            else:  # as the project below has it
                own = {k: v for k, v in own.items() if k not in ("file", "rename", "links")} if below else {}
        elif not {**below, **own}.get("file"):
            raise EditError(f"pick the file of {table} first")
        merged = {k: v for k, v in {**below, **own}.items() if v is not None}
        first = _first_rows(loaded, table, merged)
        picks = args.get("columns") or {}
        if first is not None and (own or picks):
            wanted = [loaded.declarations.entities[table].key, *(n.column for n in _needed(loaded).get(table, []))]
            own = match_columns.matched(table, own, below, first, picks, loaded.declarations, wanted)
        elif picks:
            raise EditError(f"the file of {table} is not there")
        own = {k: v for k, v in own.items() if k != "file" or v != below.get("file")}
        out = bool(args.get("out") and below)
        own = {} if args.get("out") else own
        value: Any = None if out else match_columns.written(own)
        path = ("inputs", table)

        def edit(text: str) -> str:
            return without_key(text, path) if not out and not own else _in_place(text, path, value, loaded)

        return write(ws, [change_of(ws, FILE, edit)], args.get("page"))


def _first_rows(loaded: "_Loaded", table: str, entry: dict) -> dict[str, list] | None:
    if not isinstance(entry.get("file"), str):
        return None
    d = InputDecl(table, file=entry["file"], comment=entry.get("comment"))
    try:
        return match_columns.head(table_file(d, loaded.decl.root, loaded.decl.options), d.comment)
    except SpecError:  # an option that is not there; the load refuses it
        return None


def _in_place(text: str, path: tuple, value: object, loaded: "_Loaded") -> str:
    """The text with the entry of a table, a new one before the first table that links to it: they load in this order."""
    now = value_at(held(text), path[:1])
    if not isinstance(now, dict) or path[1] in now or value is None:
        return with_key(text, path, value)
    after = {k.source for k in loaded.declarations.links.values() if k.target == path[1] and k.source != path[1]}
    if not any(t in after for t in now):
        return with_key(text, path, value)
    first = next(i for i, t in enumerate(now) if t in after)
    items = list(now.items())
    return with_key(without_key(text, path[:1]), path[:1], dict([*items[:first], (path[1], value), *items[first:]]))


# ---------------------------------------------------------------------- the skims
def _raw_skims(loaded: "_Loaded", project: "_File") -> object:
    raw = project.own.get("skims", GONE)
    raw = project.below.get("skims") if raw is GONE else raw
    return raw


def _skims(ws: "Workspace", loaded: "_Loaded", project: "_File", there: list[str]) -> dict:
    """The skims as layers, each laid over those before it: the OMX files or the store of each."""
    decl, raw = loaded.decl, _raw_skims(loaded, project)
    layers = [{"files": omx or [store], "small": small or ""} for store, omx, small in decl.skims]
    stores = store_folders(decl.skims, decl.root, decl.options)
    ready_ = [s for s in stores if is_store(s)]
    names = held_skims(ready_) if ready_ and len(ready_) == len(stores) else set()
    written = {
        t.step: {name for where, name in t.writes if where == "skims"}
        for t in loaded.graph.touched
        if any(where == "skims" for where, _ in t.writes)
    }
    reads = any(e.src == "skims" for e in loaded.graph.edges)
    choices = [f for f in there if f.endswith((".omx", "/"))]
    if skims_folder(decl.root, decl.options) != inputs_folder(decl.root, decl.options):
        choices += [f for f in _files_in(skims_folder(decl.root, decl.options)) if f.endswith("/")]
    times = decl.scaling.factors if decl.scaling is not None else {}
    every = names.union(*written.values())
    return {
        "layers": layers,
        "choices": list(dict.fromkeys(f.removesuffix("/") for f in choices)),
        "says": f"{len(names)} skims, each for its periods." if names
        else "They are read once and kept in a faster form when the first run starts." if layers else "",
        "none": "" if layers or not reads else "The models read times and costs between zones. Pick their file.",
        "times": [
            {"pattern": p, "number": text_of(x), **_fits(p, every, written, ws)} for p, x in times.items()
        ],
        "names": sorted(every),
        "raw": raw if raw is not GONE else None,
        "own": "skims" in project.own,
        "from": "this project" if "skims" in project.own else project.source("skims") if layers else "",
    }  # fmt: skip


def _fits(pattern: str, names: set[str], written: dict[str, set[str]], ws: "Workspace") -> dict:
    """How many skims a pattern of times: fits, and what is wrong with it."""
    from ..core.world.skim_catalog import _fits as fits

    makes = {step: found[0] for step, has in written.items() if (found := fits(pattern, has))}
    if makes:
        step, name = next(iter(makes.items()))
        node = ws._loaded().graph.nodes.get(str(step))
        says = f"{name} is written by the step {node.label if node is not None else step} during the run, and only a skim that no step writes can be read times a number."
        return {"fits": 0, "warn": says}
    if not names:
        return {"fits": None, "warn": ""}
    lost = [part for part in pattern.split("|") if not fits(part, names)]
    if lost:
        return {"fits": 0, "warn": f"No skim is named {and_(lost)}."}
    return {"fits": len(fits(pattern, names)), "warn": ""}


def set_skims(ws: "Workspace", _step: str, _file: str, args: dict) -> dict:
    """The skims: {layers, times, was}: layers: [{files, small}], as `_skims` gives them; times: [[pattern, number]]. was: skims:
    as the page had it. null for the layers: as the project below has them."""
    from .settings_pages import _project

    with ws._at_once():
        loaded = ws._loaded()
        project = _project(ws, loaded)
        raw = _raw_skims(loaded, project)
        now = None if raw is GONE else raw
        if "was" in args and now != args["was"]:
            stood, shown = ("" if v is None else flow(v) for v in (now, args["was"]))
            still_shown("skims", stood, shown, "")
        value = _skims_said(args.get("layers") or [], args.get("times") or [], loaded)
        value = GONE if value is None or value == project.below.get("skims", GONE) else value

        def edit(text: str) -> str:
            return without_key(text, ("skims",)) if value is GONE else with_key(text, ("skims",), value)

        return write(ws, [change_of(ws, FILE, edit)], args.get("page"))


def _skims_said(layers: Iterable[dict], times: Iterable[Sequence], loaded: "_Loaded") -> object:
    """skims: in its shortest form."""
    stores = {tuple(omx): store for store, omx, _ in loaded.decl.skims if omx}
    had = {store: tuple(omx) for store, omx, _ in loaded.decl.skims if omx}
    out: list[Any] = []
    for layer in layers:
        files = [f for f in (str(f).strip().removesuffix("/") for f in layer.get("files") or ()) if f]
        if not files:
            continue
        omx, small = [f for f in files if f.endswith(".omx")], str(layer.get("small") or "").strip()
        if len(files) > 1 and len(omx) < len(files):
            other = next(f for f in files if f not in omx)
            raise EditError(
                f"{other} is a folder of skims, not an OMX file. Lay it over the others as skims of its own"
            )
        plain_name_ = files[0].removesuffix(".omx")
        store = stores.get(tuple(omx)) or next(
            (s for s, before in had.items() if {*before} & {*omx} and s != before[0].removesuffix(".omx")), plain_name_
        )
        entry = {"store": store} | ({"omx": omx[0] if len(omx) == 1 else omx} if omx else {})
        entry |= {"small_zones": small} if small else {}
        short = omx[0] if omx else store
        out.append(short if not small and len(omx) < 2 and store == plain_name_ else entry)
    factors = {}
    for pattern, number in times:
        try:
            factors[str(pattern).strip()] = _number(number)
        except ValueError:
            raise EditError(f"{pattern}: {number!r} is not a number") from None
    factors.pop("", None)
    if not out:
        if factors:
            raise EditError("pick the files of the skims first")
        return None
    said: Any = out[0] if len(out) == 1 else out
    if factors and len(out) == 1:
        first = {"store": out[0].removesuffix(".omx")} if isinstance(out[0], str) else out[0]
        first |= {"omx": out[0]} if isinstance(out[0], str) and out[0].endswith(".omx") else {}
        said = {**first, "times": factors}
    elif factors:
        said = [*out, {"times": factors}]
    parse_catalog(take_scaling(said, FILE)[0], FILE)
    return said


def _number(said: object) -> float | int:
    number = float(str(said))
    return int(number) if number.is_integer() else number


# ---------------------------------------------------------------------- the maps, and code
def _for_the_map(ws: "Workspace", loaded: "_Loaded") -> list[dict]:
    """The files of the maps that are not there and that a command brings."""
    given, (zones, nodes) = loaded.decl.zone_map, missing_files.map_says(loaded.decl, loaded.decl.options)
    files = [(t, given.file) for t in zones] + [(t, given.nodes) for t in nodes] if given is not None else []
    return [
        {**fetch_files.said(ws, t), "text": f"missing: {_shown(loaded, file)}"}
        for t, file in files
        if file and t.command
    ]


def _shown(loaded: "_Loaded", file: Path) -> str:
    return missing_files._shown(file, loaded.decl.root)


def _map(loaded: "_Loaded", project: "_File") -> list[dict]:
    decl, given = loaded.decl, loaded.decl.zone_map
    zones, nodes = ([_said(str(t.text)) for t in found] for found in missing_files.map_says(decl, decl.options))
    there = [f"inputs/{f}" for f in _files_in(inputs_folder(decl.root, decl.options)) if not f.endswith("/")]
    shapes, tables = ([f for f in there if f.endswith(ends)] for ends in (SHAPES, TABLES))
    has: list[str] = []
    if given is not None and given.places and given.file.is_file():
        try:
            has = zone_files.look(given.file, given.layer).names or []
        except (DataError, OSError):  # map_says has it
            has = []
    rows = [
        project.row(
            "map", "zones", control={"kind": "file", "choices": shapes, "empty": "none"},
            says="One shape for each zone: GeoJSON, a shapefile, GeoPackage or GeoParquet.", warn=" ".join(zones),
        ),
        project.row(
            "map", "id", control={"kind": "list", "free": True, "choices": has, "empty": "found by its name"},
            says="What the file calls the zone's number.",
        ),
        project.row(
            "map", "of", control={"kind": "text", "empty": "the zones themselves"},
            says="If they are of larger zones: the column of the zones table that says in which one each zone is.",
        ),
        project.row(
            "map", "credit", control={"kind": "text", "wide": True, "empty": "none"},
            says="Shown in the corner of the map.",
        ),
        project.row(
            "map", "nodes", control={"kind": "file", "choices": tables, "empty": "none"},
            says="A point for each end of a road: node, lon and lat. It draws the roads and the transit lines.",
            warn=" ".join(nodes),
        ),
    ]  # fmt: skip
    if given is not None and (given.layer or (given.places and given.file.suffix == ".gpkg")):
        layer = project.row("map", "layer", says="A GeoPackage can have several.", control={"kind": "text"})
        rows.insert(1, layer)
    return rows


def _said(note: str) -> str:
    """A note of check's about map: as the row of its key says it."""
    said, _, _ = note.removeprefix("map: ").partition(", so `choicegraph ui`")
    return f"{said}."


def _code(loaded: "_Loaded", project: "_File") -> list[dict]:
    says = "Called when a run starts. It can fill any table, so the columns above are not checked."
    return [project.row("data", name="A function that loads data", control=_functions(loaded), says=says)]
