"""ActivitySim's accessibility.csv: for each zone, the jobs of every zone weighted by a decay of the travel time.

The rows are a Description, Target, Expression file of temporaries (`_decay`, `_auPkTime`: read by the rows that
follow, and written again by later blocks) and zone columns (`auPkRetail = df.RETEMPN * _decay`). The accessibility
kind reads one spec of them: each column is an option, with a term of its own that only that option has: the
expression for one origin and every zone as the destination (`od.X__AM` out, `do.X__PM` back, `dest.X` the destination's columns), and the step writes
log(1 + the sum over destinations). The skim periods ActivitySim names in each row are named in the skim.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import polars as pl

from . import spec as imp


def import_accessibility(csv: Path, constants: dict, *, model: str) -> tuple[dict, list, int]:
    """The accessibility spec, the rows not converted as (target, expression, reason), and the rows read."""
    df = pl.read_csv(csv, infer_schema=False, comment_prefix=None, truncate_ragged_lines=True)
    df = df.rename({c: c.strip() for c in df.columns})
    temps: dict[str, ast.AST] = {}
    options: dict[str, str] = {}
    skipped: list = []
    rows = 0
    for r in df.iter_rows(named=True):
        desc = (r.get("Description") or "").strip()
        target = (r.get("Target") or "").strip()
        expr = (r.get("Expression") or "").strip()
        if desc.startswith("#") or not target or not expr:
            continue
        rows += 1
        expr = re.sub(r"(?<![\w.])(exp|log|sqrt)\(", r"np.\1(", expr)  # the rows call numpy's by their bare names
        try:
            tree = imp.translate(expr, constants, {}, temps, default_ns="dest")
        except (imp.ImportError_, SyntaxError, KeyError) as exc:
            skipped.append((target, expr, str(exc)))
            temps.pop(target, None)  # a row read by the next ones is no longer what they expect
            continue
        if target.startswith("_"):
            temps[target] = tree
        else:
            options[target] = ast.unparse(tree)
    spec = {  # each option is a term of its own, an attribute that only that option has
        "model": model,
        "type": "mnl",
        "unit": "zones",
        "od": {"orig": "chooser.zone_id", "period": "MD"},
        "attributes": {name: {f"jobs_{name}": text} for name, text in options.items()},
        "alternatives": list(options),
        "utilities": [f"jobs_{name}" for name in options],
    }
    return spec, skipped, rows
