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

import hashlib
import re
from collections import Counter
from pathlib import Path

import polars as pl

from ..._closest_name import near
from ...data import key_text
from ...engine import (
    ALT_COLUMN,
    ANY,
    KEY_SEP,
    SAMPLE_KEY,
    CompiledModel,
    _covers,
    _wildness,
    index_patterns,
    load_coefficients,
)
from ...errors import SpecError
from ...spec_files import reused
from ...via_zone_logsums import VIA_KEY

_KEY = re.compile(r"^\s*([A-Za-z_]\w*)(?:\s*\[(.*)\])?\s*$")
_COLUMNS = {"name": pl.String, "index": pl.String, "value": pl.Float64, ALT_COLUMN: pl.String}


Reads = dict[str, tuple[bool, set[int]]]  # name -> (read with [alt], how many keys each place that reads it gives it)


def reads_of(spec) -> Reads:
    """How a spec reads each of its coefficients."""
    out: Reads = {}
    for read in spec.param_reads:
        by_alt, lengths = out.get(read.name, (False, set()))
        out[read.name] = (by_alt or read.by_alt, lengths | {len(read.index)})
    return out


def _keys(index: str, alt: str) -> list[tuple[str, ...]]:
    """Every key a row gives, the alternative last."""
    return [(*keys, key_text(alt)) if alt else keys for keys in index_patterns(index)]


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
            raise SpecError(f"{model}: no coefficient {name!r}{near(name, have, f'; have {have}')}")
        keys = keys.strip()
        if value is None:
            shown = f"{name}[{keys}]" if keys else name
            raise SpecError(f"{model}: {shown} has no value: a changed row needs a number (0 for a coefficient of 0)")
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
                raise SpecError(
                    f"{model}: {name}[{keys}] ends in {alt!r}, which is not an alternative"
                    + near(alt, alternatives, f": {list(alternatives)}")
                )
        rows.append((name, KEY_SEP.join(map(key_text, parts)), float(value), alt))
    times = Counter((name, keys) for name, index, _, alt in rows for keys in _keys(index, alt))
    twice = [name + (f"[{KEY_SEP.join(keys)}]" if keys else "") for (name, keys), k in times.items() if k > 1]
    if twice:
        raise SpecError(f"{model}: changed twice: {', '.join(twice)} (1 and 1.0 are one code)")
    return pl.DataFrame(rows, schema=_COLUMNS, orient="row")


def override(compiled: CompiledModel, changes) -> pl.DataFrame:
    """The model's coefficient table with the changes applied (see the module's note)."""
    spec = compiled.spec
    reads = reads_of(compiled.declared or spec)
    return override_table(spec.name, compiled.coefficients, reads, list(spec.alternative_names), changes)


def override_table(model: str, table: pl.DataFrame, reads: Reads, alternatives: list[str], changes) -> pl.DataFrame:
    """A coefficient table with the changes applied: `model` is its name for messages, `reads` how the spec reads
    each coefficient."""
    changed = _parse(model, table, reads, alternatives, changes)
    names = set(changed["name"])
    places: list[list[tuple[dict, list[tuple]]]] = []  # for each row of the table, what stands there now, with its keys
    mine: dict[str, list[int]] = {}  # the places of a changed coefficient
    holds: dict[tuple, list[int]] = {}  # and of each of its keys: a change looks at these alone
    for i, row in enumerate(table.iter_rows(named=True)):
        keys = _keys(row["index"], row["alt"]) if row["name"] in names else []
        places.append([(row, keys)])
        mine.setdefault(row["name"], []).append(i)
        for key in keys:
            holds.setdefault((row["name"], key), []).append(i)
    for new in changed.iter_rows(named=True):
        name, change = new["name"], _keys(new["index"], new["alt"])
        found = sorted({i for key in change for i in holds.get((name, key), ())})
        done = False
        for i in found:
            out = []
            for row, keys in places[i]:
                if not set(keys) & set(change):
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
            places[i] = out
        if not done:  # a key that it does not have goes above its wildcard rows, or else to its end
            there = [(i, j, row) for i in mine[name] for j, (row, _) in enumerate(places[i])]
            wild = next(((i, j) for i, j, row in there if ANY in row["index"].split(KEY_SEP)), None)
            i, j = wild or (there[-1][0], there[-1][1] + 1)
            places[i].insert(j, (new, change))
            found = [i]
        holds |= {(name, key): found[:1] for key in change}
    return pl.DataFrame([row for place in places for row, _ in place], schema=_COLUMNS, orient="row")


def _route(compiled: CompiledModel, changes) -> tuple[object, dict[str, object]]:
    """(the changes to the model's own coefficients, the changes to each sub-model by its name):
    a change named `logsum.<name>.<coefficient>`, `sample.<coefficient>` or `via.<coefficient>` (the lots' model of a
    logsum) goes to that model."""
    spec = compiled.spec
    own_names = {SAMPLE_KEY: "sample", VIA_KEY: "via"}
    shown = {SAMPLE_KEY: "sample", **{n: own_names.get(n, f"logsum.{n}") for n in compiled.submodels}}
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
            hint = near(f"logsum.{head}", have, f"; have {have}")
            raise SpecError(f"{spec.name}: no sub-model for {name!r}{hint}")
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


def digest(path: str | Path) -> str:
    """The hash of the numbers of a coefficients CSV: the same for two files that give every key the same number, in
    whatever rows and order, and whatever their notes say."""
    return reused("numbers", Path(path), lambda: _digest(load_coefficients(path)))


def _digest(table: pl.DataFrame) -> str:
    said = []
    for name, its in sorted(numbers_of(table).items()):
        said += [(name, keys, x) for keys, x in sorted(its.items()) if ANY in keys or nearest(its, keys) != x]
    return hashlib.sha256(repr(said).encode()).hexdigest()


def numbers_of(table: pl.DataFrame) -> dict[str, dict[tuple[str, ...], float]]:
    """The number of each key that a row of a coefficient table gives, the alternative last, by the coefficient."""
    out: dict[str, dict[tuple[str, ...], float]] = {}
    for name, index, value, alt in table.select("name", "index", "value", ALT_COLUMN).iter_rows():
        out.setdefault(name, {}).update(dict.fromkeys(_keys(index, alt), value))
    return out


def nearest(numbers: dict[tuple[str, ...], float], keys: tuple[str, ...]) -> float | None:
    """What a coefficient gives a key that has no row of its own: the number of the most specific row for any value (`*`)
    that covers it, None where there is none, or where two are as specific and differ."""
    fits: dict[int, set[float]] = {}
    for row, x in numbers.items():
        left = _wildness(row, len(keys)) if ANY in row and row != keys and _covers(row, keys) else None
        if left is not None:
            fits.setdefault(left, set()).add(x)
    its = fits[min(fits)] if fits else set()
    return its.pop() if len(its) == 1 else None


def new_keys(old: pl.DataFrame, new: pl.DataFrame) -> list[str]:
    """What to say of each key that `new` adds to `old` and that may be misspelt: one of its values is in no row of the
    coefficient, or of the whole table where every row of the coefficient is for any value (`*`)."""
    was, now = (
        [(name, keys) for name, index in table.select("name", "index").iter_rows() for keys in index_patterns(index)]
        for table in (old, new)
    )
    known: dict[str, set[str]] = {}
    for name, keys in was:
        known.setdefault(name, set()).update(k for k in keys if k != ANY)
    every = set().union(*known.values())
    out = []
    for name, keys in dict.fromkeys(now):
        have = known.get(name) or every
        strange = [k for k in keys if k != ANY and k not in have]
        if strange and (name, keys) not in was:
            rows = f"row of {name}" if known.get(name) else "row"
            out.append(
                f"{name}[{KEY_SEP.join(keys)}] is added as a new row: no {rows} has the key {strange[0]!r}"
                f"{near(strange[0], have)}"
            )
    return out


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
