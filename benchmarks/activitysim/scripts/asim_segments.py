"""Merge one model's per-segment specs (from asim_spec.py) into one spec whose
coefficients are indexed by a chooser column, as ActivitySim's SPEC_SEGMENTS become in
choicegraph.

    python benchmarks/activitysim/scripts/asim_segments.py --by chooser.primary_purpose \
        --out DIR work=/tmp/sf/work school=/tmp/sf/school ...

Each DIR holds the spec YAML and coefficient CSV that asim_spec.py wrote for one segment.
A term p.NAME * EXPR becomes p.NAME[BY] * EXPR, with NAME's value for each segment and 0
for segments that leave the term out. A NAME that two segments use with different
expressions, or in different alternatives, gets a numbered name per use, so no segment
picks up another's term.
An alternative's availability holds for the segments that set it, and only for them.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import polars as pl
import yaml

TERM = re.compile(r"^p\.(\w+)(?: \* (.+))?$", re.S)


def terms(utility: list) -> list[tuple[str, str | None]]:
    """(NAME, EXPR) of each p.NAME * EXPR term; a 0 adds nothing."""
    out = []
    for t in utility:
        if str(t).strip() == "0":
            continue
        m = TERM.match(str(t).strip())
        if not m:
            raise SystemExit(f"cannot read term {t!r}")
        out.append((m.group(1), m.group(2)))
    return out


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("--by", required=True, help="chooser column that names the segment")
    a.add_argument("--out", required=True)
    a.add_argument("segments", nargs="+", help="segment=DIR")
    o = a.parse_args(argv)
    segs = [s.split("=", 1) for s in o.segments]
    specs, values = {}, {}
    for seg, d in segs:
        (y,) = Path(d).glob("*.yaml")
        specs[seg] = yaml.safe_load(y.read_text())
        c = pl.read_csv(next(Path(d).glob("*.csv")))
        values[seg] = dict(zip(c["name"], c["value"]))
    first = specs[segs[0][0]]
    alts = first["alternatives"]
    # A term is NAME * EXPR in a set of alternatives. Two segments share a merged
    # coefficient only where they use NAME with the same expression in the same
    # alternatives; otherwise each pattern gets its own numbered name.
    pattern: dict[str, dict[tuple[str, str | None], frozenset]] = {}
    for seg, _ in segs:
        alts_of: dict[tuple[str, str | None], set] = {}
        for alt in alts:
            for t in terms(specs[seg]["utilities"][alt]):
                alts_of.setdefault(t, set()).add(alt)
        pattern[seg] = {t: frozenset(a) for t, a in alts_of.items()}
    kinds: dict[str, list[tuple[str | None, frozenset]]] = {}  # NAME -> distinct (EXPR, alts)
    for seg, _ in segs:
        for (name, expr), a in pattern[seg].items():
            kinds.setdefault(name, [])
            if (expr, a) not in kinds[name]:
                kinds[name].append((expr, a))

    def merged(name, expr, a):
        k = kinds[name]
        return name if len(k) == 1 else f"{name}_{k.index((expr, a)) + 1}"

    used: dict[str, dict[str, float]] = {}  # merged name -> segment -> value
    order: dict[tuple[str, str | None], None] = {}
    per_alt: dict[str, list[tuple[str, str | None]]] = {alt: [] for alt in alts}
    for seg, _ in segs:
        for (name, expr), a in pattern[seg].items():
            m = merged(name, expr, a)
            used.setdefault(m, {})[seg] = values[seg][name]
            order.setdefault((m, expr), None)
            for alt in alts:
                if alt in a and (m, expr) not in per_alt[alt]:
                    per_alt[alt].append((m, expr))
    rank = {k: i for i, k in enumerate(order)}
    utilities = {}
    for alt in alts:
        ts = sorted(per_alt[alt], key=rank.__getitem__)
        utilities[alt] = [f"p.{m}[{o.by}]" + (f" * {e}" if e else "") for m, e in ts] or [0]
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
    spec["utilities"] = utilities
    if availability:
        spec["availability"] = availability
    name = first["model"]
    (out / f"{name}.yaml").write_text(yaml.safe_dump(spec, sort_keys=False, width=10_000))
    rows = [(m, seg, used[m].get(seg, 0.0)) for m in used for seg, _ in segs]
    pl.DataFrame(rows, schema=["name", "index", "value"], orient="row").write_csv(out / f"{name}.csv")
    print(f"{out / name}.yaml: {len(used)} coefficients over {len(segs)} segments")


if __name__ == "__main__":
    main()
