"""The validation of the base run, as the app shows it and sets it up (validation/validation.yaml, core.validate).

    state     for the Run screen: the measures with their limits, how far the comparison is, and the job that goes
    setup     the file for its page: each measure with what was observed, never what the model gives
    target    a summary as a new measure would compare it: a row for each of its values, with no model value
    areas     the columns that the shares of a summary can be told apart by
    surveys   the projects that a measure's numbers can be worked out from
    results   a saved comparison of a run, for the Results screen

Nothing here compares a run: `choicegraph validate` does. What is written is validation_edit.py's.

The page that sets the file up shows and is sent no number that the model gives, so that a limit is not set to fit it.
`target` and `setup` take from the saved run only which rows there are.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

from ..core.settings import validation
from ..core.tables import road_counts, summaries
from ..errors import ChoicegraphError, SpecError
from .calibration_results import _key_said
from .calibration_setup import _run, _value_of, for_page, from_page, light, own, what_it_is
from .plain_names import plain_name
from .target_rows import Rows
from .without_commands import in_app

if TYPE_CHECKING:
    from ..core.compare_results.results_screen import Board
    from ..core.settings.validation import Measure, Validation
    from ..core.tables.summaries import Summary
    from .households import Households
    from .project_view import Workspace, _Loaded

ZONES = "zones"  # the table of zones
MOST_ROWS = 5000  # of one measure that a page is sent
MOST_PAIRS = 5000  # counts one by one, for the dots
MOST_VALUES = 200  # of a column that shares are told apart by
_YES_NO = {"1": "yes", "0": "no", "true": "yes", "false": "no"}
SHARES = ("share_of", "bins")


def ask(ws: "Workspace", board: "Board", households: "Households", route: str, query: Mapping[str, str]) -> object:
    """The answer to GET validation/`route`."""
    if route == "going":
        return ws.validating.status()
    loaded = ws._loaded()
    match route:
        case "state":
            return state(ws, loaded, board)
        case "setup":
            return for_page(setup(ws, loaded, board))
        case "target":
            return for_page(target(ws, loaded, board, from_page(json.loads(query["summary"]))))
        case "areas":
            return areas(ws, loaded, board, query.get("table", ""), query.get("of", ""))
        case "surveys":
            return {"surveys": surveys(ws)}
        case "results":
            return for_page(results(ws, loaded, board, households, query.get("run", "")))
    return None


# ---------------------------------------------------------------------------- the file and the run
def _file(loaded: "_Loaded") -> "tuple[Path | None, Validation | None, str | None]":
    """The file, what it holds, and why it does not read."""
    path = validation.find(loaded.decl.chain)
    if path is None:
        return None, None, None
    try:
        return path, validation.read(loaded.decl.chain), None
    except ChoicegraphError as exc:
        return path, None, str(exc)


def _ready(loaded: "_Loaded", run: str) -> tuple[bool, str | None]:
    """Whether the run that is validated is there to be compared, and why one that is there cannot be."""
    from ..core import validate
    from ..core.saved import runs

    folder = runs.run_folder(loaded.decl.root, run)
    if not folder.is_dir():
        return False, None
    try:
        validate._saved(loaded.decl, validation.Validation(Path(), None, run, ()), folder)
    except ChoicegraphError as exc:
        return False, in_app(str(exc))
    return True, None


def _compared(root: Path, val: "Validation") -> dict | None:
    """The comparison that the run holds: its numbers, and whether the file or its CSVs changed since."""
    from ..core import validate
    from ..core.saved import runs

    about = _about(runs.run_folder(root, val.run))
    if about is None:
        return None
    own_ones = [m for m in about.get("measures", ()) if m["group"] != "used"]
    return {
        "inside": sum(m["inside"] for m in own_ones),
        "total": len(own_ones),
        "used": len(about.get("measures", ())) - len(own_ones),
        "cannot": len(about.get("could_not_compare", ())),
        "when": about.get("validated"),
        "stale": about.get("data_sha256") != validate.data_sha256(val),
    }


def _about(folder: Path) -> dict | None:
    from ..core.validate import OUT

    path = folder / OUT / "about.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def state(ws: "Workspace", loaded: "_Loaded", board: "Board") -> dict:
    path, val, error = _file(loaded)
    run = val.run if val else validation.BASE
    ready, why = _ready(loaded, run)
    out: dict = {
        "file": None if path is None else ws._shown(path),
        "error": error,
        "run": run,
        "has_run": ready,
        "run_problem": why,
        "measures": [],
        "compared": None,
        "going": ws.validating.status(),
    }
    if val is not None:
        uses = _uses(loaded)
        out["measures"] = [_brief(loaded, val, m, uses) for m in val.measures]
        out["compared"] = _compared(Path(ws.root), val)
    return out


def _uses(loaded: "_Loaded") -> Any:
    from ..core.validation import data_used_before

    return data_used_before.find(loaded.decl)


def _used(val: "Validation", m: "Measure", uses: Any) -> list[str]:
    """Why a measure's data count as used, [] when nothing says so."""
    from ..core.validation import data_used_before

    goal = m.goal
    named = goal.counts or goal.file
    file = None if named is None else val.file.parent / str(named)
    keys = None
    if goal.counts is not None and file is not None and file.is_file():
        try:
            by = list(road_counts.groups(file, goal.by, goal.where))
            keys = road_counts.used_rows(file, by, goal.where).filter("use")
            keys = keys.unique([road_counts.LINK, *({road_counts.PERIOD} & set(keys.columns))], maintain_order=True)
        except (ChoicegraphError, pl.exceptions.PolarsError):
            keys = None
    return data_used_before.why(uses, file, None if m.survey is None else m.survey.project, keys, m.used)


# ---------------------------------------------------------------------------- in words
_BY = re.compile(r"\b(calibration|estimation)s/([\w.-]+)")


def used_chip(why: "list[str]") -> str:
    """Why data count as used, short enough for beside a name: used by calibration work_modes. "" when they don't."""
    if not why:
        return ""
    by = list(dict.fromkeys(f"{kind} {name}" for said in why for kind, name in _BY.findall(said)))
    if by:
        return f"used by {' and '.join(by)}"
    return "marked as used" if why == ["the file says used: true"] else "used before"


def _summary(loaded: "_Loaded", m: "Measure") -> "Summary | None":
    """The summary of a measure; None for counts, and where it cannot be read."""
    goal = m.goal
    if goal.counts is not None:
        return None
    try:
        if goal.summary is not None:
            return summaries._parse(m.name, goal.summary, f"{goal.where}.summary")
    except ChoicegraphError:
        return None
    homes = [p for p in loaded.declarations.packages.values() if m.name in p.summaries]
    return homes[-1].summaries[m.name] if homes else None


def limit_words(
    *,
    thing: str,
    share: bool,
    tolerance: object,
    geh: float | None,
    rmse: float | None,
    at_least: float | None,
) -> str:
    """The limit of a measure as the app says it. thing: what a row is: a share, a total, a count or a sum of counts."""
    most = "" if at_least is None else f"at least {at_least:.0%} of the {thing}s"
    said = ""
    if geh is not None:
        said = f"GEH at most {geh:g}" + (f", for {at_least:.0%} of the {thing}s" if most else "")
    elif tolerance is not None:
        if isinstance(tolerance, str):
            far = tolerance
        elif share:
            far = f"{100 * float(tolerance):g} points"  # type: ignore[arg-type]
        else:
            far = f"{float(tolerance):g}" + (" vehicles" if thing in ("count", "sum") else "")  # type: ignore[arg-type]
        said = f"{most} within {far}" if most else f"each {thing} within {far}"
    if rmse is not None:
        of = f"RMSE at most {100 * rmse:g}% of the mean count"
        said = f"{said}, and {of}" if said else of
    return said


def _thing(counts: bool, one_by_one: bool, share: bool) -> str:
    return ("count" if one_by_one else "sum") if counts else "share" if share else "total"


def _one_by_one(by: "tuple[str, ...] | list[str] | None") -> bool:
    return by is None or road_counts.LINK in by


def _limit_of(m: "Measure", s: "Summary | None") -> str:
    counts, share = m.goal.counts is not None, s is not None and s.kind in SHARES
    return limit_words(
        thing=_thing(counts, _one_by_one(m.goal.by), share),
        share=share,
        tolerance=m.goal.tolerance,
        geh=m.geh,
        rmse=m.rmse,
        at_least=m.at_least,
    )


def _brief(loaded: "_Loaded", val: "Validation", m: "Measure", uses: Any) -> dict:
    return {
        "name": m.name,
        "said": plain_name(m.name),
        "limit": _limit_of(m, _summary(loaded, m)),
        "used": (why := _used(val, m, uses)),
        "chip": used_chip(why),
    }


def _column_said(loaded: "_Loaded", table: str, column: str) -> str:
    """A column of a table as a person reads it; one of a zone says which zone: sa4 of the home zone."""
    words = loaded.words
    if said := words.columns.get(f"{table}.{column}"):
        return said
    *links, name = column.split(".")
    if not links:
        return plain_name(name)
    if not _of_a_zone(loaded, table, column):
        return f"{plain_name(name).lower()} of the {plain_name(links[-1]).lower()}"
    place = [w for w in links[-1].split("_") if w not in ("zone", "id", "taz")]
    return f"{plain_name(name).lower()} of the {' '.join([*place, 'zone'])}"


def _of_a_zone(loaded: "_Loaded", table: str, column: str) -> bool:
    """Whether the links of a column such as person.household.home_zone.sa4 end at a zone."""
    at = table
    for part in column.split(".")[:-1]:
        at = next((link.target for link in loaded.declarations.one_links(at) if link.name == part), "")
        if at == ZONES:
            return True
    return False


def _what(loaded: "_Loaded", s: "Summary") -> str:
    """households by number of cars, for each sa4 of the home zone"""
    words, table = loaded.words, str(s.table)
    rows = words.tables.get(table) or plain_name(table).lower()
    is_it = what_it_is(s, words)
    of = str(is_it["of"] or "").lower()
    out = f"{rows} by {of}" if of else rows
    if s.by:
        out += ", for each " + " and ".join(_column_said(loaded, table, c).lower() for c in s.by)
    if s.where:
        out += f", only where {s.where}"
    return out


def _area(loaded: "_Loaded", s: "Summary") -> dict | None:
    """The one column that shares are told apart by, which a grid has down its side. zone: whether it is a zone's."""
    if s.table is None or not s.share_of or len(s.by) != 1:
        return None
    column = s.by[0]
    zone = _of_a_zone(loaded, s.table, column)
    return {"column": column, "said": _column_said(loaded, s.table, column), "zone": zone}


def _codes(loaded: "_Loaded", board: "Board", run: str, table: str | None, columns: list[str]) -> dict[str, dict]:
    """What the values of columns through links stand for; entities.yaml has them on the table that holds them."""
    through = [c for c in columns if "." in c]
    if not through or table is None or not run:
        return {}
    try:
        found = {c["name"]: c for c in board.columns(run, table)}
    except ChoicegraphError:
        return {}
    return {
        c: {str(x["value"]): str(x["label"]) for x in found[c]["codes"]}
        for c in through
        if c in found and found[c]["codes"]
    }


def _said(
    loaded: "_Loaded", s_table: str | None, groups: list[str], bins: bool, key: list[str], codes: dict
) -> list[str]:
    about = {"from": s_table, "by": groups, "bins": bins or None}
    said = _key_said(list(key), about, loaded.words, loaded)
    named = groups[:-2] if bins else groups
    for i, column in enumerate(named):
        if i >= len(said):
            continue
        if column in codes and key[i] in codes[column]:
            said[i] = codes[column][key[i]]
        elif column.split(".")[-1].startswith(("is_", "has_")):  # a yes or no that nothing names
            said[i] = _YES_NO.get(key[i].lower(), said[i])
    return said


# ---------------------------------------------------------------------------- the page that sets it up
def setup(ws: "Workspace", loaded: "_Loaded", board: "Board") -> dict:
    out = state(ws, loaded, board)
    _, val, _ = _file(loaded)
    project = light(ws, loaded)
    roads = project._road_volumes() is not None
    run = _run(board, [], out["run"])[1] if out["has_run"] else ""
    out |= {"roads": roads, "cards": [], "run_used": run, "surveys": surveys(ws), "aside": []}
    if val is None:
        return out
    uses = _uses(loaded)
    out["cards"] = [_card(ws, loaded, board, run, val, m, uses) for m in val.measures]
    out["aside"] = _aside(ws, val)
    return out


def _card(
    ws: "Workspace",
    loaded: "_Loaded",
    board: "Board",
    run: str,
    val: "Validation",
    m: "Measure",
    uses: Any,
) -> dict:
    goal = m.goal
    s = _summary(loaded, m)
    share = s is not None and s.kind in SHARES
    out: dict = {
        **_brief(loaded, val, m, uses),
        "kind": "counts" if goal.counts is not None else "shares" if share else "totals",
        "source": goal.source or "",
        "surveyed": m.survey is not None,
        "survey": None if m.survey is None else ws._shown(m.survey.project),
        "forced": m.used,
        "limits": {"tolerance": goal.tolerance, "geh": m.geh, "rmse": m.rmse, "at_least": m.at_least},
        "error": None,
        "what": "",
        "area": None,
        "columns": [],
        "rows": [],
        "more": 0,
        "counts": None,
        "file": str(goal.counts or goal.file or ""),
    }
    if goal.counts is not None:
        return out | _counted(loaded, board, run, val, m)
    if s is None:
        out["error"] = "its summary cannot be read: no package has one of this name, or it is written wrong"
        return out
    written = _written(goal) or (None if s.kind == "python" else what_it_is(s, loaded.words)["summary"])
    out |= {"what": _what(loaded, s), "summary": written, "table": s.table, "area": _area(loaded, s)}
    if s.kind == "python":
        out["what"] = f"{plain_name(m.name).lower()}, worked out by the project's own code"
    if m.survey is not None:
        return out
    file = val.file.parent / str(goal.file)
    if not file.is_file():
        out["error"] = f"no file {goal.file} beside {validation.FILE}"
        return out
    groups = [*s.by, *([s.share_of] if s.share_of else ["lo", "hi"] if s.kind == "bins" else [])]
    return out | _rows(loaded, board, run, s, Rows.read(file), groups, out)


def _written(goal: Any) -> dict | None:
    return None if goal.summary is None else dict(goal.summary)


def _rows(loaded: "_Loaded", board: "Board", run: str, s: "Summary", csv: Rows, groups: list[str], out: dict) -> dict:
    """The observed values of a measure, a row for each key of its CSV and for each that only the run has. Of the run only
    the keys: no value leaves it."""
    if s.kind == "python":
        groups = csv.groups
    missing = [g for g in groups if g not in csv.header]
    if csv.lines and missing:
        return {"error": f"{out['file']} has no column {', '.join(missing)}"}
    keys, same = _model_keys(board, run, s, groups)
    keys = _every(s, keys, [r.key(groups) for r in csv.rows], same)
    given = {same(r.key(groups)): r for r in csv.rows}
    have = {same(k) for k in keys}
    every = [*keys, *(r.key(groups) for at, r in given.items() if at not in have)]
    codes = _codes(loaded, board, run, s.table, groups)
    rows = []
    for key in every[:MOST_ROWS]:
        row = given.get(same(key))
        rows.append(
            {
                "key": row.key(groups) if row else key,
                "said": _said(loaded, s.table, groups, s.kind == "bins", key, codes),
                "observed": row.cells.get("target", "") if row else "",
                "use": row.cells.get("use", "") if row else "",
            }
        )
    return {"columns": groups, "rows": rows, "more": max(0, len(every) - MOST_ROWS)}


def _every(s: "Summary", keys: list[list[str]], more: list[list[str]], same: Any) -> list[list[str]]:
    """Of shares within groups, a row for each value in each group, also one that the run has nobody of: what was
    observed there is compared with none. The order is that of the run's rows."""
    if not s.share_of or not s.by or not keys:
        return keys
    first = keys[0][:-1]  # each value once, as the run writes it where it has it
    values = list({same([*first, key[-1]]): key[-1] for key in [*more, *keys]}.values())
    have = {same(key) for key in keys}
    out: list[list[str]] = []
    for head in {tuple(key[:-1]): None for key in keys}:
        mine = {key[-1]: key for key in keys if tuple(key[:-1]) == head}
        for value in values:
            if value in mine:
                out.append(mine[value])
            elif same([*head, value]) not in have:
                out.append([*head, value])
    return out


def _model_keys(board: "Board", run: str, s: "Summary", groups: list[str]):
    """The keys that the run has of a summary, and how two ways to write one key are told to be the same."""
    keys: list[list[str]] = []
    same = lambda key: "\0".join(key)
    if run:
        try:
            has = own(board, run, s, _value_of(s), groups)
        except (ChoicegraphError, pl.exceptions.PolarsError):
            return keys, same
        keys = has.keys
        if len(has.groups) == len(groups):
            same = has.at
    return keys, same


def _counted(loaded: "_Loaded", board: "Board", run: str, val: "Validation", m: "Measure") -> dict:
    """What there is to say of a file of counts without a volume of the model: how many, how they are added up, and how
    many are on a link that no road of the run is."""
    goal = m.goal
    file = val.file.parent / str(goal.counts)
    try:
        by = road_counts.groups(file, goal.by, goal.where)
        counts = road_counts.read(file, goal.where)
    except ChoicegraphError as exc:
        return {"error": str(exc), "what": "traffic counts"}
    one = _one_by_one(goal.by)
    n = counts.filter("use").height
    added = [c for c in by if c != road_counts.LINK]
    what = (
        f"{n:,} traffic count{'' if n == 1 else 's'}, one by one"
        if one
        else f"{n:,} traffic count{'' if n == 1 else 's'}, added up by {' and '.join(added) or 'nothing'}"
    )
    unmatched = None
    if run:
        links = _links(loaded, board, run)
        if links is not None:
            unmatched = counts.filter("use", ~pl.col(road_counts.LINK).is_in(links.implode())).height
    return {"what": what, "counts": {"n": n, "unmatched": unmatched, "one_by_one": one, "by": list(by)}}


def _links(loaded: "_Loaded", board: "Board", run: str) -> pl.Series | None:
    """The links that the run put traffic on, None where that cannot be told."""
    from ..core.saved import runs
    from ..core.validate import _saved

    try:
        folder = runs.run_folder(loaded.decl.root, run)
        saved = _saved(loaded.decl, validation.Validation(Path(), None, run, ()), folder)
        return saved[0].volumes[road_counts.LINK].cast(pl.Int64).unique()
    except (ChoicegraphError, pl.exceptions.PolarsError, OSError):
        return None


# ---------------------------------------------------------------------------- a new one
def target(ws: "Workspace", loaded: "_Loaded", board: "Board", raw: Mapping) -> dict:
    """A summary (as summaries.yaml writes one) with a row for each of its values in the base run, and no value."""
    s = summaries._parse("measure", dict(raw), "the measure")
    if s.kind == "python":
        raise SpecError("a Python summary goes in models/summaries.yaml, beside its code")
    _, val, _ = _file(loaded)
    run = _run(board, [], val.run if val else validation.BASE)[1]
    if not run:
        raise SpecError("no saved run says which rows there are; run the base first")
    groups = [*s.by, *([s.share_of] if s.share_of else ["lo", "hi"] if s.kind == "bins" else [])]
    has = own(board, run, s, _value_of(s), groups)
    keys = _every(s, has.keys, [], has.at)
    codes = _codes(loaded, board, run, s.table, has.groups)
    return {
        "summary": what_it_is(s, loaded.words)["summary"],
        "what": _what(loaded, s),
        "share": s.kind in SHARES,
        "table": s.table,
        "share_of": s.share_of,
        "columns": has.groups,
        "area": _area(loaded, s),
        "rows": [
            {"key": k, "said": _said(loaded, s.table, has.groups, s.kind == "bins", k, codes)} for k in keys[:MOST_ROWS]
        ],
        "more": max(0, len(keys) - MOST_ROWS),
    }


def areas(ws: "Workspace", loaded: "_Loaded", board: "Board", table: str, of: str) -> dict:
    """The columns that the shares of a summary can be told apart by: those of the table, and of the zones that its links
    lead to, as a tour's person's household has a home zone. Those with 2 to MOST_VALUES different values in the base run,
    and of a zone first."""
    _, val, _ = _file(loaded)
    run = _run(board, [], val.run if val else validation.BASE)[1]
    entity = loaded.declarations.entities.get(table)
    if not run or entity is None:
        return {"areas": []}
    these: dict[str, dict] = {}
    for path, at in [("", table), *_through(loaded, table)]:
        found = [
            c
            for c in board.columns(run, at)
            if not c["more"] and not c.get("unit") and not c.get("cannot") and c["name"] not in (entity.key, of)
        ]
        if path:  # of a table that a link leads to, only what is of its zones
            found = [c for c in found if c["group"] == "areas"]
        counts = board.distinct(run, at, [c["name"] for c in found])
        for c in found:
            column = f"{path}{c['name']}"
            if column not in these and 2 <= counts.get(c["name"], 0) <= MOST_VALUES:
                zone = c["group"] == "areas"
                said = _column_said(loaded, table, column)
                these[column] = {"column": column, "said": said, "values": counts[c["name"]], "zone": zone}
    # an area is most often a column of the home zone, so those come first
    return {"areas": sorted(these.values(), key=lambda a: (not a["zone"], "home_zone." not in a["column"]))}


def _through(loaded: "_Loaded", table: str) -> list[tuple[str, str]]:
    """The tables that the links of `table` lead to, and those theirs lead to, each with the links that reach it:
    ("person.household.", "households"). Zones are reached as columns of the table that has the link."""
    out: list[tuple[str, str]] = []
    todo, seen = [("", table)], {table, ZONES}
    while todo:
        path, at = todo.pop(0)
        for link in loaded.declarations.one_links(at):
            if link.target not in seen and link.target in loaded.declarations.entities:
                seen.add(link.target)
                todo.append((f"{path}{link.name}.", link.target))
                out.append(todo[-1])
    return out


def _aside(ws: "Workspace", val: "Validation") -> list[dict]:
    """The surveys that measures are worked out from, each with the share of its homes that it keeps aside."""
    from ..core.validation import data_used_before

    here = Path(ws.root).resolve() / validation.FOLDER
    out = []
    for folder in dict.fromkeys(m.survey.project for m in val.measures if m.survey is not None):
        part = data_used_before.kept_by(folder)
        value = None
        if part is not None:
            simple = Fraction(part).limit_denominator(20)
            exact = abs(float(simple) - part) < 1e-9
            value = f"{simple.numerator}/{simple.denominator}" if exact else f"{part:.0%}"
        out.append({"path": _way(folder, here), "said": folder.name, "value": value})
    return out


def surveys(ws: "Workspace") -> list[dict]:
    """The projects beside or inside this one: {path, said}, path as the validation file writes it."""
    root = Path(ws.root).resolve()
    here = root / validation.FOLDER
    found = [*root.glob("*/project.yaml"), *root.parent.glob("*/project.yaml")]
    out = []
    for file in sorted(set(found)):
        folder = file.parent.resolve()
        if folder != root:
            out.append({"path": _way(folder, here), "said": folder.name})
    return out[:20]


def _way(folder: Path, start: Path) -> str:
    from .settings_folders import way

    return way(folder, start)


# ---------------------------------------------------------------------------- a saved comparison
def results(ws: "Workspace", loaded: "_Loaded", board: "Board", households: "Households", run: str) -> dict:
    """What `choicegraph validate` found of a saved run, with its keys in words."""
    from ..core import validate
    from ..core.saved import runs
    from .one_run_results import saved_folder

    folder = saved_folder(Path(ws.root), run or validation.BASE)
    about = _about(folder)
    if about is None or "measures" not in about:
        raise SpecError(f"{run} has not been compared with the observed data")
    out_folder = folder / validate.OUT
    rows = pl.read_csv(out_folder / "rows.csv", infer_schema=False) if about["measures"] else pl.DataFrame()
    pairs_file = out_folder / "pairs.csv"
    pairs = pl.read_csv(pairs_file, infer_schema=False) if pairs_file.is_file() else None
    _, val, _ = _file(loaded)
    stale = val is None or about.get("data_sha256") != validate.data_sha256(val)
    finished = runs.read(folder).get("started") if (folder / "run.json").is_file() else None
    measures = [_found(loaded, board, run, m, rows, pairs) for m in about["measures"]]
    roads = _on_the_map(loaded, board, households, val, run, about["measures"], measures)
    return {
        "run": run,
        "when": about.get("validated"),
        "started": finished,
        "stale": stale,
        "warnings": [in_app(w) for w in about.get("warnings", ())],
        "cannot": [{**c, "said": plain_name(c["measure"])} for c in about.get("could_not_compare", ())],
        "measures": measures,
        "roads": roads,
    }


# ---------------------------------------------------------------------------- on a map
def _on_the_map(
    loaded: "_Loaded",
    board: "Board",
    households: "Households",
    val: "Validation | None",
    run: str,
    about: list[dict],
    found: list[dict],
) -> bool:
    """What the maps of the results need beside the rows: to a measure by area of a zone, the area of each zone, and to
    a row of counts, its links. Returns whether the roads of the run can be drawn. A run that cannot be drawn has
    neither, and the page offers no map."""
    roads = False
    for m, out in zip(about, found, strict=True):
        try:
            if out["kind"] == "counts":
                if not roads:
                    roads = _nodes_are_placed(households, run)
                if roads and val is not None:
                    _links_of_rows(val, m["name"], m["keys"], out["rows"])
            elif m["kind"] == "share_of" and m["table"] and len(m["keys"]) == 2:
                areas_ = _areas_of_zones(loaded, board, households, run, m["table"], m["keys"][0])
                if areas_ is not None:
                    out["map"] = areas_
        except (ChoicegraphError, OSError, pl.exceptions.PolarsError):
            continue  # the table says the same
    return roads


def _nodes_are_placed(households: "Households", run: str) -> bool:
    from ..core.explain import network_nodes

    network_nodes.onto(*households.ground(run))  # raises where nothing says where the roads are
    return True


def _links_of_rows(val: "Validation", name: str, keys: list[str], rows: list[dict]) -> None:
    """`links` of each row of counts: its own, or those whose counts were added up to it."""
    if road_counts.LINK in keys:
        at = keys.index(road_counts.LINK)
        for row in rows:
            row["links"] = [int(row["key"][at])]
        return
    goal = next(m.goal for m in val.measures if m.name == name)
    counts = road_counts.used_rows(val.file.parent / str(goal.counts), keys, goal.where).filter("use")
    each = counts.select(*(pl.col(k).cast(pl.String).fill_null("") for k in keys), road_counts.LINK)
    links: dict[tuple, list[int]] = {}
    for *key, link in each.iter_rows():
        links.setdefault(tuple(key), []).append(link)
    for row in rows:
        row["links"] = sorted(set(links.get(tuple(row["key"]), [])))


def _zone_column(loaded: "_Loaded", table: str, column: str) -> str | None:
    """Of a column such as person.household.home_zone.sa4, what it is of the zone: "sa4", "" for the zone itself
    (home_zone), None where it is not of a zone."""
    *links, last = column.split(".")
    at, zone = table, False
    for part in links:
        at = next((link.target for link in loaded.declarations.one_links(at) if link.name == part), "")
        zone = zone or at == ZONES
    if any(link.name == last and link.target == ZONES for link in loaded.declarations.one_links(at)):
        return ""
    return last if zone and at == ZONES else None


def _areas_of_zones(
    loaded: "_Loaded", board: "Board", households: "Households", run: str, table: str, column: str
) -> dict | None:
    """The area of each zone of the run, for a map of shares by area: `keys` are the areas, as the rows have them, and
    `names` what they are called; `zones` the zones, and `area` the place in `keys` of each one's (-1: none)."""
    attribute = _zone_column(loaded, table, column)
    if attribute is None:
        return None
    places, _ = households.ground(run)
    if places.x is None or places.y is None:
        return None
    if attribute:
        opened = households.opened(run).run
        stored = None if opened.tables.zones is None else opened.columns.stored(opened.tables.zones, attribute)
        if stored is None:
            return None
        values = stored.cast(pl.String).fill_null("").to_list()
    else:
        values = [str(zone) for zone in places.ids]
    keys = sorted({v for v in values if v}, key=lambda v: (_number(v) is None, _number(v) or 0, v))
    index = {key: i for i, key in enumerate(keys)}
    if attribute:
        codes = _codes(loaded, board, run, table, [column])
        names = [_said(loaded, table, [column], False, [k], codes)[0] for k in keys]
    else:
        called = dict(zip((str(z) for z in places.ids), places.names, strict=False))
        names = [called.get(k) or f"Zone {k}" for k in keys]
    return {"keys": keys, "names": names, "zones": places.ids, "area": [index.get(v, -1) for v in values]}


_NUMBERS = ("model", "observed", "gap", "tolerance", "geh", "ratio", "rest", "n", "noise")


def _number(text: str | None) -> float | None:
    try:
        x = float(text) if text not in (None, "") else None
    except ValueError:
        return None
    return x if x is not None and x == x and abs(x) != float("inf") else None


def _found(
    loaded: "_Loaded", board: "Board", run: str, m: dict, rows: pl.DataFrame, pairs: pl.DataFrame | None
) -> dict:
    name, kind, keys, table = m["name"], m["kind"], m["keys"], m["table"]
    counts, share = kind == "counts", kind in SHARES
    one = _one_by_one(keys) if counts else False
    mine = rows.filter(pl.col("measure") == name) if rows.height else rows
    codes = _codes(loaded, board, run, table, keys)
    shown = []
    for r in mine.head(MOST_ROWS).iter_rows(named=True):
        key = json.loads(r["key"])
        shown.append(
            {
                "key": key,
                "said": _said(loaded, table, keys, kind == "bins", key, codes),
                **{c: _number(r.get(c)) for c in _NUMBERS},
                "inside": None if r["inside"] in (None, "") else r["inside"] == "true",
                "use": r["use"] == "true",
            }
        )
    area = None
    if table is not None and len(keys) == 2 and kind == "share_of":
        zone = _of_a_zone(loaded, table, keys[0])
        area = {"column": keys[0], "said": _column_said(loaded, table, keys[0]), "zone": zone}
    if counts:
        heads = ["Road" if k == road_counts.LINK else plain_name(k) for k in keys]
    elif kind == "bins":
        heads = [*(_column_said(loaded, table, k) if table else plain_name(k) for k in keys[:-2]), "Range"]
    else:
        heads = [_column_said(loaded, table, k) if table else plain_name(k) for k in keys]
    out = {
        **{k: m[k] for k in ("name", "group", "inside", "gap_in_limits", "source", "used_because", "rows_inside")},
        "chip": used_chip(m["used_because"]),
        "apart": m.get("apart_in_limits"),  # of homes kept aside: how far the rest of the survey is from them
        "heads": [h[0].upper() + h[1:] if h else h for h in heads],
        "said": plain_name(name),
        "kind": "counts" if counts else "shares" if share else "totals",
        "counted": kind == "count",  # its values are how many, not a sum or a mean
        "rows_used": m["rows"],
        "limit": limit_words(
            thing=_thing(counts, one, share),
            share=share,
            tolerance=m["tolerance"],
            geh=m["geh"],
            rmse=m["rmse_limit"],
            at_least=m["at_least"],
        ),
        "limits": {k: m[k] for k in ("tolerance", "geh", "rmse_limit", "at_least")},
        "rmse": m["rmse"],
        "columns": keys,
        "one_by_one": one,
        "area": area,
        "rows": shown,
        "more": max(0, mine.height - MOST_ROWS),
        "pairs": None,
    }
    if counts and pairs is not None:
        of = pairs.filter(pl.col("measure") == name)
        out["pairs"] = [
            {
                "link": r["link_id"],
                "period": r["period"] or "day",
                "observed": _number(r["observed"]),
                "model": _number(r["model"]),
            }
            for r in of.head(MOST_PAIRS).iter_rows(named=True)
        ]
        out["pairs_more"] = max(0, of.height - MOST_PAIRS)
    return out
