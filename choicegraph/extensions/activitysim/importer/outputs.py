"""What an imported project writes at the end of its run: ActivitySim's final tables, its trip matrices and the
summaries `choicegraph compare` reads.

The last steps of the package are made here, from three places: settings.yaml's `output_tables:` names the tables,
write_trip_matrices.yaml and its preprocessor the matrices, and the MTC starter's summaries.yaml the summaries, of which
the project keeps those whose columns it has.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from importlib import resources
from pathlib import Path
from typing import Any

import polars as pl
import yaml

from choicegraph.core.outputs import column_of, logsum_of, parse_tables, path_of, problems_of
from choicegraph.core.project_decl import ProjectDecl
from choicegraph.core.summaries import Summary, parse_summaries
from choicegraph.spec import SpecError

from .configs import Configs, load_yaml_file
from .report import ModelLine, Report
from .tables import TABLES, Tables

TABLES_FILE = "write_tables.yaml"
MATRICES_FILE = "trip_matrices.yaml"
SUMMARIES_FILE = "summaries.yaml"
STEPS = ("write_trip_matrices", "write_tables", "summarize")  # ActivitySim's names for what is made here
STARTER = "projects/mtc/packages/activitysim/models"
ZONES = "zones"
# ActivitySim's tables that a choicegraph run keeps in another form
ELSEWHERE = {"checkpoints": "the run folder's steps.csv lists the steps"}

# ((trips.trip_mode == 'X') & is_am & ~trips.outbound) * tour_participants / OCC_SHARED2
_MATRIX = re.compile(
    r"\(\s*\(\s*trips\.trip_mode\s*(?:==\s*(?P<one>'[^']*'|\"[^\"]*\")|\.isin\(\s*\[(?P<many>[^\]]*)\]\s*\))\s*\)"
    r"\s*&\s*is_(?P<period>\w+)(?:\s*&\s*(?P<back>~?)\s*trips\.outbound)?\s*\)"
    r"\s*\*\s*tour_participants(?:\s*/\s*(?P<people>\w+))?"
)
_PARTICIPANTS = re.compile(r"trips\.tour_id\.map\(\s*tours\.number_of_participants\s*\)")
PERIOD = "depart_period"
TRIP_COLUMNS = {  # what the matrices and the summaries read of a trip's tour
    "number_of_participants": "tour.number_of_participants",
    "tour_mode": "tour.tour_mode",
    "inbound": "not outbound",
}


class _Skip(Exception):
    """Why an output is not made: a line of the report."""


def add_outputs(out: Path, cfgs: Configs, settings: dict, tables: Tables, written: dict, report: Report) -> None:
    """The steps that write the run's outputs, at the end of the package's list, with the files they read."""
    package = out / "packages" / "activitysim"
    asked = {m for m in settings.get("models") or [] if m in STEPS}
    try:
        _trip_columns(package, cfgs)
        ProjectDecl.load(out).declarations()
    except SpecError as exc:
        why = f"not made: the project does not load yet ({exc})"
        report.outputs.append(why)
        report.models += [ModelLine(m, "", 0, 0, why) for m in STEPS if m in asked]
        return
    made: list[tuple[str, str, list[dict]]] = []  # ActivitySim's name, what the report says, its steps
    makers: list[tuple[str, bool, Callable[[], tuple[str, list[dict]]]]] = [
        ("write_trip_matrices", "write_trip_matrices" in asked, lambda: _matrices(package, cfgs, report)),
        (
            "write_tables",
            bool(settings.get("output_tables")) or "write_tables" in asked,
            lambda: _tables(out, settings, tables, written, report),
        ),
        ("summarize", True, lambda: _summaries(out, "summarize" in asked)),
    ]
    for asim, wanted, make in makers:
        if not wanted:
            continue
        try:
            said, steps = make()
        except _Skip as exc:
            report.outputs.append(f"{asim}: not made: {exc}")
            if asim in asked:
                report.models.append(ModelLine(asim, "", 0, 0, f"not made: {exc}"))
            continue
        made.append((asim, said, steps))
        report.outputs.append(said)
        if asim in asked:
            report.models.append(ModelLine(asim, steps[-1]["use"] if steps else "models/summaries.yaml", 0, 0, said))
    steps = [s for _, _, group in made for s in group]
    if steps:
        steps[0] = {"stage": "outputs", **steps[0]}
        with (package / "package.yaml").open("a") as f:  # steps: is the file's last key
            f.write(yaml.dump(steps, sort_keys=False, width=110))


def _shipped(name: str) -> dict:
    """A file of the MTC starter's models, whose columns are named as ActivitySim names them."""
    return yaml.safe_load(
        resources.files("choicegraph.extensions.activitysim").joinpath(f"{STARTER}/{name}").read_text()
    )


def _dump(path: Path, comment: str, body: Any) -> None:
    path.write_text(comment + yaml.dump(body, sort_keys=False, width=110, default_flow_style=None))


def _known(decl, table: str) -> set[str]:
    e = decl.entities[table]
    return set(e.columns) | set(e.derived) | {link.name for link in decl.one_links(table)}


# ===================================================================== a trip's columns
def _trip_columns(package: Path, cfgs: Configs) -> None:
    """The derived columns of trips the outputs read, added to entities.yaml where the import made none of that name:
    the period a trip leaves in, by the hours of write_trip_matrices.yaml, and two of its tour's columns."""
    path = package / "entities.yaml"
    text = path.read_text()
    body = yaml.safe_load(text)
    entities = body["entities"]
    trips = entities.setdefault("trips", {"key": "trip_id"})
    have = set(trips.get("attrs") or []) | set(trips.get("derived") or {})
    add = {c: e for c, e in TRIP_COLUMNS.items() if c not in have}
    if PERIOD not in have and (periods := _periods(cfgs)):
        add[PERIOD] = _period_of(periods)
    trips["derived"] = {**(trips.get("derived") or {}), **add}
    comment = "".join(line for line in text.splitlines(keepends=True) if line.startswith("#"))
    path.write_text(comment + yaml.dump(body, sort_keys=False, width=110))


def _config(cfgs: Configs) -> dict:
    found = cfgs.path("write_trip_matrices", (".yaml",))
    return load_yaml_file(found) if found else {}


def _periods(cfgs: Configs) -> dict[str, tuple[int, int]]:
    """write_trip_matrices.yaml's time_periods: the first and last hour of each."""
    given = (_config(cfgs).get("CONSTANTS") or {}).get("time_periods") or {}
    try:
        return {str(p): (int(h["first_hour"]), int(h["last_hour"])) for p, h in given.items()}
    except (KeyError, TypeError, ValueError):
        return {}


def _period_of(periods: dict[str, tuple[int, int]]) -> str:
    """The period of a trip's departure hour. The period that runs over midnight (19 to 2), or else the last one, is
    what is left when no other holds the hour."""
    rest = next((p for p, (first, last) in periods.items() if first > last), list(periods)[-1])
    expr = repr(rest)
    for p, (first, last) in reversed(periods.items()):
        if p != rest:
            expr = f"where(depart >= {first} and depart <= {last}, {p!r}, {expr})"
    return expr


# ===================================================================== the trip matrices
def _matrices(package: Path, cfgs: Configs, report: Report) -> tuple[str, list[dict]]:
    config = _config(cfgs)
    periods = _periods(cfgs)
    if not config.get("MATRICES") or not periods:
        raise _Skip("write_trip_matrices.yaml has no MATRICES or no time_periods")
    fields = _fields(cfgs, config, periods, report)
    classes: dict[str, dict] = {}
    files: dict[str, dict[str, dict[str, str]]] = {}  # the file's name with {period} -> period -> {table: class}
    text: dict[str, dict[str, str]] = {}  # ... -> period -> how the name spells it
    suffixed = True
    for entry in config["MATRICES"]:
        file, held = str(entry["file_name"]), {}
        for t in entry.get("tables") or []:
            field = fields.get(str(t["data_field"]))
            if field is None:
                report.outputs.append(f"write_trip_matrices: {file} leaves out {t['name']}, which was not converted")
                continue
            period, body = field
            cls = _without(str(t["data_field"]), period)
            if classes.setdefault(cls, body) != body:
                raise _Skip(f"{cls} is not made the same way in every period")
            held[str(t["name"])] = (period, cls)
        found = {p for p, _ in held.values()}
        if not held:
            continue
        if len(found) != 1:
            raise _Skip(f"{file} holds more than one period")
        (period,) = found
        spelt = re.search(rf"(?<![A-Za-z]){re.escape(period)}(?![A-Za-z])", file, re.I)
        if spelt is None:
            raise _Skip(f"{file} does not have its period ({period}) in its name")
        name = f"{file[: spelt.start()]}{{period}}{file[spelt.end() :]}"
        suffixed = suffixed and all(t.endswith(f"_{period}") for t in held)
        files.setdefault(name, {})[period] = {t: c for t, (_, c) in held.items()}
        text.setdefault(name, {})[period] = spelt.group()
    if not files:
        raise _Skip("no matrix of write_trip_matrices.yaml was converted")
    used = [p for p in periods if any(p in by for by in files.values())]
    spellings = {p: {by[p] for by in text.values() if p in by} for p in used}
    if any(len(s) != 1 for s in spellings.values()) or any(set(by) != set(used) for by in files.values()):
        raise _Skip("its files are not the same for every period")
    named = "{table}_{period}" if suffixed else "{table}"
    groups: dict[str, dict[str, str]] = {}
    for name, by in files.items():
        alike = [{(_without(t, p) if suffixed else t): c for t, c in held.items()} for p, held in by.items()]
        if any(one != alike[0] for one in alike):
            raise _Skip(f"{name} does not hold the same matrices in every period")
        groups[name] = alike[0]
    _dump(
        package / "models" / MATRICES_FILE,
        "# One class a matrix, as write_trip_matrices.yaml and its preprocessor make them: counting people, or vehicles where\n"
        "# occupancy (people per vehicle) is given.\n",
        {"classes": classes},
    )
    spell = {p: next(iter(spellings[p])) for p in used}
    with_: dict[str, Any] = {"matrices": "trip_matrices"}
    if len(groups) == 1 and all(t == c for t, c in next(iter(groups.values())).items()):
        (name,) = groups
        with_["files"] = {p: name.format(period=spell[p]) for p in used}
    else:
        with_["tables"] = groups
        with_["periods"] = used if all(p == s for p, s in spell.items()) else spell
    if not suffixed:
        with_["named"] = named
    steps: list[dict] = [
        {
            "od_matrices": {
                "name": "trip_matrices",
                "from": "trips",
                "mode_column": "trip_mode",
                "weight": "number_of_participants",
                "origin": "origin",
                "destination": "destination",
                "period": PERIOD,
                "classes": f"models/{MATRICES_FILE}#classes",
            }
        },
        {"use": "activitysim.write_trip_matrices", "with": with_},
    ]
    count = len(groups) * len(used)
    return f"write_trip_matrices: {count} files of trip matrices, {len(classes)} matrices for each period", steps


def _without(name: str, period: str) -> str:
    return re.sub(rf"_{re.escape(period)}$", "", name, flags=re.I)


def _fields(cfgs: Configs, config: dict, periods: dict, report: Report) -> dict[str, tuple[str, dict]]:
    """Each matrix column of the preprocessor: its period, and the class of trips it counts."""
    spec = str((config.get("preprocessor") or {}).get("SPEC") or "write_trip_matrices_annotate_trips_preprocessor")
    path = cfgs.path(spec)
    if path is None:
        raise _Skip(f"{spec}.csv not found")
    try:
        rows = pl.read_csv(path, comment_prefix="#", infer_schema=False).select("Target", "Expression")
    except pl.exceptions.PolarsError as exc:
        raise _Skip(f"{path.name} is not a table with Target and Expression ({exc})") from None
    wanted = {str(t["data_field"]) for e in config["MATRICES"] for t in e.get("tables") or []}
    constants = config.get("CONSTANTS") or {}
    labels = {p.lower(): p for p in periods}
    counted = False
    out: dict[str, tuple[str, dict]] = {}
    for target, expr in rows.iter_rows():
        target, expr = (target or "").strip(), (expr or "").strip()
        if target == "tour_participants":
            counted = _PARTICIPANTS.fullmatch(expr) is not None
        if target not in wanted:
            continue
        m = _MATRIX.fullmatch(expr)
        period = labels.get(m["period"].lower()) if m else None
        people = constants.get(m["people"]) if m and m["people"] else None
        if m is None or period is None or (m["people"] and not isinstance(people, (int, float))):
            report.outputs.append(f"write_trip_matrices: {target} was not converted: `{expr}`")
            continue
        modes = [x.strip().strip("'\"") for x in (m["one"] or m["many"]).split(",") if x.strip()]
        body: dict[str, Any] = {"modes": modes}
        if m["back"] is not None:
            body["where"] = "inbound" if m["back"] else "outbound"
        if people:
            body["occupancy"] = {mode: people for mode in modes}
        out[target] = (period, body)
    if not counted:
        raise _Skip("its preprocessor does not weight a trip by its tour's number_of_participants")
    return out


# ===================================================================== the final tables
def _tables(out: Path, settings: dict, tables: Tables, written: dict, report: Report) -> tuple[str, list[dict]]:
    given = settings.get("output_tables") or {}
    names: list[str] = []
    for t in given.get("tables") or []:
        names.append(str(t.get("tablename") if isinstance(t, dict) else t))
    shipped = _shipped(TABLES_FILE)
    decl = ProjectDecl.load(out).declarations()
    models = {str(s.label) for p in decl.packages.values() for s in p.steps if s.kind == "model"}
    if given.get("action") == "skip" or not names:  # every table but these
        names = [n for n in shipped if n not in names]
    own = yaml.safe_load((out / "packages/activitysim/entities.yaml").read_text())["entities"]
    prefix = str(given.get("prefix", "final_"))
    made = sorted({*tables.attached.get(ZONES, ()), *written.get(ZONES, [])})  # what the run writes on the zones
    body: dict[str, dict] = {}
    for name in names:
        entity = TABLES.get(name, ZONES if name == "accessibility" else name)
        if entity not in decl.entities:
            why = ELSEWHERE.get(name, "the project has no such table")
            report.outputs.append(f"write_tables: {name} is not written: {why}")
            continue
        entry: dict[str, Any] = {"table": entity} if entity != name else {}
        known = _known(decl, entity)
        columns = [c for c in (shipped.get(name) or {}).get("columns") or [] if _has(c, entity, decl, known, models)]
        key = decl.entities[entity].key
        if key not in columns:
            columns.insert(0, key)
        listed = {c if isinstance(c, str) else next(iter(c)) for c in columns}
        mine = own.get(entity) or {}
        helpers = {*tables.agg_derived.get(entity, ()), *((PERIOD, *TRIP_COLUMNS) if entity == "trips" else ())}
        helpers |= {c for c in mine.get("derived") or () if c.startswith("n_")}  # the import's own names for counts
        rest = [c for c in (*(mine.get("attrs") or ()), *(mine.get("derived") or ())) if c not in {*listed, *helpers}]
        if name == "accessibility":
            if not made:
                report.outputs.append("write_tables: accessibility is not written: no step makes it")
                continue
            order = [c for c in shipped[name]["columns"] if c in made]
            columns, rest = [key, *order, *(c for c in made if c not in order)], []
        elif name == "land_use":  # the zones without what the run writes on them, which is the table above
            columns, rest = [c for c in columns if c not in made], [c for c in rest if c not in made]
        entry |= {"file": f"{prefix}{name}", "columns": [*columns, *rest], "only": True}
        body[name] = entry
    if not body:
        raise _Skip("settings.yaml's output_tables names no table of the project")
    _dump(
        out / "packages/activitysim/models" / TABLES_FILE,
        "# settings.yaml's output_tables, in ActivitySim's column names. A link is written as <link>_id. Without only: true a\n"
        "# table has every other column too, such as the counts the import made for the models' terms.\n",
        body,
    )
    step: dict[str, Any] = {"use": "activitysim.write_tables"}
    form = "csv" if given.get("file_type") == "csv" else "parquet"
    if form == "csv":
        step["with"] = {"format": form}
    return f"write_tables: {', '.join(e['file'] for e in body.values())}, as {form} files", [step]


def _has(column: str | dict, entity: str, decl, known: set[str], models: set[str]) -> bool:
    """Whether the project can write this column of the starter's file."""
    what = column if isinstance(column, str) else next(iter(column.values()))
    if logsum_of(what) or path_of(what):
        one = parse_tables({entity: {"columns": [column]}}, "")
        return not problems_of(one, decl, lambda _: known, models)
    return column_of(what) in known


# ===================================================================== the summaries
def _summaries(out: Path, asked: bool) -> tuple[str, list[dict]]:
    """The starter's summaries that read only what this project has."""
    decl = ProjectDecl.load(out).declarations()
    shipped = _shipped(SUMMARIES_FILE)["summaries"]
    parsed: dict[str, Summary] = parse_summaries({"summaries": shipped}, SUMMARIES_FILE)
    kept = {}
    for name, s in parsed.items():
        if s.kind != "python" and s.table in decl.entities:
            known = _known(decl, s.table)
            if all(c in known for c in s.columns()):
                kept[name] = shipped[name]
    if not kept:
        raise _Skip("no summary of the MTC starter fits the project's columns")
    lines = "".join(
        f"  {name}: {yaml.dump(body, sort_keys=False, width=1000, default_flow_style=True).strip()}\n"
        for name, body in kept.items()
    )
    (out / "packages/activitysim/models" / SUMMARIES_FILE).write_text(
        "# Written to the run's summaries folder, one CSV each; `choicegraph compare` sets two runs' side by side.\n"
        f"summaries:\n{lines}"
    )
    left = "; summarize.csv is not converted" if asked else ""
    return f"summaries: {', '.join(kept)} (those of the MTC starter whose columns the project has{left})", []
