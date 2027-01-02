"""Merge one model's per-segment specs (from asim_spec.py) into one spec whose
coefficients are indexed by a chooser column, as ActivitySim's SPEC_SEGMENTS become in
choicegraph.

    python -m choicegraph.extensions.activitysim.importer.segments --by chooser.primary_purpose \
        --out DIR work=/tmp/sf/work school=/tmp/sf/school ...

Each DIR holds the spec YAML and coefficient CSV that asim_spec.py wrote for one segment.
A term p.NAME * EXPR becomes p.NAME[BY] * EXPR, and p.NAME[alt] * EXPR becomes
p.NAME[BY, alt] * EXPR, with NAME's values for each segment and 0 for segments that
leave the term out. A NAME that two segments use with different expressions gets a
numbered name per use, so no segment picks up another's term, and so does each of the same rows of one segment.
An alternative's availability holds for the segments that set it, and only for them. One that only some segments have
is available to those alone.
"""

from __future__ import annotations

import argparse
import copy
import itertools
import re
from collections import Counter
from pathlib import Path

import polars as pl
import yaml

from choicegraph._yaml import load_yaml

from . import shared_coefficients

TERM = re.compile(r"^p\.(\w+)(\[alt\])?(?: \* (.+))?$", re.S)


def segment_value(segment: str) -> int | str:
    """A segment as its column holds it: a whole number is a number."""
    return int(segment) if re.fullmatch(r"-?\d+", segment) else segment


def terms(utilities: list) -> list[tuple[str, bool, str | None]]:
    """(NAME, has [alt], EXPR) of each term; a 0 adds nothing."""
    out = []
    for t in utilities:
        if str(t).strip() == "0":
            continue
        m = TERM.match(str(t).strip())
        if not m:
            raise ValueError(f"cannot read term {t!r}")
        out.append((m.group(1), bool(m.group(2)), m.group(3)))
    return out


NUMBER_TERM = re.compile(r"^(-?\d+(?:\.\d+)?(?:e[-+]\d+)?)( \* .+)?$", re.S)  # 0.5 * x, 2e-05 * x, 0.5


def _named_numbers(specs: dict[str, dict], tables: dict[str, pl.DataFrame]) -> tuple[dict, dict]:
    """A term whose coefficient is a number (SEMCOG's `0.5 * (alt.tot_tours == 1)`, a coefficient the file gave
    as a value) is a coefficient of its own, named for the number, so segments that lack it can have 0."""
    specs = copy.deepcopy(specs)
    tables = dict(tables)
    for seg, spec in specs.items():
        extra: list[dict] = []
        for i, t in enumerate(spec["utilities"]):
            m = NUMBER_TERM.match(str(t).strip())
            if m:
                name = "fixed_" + m.group(1).replace("-", "m").replace(".", "_").replace("+", "")
                spec["utilities"][i] = f"p.{name}{m.group(2) or ''}"
                if name not in {r["name"] for r in extra}:
                    extra.append({"name": name, "value": float(m.group(1))})
        if extra:
            df = tables[seg]
            add = pl.DataFrame(extra, schema={"name": pl.String, "value": pl.Float64})
            add = add.with_columns(
                pl.lit(None).cast(dtype).alias(c) for c, dtype in df.schema.items() if c not in add.columns
            )
            tables[seg] = pl.concat([df, add.select(df.columns).cast(df.schema)])
    return specs, tables


def merge(
    specs: dict[str, dict],
    tables: dict[str, pl.DataFrame],
    by: str,
    sources: dict[str, pl.DataFrame] | None = None,
) -> tuple[list, pl.DataFrame, pl.DataFrame]:
    """The merged utilities and coefficient table of `{segment: spec}`, indexed by
    the key that `segment_key(by)` declares, and where each cell of the table came from (shared_coefficients.py) when each segment's
    `sources` are given. A cell for a segment that leaves the term out is a held 0."""
    specs, tables = _named_numbers(specs, tables)
    segs = list(specs)
    rows_of = {seg: {r["name"]: r for r in tables[seg].iter_rows(named=True)} for seg in segs}
    order: dict[tuple[str, bool, str | None, int], list[str]] = {}  # term -> segments that have it
    for seg in segs:
        times: Counter = Counter()
        for term in terms(specs[seg]["utilities"]):
            times[term] += 1  # a row given twice adds twice
            order.setdefault((*term, times[term]), []).append(seg)
    uses = Counter(name for name, *_ in order)
    taken = set(uses)
    utilities: list = []
    rows: list[dict] = []
    columns: dict = {}
    from_of = {
        seg: {
            (r["name"], r["alt"]): (r["source"], r["held"])
            for r in (sources or {}).get(seg, shared_coefficients.empty()).iter_rows(named=True)
        }
        for seg in segs
    }
    merged_from: list[tuple] = []
    for (name, alt, expr, _), have in order.items():
        merged = name
        if uses[name] > 1:
            merged = next(m for n in itertools.count(1) if (m := f"{name}_{n}") not in taken)
            taken.add(merged)
        key = f"{by.split('.')[-1]}, alt" if alt else by.split(".")[-1]
        utilities.append(f"p.{merged}[{key}]" + (f" * {expr}" if expr else ""))
        filled = dict.fromkeys(
            c for seg in have for c, v in rows_of[seg][name].items() if c not in ("name", "index") and v is not None
        )
        columns |= filled
        for seg in segs:
            row: dict = {"name": merged, "index": seg}
            for c in filled:
                v = rows_of[seg][name].get(c) if seg in have else None  # a segment may lack an alternative
                row[c] = 0.0 if v is None else v
                merged_from.append(
                    (
                        merged,
                        seg,
                        "" if c == "value" else c,
                        *(
                            from_of[seg].get((name, "" if c == "value" else c), ("", True))
                            if v is not None
                            else ("", True)
                        ),
                    )
                )
            rows.append(row)
    named = [c for c in columns if c != "value"]
    schema = {"name": pl.String, "index": pl.String, "value": pl.Float64, **dict.fromkeys(named, pl.Float64)}
    return utilities or [0], pl.DataFrame(rows, schema=schema), shared_coefficients.records(merged_from)


def segment_key(by: str, segments: list[str]) -> dict:
    """The keys: entry for the column the segments are read from."""
    return {by.split(".")[-1]: {"from": by, "values": [segment_value(x) for x in segments]}}


def combine(
    specs: dict[str, dict],
    tables: dict[str, pl.DataFrame],
    by: str,
    sources: dict[str, pl.DataFrame] | None = None,
) -> tuple[dict, pl.DataFrame, pl.DataFrame]:
    """One spec and coefficient table (and where its cells came from) from `{segment: spec}` and
    `{segment: coefficients}`, the coefficients indexed by the chooser column `by` (`chooser.primary_purpose`)."""
    segs = list(specs)
    utilities, table, from_ = merge(specs, tables, by, sources)
    first = specs[segs[0]]
    availability = {}
    alternatives = list(dict.fromkeys(alt for seg in segs for alt in specs[seg]["alternatives"]))
    for alt in alternatives:
        have = [seg for seg in segs if alt in specs[seg]["alternatives"]]
        by_expr: dict[str | None, list[str]] = {}
        for seg in have:
            by_expr.setdefault((specs[seg].get("availability") or {}).get(alt), []).append(seg)
        if have == segs and list(by_expr) == [None]:
            continue
        if have == segs and None not in by_expr and len(by_expr) == 1:
            availability[alt] = next(iter(by_expr))
            continue
        if have == segs and len(by_expr) == 2 and None in by_expr:  # the segments name every value of BY
            expr = next(e for e in by_expr if e is not None)
            availability[alt] = " or ".join(f"{by} == {segment_value(x)!r}" for x in by_expr[None]) + f" or ({expr})"
            continue
        parts: list[str] = []
        for cond, ss in by_expr.items():
            who = " or ".join(f"{by} == {segment_value(x)!r}" for x in ss)
            parts.append(f"({who})" if cond is None else f"(({who}) and ({cond}))")
        availability[alt] = " or ".join(parts)
    spec = {k: v for k, v in first.items() if k not in ("utilities", "availability")}
    spec["alternatives"] = alternatives
    spec["keys"] = segment_key(by, segs)
    spec["utilities"] = utilities
    if availability:
        spec["availability"] = availability
    return spec, table, from_


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--by", required=True, help="chooser column that names the segment")
    a.add_argument("--out", required=True)
    a.add_argument("segments", nargs="+", help="segment=DIR")
    o = a.parse_args(argv)
    segs = [s.split("=", 1) for s in o.segments]
    specs, tables = {}, {}
    for seg, d in segs:
        (y,) = Path(d).glob("*.yaml")
        specs[seg] = load_yaml(y.read_text(encoding="utf-8"))
        values = next(Path(d).glob("*.csv"))
        tables[seg] = pl.read_csv(values, schema_overrides={"index": pl.String}, infer_schema_length=None)
    spec, table, _ = combine(specs, tables, o.by)
    out = Path(o.out)
    out.mkdir(parents=True, exist_ok=True)
    name = spec["model"]
    (out / f"{name}.yaml").write_text(yaml.safe_dump(spec, sort_keys=False, width=10_000), encoding="utf-8")
    table.write_csv(out / f"{name}.csv")
    print(f"{out / name}.yaml: {table['name'].n_unique()} coefficients over {len(segs)} segments")


if __name__ == "__main__":
    main()
