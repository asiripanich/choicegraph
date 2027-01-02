"""What the page says about a step beside its model: one sentence, the columns it reads and writes with what each is
and which steps write or read it, and its settings as rows with a value each.

A step without a model (an extension's Python step, a project's own code, trip matrices) is these and nothing more.
Column by column, the reads and writes are what the step declares; who writes and who reads them is check's.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from ..spec_expressions import one_line
from .plain_names import Words, plain_name

if TYPE_CHECKING:
    from ..core.packages.declarations import Declarations, StepDecl

LOG = "log"  # what a step lists to read or write the choices themselves
ROWS = "rows"
MANY = 12  # settings with more entries than this start closed


def sentence(words: Words, label: str, step: "StepDecl", summary: list[str], own: str = "") -> str:
    """What the step does, in one sentence: what the project itself says of it (own), else the extension's
    words, else the description that came with it."""
    said = (
        own or words.steps.get(label) or str(step.options.get("description") or "") or (summary[0] if summary else "")
    )
    said = re.split(r"(?<=[a-z)])\.\s", said.strip())[0]
    if not said:
        return ""
    return said[0].upper() + said[1:] + ("" if said[-1] in ".!?" else ".")


def meaning(declared: "Declarations", words: Words, table: str, column: str) -> str:
    """What a column holds, in a few words; "" when nothing says so."""
    said = words.columns.get(f"{table}.{column}")
    if said:
        return said
    entity = declared.entities.get(table)
    if entity is None:
        return ""
    held = entity.attrs.get(column)
    if held is not None and held.description:
        return held.description
    link = declared.links.get(f"{table}.{column}")
    if link is not None:
        return "the zone number" if link.target == "zones" else f"a row of {link.target}"
    if held is not None and held.codes and any(held.codes.values()):
        return ", ".join(f"{k} {v}" for k, v in held.codes.items() if v)
    return ""


def io_tables(
    step: "StepDecl", declared: "Declarations", words: Words, feeds: dict, writers: dict[str, list[str]]
) -> dict[str, list[dict]]:
    """{reads, writes}: the tables, each {name, rows: [{column, says, steps, note}]}. feeds: the steps on both sides,
    with their columns. writers: `table.column` -> the steps of the run that write it, whether before this one or
    after."""
    before, after = _by_column(feeds["from"]), _by_column(feeds["to"])

    def one(name: str, there: dict[str, list[str]], reading: bool) -> tuple[str, dict]:
        table, _, column = name.partition(".")
        if table == LOG:
            choices = [s for c, steps in there.items() if c.endswith(" choices") for s in steps]
            says = "what the steps chose, and the chances they chose from"
            return "the choices", _row("", says, choices, "")
        if table == "od_matrices":
            return table, _row(column, _classes(declared, column), there.get(name, []), "")
        known = declared.entities.get(table)
        if not column:
            note = "" if known or there.get(f"{table} {ROWS}") else "A table that comes with the package"
            says = "every column" if reading else "new or changed rows"
            return table, _row("", words.columns.get(f"{table}.*") or says, there.get(f"{table} {ROWS}", []), note)
        steps, note = there.get(name, []), ""
        formula = known.derived.get(column) if known else None
        if reading and not steps:
            if formula:
                short = one_line(formula)
                note = f"Formula: {short}" if len(short) < 60 else "Worked out by a formula in entities.yaml"
            elif there.get(f"{table} {ROWS}"):
                steps = there[f"{table} {ROWS}"]
            elif known and (column in known.columns or name in declared.links) and not writers.get(name):
                note = f"From the inputs, {table}"
            elif writers.get(name):
                note = "Empty until a later step fills it"
        return table, _row(column, meaning(declared, words, table, column), steps, note)

    def tables(names: Iterable[str], there: dict[str, list[str]], reading: bool) -> list[dict]:
        out: dict[str, list[dict]] = {}
        for name in dict.fromkeys(names):
            table, row = one(name, there, reading)
            out.setdefault(table, []).append(row)
        return [{"name": t, "rows": rows} for t, rows in out.items()]

    options = step.options
    reads = [str(r) for r in options.get("reads") or _matrix_reads(options)]
    writes = [str(w) for w in options.get("writes") or ([] if "reads" in options else [f"od_matrices.{step.target}"])]
    got = {"reads": tables(reads, before, True), "writes": tables(writes, after, False)}
    skims = [str(s) for s in options.get("skims") or []]
    if skims:
        got["reads"].append({"name": "skims", "rows": [_row(s, "", [], "From the inputs, skims") for s in skims]})
    made = _files(options.get("with") or {})
    if made:
        got["writes"].append({"name": "files", "rows": [_row(f, says, [], "") for f, says in made]})
    return got


def _row(column: str, says: str, steps: Iterable[str], note: str) -> dict:
    return {"column": column, "says": says, "steps": list(dict.fromkeys(steps)), "note": note}


def _by_column(sides: list[dict]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for d in sides:
        for column in d["columns"] if d["step"] else ():
            out.setdefault(column, []).append(d["step"])
    return out


def _matrix_reads(options: dict) -> list[str]:
    """The columns that trip matrices are added up from."""
    table = options.get("from")
    legs = [c for leg in options.get("legs") or [] for c in leg if c]
    where = [c.get("where") for c in (options.get("classes") or {}).values()]
    names = [*legs, options.get("mode_column"), options.get("weight"), *where]
    return [f"{table}.{n}" for n in dict.fromkeys(names) if isinstance(n, str) and n.isidentifier()]


def _classes(declared: "Declarations", name: str) -> str:
    for package in declared.packages.values():
        for step in package.steps:
            if step.target == name and isinstance(step.options.get("classes"), dict):
                return f"{len(step.options['classes'])} classes, for each time period"
    return ""


def _files(settings: dict) -> list[tuple[str, str]]:
    """The files that the settings of a step name for the run's outputs."""
    out: list[tuple[str, str]] = []
    if isinstance(settings.get("files"), dict):
        out += [(str(v), str(k)) for k, v in settings["files"].items() if isinstance(v, str)]
    for name, table in settings["tables"].items() if isinstance(settings.get("tables"), dict) else ():
        if isinstance(table, dict) and isinstance(table.get("file"), str):
            columns = table.get("columns")
            says = f"{len(columns)} columns of {name}" if isinstance(columns, list) else str(name)
            out.append((f"{table['file']}.{settings.get('format') or 'parquet'}", says))
        elif isinstance(table, dict):
            out.append((str(name), f"{len(table)} matrices"))
    return out


# ---------------------------------------------------------------------- settings
def said_of(said: dict, key: str) -> str:
    """What a setting does, by the words of its step (words.yaml): a sentence, or the `says` of a mapping."""
    word = said.get(key)
    return str((word.get("says") if isinstance(word, dict) else word) or "")


def groups_of(rows: list[dict], said: dict, file: str) -> list[dict]:
    """A step's settings (`with:`) as tables of values: the plain ones together, and one table for each setting that
    is a mapping. rows: {key, now, starter, filled}, the values as read. said: the words for them."""
    plain: list[dict] = []
    out: list[dict] = []
    for row in rows:
        now = row["now"]
        if not isinstance(now, dict) or not now:
            plain.append(_setting(row, (), now, row["starter"], said))
            continue
        inner = {k: v for k, v in now.items() if isinstance(v, dict) and v}
        if len(inner) == len(now) and len(now) <= MANY:
            for k, v in inner.items():
                out.append(_group(row, (str(k),), v, _at(row["starter"], (k,)), said, file))
        else:
            out.append(_group(row, (), now, row["starter"], said, file))
    if plain:
        out.insert(0, {"title": "", "says": "", "file": file, "heads": ["Value"], "rows": plain, "key": None})
    return out


def _at(value: Any, path: tuple) -> Any:
    for k in path:
        value = value.get(k) if isinstance(value, dict) else None
    return value


def _group(row: dict, path: tuple[str, ...], now: dict, starter: Any, said: dict, file: str) -> dict:
    title = path[-1] if path else row["key"]
    pairs = any(isinstance(v, list) and len(v) == 2 and isinstance(v[1], (int, float)) for v in now.values())
    heads = said.get("heads")
    return {
        "title": plain_name(title) if title.isidentifier() else title,
        "says": said_of(said, title),
        "file": file,
        "heads": (heads if isinstance(heads, list) else ["Value", "Times"]) if pairs else ["Value"],
        "key": row["key"] if not path else None,
        "rows": [_setting(row, (*path, str(k)), v, _at(starter, (k,)), said, pairs) for k, v in now.items()],
    }


def _setting(row: dict, path: tuple[str, ...], now: Any, starter: Any, said: dict, pair: bool = False) -> dict:
    """One setting. pair: a value that may be two, `[DRV_LOC_WLK_DDIST, 0.01]`, with a cell for each."""
    from ..core.editing.step_edits import flow

    def cell(now: Any, starter: Any) -> dict:
        return {
            "op": "set_setting",
            "key": row["key"],
            "path": list(path),
            "value": "" if now is None else flow(now),
            "was": "" if starter is None else flow(starter),
        }

    key = path[-1] if path else row["key"]
    return {
        "name": key,
        "says": said_of(said, key),
        "standard": row["filled"],
        "fixed": bool(row.get("fixed")),
        "pair": pair,
        "cells": [cell(a, b) for a, b in zip(_two(now), _two(starter))] if pair else [cell(now, starter)],
    }


def _two(value: Any) -> tuple[Any, Any]:
    return (value[0], value[1]) if isinstance(value, list) and len(value) == 2 else (value, None)


def matrix_groups(raw: dict, said: dict, file: str, starter: dict | None) -> list[dict]:
    """The settings of a trip matrices step: how trips are counted, and its classes."""
    from ..core.editing.step_edits import flow

    base = starter if starter is not None else raw

    def cell(path: tuple[str, ...], shown: Callable[[Any], str] = flow, **more: object) -> dict:
        now, was = _at(raw, path), _at(base, path)
        return {
            "op": "set_value",
            "path": list(path),
            "value": "" if now is None else shown(now),
            "was": "" if was is None else shown(was),
            **more,
        }

    out = []
    counted = raw.get("od_matrices")
    if isinstance(counted, dict):
        rows = [{"name": str(k), "says": said_of(said, k), "cells": [cell(("od_matrices", str(k)))]} for k in counted]
        out.append({"title": "How trips are counted", "says": "", "file": file, "heads": ["Value"], "rows": rows})
    classes = raw.get("classes")
    if isinstance(classes, dict):

        def names(value: Any) -> str:
            return ", ".join(map(str, value)) if isinstance(value, list) else flow(value)

        def each(value: Any) -> str:
            seen = set(value.values()) if isinstance(value, dict) else set()
            return flow(seen.pop()) if len(seen) == 1 else flow(value)

        rows = []
        for name, held in classes.items():
            at = ("classes", str(name))
            modes = [str(m) for m in (held or {}).get("modes") or []] if isinstance(held, dict) else []
            cells = [
                cell((*at, "modes"), names, list=True),
                cell((*at, "occupancy"), each, each=modes),
                cell((*at, "where"), hint="both"),
            ]
            rows.append({"name": str(name), "says": "", "cells": cells})
        heads = ["Trip modes", "People per vehicle", "Only where"]
        says = said_of(said, "classes") or "One matrix per class."
        out.append({"title": "Classes", "says": says, "file": file, "heads": heads, "rows": rows})
    return out


def file_tables(raw: dict, file: str, starter: dict | None) -> list[dict]:
    """The tables a step's own file lists under its name (write_tables: the file and the columns of each)."""
    base = starter if starter is not None else raw
    rows = []
    for name, held in raw.items():
        if not isinstance(held, dict) or not isinstance(held.get("file"), str):
            continue
        columns = held.get("columns") if isinstance(held.get("columns"), list) else []
        assert isinstance(columns, list)
        said = [c if isinstance(c, str) else str(next(iter(c), "")) if isinstance(c, dict) else str(c) for c in columns]
        was = _at(base, (name, "file"))
        cell = {"op": "set_value", "path": [str(name), "file"], "value": held["file"], "was": str(was or "")}
        rows.append({"name": str(name), "says": "", "columns": said, "cells": [cell]})
    if not rows:
        return []
    return [{"title": "Tables", "says": "", "file": file, "heads": ["File"], "rows": rows}]
