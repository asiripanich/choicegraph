"""Merge one model's per-segment specs (from asim_spec.py) into one spec whose
coefficients are indexed by a chooser column, as ActivitySim's SPEC_SEGMENTS become in
choicegraph.

    python benchmarks/activitysim/scripts/asim_segments.py --by chooser.primary_purpose \
        --out DIR work=/tmp/sf/work school=/tmp/sf/school ...

Each DIR holds the spec YAML and coefficient CSV that asim_spec.py wrote for one segment.
A term p.NAME * EXPR becomes p.NAME[BY] * EXPR, and p.NAME[alt] * EXPR becomes
p.NAME[BY, alt] * EXPR, with NAME's values for each segment and 0 for segments that
leave the term out. A NAME that two segments use with different expressions gets a
numbered name per use, so no segment picks up another's term.
An alternative's availability holds for the segments that set it, and only for them.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import polars as pl
import yaml

TERM = re.compile(r"^p\.(\w+)(\[alt\])?(?: \* (.+))?$", re.S)


def terms(utilities: list) -> list[tuple[str, bool, str | None]]:
    """(NAME, has [alt], EXPR) of each term; a 0 adds nothing."""
    out = []
    for t in utilities:
        if str(t).strip() == "0":
            continue
        m = TERM.match(str(t).strip())
        if not m:
            raise SystemExit(f"cannot read term {t!r}")
        out.append((m.group(1), bool(m.group(2)), m.group(3)))
    return out


def merge(specs: dict[str, dict], tables: dict[str, pl.DataFrame], by: str) -> tuple[list, pl.DataFrame]:
    """The merged utilities and coefficient table of `{segment: spec}`, indexed by
    the key that `segment_key(by)` declares."""
    segs = list(specs)
    rows_of = {seg: {r["name"]: r for r in tables[seg].iter_rows(named=True)} for seg in segs}
    kinds: dict[str, list[tuple[bool, str | None]]] = {}  # NAME -> distinct uses
    order: dict[tuple[str, bool, str | None], list[str]] = {}  # term -> segments that have it
    for seg in segs:
        for name, alt, expr in terms(specs[seg]["utilities"]):
            if (alt, expr) not in kinds.setdefault(name, []):
                kinds[name].append((alt, expr))
            order.setdefault((name, alt, expr), []).append(seg)
    utilities, rows, columns = [], [], {}
    for (name, alt, expr), have in order.items():
        k = kinds[name]
        merged = name if len(k) == 1 else f"{name}_{k.index((alt, expr)) + 1}"
        key = f"{by.split('.')[-1]}, alt" if alt else by.split(".")[-1]
        utilities.append(f"p.{merged}[{key}]" + (f" * {expr}" if expr else ""))
        filled = dict.fromkeys(
            c for seg in have for c, v in rows_of[seg][name].items() if c not in ("name", "index") and v is not None
        )
        columns |= filled
        for seg in segs:
            row = {"name": merged, "index": seg}
            for c in filled:
                v = rows_of[seg][name][c] if seg in have else None
                row[c] = 0.0 if v is None else v
            rows.append(row)
    named = [c for c in columns if c != "value"]
    schema = {"name": pl.String, "index": pl.String, "value": pl.Float64, **{c: pl.Float64 for c in named}}
    return utilities or [0], pl.DataFrame(rows, schema=schema)


def segment_key(by: str, segments: list[str]) -> dict:
    """The keys: entry for the column the segments are read from."""
    return {by.split(".")[-1]: {"from": by, "values": segments}}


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
        specs[seg] = yaml.safe_load(y.read_text())
        tables[seg] = pl.read_csv(next(Path(d).glob("*.csv")), schema_overrides={"index": pl.String})
    utilities, table = merge(specs, tables, o.by)
    first = specs[segs[0][0]]
    alts = first["alternatives"]
    availability = {}
    for alt in alts:
        by_expr: dict[str | None, list[str]] = {}
        for seg, _ in segs:
            by_expr.setdefault((specs[seg].get("availability") or {}).get(alt), []).append(seg)
        if list(by_expr) == [None]:
            continue
        if None not in by_expr and len(by_expr) == 1:
            availability[alt] = next(iter(by_expr))
            continue
        if len(by_expr) == 2 and None in by_expr:  # the segments name every value of BY
            expr = next(e for e in by_expr if e is not None)
            availability[alt] = " or ".join(f"{o.by} == '{x}'" for x in by_expr[None]) + f" or ({expr})"
            continue
        parts = []
        for expr, ss in by_expr.items():
            who = " or ".join(f"{o.by} == '{x}'" for x in ss)
            parts.append(f"({who})" if expr is None else f"(({who}) and ({expr}))")
        availability[alt] = " or ".join(parts)
    out = Path(o.out)
    out.mkdir(parents=True, exist_ok=True)
    spec = {k: v for k, v in first.items() if k not in ("utilities", "availability")}
    spec["keys"] = segment_key(o.by, [seg for seg, _ in segs])
    spec["utilities"] = utilities
    if availability:
        spec["availability"] = availability
    name = first["model"]
    (out / f"{name}.yaml").write_text(yaml.safe_dump(spec, sort_keys=False, width=10_000))
    table.write_csv(out / f"{name}.csv")
    print(f"{out / name}.yaml: {table['name'].n_unique()} coefficients over {len(segs)} segments")


if __name__ == "__main__":
    main()
