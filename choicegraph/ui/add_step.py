"""A step that the project does not run yet, put in the run: one that its package has a file for and does not list, a model
of another starter, or a new one, written from what the page asks.

A step is `models/<name>.yaml` and a place. The files go in the project's own package folder. The place is a line of
`steps:` in project.yaml, or, in a package.yaml that the project owns and that lists its steps by stage, the step's name
in its stage. The files that the app made go again when the step is taken back (change_history.py), unless someone else wrote in
them.
"""

from __future__ import annotations

import csv
import io
import keyword
import re
import tempfile
from collections.abc import Iterator, Mapping
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from .._yaml import load_yaml, with_names
from ..core.editing.files import plain, read
from ..core.editing.spec_edits import Change, EditError, change
from ..core.editing.step_edits import add_to_stage, flow, set_step_change
from ..core.packages.run_order import label_in, package_of
from ..spec_files import named_file
from .change_history import _named, _raw
from .removed_steps import _loads

if TYPE_CHECKING:
    from ..core.packages.declarations import Declarations, EntityDecl, StepDecl
    from .project_view import Workspace, _Loaded

OP = "add_step"
KINDS = {  # the kinds of a new step, as the page asks for one
    "yes_or_no": "Yes or no",
    "one_of_a_list": "One of a list",
    "one_of_the_zones": "One of the zones",
    "shares": "Shares from a table",
    "python": "Python code of your own",
}
NAME = re.compile(r"[a-z][a-z0-9_]*")
NUMBERS = ("int", "float", None)  # None: the project says no type


# ---------------------------------------------------------------------- what there is to add
def ready(ws: "Workspace") -> dict:
    """What the page offers: the steps that are ready, those of other starters, and what a new one can be about."""
    loaded = ws.state().loaded
    if loaded is None:
        return {"error": ws.state().error}
    decl, order = loaded.declarations, ws.steps()
    shown = {t["id"] for t in order["taken_out"]}  # the run order has a Put back for these
    known = loaded.files(ws)
    own, others = [], []
    for name, pkg in decl.packages.items():
        labels = [s.label for s in pkg.steps]
        if not labels:  # nothing of it runs, so there is no place beside one of its steps
            continue
        for label, file in _spare(ws, pkg).items():
            if label not in labels and f"{name}.{label}" not in shown and file.resolve() not in known:
                own.append(_row(ws, loaded, name, label, _says(file), labels))
        for label, says in _whole(ws, pkg).items():
            if label not in labels and f"{name}.{label}" not in shown:
                own.append(_row(ws, loaded, name, label, says, labels))
    for starter, folder in _others(ws):
        theirs, rows = _read_project(folder), []
        for name, pkg in decl.packages.items() if theirs else ():
            labels = [s.label for s in pkg.steps]
            for step in _steps_in(folder, name) if labels else ():
                found = _file_of(folder, name, step.label) if step.folder else None
                if theirs and found and step.label not in labels and pkg.find(f"models/{step.label}.yaml") is None:
                    rows.append(_row(ws, theirs, name, step.label, _says(found), labels))
        if rows:
            others.append({"starter": starter, "rows": rows})
    return {
        "error": None,
        "own": own,
        "others": others,
        "kinds": KINDS,
        "tables": _tables(decl),
        "places": [{k: s[k] for k in ("id", "label", "stage", "package", "loop", "number")} for s in order["steps"]],
    }


def _row(ws: "Workspace", of: "_Loaded", package: str, label: str, says: str, labels: list[str]) -> dict:
    says = of.words.steps.get(label) or says
    return {"name": label, "package": package, "says": says, "after": _beside(ws, package, label, labels, says)}


def _spare(ws: "Workspace", pkg: Any) -> dict[str, Path]:
    """The steps that files of the package's models/ hold, the nearest folder's first."""
    from ..core.packages.extensions import offers

    out: dict[str, Path] = {}
    for root in pkg.roots:
        files = sorted((root / "models").glob("*.yaml"))
        for path in files:
            if path.stem in out or not _loads(pkg, path.stem):
                continue
            # a file that another one names is a part of its step, as cdap_joint_tour is of cdap
            if offers(pkg.name, path.stem) or (
                ws.owned(path) and _says_step(path) and not any(path.name in read(f) for f in files if f != path)
            ):
                out[path.stem] = path
    return out


def _whole(ws: "Workspace", pkg: Any) -> dict[str, str]:
    """The steps that a starter lists and that need no file, as the package's extension ships them whole, with what each does."""
    from ..core.packages.extensions import find_step

    out: dict[str, str] = {}
    for _, folder in _others(ws):
        for step in _steps_in(folder, pkg.name):
            ships = find_step(f"{pkg.name}.{step.label}")
            if (
                ships
                and _file_of(folder, pkg.name, step.label) is None
                and pkg.find(f"models/{step.label}.yaml") is None
            ):
                out[step.label] = f"{ships.description[:1].upper()}{ships.description[1:]}."
    return out


def _says_step(path: Path) -> bool:
    """Whether a file of models/ holds a step: a model's spec, or what the step runs."""
    try:
        raw = load_yaml(plain(read(path)))
    except (yaml.YAMLError, OSError, ValueError):
        return False
    return isinstance(raw, dict) and any(k in with_names(raw, path) for k in ("model", "use", "python", "od_matrices"))


def _says(file: Path) -> str:
    """What a step's file says the step is for: its description, else the comment that it starts with."""
    said = _raw(file).get("description")
    if said:
        return str(said)
    above = re.match(r"(?:#.*\n)+", plain(read(file)))
    words = " ".join(line.lstrip("# ").strip() for line in above.group().splitlines()) if above else ""
    return re.split(r"(?<=\.)\s", words)[0]


@lru_cache(maxsize=8)
def _read_project(folder: Path) -> "_Loaded | None":
    from .project_view import Workspace

    return Workspace(folder).state().loaded


def _others(ws: "Workspace") -> Iterator[tuple[str, Path]]:
    """The starters that the project does not extend and that have a package of its own: (name, folder)."""
    from ..core.packages.extensions import starters

    loaded = ws.state().loaded
    chain = {Path(layer.folder).resolve() for layer in loaded.decl.chain} if loaded else set()
    packages = loaded.declarations.packages if loaded else {}
    for name, folder in starters().items():
        if folder.resolve() not in chain and any((folder / "packages" / p).is_dir() for p in packages):
            yield name, folder


def _steps_in(folder: Path, package: str) -> "list[StepDecl]":
    loaded = _read_project(folder)
    pkg = loaded.declarations.packages.get(package) if loaded else None
    return pkg.steps if pkg else []


def _file_of(folder: Path, package: str, label: str) -> Path | None:
    loaded = _read_project(folder)
    return loaded.declarations.packages[package].find(f"models/{label}.yaml") if loaded else None


def _beside(ws: "Workspace", package: str, label: str, labels: list[str], says: str) -> str:
    """The step of the project that a step best runs after: the nearest one before it in a starter that lists it, else
    the one that what is said of it names, else the one whose name is the most like its own."""
    for _, folder in _others(ws):
        theirs = [s.label for s in _steps_in(folder, package)]
        if label in theirs:
            before = (x for x in reversed(theirs[: theirs.index(label)]) if x in labels)
            return next((f"{package}.{x}" for x in before), "")

    def alike(other: str) -> int:
        a, b = label.split("_"), other.split("_")
        return next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))

    best = max(map(alike, labels), default=0)
    return next((f"{package}.{x}" for x in labels if x in says), None) or next(
        (f"{package}.{x}" for x in reversed(labels) if alike(x) == best), ""
    )


def _tables(decl: "Declarations") -> list[dict]:
    """The tables whose rows can choose or be chosen, with the columns of numbers and those whose codes are known."""
    specs = [_raw(f) for p in decl.packages.values() for s in p.steps if (f := p.find(s.target)) is not None]
    used = [str(raw.get("unit") or raw.get("chooser") or "").partition("[")[0] for raw in specs if raw]
    names = sorted(decl.entities, key=lambda n: -used.count(n))
    out = []
    for name in names:
        attrs = decl.entities[name].attrs
        numbers = [c for c, a in attrs.items() if a.type in NUMBERS and not a.codes]
        codes = {c: [str(k) for k in a.codes] for c, a in attrs.items() if a.codes}
        out.append({"name": name, "numbers": numbers, "codes": codes})
    return out


# ---------------------------------------------------------------------- adding one
def added(ws: "Workspace", loaded: "_Loaded", args: Mapping[str, Any]) -> tuple[str, list[Change]]:
    """(the step's id, the changes that put it in the run). args: from (own, blank or a starter's name), name, after (a
    step's id; "": first), package for one that is ready; and of a new one its kind, who, says and the rest of `_blank`."""
    name, source = str(args.get("name") or "").strip(), str(args.get("from") or "")
    steps = ws.steps()["steps"]
    after = str(args.get("after") or "")
    beside = next((s for s in steps if s["id"] == after), None if after else steps[0] if steps else None)
    if beside is None:
        raise EditError(f"the run has no step {after} to put it after" if after else "the run has no step yet")
    package = str(beside["package"])
    if source != "blank" and args.get("package") not in (None, package):
        raise EditError(f"{name} is a step of {args['package']}, so it goes after a step of that package")
    pkg = loaded.declarations.packages[package]
    if name in [s.label for s in pkg.steps]:
        raise EditError(f"{package} has a step {name} already")
    folder = ws.root / "packages" / package
    if source == "blank":
        files = _blank(loaded.declarations, name, args)
        there = next((f for f in files if pkg.find(str(f)) is not None), None)
        if there:
            raise EditError(f"{package} has a file {there} already; give the step another name")
        made = [Change(folder / rel, None, text, start=text) for rel, text in files.items()]
    elif source == "own":
        if not _loads(pkg, name):
            raise EditError(f"{package} has no file models/{name}.yaml that holds a step")
        made = []
    else:
        made = _copies(ws, package, name, source, folder)
    sid = f"{package}.{name}"
    return sid, [*made, _placed(ws, loaded, sid, str(beside["label"]), str(beside["stage"]), first=not after)]


def _placed(ws: "Workspace", loaded: "_Loaded", sid: str, label: str, stage: str, first: bool) -> Change:
    """The change that names the step in the run beside another."""
    package, name = package_of(sid), label_in(sid)
    pkg = loaded.declarations.packages[package]
    if ws._in_place(loaded, package):
        file = ws._list_file(pkg)
        if isinstance((load_yaml(plain(read(file))) or {}).get("steps"), dict):
            labels = [s.label.removeprefix("od_matrices.") for s in pkg.steps if s.stage == stage]
            above = [] if first else labels[: labels.index(label.removeprefix("od_matrices.")) + 1]
            return change(file, lambda text: add_to_stage(text, stage, flow(name), above))
    place = f"{package}.{label}" if "." in label else label  # od_matrices.trips would read as a package's
    entry = {"before" if first else "after": place}
    return change(ws.root / "project.yaml", lambda text: set_step_change(text, sid, entry))


def _copies(ws: "Workspace", package: str, name: str, source: str, folder: Path) -> list[Change]:
    """The step's files of a starter that the project does not have, as copies of its own."""
    start = next((f for s, f in _others(ws) if s == source), None)
    spec = _file_of(start, package, name) if start else None
    theirs = _read_project(start) if start else None
    if spec is None or theirs is None:
        raise EditError(f"there is no starter {source} with a step {name}")
    mine, pkg = ws._loaded().declarations.packages[package], theirs.declarations.packages[package]
    found: dict[str, Path] = {}

    def take(file: Path) -> None:
        rel = str(pkg.relative(file))
        if rel in found or mine.find(rel) is not None:
            return
        found[rel] = file
        for said in _named(_raw(file)) if file.suffix == ".yaml" else ():
            other = named_file(file, said, tuple(pkg.roots))
            if other.exists():
                take(other)

    take(spec)
    return [Change(folder / rel, None, read(file), copied_from=file) for rel, file in found.items()]


def _blank(decl: "Declarations", name: str, args: Mapping[str, Any]) -> dict[str, str]:
    """The files of a new step, by their place in the package."""
    kind, who = str(args.get("kind") or ""), str(args.get("who") or "")
    if not NAME.fullmatch(name) or keyword.iskeyword(name):
        raise EditError(f"{name!r} is not a name for a step: use small letters, digits and _, a letter first")
    if kind not in KINDS:
        raise EditError(f"there is no kind of step {kind!r}")
    if who not in decl.entities:
        raise EditError(f"the project has no table {who!r}")
    table = decl.entities[who]
    if name in table.columns or name in table.derived:
        raise EditError(f"{who} has a column {name} already; the step's choice would be a second one")
    about = f"description: {flow(str(args['says']).strip())}\n" if str(args.get("says") or "").strip() else ""
    spec, side = f"models/{name}.yaml", f"models/{name}.csv"
    if kind == "python":
        head = f"python: {name}.{name}\n{about}reads: [{who}]\nwrites: [{who}.{name}]\n"
        return {spec: head, f"{name}.py": _python(name, table, str(args.get("says") or ""))}
    head = f"as: {name}\n{about}\nmodel: {name}\n"
    if kind == "one_of_the_zones":
        return {spec: head + _zones(decl, who, args), side: _csv(["name", "index", "value"], ["size", "", "1"])}
    options = ["no", "yes"] if kind == "yes_or_no" else _options(args.get("options"))
    if kind == "shares":
        by = str(args.get("by") or "")
        codes = list(table.attrs[by].codes) if by in table.attrs else []
        if by and not codes:
            raise EditError(f"{who}.{by} has no list of codes, so there is no row to write for each")
        share = f"{1 / len(options):.6g}"
        rows = [[*([str(c)] if by else []), *([share] * len(options))] for c in codes or [""]]
        text = f"unit: {who}\nprobabilities:\n  table: {name}.csv\n  match: [{by}]\n"
        return {spec: head + text, side: _csv([*([by] if by else []), *options], *rows)}
    if kind == "yes_or_no":
        head = f'as: {{{name}: "yes"}}   # a column that is true for yes\n{about}\nmodel: {name}\n'
    text = f"unit: {who}\nalternatives: {flow(options)}\nutilities:\n- p.asc[alt]   # Constant\n"
    zeros = ["asc", "", "", "", *(["0"] * (len(options) - 1))]  # beside the first, which is the one compared with
    return {spec: head + text, side: _csv(["name", "index", "value", *options], zeros)}


def _options(given: Any) -> list[str]:
    said = given.split(",") if isinstance(given, str) else given or []
    options = [str(x).strip() for x in said if str(x).strip()]
    if len(options) < 2:
        raise EditError("a choice has two alternatives at least: write them with a comma between")
    if len(set(options)) < len(options):
        raise EditError("two of the alternatives have the same name")
    wrong = next((x for x in options if not re.fullmatch(r"\w+", x) or x in ("name", "index", "value")), None)
    if wrong:
        raise EditError(f"{wrong!r} is not a name for an alternative: use letters, digits and _")
    return options


def _zones(decl: "Declarations", who: str, args: Mapping[str, Any]) -> str:
    where, size = str(args.get("where") or "zones"), str(args.get("size") or "")
    held = decl.entities.get(where)
    if held is None or size not in held.attrs:
        raise EditError(f"say what draws people to one of the {where}: one of its columns of numbers")
    return f"chooser: {who}\nalternatives: {where}[{size} > 0]\nutility:\n- p.size * log({size})   # Size\n"


def _csv(*rows: list[str]) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue()


def _python(name: str, table: "EntityDecl", says: str) -> str:
    says = " ".join(says.split()).replace("\\", "/").replace('"', "'") or f"A column of {table.name}."
    return f'''"""{says}"""

import polars as pl


def {name}({table.name}: pl.DataFrame) -> pl.DataFrame:
    """{table.name}.{name}, for each row of {table.name}. What a step may read and write is in models/{name}.yaml."""
    return {table.name}.with_columns({name}=pl.lit(0))
'''


# ---------------------------------------------------------------------- whether one would fit
def checked(ws: "Workspace", args: Mapping[str, Any]) -> dict:
    """What check would say of the step in the run, of a project beside this one that extends it: nothing is written here."""
    from .project_view import Workspace

    loaded = ws._loaded()
    sid, made = added(ws, loaded, args)
    package = package_of(sid)
    before = {p["text"] for p in ws.project()["problems"]}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "with_it"
        for c in made[:-1]:
            file = root / c.path.relative_to(ws.root)
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(c.after or "", encoding="utf-8")
        root.mkdir(exist_ok=True)
        after = str(args.get("after") or "")
        first = next(s["label"] for s in ws.steps()["steps"])
        beside = label_in(after) or first
        entry = {"after" if after else "before": f"{package}.{beside}" if "." in beside else beside}
        text = f"name: with_it\nextends: {flow(str(ws.root))}\nsteps:\n  {sid}: {flow(entry)}\n"
        (root / "project.yaml").write_text(text, encoding="utf-8")
        other = Workspace(root)
        error = other.state().error
        found = [] if error else [p["text"] for p in other.project()["problems"] if sid in p["steps"]]
    return {"problems": [error] if error else [t for t in found if t not in before]}
