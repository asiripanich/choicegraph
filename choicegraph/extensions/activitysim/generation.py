"""The generation kind: a frequency choice that makes new rows (tours, stops).

Each alternative of the choice stands for counts of row types, read from a
CSV the project owns (ActivitySim's *_frequency_alternatives.csv):

    alt,work,school
    work1,1,0
    work_and_school,1,1

The step's `with:` names everything the rows get, so nothing is hidden:

    makes:   tours                    # entity the new rows belong to
    link:    person                   # link from the new rows to the choosers, or
                                      # {person: point_person}: a link of the new rows that
                                      # takes the chooser's column (a household's tours
                                      # belong to its point person)
    counts:  mandatory_tour_frequency_alternatives.csv   # beside package.yaml
    types:   [work, school]           # count columns, in the order rows are numbered
    columns:                          # where the row's type and numbers go
      type: tour_type                 #   required
      num: tour_num                   #   1.. across a chooser's new rows (optional)
      count: tour_count               #   how many new rows the chooser has (optional)
      type_num: tour_type_num         #   1.. within the type (optional)
      type_count: tour_type_count     #   how many of the type (optional)
    set: {tour_category: mandatory}   # fixed values (optional)
    links:                            # links of the new rows, by type, from the chooser's links (optional)
      destination: {work: work_zone, school: school_zone}
    lasts: year                       # year: the rows are gone next year; forever: they stay

Every logged choice row makes its rows with the row's weight, so in micro mode
each chooser gets the rows of its chosen alternative, and in fractional mode a
segment gets the rows of every alternative, weighted by its probability.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from ...core.choice import run_named
from ...spec import SpecError

_KEYS = {"makes", "link", "counts", "types", "columns", "set", "lasts", "links"}
_COLUMNS = {"type", "num", "count", "type_num", "type_count"}


def generation(step, model, compiled):
    opts = _options(step, model)
    choosers = step.choosers(model)
    data = step.snapshot.context(model.choosers, choosers=choosers, table=step.table)
    result = run_named(
        compiled,
        data,
        choosers,
        year=step.year,
        streams=step.project.streams,
        kind=step.mode,
        explain=step.step.options.get("explain", True),
    )
    rows = make_rows(result, _counts(step, model, opts, result.labels), opts)
    if rows.height:
        entity = step.project.declarations.entities[opts["makes"]]
        keys = step.world.new_keys(opts["makes"], rows.height)
        new = rows.drop("_parent").with_columns(pl.Series(entity.key, keys))
        new = new.with_columns(
            pl.lit(None).alias(a) for a in entity.attrs if a not in new.columns
        )  # filled later (start, end)
        step.world.add(opts["makes"], new, step.year)
        name, column = _link(opts)
        link = step.project.declarations.link(opts["makes"], name)
        parent = rows["_parent"].to_numpy() if column is None else _chooser_values(step, model, choosers, rows, column)
        ok = ~pl.Series(parent).is_null().to_numpy()
        step.world.link(link.id, keys[ok], parent[ok].astype(np.int64), step.year)
        _set_links(step, model, opts, choosers, rows, keys)
        if opts["lasts"] == "year":
            step.world.remove(opts["makes"], keys, step.year + 1)
    return result


def _link(opts) -> tuple[str, str | None]:
    """link: names a link to the choosers, or {link: chooser column}."""
    link = opts["link"]
    return (link, None) if isinstance(link, str) else next(iter(link.items()))


def _rows_at(step, model, choosers, rows) -> np.ndarray:
    """Each new row's chooser, as a row number of choosers."""
    by_key = choosers[step.project.declarations.entities[model.choosers].key].to_numpy()
    order = np.argsort(by_key)
    return order[np.searchsorted(by_key, rows["_parent"].to_numpy(), sorter=order)]


def _chooser_values(step, model, choosers, rows, column) -> np.ndarray:
    if column not in choosers.columns:
        raise SpecError(f"{model.name}: link: takes {column!r}, which is not a column of {model.choosers}")
    return choosers[column].to_numpy()[_rows_at(step, model, choosers, rows)]


def _set_links(step, model, opts, choosers, rows, keys) -> None:
    """links: each new row's link takes its chooser's value of the column its type names."""
    decl = step.project.declarations
    at = _rows_at(step, model, choosers, rows)
    types = rows[opts["columns"]["type"]].to_numpy()
    for name, by_type in (opts.get("links") or {}).items():
        link = decl.link(opts["makes"], name)
        if link is None or link.many:
            raise SpecError(f"{model.name}: links: {name!r} is not a link to one row from {opts['makes']}")
        src, dst = [], []
        for typ, col in by_type.items():
            if typ not in opts["types"] or col not in choosers.columns:
                raise SpecError(
                    f"{model.name}: links: {name}: {typ}: {col} needs a type in types: and a column of {model.choosers}"
                )
            m = types == typ
            v = choosers[col].to_numpy()[at[m]]
            ok = ~pl.Series(v).is_null().to_numpy()
            src.append(keys[m][ok])
            dst.append(v[ok])
        if src and sum(len(a) for a in src):
            step.world.link(link.id, np.concatenate(src), np.concatenate(dst).astype(np.int64), step.year)


def make_rows(result, counts: np.ndarray, opts: dict) -> pl.DataFrame:
    """One row per count of each type in each logged choice row's alternative.

    counts: (alternatives x types) array, in the order of result.labels and opts["types"]."""
    types, cols = opts["types"], opts["columns"]
    per = counts[result.options]  # logged rows x types
    n = per.sum(axis=1)
    parent = np.repeat(result.keys, n)
    weight = np.repeat(result.weight, n)
    type_idx = np.concatenate([np.repeat(np.arange(len(types)), r) for r in per]) if n.sum() else np.array([], int)
    type_num = np.concatenate([np.arange(1, c + 1) for r in per for c in r]) if n.sum() else np.array([], int)
    num = np.concatenate([np.arange(1, k + 1) for k in n]) if n.sum() else np.array([], int)
    out = {"_parent": parent, "weight": weight, cols["type"]: np.asarray(types, dtype=object)[type_idx].astype(str)}
    if "num" in cols:
        out[cols["num"]] = num
    if "count" in cols:
        out[cols["count"]] = np.repeat(n, n)
    if "type_num" in cols:
        out[cols["type_num"]] = type_num
    if "type_count" in cols:
        out[cols["type_count"]] = np.repeat(per, n, axis=0)[np.arange(len(parent)), type_idx] if n.sum() else num
    df = pl.DataFrame(out)
    for c, v in (opts.get("set") or {}).items():
        df = df.with_columns(pl.lit(v).alias(c))
    return df


def _options(step, model) -> dict:
    where = f"{model.name} (kind activitysim.generation)"
    opts = step.step.options.get("with") or {}
    unknown = set(opts) - _KEYS
    if unknown:
        raise SpecError(f"{where}: unknown with: keys {sorted(unknown)}; use {sorted(_KEYS)}")
    missing = [k for k in ("makes", "link", "counts", "types", "columns", "lasts") if k not in opts]
    if missing:
        raise SpecError(f"{where}: with: needs {missing}")
    decl = step.project.declarations
    if opts["makes"] not in decl.entities:
        raise SpecError(f"{where}: makes {opts['makes']!r}, which is not a declared entity")
    if not isinstance(opts["link"], str) and not (isinstance(opts["link"], dict) and len(opts["link"]) == 1):
        raise SpecError(f"{where}: link: is a link to {model.choosers}, or one {{link: chooser column}}")
    name, column = _link(opts)
    link = decl.link(opts["makes"], name)
    if link is None or link.many or (column is None and link.target != model.choosers):
        raise SpecError(
            f"{where}: link must name a link from {opts['makes']} to {model.choosers}, or map "
            f"a link of {opts['makes']} to one row to a column of {model.choosers}; "
            f"{opts['link']!r} is neither"
        )
    cols = opts["columns"]
    if not isinstance(cols, dict) or "type" not in cols or set(cols) - _COLUMNS:
        raise SpecError(f"{where}: columns: maps type (required), num, count, type_num, type_count to column names")
    if opts["lasts"] not in ("year", "forever"):
        raise SpecError(f"{where}: lasts: is year (the rows are gone next year) or forever")
    if not opts["types"] or not all(isinstance(t, str) for t in opts["types"]):
        raise SpecError(f"{where}: types: lists the count columns, e.g. [work, school]")
    return opts


def _counts(step, model, opts, labels) -> np.ndarray:
    path = step.package.root / opts["counts"]
    if not path.exists():
        raise SpecError(f"{model.name}: counts file {opts['counts']} is not beside package.yaml")
    t = pl.read_csv(path, comment_prefix="#")
    missing = [c for c in ["alt", *opts["types"]] if c not in t.columns]
    if missing:
        raise SpecError(f"{model.name}: {opts['counts']} lacks columns {missing}")
    t = t.with_columns(pl.col("alt").cast(pl.String))
    absent = sorted(set(labels) - set(t["alt"]))
    if absent:
        raise SpecError(f"{model.name}: {opts['counts']} has no row for alternatives {absent}")
    t = pl.DataFrame({"alt": labels}).join(t, on="alt", how="left", maintain_order="left")
    return t.select(opts["types"]).to_numpy().astype(np.int64)
