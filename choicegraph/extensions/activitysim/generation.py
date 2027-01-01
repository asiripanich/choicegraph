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

from choicegraph.extend import KEY_ROWS, DataError, Kind, SpecError, never, positions

from . import settings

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
    opts = step.options
    entities = step.declarations.entities
    # the columns of the choosers the new rows copy or count from: all that is kept of them after the run
    prepared = step.prepare(model)
    key = entities[model.choosers].key
    known = {*prepared.rows.columns, *(model.prepare.columns if model.prepare else ())}
    wanted = dict.fromkeys(c for c in _chooser_columns(opts) if c in known and c != key)
    result = prepared.run(compiled, keep=list(wanted))
    choosers = result.kept if result.kept is not None else pl.DataFrame({key: result.keys})  # aligned to result.keys
    _make(step, model, opts, result, choosers)
    return result


def remake(step, model, choosers: pl.DataFrame, options: np.ndarray, labels: list[str]) -> np.ndarray:
    """The rows the step makes for these choosers (their rows as the step reads them: its prepare: columns made)
    at these choices (each as the step logs it: the alternative's number, or the key of the alternatives table's
    row; labels: the alternatives' names, as the step's ChoiceResult has them), added to the tables, extend: drawn
    from the run's own streams; their keys. A calibration's stand-in for each alternative
    (core.calibration.calibrate), on tables it puts back."""
    opts = step.options
    entities = step.declarations.entities
    key = entities[model.choosers].key
    wanted = [c for c in dict.fromkeys(_chooser_columns(opts)) if c in choosers.columns and c != key]
    keys = choosers[key].to_numpy().astype(np.int64)
    table = model.alternatives_from if model.alternatives_from in entities else None
    result = _Chosen(keys, np.ones(keys.size), labels, np.asarray(options), table)
    return _make(step, model, opts, result, choosers.select(key, *wanted))


class _Chosen:
    """What _make reads of a ChoiceResult."""

    def __init__(
        self, keys: np.ndarray, weight: np.ndarray, labels: list[str], options: np.ndarray, alternatives: str | None
    ):
        self.keys, self.weight, self.labels, self.options = keys, weight, labels, options
        self.alternatives = alternatives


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
    entities = step.declarations.entities
    if (table := result.alternatives) is None:
        labels, chosen = result.labels, result.options
    else:  # the choice is logged as the alternatives table's key
        keys = np.sort(step.table(table)[entities[table].key].to_numpy())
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
    # also when there are none: the table's columns take their types here, for the steps after this one
    entity = step.declarations.entities[opts["makes"]]
    keys = step.new_keys(opts["makes"], rows["_parent"].to_numpy(), _ordinals(step, model, rows))
    new = rows.drop("_parent", "_last", "_ordinal", "_type").with_columns(pl.Series(entity.key, keys))
    at = _rows_at(step, model, choosers, rows)
    new = new.with_columns(_by_type(model, opts, "last", choosers, rows, at))
    name, column = _link(opts)
    parents = rows["_parent"] if column is None else _chooser_values(model, choosers, at, column)
    links = {name: parents}
    for own in _by_type(model, opts, "links", choosers, rows, at):  # may set the same link for some types
        links[own.name] = own.fill_null(links[own.name].cast(pl.Int64)) if own.name in links else own
    step.world.add_rows(opts["makes"], new, links)
    return keys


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
    """New rows of the table it makes, for check and the graph."""
    return [options["makes"]]


def reads(model, options) -> list[str]:
    """The chooser columns that with: copies to the new rows or extends their counts by, and the counts of each type
    per alternative, with the column that names the alternative where the table has one (_alternatives)."""
    counts = (f"{options['counts']}.{c}" for c in ("alt", *_count_columns(options)))
    return [*(f"{model.choosers}.{c}" for c in _chooser_columns(options)), *counts]


def _count_columns(opts) -> list[str]:
    """The columns of the counts table that types: or slots: names."""
    return [c for slot in opts["slots"].values() for c in slot["columns"]] if "slots" in opts else opts["types"]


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
    key = step.key(model.choosers)
    return positions(choosers[key].to_numpy(), rows["_parent"].to_numpy())


def _chooser_values(model, choosers, at, column) -> pl.Series:
    if column not in choosers.columns:
        raise SpecError(f"{model.name}: link: takes {column!r}, which is not a column of {model.choosers}")
    return choosers[column].gather(at)


def _by_type(model, opts, key: str, choosers, rows, at) -> list[pl.Series]:
    """links: and last: (`key`), a column for each name in them: each new row (last: only the last one of each type)
    has its chooser's value of the column that its type names, and the others are empty."""
    types, last = rows["_type"], rows["_last"].to_numpy()
    out = []
    for name, by_type in (opts.get(key) or {}).items():
        values = None
        for typ, col in by_type.items():
            if col not in choosers.columns:
                raise SpecError(f"{model.name}: {_unknown_source(model, key, name, typ, col)}")
            m = (types == typ).to_numpy()
            if key == "last":
                m &= last
            got = choosers[col].gather(at[m])  # only the rows of this type, typed: no object array
            if key == "links":
                got = got.cast(pl.Int64)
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
    # the columns are made one at a time and kept in the smallest type that holds them (counts and 1.. numbers
    # are small), so no more than a few arrays of one value per new row are alive at once
    out: dict = {"_parent": np.repeat(result.keys, n), "weight": np.repeat(result.weight, n)}
    # type_idx: each cell's type, as often as its count; type_num and num: 1.. within the cell and within the row
    type_idx = np.repeat(np.tile(np.arange(len(types), dtype=np.int16), len(per)), cells)
    out["_type"] = pl.Series(types, dtype=pl.String).gather(type_idx)
    shown = opts.get("type_values")
    out[cols["type"]] = pl.Series([shown[t] for t in types]).gather(type_idx) if shown else out["_type"]
    type_num, type_count = numbers(cells), np.repeat(cells.astype(np.int16), cells)
    span = (KEY_ROWS - 1) // len(types)  # each type's share of a chooser's key numbers; 0 marks a row past it
    out["_ordinal"] = np.where(type_num <= span, type_idx.astype(np.int32) * span + type_num, 0).astype(np.int32)
    return _numbered(out, opts, n, type_num, type_count)


def numbers(count: np.ndarray) -> np.ndarray:
    """1.. within each run of `count` rows, as Int16 (a run is short)."""
    start = (np.cumsum(count) - count).astype(np.int32)
    return (np.arange(count.sum(), dtype=np.int32) - np.repeat(start, count) + 1).astype(np.int16)


def _numbered(out: dict, opts: dict, n: np.ndarray, type_num: np.ndarray, type_count: np.ndarray) -> pl.DataFrame:
    """The new rows with their numbers, in the columns that columns: names, and the values of set:.
    n: the rows of each logged choice; type_num and type_count: each row's number within its type, of how many."""
    cols = opts["columns"]
    if "num" in cols:
        out[cols["num"]] = numbers(n)
    if "count" in cols:
        out[cols["count"]] = np.repeat(n.astype(np.int16), n)
    if "type_num" in cols:
        out[cols["type_num"]] = type_num
    if "type_count" in cols:
        out[cols["type_count"]] = type_count
    out["_last"] = type_num == type_count
    return pl.DataFrame(out).with_columns(pl.lit(v).alias(c) for c, v in (opts.get("set") or {}).items())


def make_slot_rows(result, slots: dict[str, np.ndarray], opts: dict) -> pl.DataFrame:
    """One row per filled slot of each logged choice row, in slot order.

    slots: column name -> (logged rows x slots) values, None where the slot makes no row;
    the type column's None marks the empty slots."""
    typ = slots[opts["columns"]["type"]]
    filled = typ != None  # noqa: E711  (elementwise on the object array)
    i, j = np.nonzero(filled)  # row-major: logged row, then slot order
    types = typ[i, j].astype(str)
    out: dict = {"_parent": result.keys[i], "weight": result.weight[i], "_type": types}
    for name, v in slots.items():  # the values the settings give say the type of a column, also when no slot is filled
        values = pl.Series(list(opts["slots"][name]["values"].values()), strict=False)
        out[name] = types if v is typ else pl.Series(v[i, j].tolist(), dtype=values.dtype, strict=False)
    out["_ordinal"] = np.where(j + 1 < KEY_ROWS, j + 1, 0)  # the slot's place; 0 marks a slot past the key numbers
    type_num, type_count = np.zeros(len(i), np.int16), np.zeros(len(i), np.int16)
    for t in np.unique(types):
        m = types == t
        count = np.unique(i[m], return_counts=True)[1]  # of the type in each logged row that has it
        type_num[m], type_count[m] = numbers(count), np.repeat(count, count)
    return _numbered(out, opts, filled.sum(axis=1), type_num, type_count)


def options(model, given, decl) -> dict:
    """types: is filled in for slots: and follows order:, and counts: is the table of the counts of each type."""
    unknown = set(given) - _KEYS
    if unknown:
        raise SpecError(f"unknown with: keys {sorted(unknown)}; use {sorted(_KEYS)}")
    missing = [k for k in ("makes", "link", "columns") if k not in given]
    if "types" not in given and "slots" not in given:
        missing.append("types (or slots)")
    if missing:
        raise SpecError(f"with: needs {missing}")
    if "types" in given and "slots" in given:
        raise SpecError("with: takes types: (count columns) or slots:, not both")
    cols = given["columns"]
    if not isinstance(cols, dict) or "type" not in cols or set(cols) - _COLUMNS:
        raise SpecError("columns: maps type (required), num, count, type_num, type_count to column names")
    _check_forms(given)
    opts = {**given, "counts": _table(model, given)}
    if "slots" in opts:
        opts["types"] = _slot_types(opts)
    types = opts["types"]
    if not isinstance(types, list) or not types or not all(isinstance(t, str) for t in types):
        raise SpecError("types: lists the count columns, e.g. [work, school]")
    if len(set(types)) < len(types):
        raise SpecError(f"types: lists each count column once, not {types}")
    settings.whole(opts, "add")
    if "type_values" in opts and (
        "slots" in opts or not isinstance(opts["type_values"], dict) or set(opts["type_values"]) != set(types)
    ):
        raise SpecError(
            f"type_values: gives a value for every one of types: {types}, and works with types:, not slots:"
        )
    if "order" in opts:
        if "slots" in opts or sorted(map(str, _listed(opts["order"]))) != sorted(types):
            raise SpecError(f"order: lists every one of types: once, {types}")
        opts["types"] = list(opts["order"])
    ext = opts.get("extend")
    if ext and (not isinstance(ext, dict) or set(ext) != {"probs", "by"} or not isinstance(ext["by"], list)):
        raise SpecError("extend: needs probs: (a file in the package) and by: (a list of chooser columns)")
    if ext:
        settings.names("extend: by:", ext["by"])
    # beside the step's settings, which are in package.yaml or in models/<step>.yaml
    if ext and not any((f / at / str(ext["probs"])).is_file() for f in model.folders for at in ("", "models")):
        raise SpecError(f"extend: probs file {ext['probs']} is not in the package, beside the file that names it")
    _check_names(model, opts, decl)
    return opts


def _check_forms(given: dict) -> None:
    """Each setting that names a column, a table or a link gives one name, and each value is one value."""
    settings.name("makes:", given["makes"])
    for key in ("link", "counts"):
        if given.get(key) is not None and not (key == "link" and isinstance(given[key], dict)):
            settings.name(f"{key}:", given[key])
    if isinstance(given["link"], dict):
        for link, column in given["link"].items():
            settings.name(f"link: {link}:", column)
    for what, column in given["columns"].items():
        settings.name(f"columns: {what}:", column)
    if not isinstance(given.get("set") or {}, dict):
        raise SpecError("set: maps columns of the new rows to their values, e.g. {tour_category: mandatory}")
    for key in ("set", "type_values"):
        for name, value in (given.get(key) or {}).items() if isinstance(given.get(key), dict) else ():
            settings.one_value(f"{key}: {name}:", value)
    for key in ("links", "last"):
        by_name = given.get(key) or {}
        if not isinstance(by_name, dict) or not all(isinstance(by_type, dict) for by_type in by_name.values()):
            raise SpecError(
                f"{key}: maps a column of the new rows to {{type: column of the choosers}}, not {by_name!r}"
            )
        for name, by_type in by_name.items():
            for typ, column in by_type.items():
                settings.name(f"{key}: {name}: {typ}:", column)


def _check_names(model, opts, decl) -> None:
    """The tables, columns, links and types that with: names are declared."""
    makes, table = opts["makes"], opts["counts"]
    if makes not in decl.entities:
        raise SpecError(f"makes {makes!r}, which is not a declared entity")
    if not isinstance(opts["link"], str) and not (isinstance(opts["link"], dict) and len(opts["link"]) == 1):
        raise SpecError(f"link: is a link to {model.choosers}, or one {{link: chooser column}}")
    name, column = _link(opts)
    link = decl.link(makes, name)
    if link is None or link.many or (column is None and link.target != model.choosers):
        raise SpecError(
            f"link must name a link from {makes} to {model.choosers}, or map "
            f"a link of {makes} to one row to a column of {model.choosers}; "
            f"{opts['link']!r} is neither"
        )
    if table is None:
        raise SpecError("with: needs counts: a table, or a spec with alternatives_from: or files: naming one")
    if table not in decl.entities:
        raise SpecError(f"counts table {table} is not declared in entities.yaml")
    named = [(f"columns: {what}", column) for what, column in opts["columns"].items()]
    named += [(key, column) for key in ("set", "slots", "last") for column in opts.get(key) or {}]
    for at, column in named:
        # a row's weight can be set as well, but not by last:, which leaves the other rows empty
        if column not in decl.entities[makes].attrs and (column != "weight" or at == "last"):
            raise SpecError(f"{at}: {column!r} is not a column of {makes}")
    for name in opts.get("links") or {}:
        link = decl.link(makes, name)
        if link is None or link.many:
            raise SpecError(f"links: {name!r} is not a link to one row from {makes}")
    for key in ("links", "last"):
        for name, by_type in (opts.get(key) or {}).items():
            for typ, col in by_type.items():
                if typ not in opts["types"]:
                    raise SpecError(_unknown_source(model, key, name, typ, col))


def _unknown_source(model, key: str, name: str, typ, col) -> str:
    return f"{key}: {name}: {typ}: {col} needs a type in types: and a column of {model.choosers}"


def _listed(v) -> list:
    return v if isinstance(v, list) else [v]


def _slot_types(opts) -> list[str]:
    """Check slots: and return the row types its type slot can make, in code order."""
    slots, cols = opts["slots"], opts["columns"]
    if not isinstance(slots, dict) or cols.get("type") not in slots:
        raise SpecError(f"slots: maps column names to {{columns:, values:}}, one of them {cols.get('type')!r}")
    width = None
    for name, slot in slots.items():
        if (
            not isinstance(slot, dict)
            or set(slot) != {"columns", "values"}
            or not (isinstance(slot["columns"], list) and isinstance(slot["values"], dict))
        ):
            raise SpecError(f"slots: {name}: needs columns: (one per slot) and values: (code: value)")
        settings.names(f"slots: {name}: columns:", slot["columns"])
        for code, value in slot["values"].items():
            settings.one_value(f"slots: {name}: values: {code}:", value)
        if width is not None and len(slot["columns"]) != width:
            raise SpecError("slots: every entry lists the same number of columns")
        width = len(slot["columns"])
    if opts.get("extend") or opts.get("add"):
        raise SpecError("extend: and add: work with types:, not slots:")
    values = slots[cols["type"]]["values"]
    return list(dict.fromkeys(str(values[k]) for k in sorted(values)))


def _slots(step, model, opts, labels, chosen) -> dict[str, np.ndarray]:
    """Each logged row's slot values, by column: (logged rows x slots), None where empty."""
    slots = opts["slots"]
    t = _alternatives(step, model, opts, labels)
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


def _alternatives(step, model, opts, labels) -> pl.DataFrame:
    """The alternatives' columns, one row per label in order, from the counts table (or
    the spec's alternatives table): its alt column holds the labels, or else its key does."""
    table = opts["counts"]
    t = step.table(table)
    key = step.key(table)
    if key == "alt" or "alt" not in t.columns:
        t = t.with_columns(pl.col(key).cast(pl.String).alias("alt"))
    if lacks := [c for c in _count_columns(opts) if c not in t.columns]:
        raise SpecError(f"{model.name}: the {table} table lacks columns {lacks}")
    t = t.with_columns(pl.col("alt").cast(pl.String))
    absent = sorted(set(labels) - set(t["alt"]))
    if absent:
        raise SpecError(f"{model.name}: the {table} table has no row for alternatives {absent}")
    return pl.DataFrame({"alt": labels}).join(t, on="alt", how="left", maintain_order="left")


def _counts(step, model, opts, labels) -> np.ndarray:
    """(alternatives x types) counts, in the order of labels."""
    t = _alternatives(step, model, opts, labels)
    return t.select(opts["types"]).to_numpy().astype(np.int64)


def _extend(step, model, opts, choosers, result, per, most) -> np.ndarray:
    """ActivitySim's extend_tour_counts: more rows of a type whose count is at its most."""
    ext = opts["extend"]
    where = f"{model.name}: extend:"
    path = step.file(ext["probs"])  # of whichever folder holds it: a project may overlay only package.yaml
    if path is None:
        raise SpecError(f"{where} probs file {ext['probs']} is not in the package, beside the file that names it")
    probs = pl.read_csv(path, comment_prefix="#", infer_schema_length=None)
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
        u = step.streams.step(f"{model.name}.extend.{typ}").uniform(result.keys[rows])[:, 0]
        per[rows, i] += (u[:, None] >= cum[:, :2]).sum(axis=1)
    return per


KIND = Kind(
    run=generation,
    options=options,
    writes=writes,
    reads=reads,
    plain=True,
    meets=never,
    made=made,
    remake=remake,
    micro=lambda model, options: "extend: draws extra rows" if options.get("extend") else "",
)
