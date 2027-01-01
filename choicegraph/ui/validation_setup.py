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
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

from ..core.settings import validation
from ..core.tables import road_counts, summaries
from ..errors import ChoicegraphError, SpecError
from .calibration import _key_said
from .calibration_setup import _run, _value_of, for_page, from_page, light, own, what_it_is
from .target_rows import Rows
from .words import plain_name

if TYPE_CHECKING:
    from ..core.dashboard.board import Board
    from ..core.settings.validation import Measure, Validation
    from ..core.tables.summaries import Summary
    from .workspace import Workspace, _Loaded

ZONES = "zones"  # the table of zones
MOST_ROWS = 5000  # of one measure that a page is sent
MOST_PAIRS = 5000  # counts one by one, for the dots
MOST_VALUES = 200  # of a column that shares are told apart by
SHARES = ("share_of", "bins")


def ask(ws: "Workspace", board: "Board", route: str, query: Mapping[str, str]) -> object:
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
            return for_page(results(ws, loaded, board, query.get("run", "")))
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
        return False, str(exc)
    return True, None


def _compared(root: Path, val: "Validation") -> dict | None:
    """The comparison that the run holds: its numbers, and whether the file or its CSVs changed since."""
    from ..core import validate
    from ..core.saved import runs

    about = _about(runs.run_folder(root, val.run))
    if about is None:
        return None
    own_ones = [m for m in about.get("measures", ()) if m["group"] == "independent"]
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
    from ..core.validation import used

    return used.find(loaded.decl)


def _used(val: "Validation", m: "Measure", uses: Any) -> list[str]:
    """Why a measure's data count as used, [] when nothing says so."""
    from ..core.validation import used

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
    return used.why(uses, file, None if m.survey is None else m.survey.project, keys, m.used)


# ---------------------------------------------------------------------------- in words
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
        "used": _used(val, m, uses),
    }


def _column_said(loaded: "_Loaded", table: str, column: str) -> str:
    """A column of a table as a person reads it; one through a link says of which zone: sa4 of the home zone."""
    words = loaded.words
    if said := words.columns.get(f"{table}.{column}"):
        return said
    link, dot, rest = column.partition(".")
    if not dot:
        return plain_name(column)
    place = [w for w in link.split("_") if w not in ("zone", "id", "taz")]
    return f"{plain_name(rest).lower()} of the {' '.join([*place, 'zone'])}"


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
    """The column that the rows are told apart by, when it is one column of a zone."""
    if s.table is None or len(s.by) != 1:
        return None
    column = s.by[0]
    if column.partition(".")[0] not in _zone_links(loaded, s.table):
        return None
    return {"column": column, "said": _column_said(loaded, s.table, column)}


def _zone_links(loaded: "_Loaded", table: str) -> set[str]:
    """The links of a table that lead to a zone."""
    return {link.name for link in loaded.declarations.one_links(table) if link.target == ZONES}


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
        if column in codes and i < len(said) and key[i] in codes[column]:
            said[i] = codes[column][key[i]]
    return said


# ---------------------------------------------------------------------------- the page that sets it up
def setup(ws: "Workspace", loaded: "_Loaded", board: "Board") -> dict:
    out = state(ws, loaded, board)
    _, val, _ = _file(loaded)
    project = light(ws, loaded)
    roads = project._road_volumes() is not None
    run = _run(board, [], out["run"])[1] if out["has_run"] else ""
    out |= {"roads": roads, "cards": [], "run_used": run, "surveys": surveys(ws)}
    if val is None:
        return out
    uses = _uses(loaded)
    out["cards"] = [_card(ws, loaded, board, run, val, m, uses) for m in val.measures]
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
    out |= {"what": _what(loaded, s), "summary": _written(goal), "table": s.table, "area": _area(loaded, s)}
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
    keys = has.keys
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
    lead to, with 2 to MOST_VALUES different values in the base run. Those of a zone come first."""
    _, val, _ = _file(loaded)
    run = _run(board, [], val.run if val else validation.BASE)[1]
    entity = loaded.declarations.entities.get(table)
    if not run or entity is None:
        return {"areas": []}
    found = [
        c
        for c in board.columns(run, table)
        if not c["more"] and not c.get("unit") and c["name"] not in (entity.key, of) and not c.get("cannot")
    ]
    counts = board.distinct(run, table, [c["name"] for c in found])
    these = [c for c in found if 2 <= counts.get(c["name"], 0) <= MOST_VALUES]
    these.sort(key=lambda c: c["group"] != "areas")
    return {
        "areas": [
            {
                "column": c["name"],
                "said": _column_said(loaded, table, c["name"]),
                "values": counts[c["name"]],
                "zone": c["group"] == "areas",
            }
            for c in these
        ]
    }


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
    from .own_folders import way

    return way(folder, start)


# ---------------------------------------------------------------------------- a saved comparison
def results(ws: "Workspace", loaded: "_Loaded", board: "Board", run: str) -> dict:
    """What `choicegraph validate` found of a saved run, with its keys in words."""
    from ..core import validate
    from ..core.saved import runs
    from .results import saved_folder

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
    return {
        "run": run,
        "when": about.get("validated"),
        "started": finished,
        "stale": stale,
        "warnings": about.get("warnings", []),
        "cannot": [{**c, "said": plain_name(c["measure"])} for c in about.get("could_not_compare", ())],
        "measures": [_found(loaded, board, run, m, rows, pairs) for m in about["measures"]],
    }


_NUMBERS = ("model", "observed", "gap", "tolerance", "geh", "ratio")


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
                **{c: _number(r[c]) for c in _NUMBERS},
                "inside": None if r["inside"] in (None, "") else r["inside"] == "true",
                "use": r["use"] == "true",
            }
        )
    area = None
    if table is not None and len(keys) == 2 and kind in SHARES:
        area = {"column": keys[0], "said": _column_said(loaded, table, keys[0])}
        if keys[0].partition(".")[0] not in _zone_links(loaded, table):
            area = None
    out = {
        **{k: m[k] for k in ("name", "group", "inside", "gap_in_limits", "source", "used_because", "rows_inside")},
        "said": plain_name(name),
        "kind": "counts" if counts else "shares" if share else "totals",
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
