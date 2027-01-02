"""A study as a column of the Scenarios sheet: a cell says the range of one number, as a person types it.

    -20% to +50%             {from: -20%, to: +50%}
    15 to 25, likely 18      {from: 15, to: 25, likely: 18}
    ±10%                     {from: -10%, to: +10%}
    sd 10%                   {sd: 10%}
    20 sd 2                  {mean: 20, sd: 2}
    low, high                {values: [low, high]}
    as fuel                  {as: fuel}: it moves with another entry
    ... called fuel          any of them with what the results call it, {..., name: fuel}

`cells` reads a study's file, and `set_cell` gives the changes that a cell's text makes to it; settings.write writes them,
and refuses with the study's own reader (`check`) what would not run. A row is `part/name`, or `coefficients/MODEL/NAME`. The
first range makes the study: a study without one is no study. `head` is what a study says besides its ranges, `set_head`
changes one of those, and `column` is all that the sheet shows over a study's cells. A study of a project that this one extends
is copied into this project at its first edit.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..core.editing.files import as_was, plain, read
from ..core.editing.spec_edits import Change, EditError, still_shown
from ..core.editing.step_edits import flow
from ..core.settings import studies
from ..errors import SpecError
from .settings import (
    GONE,
    as_json,
    change_of,
    file_in,
    held,
    row_of,
    schema_at,
    typed,
    value_at,
    with_key,
    without_key,
)

if TYPE_CHECKING:
    from .project_view import Workspace

RUNS = 100  # the draws of a study that is made here
FORMS = "-20% to +50%, 15 to 25, sd 10%, or low, high"
_CALLED = re.compile(r"(?:^|[\s,]+)called\s+(.+)$")
_AS = re.compile(r"as\s+(.+)")
_LIKELY = re.compile(r"(?:,\s*|\s+)(?:likely|most often)\s+(.+)$")
_BETWEEN = re.compile(r"(?:from\s+)?(\S+)\s+to\s+(\S+)")
_AROUND = re.compile(r"(?:±|\+/?-)\s*(\S+)")
_BELL = re.compile(r"(?:(?:mean\s+)?(\S+?),?\s+)?sd\s+(\S+)")


# ---------------------------------------------------------------------- the text of a range
def text_of(entry: Mapping[str, Any]) -> str:
    """The range of an entry of `vary:` as a cell says it, without what the results call it."""
    if "as" in entry:
        return f"as {entry['as']}"
    if "values" in entry:
        return ", ".join(map(flow, entry["values"] or []))
    if "sd" in entry:
        return f"{entry['mean']} sd {entry['sd']}" if "mean" in entry else f"sd {entry['sd']}"
    likely = f", likely {entry['likely']}" if "likely" in entry else ""
    return f"{entry.get('from', '')} to {entry.get('to', '')}{likely}"


def entry_of(text: str) -> dict:
    """What a study's file says for a range that was typed. Whether the numbers fit together is the study's to say."""
    words, more = " ".join(text.replace("\u2212", "-").split()), {}
    if found := _CALLED.search(words):
        words, more = words[: found.start()].strip(), {"name": found[1]}
    if found := _AS.fullmatch(words):
        if more:
            raise EditError(f"{text!r}: what moves with another entry is called what that one is")
        return {"as": found[1]}
    if found := _BELL.fullmatch(words):
        mean = {} if found[1] is None else {"mean": _value(found[1])}
        return {**mean, "sd": _value(found[2]), **more}
    if found := _AROUND.fullmatch(words):
        size = found[1]
        if not size.endswith("%"):
            raise EditError(f"{text!r}: write a percent, such as ±10%, or both ends, such as 15 to 25")
        return {"from": f"-{size}", "to": f"+{size}", **more}
    likely = _LIKELY.search(words)
    if found := _BETWEEN.fullmatch(words[: likely.start()] if likely else words):
        most = {"likely": _value(likely[1])} if likely else {}
        return {"from": _value(found[1]), **most, "to": _value(found[2]), **more}
    listed = words[1:-1] if words.startswith("[") and words.endswith("]") else words
    values = [v.strip() for v in re.split(r",|\s+or\s+", listed)]
    if len(values) < 2 or not all(values):
        raise EditError(f"{text!r} is no range: write {FORMS}")
    return {"values": [_value(v) for v in values], **more}


def _value(word: str) -> object:
    """A number, true or false where the word is one, and else the word."""
    return typed(word, {})


# ---------------------------------------------------------------------- a study in the sheet
def path_of(row: str) -> tuple[str, ...]:
    """Where the range of a row stands in a study's file."""
    part, _, name = row.partition("/")
    if part not in studies.HEADINGS or not name:
        raise EditError(cannot(row) or f"no row {row!r}")
    if part != studies.COEFFICIENTS:
        return ("vary", part, name)
    model, _, coefficient = name.partition("/")
    if not coefficient:
        raise EditError(f"no row {row!r}")
    return ("vary", part, model, coefficient)


def cannot(row: str) -> str:
    """Why a study can't vary a row of the sheet; "" for one that it can."""
    part, _, name = row.partition("/")
    if part not in studies.HEADINGS:
        words = {"inputs": "an input file", "steps": "how shadow prices are found"}.get(part, part)
        return f"a study can't vary {words}; make a scenario of it, and name that under the study's scenarios"
    if part == studies.SKIMS and name in ("store", "omx", "small_zones"):
        return "a study can't vary the skim files; make a scenario of them, and name that under the study's scenarios"
    return ""


def cells(ws: "Workspace", file: str) -> dict[str, dict]:
    """The cells of a study's column, by row: {text, note, called}. note: what the results call the entry."""
    raw = held(plain(read(found_in(ws, file))))
    out: dict[str, dict] = {}
    vary = raw.get("vary")
    for part, entries in (vary if isinstance(vary, dict) else {}).items():
        if part not in studies.HEADINGS or not isinstance(entries, dict):
            continue
        for name, entry in entries.items():
            its = entry if part == studies.COEFFICIENTS else {None: entry}
            for coefficient, one in (its if isinstance(its, dict) else {}).items():
                if isinstance(one, dict):
                    called = str(one.get("name") or "")
                    row = "/".join(map(str, filter(None, (part, name, coefficient))))
                    out[row] = {"text": text_of(one), "note": f"called {called}" if called else "", "called": called}
    return out


def set_cell(ws: "Workspace", file: str, row: str, text: str) -> list[Change]:
    """The changes that give the study the range that was typed for a row; "" takes the row out of it. A name that the
    results call the entry by stays, unless the text says another."""
    path = path_of(row)

    def edit(now: str) -> str:
        old = value_at(held(now), path)
        if not text.strip():
            left = now if old is GONE else without_key(now, path)
            if not held(left).get("vary"):
                raise EditError(
                    f"a study needs a number that varies: give it another first, or delete {Path(file).stem}"
                )
            return left
        entry = entry_of(text)
        if isinstance(old, dict) and old.get("name") and "as" not in entry:
            entry = {**entry, "name": entry.get("name", old["name"])}
        if why := cannot(row):
            raise EditError(why)
        out = now if held(now) else with_key(now, ("runs",), RUNS)
        return _with_entry(out, path, entry)

    return [change_in(ws, file, edit)]


def change_in(ws: "Workspace", file: str, edit: Callable[[str], str]) -> Change:
    """The change that `edit` makes to a study's plain text: to a copy of it where another project has it, and to "" for a
    study that is new."""
    theirs = None if (ws.root / file).exists() else _there(ws, file)
    if theirs is None:
        return change_of(ws, file, edit)
    text = read(theirs)
    return Change(file_in(ws, file), None, as_was(text, edit(plain(text))))


def _with_entry(text: str, path: tuple[str, ...], entry: dict) -> str:
    """The text with an entry of vary:, on one line as people write them, under headings with a line each."""
    if value_at(held(text), path) is GONE:
        text = with_key(text, path, 0)
    return with_key(text, path, entry, block=False)


# ---------------------------------------------------------------------- the study besides its ranges
def head(ws: "Workspace", file: str) -> list[dict]:
    """The rows of what a study says besides its ranges: its question, its draws, the scenarios and the estimations."""
    from ..core.settings import scenarios

    loaded = ws._loaded()
    raw = held(plain(read(found_in(ws, file))))
    fitted = sorted(
        {p.parent.name for layer in loaded.decl.chain for p in (layer.folder / "estimations").glob("*/covariance.csv")}
    )
    more: dict[tuple[str, ...], dict] = {
        ("description",): {"control": {"kind": "text", "wide": True}},
        ("runs",): {"name": "Runs"},
        ("scenarios",): {
            "name": "Scenarios",
            "says": "Each of them is run with the same draws, for the range of what it changes.",
            "control": {"kind": "names", "choices": scenarios.names(loaded.decl.chain)},
        },
        ("vary", studies.ESTIMATIONS): {
            "name": "Estimated coefficients",
            "says": "Of these estimations, every coefficient is drawn too, by how sure the survey makes it.",
            "control": {"kind": "names", "choices": fitted},
        },
        ("keep",): {
            "name": "What to keep",
            "says": "The results are enough for every range. Whole runs have every table too, and take far more room.",
            "control": {
                "kind": "buttons",
                "choices": [[studies.RESULTS, "Results only"], [studies.RUNS, "Whole runs"]],
            },
        },
    }
    below: dict[tuple[str, ...], object] = {("keep",): studies.RESULTS}
    return [
        row_of(
            file,
            path,
            schema_at("study", path),
            written=value_at(raw, path),
            below=below.get(path, GONE),
            **said,
        )
        for path, said in more.items()
        if path[-1] != studies.ESTIMATIONS or fitted or value_at(raw, path) is not GONE
    ]


def set_head(ws: "Workspace", file: str, args: dict) -> list[Change]:
    """The changes that set what a study says besides its ranges: {path, value, was}, as settings.set_key takes them."""
    path = tuple(map(str, args.get("path") or ()))
    if path not in {tuple(row["path"]) for row in head(ws, file)}:
        raise EditError(f"no {'.'.join(path) or 'key'} of a study")
    given = args.get("value")
    value = typed(given, schema_at("study", path)) if isinstance(given, str) else GONE if given in (None, []) else given

    def edit(now: str) -> str:
        has = as_json(value_at(held(now), path))
        if "was" in args and has != args["was"]:
            still_shown(path[-1], *("" if x is None else flow(x) for x in (has, args["was"], as_json(value))))
        return without_key(now, path) if value is GONE else with_key(now, path, value, block=False)

    return [change_in(ws, file, edit)]


def column(ws: "Workspace", name: str) -> dict:
    """A study over its column of the sheet: what it says, and how many of its runs are saved. A file that does not read,
    as it is being edited by hand, says so in the reason that a run would not start (`check`)."""
    from ..core.saved import runs, study_runs

    file, folder = f"{studies.FOLDER}/{name}{studies.SUFFIX}", runs.run_folder(ws.root, name)
    out = {
        "id": f"study/{name}",
        "kind": "study",
        "name": name,
        "file": file,
        "files": [file],
        "owned": (ws.root / file).is_file(),
        "says": "",
        "from": None,
        "runs": [name] if study_runs.is_study(folder) else [],
        "saved": None,
        "settings": [],
        "cells": {},
    }
    if out["runs"]:
        meta = study_runs.read(folder)
        out["saved"] = {"done": len(study_runs.finished(meta)), "of": len(meta.get("wanted") or [])}
    try:
        rows, its = head(ws, file), cells(ws, file)
    except (EditError, OSError):
        return out
    says = next(row["value"] for row in rows if row["path"] == ["description"])
    more = [row for row in rows if row["path"] != ["description"]]
    return {**out, "says": says if isinstance(says, str) else "", "settings": more, "cells": its}


def names(ws: "Workspace") -> list[str]:
    """The studies of the project, and of those that it extends."""
    return studies.names(ws._loaded().decl.chain)


def _there(ws: "Workspace", file: str) -> Path | None:
    from ..core.settings import extends

    folder, _, name = file.partition("/")
    return extends.find(ws._loaded().decl.chain, file) if folder == studies.FOLDER and "/" not in name else None


def found_in(ws: "Workspace", file: str) -> Path:
    """The study's file, the project's own or that of a project it extends."""
    path = _there(ws, file)
    if path is None:
        raise SpecError(f"the project has no {file}")
    return path


def check(ws: "Workspace", name: str) -> None:
    """Raise when a study does not read, or names what the project or one of its scenarios does not have. Its skims are not
    looked for while the project has no store of them."""
    from ..core.study_plan import Plan

    Plan.of(str(ws.root), name, ws.flow, {}, None, make_skims=False)
