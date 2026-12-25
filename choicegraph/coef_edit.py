"""Change a model's coefficients without touching its CSV: overrides, and the CSV layout back.

A change names a coefficient the way the spec reads it, in the slash form of the CSV's
index: `{"asc[work/walk]": 0.3, "b_cost": -0.2}`. For a parameter read as
p.asc[chooser.purpose, alt] the last key is the alternative and the rest is the CSV's index;
for any other the keys are all index. The same changes can come as a Polars table with
columns name, value and (optionally) index, the dict being turned into that table.

An override replaces the row that gives that key, however the CSV lays it out: a row that
lists several keys (`work|school`) is split, so only the key that changed takes the new
value. A change that lists several keys is one row, and takes them out of the rows that had them.
A change written as a row of the CSV is (`work|school`, or a lone `*` for any index) gives that
row its value. A key the CSV does not have is added, and the most specific row still wins.

A model that reads the logsum of another (`logsums:`) or draws a sample of destinations
(`sample:`) has those models' coefficients too. A change reaches one by a prefix:
`logsum.<name>.<coefficient>` for the logsum model of that name, `sample.<coefficient>` for
the sample model; the rest is a key as above (`logsum.mode.asc[walk]`).
"""

from __future__ import annotations

import ast
import difflib
import re
from pathlib import Path

import polars as pl

from .engine import ALT_COLUMN, SAMPLE_KEY, KEY_SEP, CompiledModel, _param_name, _param_nodes, index_patterns
from .spec import SpecError

_KEY = re.compile(r"^\s*([A-Za-z_]\w*)\s*(?:\[(.*)\])?\s*$")
_COLUMNS = {"name": pl.String, "index": pl.String, "value": pl.Float64, ALT_COLUMN: pl.String}


Reads = dict[str, tuple[bool, set[int]]]  # name -> (read with [alt], how many keys each place that reads it gives it)


def reads_of(spec) -> Reads:
    """How a spec reads each of its coefficients."""
    out: Reads = {}
    for node in _param_nodes(spec):
        elts = []
        if isinstance(node, ast.Subscript):
            elts = list(node.slice.elts) if isinstance(node.slice, ast.Tuple) else [node.slice]
        by_alt, lengths = out.get(_param_name(node), (False, set()))
        out[_param_name(node)] = (by_alt or any(hasattr(e, "_alt") for e in elts), lengths | {len(elts)})
    return out


def _keys(index: str, alt: str) -> list[tuple[str, ...]]:
    """Every key a row gives, the alternative last."""
    return [(*keys, alt) if alt else keys for keys in index_patterns(index)]


def _parse(model: str, table: pl.DataFrame, reads: Reads, alternatives: list[str], changes) -> pl.DataFrame:
    """The changes as rows of the coefficient table: name, index, value, alt."""
    have = sorted(set(table["name"].to_list()))
    if isinstance(changes, dict):
        pairs = []
        for key, value in changes.items():
            m = _KEY.match(str(key))
            if m is None:
                raise SpecError(f"{model}: coefficient {key!r} is not name or name[key/key]")
            pairs.append((m[1], m[2] or "", value))
    elif isinstance(changes, pl.DataFrame):
        missing = [c for c in ("name", "value") if c not in changes.columns]
        extra = set(changes.columns) - {"name", "index", "value"}
        if missing or extra:
            raise SpecError(
                f"{model}: changes are a table with columns name, index (optional) and value; got {changes.columns}"
            )
        index = changes["index"].fill_null("") if "index" in changes.columns else pl.Series([""] * changes.height)
        pairs = list(zip(changes["name"], index, changes["value"]))
    else:
        raise SpecError(f"{model}: changes are a dict or a Polars table, not {type(changes).__name__}")
    as_written = {(n, frozenset(_keys(i, a))) for n, i, a in table.select("name", "index", ALT_COLUMN).iter_rows()}
    rows = []
    for name, keys, value in pairs:
        if name not in have:
            close = difflib.get_close_matches(name, have, n=1)
            raise SpecError(
                f"{model}: no coefficient {name!r}" + (f"; did you mean {close[0]!r}?" if close else f"; have {have}")
            )
        keys = keys.strip()
        if (name, frozenset(index_patterns(keys, f"{model}: {name}"))) in as_written:
            rows.append((name, keys, float(value), ""))
            continue
        by_alt, lengths = reads.get(name, (False, set()))
        parts = [k.strip() for k in keys.split(KEY_SEP)] if keys else []
        if lengths and len(parts) not in lengths:
            raise SpecError(
                f"{model}: {name} is read with {' or '.join(map(str, sorted(lengths)))} keys"
                f"{' (the last is the alternative)' if by_alt else ''}, not {len(parts)}: {name}[{keys}]"
            )
        alt = ""
        if by_alt:
            alt = parts.pop()
            if alt not in alternatives:
                close = difflib.get_close_matches(alt, alternatives, n=1)
                raise SpecError(
                    f"{model}: {name}[{keys}] ends in {alt!r}, which is not an alternative"
                    + (f"; did you mean {close[0]!r}?" if close else f": {list(alternatives)}")
                )
        rows.append((name, KEY_SEP.join(parts), float(value), alt))
    given = [(n, keys) for n, i, _, a in rows for keys in _keys(i, a)]
    if len(set(given)) != len(given):
        n, keys = next(g for g in given if given.count(g) > 1)
        raise SpecError(f"{model}: {n}{f'[{KEY_SEP.join(keys)}]' if keys else ''} is changed twice; give it one row")
    return pl.DataFrame(rows, schema=_COLUMNS, orient="row")


def override(compiled: CompiledModel, changes) -> pl.DataFrame:
    """The model's coefficient table with the changes applied (see the module's note)."""
    spec = compiled.spec
    reads = reads_of(compiled.declared or spec)
    return override_table(spec.name, compiled.coefficients, reads, list(spec.alternative_names), changes)


def override_table(model: str, table: pl.DataFrame, reads: Reads, alternatives: list[str], changes) -> pl.DataFrame:
    """A coefficient table with the changes applied: `model` is its name for messages, `reads` how the spec reads
    each coefficient."""
    rows = [(row, _keys(row["index"], row["alt"])) for row in table.iter_rows(named=True)]
    for new in _parse(model, table, reads, alternatives, changes).iter_rows(named=True):
        change = _keys(new["index"], new["alt"])
        out, done = [], False
        for row, keys in rows:
            if row["name"] != new["name"] or not set(keys) & set(change):
                out.append((row, keys))
                continue
            if not done:
                as_written = set(keys) == set(change)  # the row keeps its place and its layout
                out.append(({**(row if as_written else new), "value": new["value"]}, change))
                done = True
            # a row for several keys keeps the others, each as a row of its own
            for k in keys:
                if k not in change:
                    out.append(({**row, "index": KEY_SEP.join(k[:-1] if row["alt"] else k)}, [k]))
        if not done:
            same = [i for i, (r, _) in enumerate(out) if r["name"] == new["name"]]
            wild = [i for i in same if "*" in out[i][0]["index"].split(KEY_SEP)]
            at = wild[0] if wild else (same[-1] + 1 if same else len(out))  # above the wildcard rows
            out.insert(at, (new, change))
        rows = out
    return pl.DataFrame([row for row, _ in rows], schema=_COLUMNS, orient="row")


def _route(compiled: CompiledModel, changes) -> tuple[object, dict[str, object]]:
    """(the changes to the model's own coefficients, the changes to each sub-model by its name):
    a change named `logsum.<name>.<coefficient>` or `sample.<coefficient>` goes to that model."""
    spec = compiled.spec
    shown = {SAMPLE_KEY: "sample", **{n: f"logsum.{n}" for n in compiled.submodels if n != SAMPLE_KEY}}
    by_prefix = {f"{v}.": k for k, v in shown.items()}

    def where(name: str) -> tuple[str | None, str]:
        for prefix, sub in by_prefix.items():
            if name.startswith(prefix):
                if sub not in compiled.submodels:
                    raise SpecError(f"{spec.name}: has no sample model to change")
                return sub, name[len(prefix) :]
        if name.startswith("logsum.") or name.startswith("sample."):
            head = name.removeprefix("logsum.").partition(".")[0] if name.startswith("logsum.") else "sample"
            have = [v for k, v in shown.items()]
            close = difflib.get_close_matches(f"logsum.{head}", have, n=1)
            raise SpecError(
                f"{spec.name}: no sub-model for {name!r}"
                + (f"; did you mean {close[0]!r}?" if close else f"; have {have}")
            )
        return None, name

    own: dict = {}
    subs: dict[str, object] = {}
    if isinstance(changes, dict):
        for key, value in changes.items():
            sub, rest = where(str(key).strip())
            if sub is None:
                own[key] = value
            else:
                subs.setdefault(sub, {})[rest] = value  # type: ignore[index]
        return own, subs
    if isinstance(changes, pl.DataFrame) and "name" in changes.columns:
        routed = [where(n) for n in changes["name"].to_list()]
        mask = pl.Series([r[0] for r in routed], dtype=pl.String)
        for sub in sorted({r[0] for r in routed if r[0] is not None}):
            part = changes.filter(mask == sub).with_columns(name=pl.Series([r[1] for r in routed if r[0] == sub]))
            subs[sub] = part
        return changes.filter(mask.is_null()), subs
    return changes, subs


def edit(compiled: CompiledModel, changes) -> tuple[CompiledModel, pl.DataFrame]:
    """(the model with the changes made, its own coefficient table): changes to a sub-model
    rebuild it, and the model that reads it, with the new values."""
    own, subs = _route(compiled, changes)
    table = override(compiled, own)
    if not subs:
        return compiled.with_coefficients(table), table
    submodels = dict(compiled.submodels)
    for name, part in subs.items():
        submodels[name], _ = edit(submodels[name], part)
    return compiled.with_coefficients(table, submodels), table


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
