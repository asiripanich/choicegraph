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

from .configs import expression_rows
from .translate_expressions import ImportError_, Translator


def import_accessibility(csv: Path, constants: dict, *, model: str) -> tuple[dict, list, int, list]:
    """The accessibility spec, the rows not converted as (target, expression, reason), the rows read, and what the report
    says of some."""
    translator = Translator(constants, default_ns="dest", on_table=True)
    options: dict[str, str] = {}
    skipped: list = []
    remarks: list = []
    rows = 0
    for target, expr in expression_rows(csv):
        if not expr:
            continue
        rows += 1
        expr = re.sub(r"(?<![\w.])(exp|log|sqrt)\(", r"np.\1(", expr)  # the rows call numpy's by their bare names
        try:
            tree = translator.translate(expr)
        except ImportError_ as exc:
            skipped.append((target, expr, str(exc)))
            translator.made.pop(target, None)  # a row read by the next ones is no longer what they expect
            continue
        remarks += [(target, remark) for remark in translator.remarks]
        translator.made[target] = tree
        if not target.startswith("_"):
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
    return spec, skipped, rows, remarks
