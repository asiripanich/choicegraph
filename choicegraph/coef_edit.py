"""Change a model's coefficients without touching its CSV: overrides, and the CSV layout back.

A change names a coefficient the way the spec reads it, in the slash form of the CSV's
index: `{"asc[work/walk]": 0.3, "b_cost": -0.2}`. For a parameter read as
p.asc[chooser.purpose, alt] the last key is the alternative and the rest is the CSV's index;
for any other the keys are all index. The same changes can come as a Polars table with
columns name, value and (optionally) index, the dict being turned into that table.

An override replaces the row that gives that key, however the CSV lays it out: a row that
lists several keys (`work|school`) is split, so only the key that changed takes the new
value. A key the CSV does not have is added, and the most specific row still wins.
"""

from __future__ import annotations

import ast
import difflib
import re
from pathlib import Path

import polars as pl

from .engine import ALT_COLUMN, KEY_SEP, CompiledModel, _param_name, _param_nodes, index_patterns
from .spec import SpecError

_KEY = re.compile(r"^\s*([A-Za-z_]\w*)\s*(?:\[(.*)\])?\s*$")
_COLUMNS = {"name": pl.String, "index": pl.String, "value": pl.Float64, ALT_COLUMN: pl.String}


def _reads(compiled: CompiledModel) -> dict[str, tuple[bool, set[int]]]:
    """name -> (read with [alt], how many keys each place that reads it gives it)."""
    out: dict[str, tuple[bool, set[int]]] = {}
    for node in _param_nodes(compiled.declared or compiled.spec):
        elts = []
        if isinstance(node, ast.Subscript):
            elts = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
        by_alt, lengths = out.get(_param_name(node), (False, set()))
        out[_param_name(node)] = (by_alt or any(hasattr(e, "_alt") for e in elts), lengths | {len(elts)})
    return out


def _parse(compiled: CompiledModel, changes) -> pl.DataFrame:
    """The changes as rows of the coefficient table: name, index, value, alt."""
    spec, reads = compiled.spec, _reads(compiled)
    have = sorted(set(compiled.coefficients["name"].to_list()))
    if isinstance(changes, dict):
        pairs = []
        for key, value in changes.items():
            m = _KEY.match(str(key))
            if m is None:
                raise SpecError(f"{spec.name}: coefficient {key!r} is not name or name[key/key]")
            pairs.append((m[1], m[2] or "", value))
    elif isinstance(changes, pl.DataFrame):
        missing = [c for c in ("name", "value") if c not in changes.columns]
        extra = set(changes.columns) - {"name", "index", "value"}
        if missing or extra:
            raise SpecError(
                f"{spec.name}: changes are a table with columns name, index (optional) and value; got {changes.columns}"
            )
        index = changes["index"].fill_null("") if "index" in changes.columns else pl.Series([""] * changes.height)
        pairs = list(zip(changes["name"], index, changes["value"]))
    else:
        raise SpecError(f"{spec.name}: changes are a dict or a Polars table, not {type(changes).__name__}")
    rows = []
    for name, keys, value in pairs:
        if name not in have:
            close = difflib.get_close_matches(name, have, n=1)
            raise SpecError(
                f"{spec.name}: no coefficient {name!r}"
                + (f"; did you mean {close[0]!r}?" if close else f"; have {have}")
            )
        by_alt, lengths = reads.get(name, (False, set()))
        parts = [k.strip() for k in keys.split(KEY_SEP)] if keys.strip() else []
        if lengths and len(parts) not in lengths:
            raise SpecError(
                f"{spec.name}: {name} is read with {' or '.join(map(str, sorted(lengths)))} keys"
                f"{' (the last is the alternative)' if by_alt else ''}, not {len(parts)}: {name}[{keys}]"
            )
        alt = ""
        if by_alt:
            alt = parts.pop()
            if alt not in spec.alternative_names:
                close = difflib.get_close_matches(alt, spec.alternative_names, n=1)
                raise SpecError(
                    f"{spec.name}: {name}[{keys}] ends in {alt!r}, which is not an alternative"
                    + (f"; did you mean {close[0]!r}?" if close else f": {list(spec.alternative_names)}")
                )
        rows.append((name, KEY_SEP.join(parts), float(value), alt))
    if len({(n, i, a) for n, i, _, a in rows}) != len(rows):
        raise SpecError(f"{spec.name}: a coefficient is changed twice")
    return pl.DataFrame(rows, schema=_COLUMNS, orient="row")


def override(compiled: CompiledModel, changes) -> pl.DataFrame:
    """The model's coefficient table with the changes applied (see the module's note)."""
    rows = list(compiled.coefficients.iter_rows(named=True))
    for new in _parse(compiled, changes).iter_rows(named=True):
        key = tuple(new["index"].split(KEY_SEP)) if new["index"] else ()
        out, done = [], False
        for row in rows:
            if row["name"] != new["name"] or row["alt"] != new["alt"] or key not in index_patterns(row["index"]):
                out.append(row)
                continue
            if not done:
                out.append({**row, "index": new["index"], "value": new["value"]})
                done = True
            # a row for several keys keeps the others, each as a row of its own
            out += [{**row, "index": KEY_SEP.join(p)} for p in index_patterns(row["index"]) if p != key]
        if not done:
            same = [i for i, r in enumerate(out) if r["name"] == new["name"]]
            wild = [i for i in same if "*" in out[i]["index"].split(KEY_SEP)]
            at = wild[0] if wild else (same[-1] + 1 if same else len(out))  # above the wildcard rows
            out.insert(at, {"name": new["name"], "index": new["index"], "value": new["value"], "alt": new["alt"]})
        rows = out
    return pl.DataFrame(rows, schema=_COLUMNS, orient="row")


def changed_names(old: pl.DataFrame, new: pl.DataFrame) -> set[str]:
    """The parameters whose rows differ between two coefficient tables."""
    both = old.join(new, on=["name", "index", ALT_COLUMN], how="full", coalesce=True, suffix="_new")
    differ = both.filter(
        pl.col("value").is_null() | pl.col("value_new").is_null() | (pl.col("value") != pl.col("value_new"))
    )
    return set(differ["name"].to_list())


def csv_layout(table: pl.DataFrame, alternatives) -> pl.DataFrame:
    """The coefficient table as a CSV has it: name, index, value, then one column per
    alternative for a coefficient that differs by alternative."""
    keys = table.select("name", "index").unique(maintain_order=True)
    plain = table.filter(pl.col(ALT_COLUMN) == "").select("name", "index", "value")
    out = keys.join(plain, on=["name", "index"], how="left", maintain_order="left")
    by_alt = table.filter(pl.col(ALT_COLUMN) != "")
    if by_alt.height:
        wide = by_alt.pivot(on=ALT_COLUMN, index=["name", "index"], values="value")
        order = [a for a in alternatives if a in wide.columns]
        out = out.join(wide.select("name", "index", *order), on=["name", "index"], how="left", maintain_order="left")
    return out.with_columns(pl.col("index").replace("", None))


def write_csv(table: pl.DataFrame, alternatives, path: str | Path) -> Path:
    path = Path(path)
    csv_layout(table, alternatives).write_csv(path)
    return path
