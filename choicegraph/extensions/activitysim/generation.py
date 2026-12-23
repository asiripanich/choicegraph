"""The generation kind: a frequency choice that makes new rows (tours, stops).

Each alternative of the choice stands for counts of row types, read from an
alternatives table (ActivitySim's *_frequency_alternatives.csv, a file the spec names
under files:), whose alt column holds the spec's alternative labels:

    alt,work,school
    work1,1,0
    work_and_school,1,1

The step's `with:` names everything the rows get, so nothing is hidden:

    makes:   tours                    # entity the new rows belong to
    link:    person                   # link from the new rows to the choosers, or
                                      # {person: point_person}: a link of the new rows that
                                      # takes the chooser's column (a household's tours
                                      # belong to its point person)
    counts:  mtf_alts                 # the alternatives table; left out, it is the spec's
                                      # alternatives_from: table (96 non-mandatory alternatives)
                                      # or the only table under its files:
    types:   [work, school]           # count columns, in the order rows are numbered
    type_values: {out: true, in: false}   # optional: the value each type stores in the type column,
                                      # where the type's own name is not what the table holds
    order:   [school, work]           # optional: another order of the types, where the model fixes types:
    columns:                          # where the row's type and numbers go
      type: tour_type                 #   required
      num: tour_num                   #   1.. across a chooser's new rows (optional)
      count: tour_count               #   how many new rows the chooser has (optional)
      type_num: tour_type_num         #   1.. within the type (optional)
      type_count: tour_type_count     #   how many of the type (optional)
    set: {tour_category: mandatory}   # fixed values (optional)
    links:                            # links of the new rows, by type, from the chooser's links (optional)
      destination: {work: workplace_zone_id, school: school_zone_id}
    add: 1                            # optional: each type gets this many rows more than its
                                      # count (a tour leg has one trip more than it has stops)
    last:                             # optional: columns the last row of each type takes from
      purpose: {out: primary_purpose, in: return_purpose}   # a chooser column, by type
    slots:                            # instead of types: each alternative lists its rows
      tour_type:                      #   one slot at a time (ActivitySim's ALTS_TABLE_STRUCTURE
        columns: [purpose1, purpose2] #   in joint_tour_frequency_composition): a slot makes a
        values: {5: shopping, 6: othmaint}   # row when its code is in values:, of that type,
      composition:                    #   and the row's other columns take the same slot's
        columns: [party1, party2]     #   values; rows are numbered in slot order. The key
        values: {1: adults, 2: children, 3: mixed}   # that names columns: type: is required
    extend:                           # optional: ActivitySim's extend_tour_counts
      probs: non_mandatory_tour_frequency_extension_probs.csv   # beside the step's own file
      by: [ptype, has_mandatory_tour, has_joint_tour]           # chooser columns the file matches

With extend:, a chooser with 1 to 4 rows in all may get more rows of a type whose count
is the most any alternative has (2 escort tours, 1 of the others): 0, 1 or 2 more, drawn
with the cumulative probabilities 0_tours, 1_tours, 2_tours of the file's row that matches
the chooser's `by` columns and the type (nonmandatory_tour_type, 1 for the first type in
types:). Each type draws from its own random stream, keyed by chooser. Micro mode only.

Every logged choice row makes its rows with the row's weight, so in micro mode
each chooser gets the rows of its chosen alternative, and in fractional mode a
segment gets the rows of every alternative, weighted by its probability.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.extend import KEY_ROWS, DataError, Kind, SpecError, never

_KEYS = {
    "makes",
    "link",
    "counts",
    "types",
    "type_values",
    "slots",
    "columns",
    "set",
    "links",
    "extend",
    "add",
    "last",
    "order",
}
_EXTEND = ["0_tours", "1_tours", "2_tours"]
_COLUMNS = {"type", "num", "count", "type_num", "type_count"}


def generation(step, model, compiled):
    opts = _options(step, model)
    entities = step.project.declarations.entities
    entity = model.alternatives_from if model.alternatives_from in entities else None
    # the columns of the choosers the new rows copy or count from: all that is kept of them after the run
    prepared = step.prepare(model)
    key = entities[model.choosers].key
    known = {*prepared.rows.columns, *(model.prepare.columns if model.prepare else ())}
    wanted = dict.fromkeys(c for c in _chooser_columns(opts) if c in known and c != key)
    result = prepared.run(compiled, keep=list(wanted), entity=entity)
    choosers = result.kept if result.kept is not None else pl.DataFrame({key: result.keys})  # aligned to result.keys
    _make(step, model, opts, result, choosers)
    return result


def remake(step, model, choosers: pl.DataFrame, options: np.ndarray, labels: list[str]) -> np.ndarray:
    """The rows the step makes for these choosers (their rows as the step reads them: its prepare: columns made)
    at these choices (each as the step logs it: the alternative's number, or the key of the alternatives table's
    row; labels: the alternatives' names, as the step's ChoiceResult has them), added to the tables, extend: drawn
    from the run's own streams; their keys. A calibration's stand-in for
    each alternative (core.calibrate), on tables it puts back."""
    opts = _options(step, model)
    key = step.project.declarations.entities[model.choosers].key
    wanted = [c for c in dict.fromkeys(_chooser_columns(opts)) if c in choosers.columns and c != key]
    keys = choosers[key].to_numpy().astype(np.int64)
    result = _Chosen(keys, np.ones(keys.size), labels, np.asarray(options))
    return _make(step, model, opts, result, choosers.select(key, *wanted))


class _Chosen:
    """What _make reads of a ChoiceResult."""

    def __init__(self, keys: np.ndarray, weight: np.ndarray, labels: list[str], options: np.ndarray):
        self.keys, self.weight, self.labels, self.options = keys, weight, labels, options


def made(model, options) -> tuple[str, str, set[str], pl.DataFrame | None]:
    """(the table the step's rows go to, their link to the choosers, the columns the step gives them: type and
    numbers, set:, links:, last:; the rows it can make as far as type and set: tell them apart, one per type, or
    None for slots:)."""
    cols = options.get("columns") or {}
    given = {*cols.values(), *(options.get("set") or {}), *(options.get("links") or {}), *(options.get("last") or {})}
    for slot in (options.get("slots") or {}).values():
        given |= set(slot.get("columns") or [])
    link = _link(options)[0]
    possible = None
    if options.get("types") and "type" in cols:
        shown = options.get("type_values") or {}
        possible = pl.DataFrame({cols["type"]: [shown.get(t, t) for t in options["types"]]})
        possible = possible.with_columns(pl.lit(v).alias(c) for c, v in (options.get("set") or {}).items())
    return options["makes"], link, given | {link}, possible


def _make(step, model, opts, result, choosers) -> np.ndarray:
    """The rows of the choices in result, added to the table they belong to; their keys."""
    entities = step.project.declarations.entities
    entity = model.alternatives_from if model.alternatives_from in entities else None
    if entity is None:
        labels, chosen = result.labels, result.options
    else:  # the choice is logged as the alternatives table's key
        keys = np.sort(step.table(entity)[entities[entity].key].to_numpy())
        labels, chosen = [str(k) for k in keys], np.searchsorted(keys, result.options)
    if "slots" in opts:
        rows = make_slot_rows(result, _slots(step, model, opts, labels, chosen), opts)
    else:
        counts = _counts(step, model, opts, labels)
        per = counts[chosen] + opts.get("add", 0)  # logged rows x types
        if opts.get("extend"):
            per = _extend(step, model, opts, choosers, result, per, counts.max(axis=0))
        rows = make_rows(result, per, opts)
        del per, counts
    if rows.height:
        entity = step.project.declarations.entities[opts["makes"]]
        keys = step.new_keys(opts["makes"], rows["_parent"].to_numpy(), _ordinals(step, model, rows))
        new = rows.drop("_parent", "_last", "_ordinal", "_type").with_columns(pl.Series(entity.key, keys))
        at = _rows_at(step, model, choosers, rows)
        new = new.with_columns(_last_values(step, model, opts, choosers, rows, at))
        new = new.with_columns(
            pl.lit(None).alias(a) for a in entity.attrs if a not in new.columns
        )  # filled later (start, end)
        step.world.add(opts["makes"], new)
        name, column = _link(opts)
        link = step.project.declarations.link(opts["makes"], name)
        if column is None:
            step.world.link(link.id, keys, rows["_parent"].to_numpy().astype(np.int64))
        else:
            parent = _chooser_values(model, choosers, at, column)  # a Series: no NumPy copy of the whole column
            ok = parent.is_not_null().to_numpy()
            step.world.link(link.id, keys[ok], parent.filter(ok).cast(pl.Int64).to_numpy())
        _set_links(step, model, opts, choosers, rows, keys, at)
        return keys
    return np.empty(0, dtype=np.int64)


def _chooser_columns(opts) -> list[str]:
    """The chooser columns read after the run: the ones copied to the new rows (links:, last:), the link's
    column and the ones extend: counts by."""
    copied = [c for k in ("links", "last") for by_type in (opts.get(k) or {}).values() for c in by_type.values()]
    column = _link(opts)[1]
    return [*copied, *([column] if column else []), *((opts.get("extend") or {}).get("by") or [])]


def _ordinals(step, model, rows: pl.DataFrame) -> np.ndarray | None:
    """Each new row's number under its chooser, for its key. In a micro run it is the row's
    type and its number within the type (or its slot), so a chooser who makes one more
    school tour in a scenario keeps the keys, and so the random draws, of the work tours.
    A fractional run makes rows for every alternative of a chooser, so there the rows are
    numbered as they come."""
    if step.mode != "micro":
        return None
    ordinals = rows["_ordinal"].to_numpy()
    if (ordinals <= 0).any():
        raise DataError(
            f"{model.name}: a chooser makes more rows of one type than keys have room for "
            f"({KEY_ROWS - 1} rows a chooser, shared evenly by the types)"
        )
    return ordinals


def writes(model, options) -> list[str]:
    """New rows of the table it makes, for lint and the graph."""
    return [options["makes"]]


def reads(model, options) -> list[str]:
    """The chooser columns that with: copies to the new rows or extends their counts by."""
    copied = [c for k in ("links", "last") for by_type in (options.get(k) or {}).values() for c in by_type.values()]
    parent = [] if isinstance(options["link"], str) else list(options["link"].values())
    out = [f"{model.choosers}.{c}" for c in (*copied, *parent, *(options.get("extend") or {}).get("by", []))]
    table = _table(model, options)
    if table is not None:  # the counts of each type per alternative: a small table, read whole
        out.append(table)
    return out


KIND = Kind(run=generation, writes=writes, reads=reads, plain=True, meets=never, made=made, remake=remake)


def _table(model, opts) -> str | None:
    """The table of the counts of each type by alternative: counts:, else the spec's own."""
    if opts.get("counts"):
        return opts["counts"]
    if isinstance(model.alternatives_from, str):
        return model.alternatives_from
    files = list(model.files or {})
    return files[0] if len(files) == 1 else None


def _link(opts) -> tuple[str, str | None]:
    """link: names a link to the choosers, or {link: chooser column}."""
    link = opts["link"]
    return (link, None) if isinstance(link, str) else next(iter(link.items()))


def _rows_at(step, model, choosers, rows) -> np.ndarray:
    """Each new row's chooser, as a row number of choosers."""
    by_key = choosers[step.project.declarations.entities[model.choosers].key].to_numpy()
    order = np.argsort(by_key)
    return order[np.searchsorted(by_key, rows["_parent"].to_numpy(), sorter=order)]


def _chooser_values(model, choosers, at, column) -> pl.Series:
    if column not in choosers.columns:
        raise SpecError(f"{model.name}: link: takes {column!r}, which is not a column of {model.choosers}")
    return choosers[column].gather(at)


def _set_links(step, model, opts, choosers, rows, keys, at) -> None:
    """links: each new row's link takes its chooser's value of the column its type names."""
    decl = step.project.declarations
    types = rows["_type"]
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
            m = (types == typ).to_numpy()
            v = choosers[col].gather(at[m])  # only the rows of this type, typed: no object array
            ok = v.is_not_null().to_numpy()
            src.append(keys[m][ok])
            dst.append(v.filter(ok).cast(pl.Int64).to_numpy())
        if src and sum(len(a) for a in src):
            step.world.link(link.id, np.concatenate(src), np.concatenate(dst))


def _last_values(step, model, opts, choosers, rows, at) -> list[pl.Series]:
    """last: the last new row of each type takes its chooser's value of the column its type
    names; the other rows are left empty."""
    types, last = rows["_type"], rows["_last"].to_numpy()
    out = []
    for name, by_type in (opts.get("last") or {}).items():
        if name not in step.project.declarations.entities[opts["makes"]].attrs:
            raise SpecError(f"{model.name}: last: {name!r} is not a column of {opts['makes']}")
        values = None
        for typ, col in by_type.items():
            if typ not in opts["types"] or col not in choosers.columns:
                raise SpecError(
                    f"{model.name}: last: {name}: {typ}: {col} needs a type in types: and a column of {model.choosers}"
                )
            m = (types == typ).to_numpy() & last
            got = choosers[col].gather(at[m])
            if values is None:
                values = pl.repeat(None, rows.height, dtype=got.dtype, eager=True).alias(name)
            values = values.scatter(np.flatnonzero(m), got.cast(values.dtype))
        out.append(values if values is not None else pl.repeat(None, rows.height, eager=True).alias(name))
    return out


def make_rows(result, per: np.ndarray, opts: dict) -> pl.DataFrame:
    """One row per count of each type in each logged choice row.

    per: (logged rows x types) counts, in the order of opts["types"]."""
    types, cols = opts["types"], opts["columns"]
    n = per.sum(axis=1)
    cells = per.ravel()  # one count per (logged row, type), row by row
    total = int(cells.sum())
    # the columns are made one at a time and kept in the smallest type that holds them (counts and 1.. numbers
    # are small), so no more than a few arrays of one value per new row are alive at once
    out: dict = {"_parent": np.repeat(result.keys, n), "weight": np.repeat(result.weight, n)}
    # type_idx: each cell's type, as often as its count; type_num and num: 1.. within the cell and within the row
    type_idx = np.repeat(np.tile(np.arange(len(types), dtype=np.int16), len(per)), cells)
    out["_type"] = pl.Series(types, dtype=pl.String).gather(type_idx)
    shown = opts.get("type_values")
    out[cols["type"]] = pl.Series([shown[t] for t in types]).gather(type_idx) if shown else out["_type"]
    type_num = _within(np.cumsum(cells) - cells, cells, total)
    if "num" in cols:
        out[cols["num"]] = _within(np.cumsum(n) - n, n, total)
    if "count" in cols:
        out[cols["count"]] = np.repeat(n.astype(np.int16), n)
    if "type_num" in cols:
        out[cols["type_num"]] = type_num
    type_count = np.repeat(cells.astype(np.int16), cells)
    if "type_count" in cols:
        out[cols["type_count"]] = type_count
    out["_last"] = type_num == type_count
    span = (KEY_ROWS - 1) // len(types)  # each type's share of a chooser's key numbers; 0 marks a row past it
    out["_ordinal"] = np.where(type_num <= span, type_idx.astype(np.int32) * span + type_num, 0).astype(np.int32)
    df = pl.DataFrame(out)
    for c, v in (opts.get("set") or {}).items():
        df = df.with_columns(pl.lit(v).alias(c))
    return df


def _within(start: np.ndarray, count: np.ndarray, total: int) -> np.ndarray:
    """1.. within each run of `count` rows, the runs starting at `start` (row numbers), as Int16 (a run is short)."""
    return (np.arange(total, dtype=np.int32) - np.repeat(start.astype(np.int32), count) + 1).astype(np.int16)


def make_slot_rows(result, slots: dict[str, np.ndarray], opts: dict) -> pl.DataFrame:
    """One row per filled slot of each logged choice row, in slot order.

    slots: column name -> (logged rows x slots) values, None where the slot makes no row;
    the type column's None marks the empty slots."""
    cols = opts["columns"]
    typ = slots[cols["type"]]
    filled = typ != None  # noqa: E711  (elementwise on the object array)
    n = filled.sum(axis=1)
    i, j = np.nonzero(filled)  # row-major: logged row, then slot order
    types = typ[i, j].astype(str)
    out: dict = {"_parent": result.keys[i], "weight": result.weight[i], cols["type"]: types, "_type": types}
    for name, v in slots.items():
        if name != cols["type"]:
            out[name] = v[i, j]
    num = np.arange(len(i)) - np.repeat(np.cumsum(n) - n, n) + 1
    type_num, type_count = np.zeros(len(i), int), np.zeros(len(i), int)
    for t in np.unique(types):
        m = types == t
        rows_m = i[m]
        # 1.. within the type, per logged row, in slot order
        first = np.r_[True, rows_m[1:] != rows_m[:-1]]
        start = np.flatnonzero(first)
        tn = np.arange(m.sum()) - np.repeat(start, np.diff(np.r_[start, m.sum()])) + 1
        type_num[m] = tn
        type_count[m] = np.repeat(np.diff(np.r_[start, m.sum()]), np.diff(np.r_[start, m.sum()]))
    if "num" in cols:
        out[cols["num"]] = num
    if "count" in cols:
        out[cols["count"]] = np.repeat(n, n)
    if "type_num" in cols:
        out[cols["type_num"]] = type_num
    if "type_count" in cols:
        out[cols["type_count"]] = type_count
    out["_last"] = type_num == type_count
    out["_ordinal"] = np.where(j + 1 < KEY_ROWS, j + 1, 0)  # the slot's place; 0 marks a slot past the key numbers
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
    missing = [k for k in ("makes", "link", "columns") if k not in opts]
    if "types" not in opts and "slots" not in opts:
        missing.append("types (or slots)")
    if missing:
        raise SpecError(f"{where}: with: needs {missing}")
    if "types" in opts and "slots" in opts:
        raise SpecError(f"{where}: with: takes types: (count columns) or slots:, not both")
    if "slots" in opts:
        opts = {**opts, "types": _slot_types(where, opts)}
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
    if not isinstance(opts.get("add", 0), int) or opts.get("add", 0) < 0:
        raise SpecError(f"{where}: add: is a whole number of rows each type gets more than its count")
    if not opts["types"] or not all(isinstance(t, str) for t in opts["types"]):
        raise SpecError(f"{where}: types: lists the count columns, e.g. [work, school]")
    if "type_values" in opts and (
        "slots" in opts or not isinstance(opts["type_values"], dict) or set(opts["type_values"]) != set(opts["types"])
    ):
        raise SpecError(
            f"{where}: type_values: gives a value for every one of types: {opts['types']}, and works with types:, not slots:"
        )
    if "order" in opts:
        if "slots" in opts or sorted(map(str, _listed(opts["order"]))) != sorted(opts["types"]):
            raise SpecError(f"{where}: order: lists every one of types: once, {opts['types']}")
        opts = {**opts, "types": list(opts["order"])}
    return opts


def _listed(v) -> list:
    return v if isinstance(v, list) else [v]


def _slot_types(where, opts) -> list[str]:
    """Check slots: and return the row types its type slot can make, in code order."""
    slots, cols = opts["slots"], opts["columns"]
    if not isinstance(slots, dict) or cols.get("type") not in slots:
        raise SpecError(f"{where}: slots: maps column names to {{columns:, values:}}, one of them {cols.get('type')!r}")
    width = None
    for name, slot in slots.items():
        if not isinstance(slot, dict) or set(slot) != {"columns", "values"} or not isinstance(slot["values"], dict):
            raise SpecError(f"{where}: slots: {name}: needs columns: (one per slot) and values: (code: value)")
        if width is not None and len(slot["columns"]) != width:
            raise SpecError(f"{where}: slots: every entry lists the same number of columns")
        width = len(slot["columns"])
    if opts.get("extend") or opts.get("add"):
        raise SpecError(f"{where}: extend: and add: work with types:, not slots:")
    values = slots[cols["type"]]["values"]
    return list(dict.fromkeys(str(values[k]) for k in sorted(values)))


def _slots(step, model, opts, labels, chosen) -> dict[str, np.ndarray]:
    """Each logged row's slot values, by column: (logged rows x slots), None where empty."""
    slots = opts["slots"]
    need = [c for slot in slots.values() for c in slot["columns"]]
    t, _ = _alternatives(step, model, opts, labels, need)
    typ = opts["columns"]["type"]
    filled = None
    out = {}
    for name in [typ, *[n for n in slots if n != typ]]:
        slot = slots[name]
        codes = t.select(pl.col(c).fill_null(0).cast(pl.Int64) for c in slot["columns"]).to_numpy()
        values = {int(k): v for k, v in slot["values"].items()}
        mapped = np.array([[values.get(int(c)) for c in r] for r in codes], dtype=object).reshape(codes.shape)
        if filled is None:
            filled = mapped != None  # noqa: E711 (elementwise)
        mapped[~filled] = None
        out[name] = mapped[chosen]
    return out


def _alternatives(step, model, opts, labels, need) -> tuple[pl.DataFrame, str]:
    """The alternatives' columns need, one row per label in order, from the counts table (or
    the spec's alternatives table): its alt column holds the labels, or else its key does."""
    table = _table(model, opts)
    entities = step.project.declarations.entities
    if table is None:
        raise SpecError(
            f"{model.name}: with: needs counts: a table, or a spec with alternatives_from: or files: naming one"
        )
    if table not in entities:
        raise SpecError(f"{model.name}: counts table {table} is not declared in entities.yaml")
    t = step.table(table)
    key = entities[table].key
    where = f"the {table} table"
    if key == "alt" or "alt" not in t.columns:
        t = t.with_columns(pl.col(key).cast(pl.String).alias("alt"))
    missing = [c for c in ["alt", *need] if c not in t.columns]
    if missing:
        raise SpecError(f"{model.name}: {where} lacks columns {missing}")
    t = t.with_columns(pl.col("alt").cast(pl.String))
    absent = sorted(set(labels) - set(t["alt"]))
    if absent:
        raise SpecError(f"{model.name}: {where} has no row for alternatives {absent}")
    return pl.DataFrame({"alt": labels}).join(t, on="alt", how="left", maintain_order="left"), where


def _counts(step, model, opts, labels) -> np.ndarray:
    """(alternatives x types) counts, in the order of labels."""
    t, _ = _alternatives(step, model, opts, labels, opts["types"])
    return t.select(opts["types"]).to_numpy().astype(np.int64)


def _extend(step, model, opts, choosers, result, per, most) -> np.ndarray:
    """ActivitySim's extend_tour_counts: more rows of a type whose count is at its most."""
    ext = opts["extend"]
    where = f"{model.name}: extend:"
    if step.mode != "micro":
        raise SpecError(f"{where} draws extra rows, so it runs in micro mode only")
    if not isinstance(ext, dict) or set(ext) != {"probs", "by"}:
        raise SpecError(f"{where} needs probs: (a file in the package) and by: (chooser columns)")
    path = step.file(ext["probs"])  # of whichever folder holds it: a project may overlay only package.yaml
    if path is None:
        raise SpecError(f"{where} probs file {ext['probs']} is not in the package, beside the file that names it")
    probs = pl.read_csv(path, comment_prefix="#")
    by = list(ext["by"])
    missing = [c for c in [*by, "nonmandatory_tour_type", *_EXTEND] if c not in probs.columns]
    if missing:
        raise SpecError(f"{where} {ext['probs']} lacks columns {missing}")
    absent = [c for c in by if c not in choosers.columns]
    if absent:
        raise SpecError(f"{where} by: names {absent}, which are not columns of {model.choosers}")
    at = _rows_at(step, model, choosers, pl.DataFrame({"_parent": result.keys}))
    who = choosers[at].select(*[pl.col(c).cast(pl.Int64) for c in by])
    per = per.copy()
    eligible = (per.sum(axis=1) >= 1) & (per.sum(axis=1) <= 4)
    for i, typ in enumerate(opts["types"]):
        rows = np.flatnonzero(eligible & (per[:, i] == most[i]))
        if not rows.size:
            continue
        p = who[rows].join(
            probs.filter(pl.col("nonmandatory_tour_type") == i + 1).select(*by, *_EXTEND),
            on=by,
            how="left",
            maintain_order="left",
        )
        cum = p.select(_EXTEND).to_numpy().astype(float)
        if np.isnan(cum).any():
            raise SpecError(f"{where} {ext['probs']} has no row for some {typ} choosers' {by}")
        u = step.project.streams.step(f"{model.name}.extend.{typ}").uniform(result.keys[rows])[:, 0]
        per[rows, i] += (u[:, None] >= cum[:, :2]).sum(axis=1)
    return per
