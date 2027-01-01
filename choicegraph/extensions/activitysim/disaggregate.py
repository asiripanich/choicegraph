"""ActivitySim's disaggregate accessibility: initialize_proto_population,
compute_disaggregate_accessibility and the merge of the results onto the households.

A project lists it after the zone accessibility, with its settings under with: (ActivitySim's
disaggregate_accessibility.yaml):

    # models/disaggregate_accessibility.yaml
    with:
      templates:                      # one row per made-up household, person and tour
        households: proto_households.csv
        persons: proto_persons.csv
        tours: proto_tours.csv
      origins: {link: households.home_zone_id, size: 5000, weight: TOTPOP}
      destinations: 0.5               # DESTINATION_SAMPLE_SIZE
      columns:                        # households column: whose logsums it averages
        workplace_location_accessibility: {step: workplace_location}
        shopping_accessibility: {step: non_mandatory_tour_destination, where: {tour_type: shopping}}
      merge_on: [auto_ownership_input, income_segment]   # MERGE_ON's by, besides the zone
      nearest: {skim: DIST, period: MD}                  # NEAREST_METHOD skims

The templates are written in the project's own columns. Each template's key column is
its table's key, and a column named after one of the table's links holds the template
key of the row it points to (a person's household, a tour's person). Columns a table
declares that a template leaves out start empty, and entities.yaml works out the
derived ones, as ActivitySim's annotate steps do.

The step copies the templates into each origin zone: every zone whose weight column is
above 0 when size is 0 or at least that many zones, otherwise a draw of size zones
weighted by that column (ORIGIN_SAMPLE_SIZE, ORIGIN_WEIGHTING_COLUMN). It runs, in a
sandbox with the same packages and skims and only the zones besides the made-up rows,
each named step's model for its logsums, with nothing chosen (ActivitySim's
skip_choice). destinations sets those models' sample: 0 computes utilities for every zone, a share
below 1 that share of the zones (rounded), a whole number that many.

Each made-up household's value of a column is the mean of its choosers' logsums (the
choosers that pass where:, whose columns are the chooser's or else its household's, so
where: {auto_ownership: 0} makes a column for the households without a car). Then each household of the project takes the mean over the
made-up persons in its nearest origin zone (the zone with the smallest skim from home,
itself when it is an origin) whose households match it on merge_on, as ActivitySim's
merge does; with no match the column stays empty. The columns are written on the
households, which must declare them. The step reads the zones, the households and the skim nearest: names.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable
from pathlib import Path

import numpy as np
import polars as pl

from choicegraph.extend import Declarations, SpecError, StepContext, key_text, key_texts
from choicegraph.extensions.activitysim import settings

KEYS = ("templates", "origins", "destinations", "columns", "merge_on", "nearest")  # its with:
NEEDS = ("templates", "origins", "columns", "nearest")
ORIGIN = "_origin"  # the origin zone of a made-up household
HOUSEHOLD = "_household"  # the made-up household a made-up row belongs to
CELLS = 16_000_000  # pairs of zones whose skim is looked at together for the nearest origin


def check(options: dict, decl: Declarations, known: Callable[[str], set[str]] | None = None) -> list[str]:
    """What check says about the settings: whether the steps whose logsums the columns average are there."""
    steps = {f"columns: {column}: step": how["step"] for column, how in options["columns"].items()}
    return settings.not_model_steps(decl, steps)


def accessibility(ctx: StepContext) -> None:
    """Destination choice logsums of a made-up population in each origin zone, averaged
    onto the project's households (ActivitySim's disaggregate accessibility)."""
    opts = ctx.options  # checked by the step's options (steps.py)
    where = f"{ctx.package.name}.{ctx.step.label}"
    decl = ctx.declarations
    if wrong := check(opts, decl):
        raise SpecError(f"{where}: {wrong[0]}")
    link = decl.links.get(str(opts["origins"].get("link")))
    if link is None:
        raise SpecError(f"{where}: origins: link: names a link such as households.home_zone_id")
    hh_entity, zone_entity = link.source, link.target
    if hh_entity not in opts["templates"]:
        raise SpecError(f"{where}: origins: link {link.id} starts from {hh_entity}, which has no template")

    zones = ctx.table(zone_entity)
    origins = _origins(ctx, zones, decl.entities[zone_entity].key, opts["origins"], where)

    def of_share(share: slice) -> tuple[pl.DataFrame, dict[str, str]]:
        """The means of the made-up persons in these origin zones, and why a column has none."""
        sandbox = ctx.sandbox()
        _copy_zones(ctx, sandbox, zone_entity)
        owner = _proto_population(ctx, sandbox, opts["templates"], link, origins, origins[share], where)
        per_household, empty = _logsums(sandbox, opts, decl, hh_entity, owner, zones.height, where)
        return _means(decl, sandbox, opts, hh_entity, owner, per_household, where), empty

    # each process of a shared phase takes a share of the origin zones, or all of them when there are fewer than processes
    if len(origins) < ctx.team.size:
        found = [of_share(slice(None))]
    else:
        found = ctx.team.shares(f"disaggregate accessibility {where}", len(origins), of_share)
    for column, why in found[0][1].items():
        if all(column in empty for _, empty in found):
            warnings.warn(f"{where}: columns: {column}: {why}, so the column is empty", stacklevel=2)
    _merge(ctx, opts, hh_entity, link, origins, pl.concat([means for means, _ in found]), where)


def _logsums(sandbox, opts, decl, hh_entity, owner, n_zones, where) -> tuple[list[pl.DataFrame], dict[str, str]]:
    """For each column, its mean logsum for each made-up household; and the columns that no chooser counts for, with why."""
    size = _sample_size(opts.get("destinations") or 0, n_zones, where)
    per_household, empty = [], {}
    computed: dict[str, tuple[str, pl.DataFrame]] = {}  # step -> its choosers' table and logsums: columns share a step
    for column, how in opts["columns"].items():
        step = how["step"]
        if step not in computed:
            call = sandbox.model(step, sample=size or "all")
            computed[step] = call.spec.choosers, call.logsums()
        chooser, ls = computed[step]
        if chooser not in owner:
            raise SpecError(f"{where}: columns: {column}: {step} chooses for {chooser}, which has no template")
        ls = ls.join(owner[chooser].select("key", HOUSEHOLD), on="key", how="inner")
        conditions = how.get("where") or {}
        if conditions:
            for col, value in conditions.items():
                for table, key in ((chooser, "key"), (hh_entity, HOUSEHOLD)):
                    rows = sandbox.view(table)
                    if col in rows.columns:
                        break
                else:
                    raise SpecError(
                        f"{where}: columns: {column}: neither {chooser} nor {hh_entity} has a column {col!r}"
                    )
                rows = rows.filter(key_texts(rows[col]) == key_text(value))
                ls = ls.filter(pl.col(key).is_in(rows[decl.entities[table].key].implode()))
        if not ls.height:
            has = ", ".join(f"{c} {v}" for c, v in conditions.items())
            why = f"where: none of the {chooser} of the templates that {step} computes utilities for has {has}"
            none = f"{step} chooses for none of the {chooser} of the templates (its filter: leaves them all out)"
            empty[column] = why if conditions else none
        per_household.append(ls.group_by(HOUSEHOLD).agg(pl.col("logsum").mean().alias(column)))
    return per_household, empty


def _origins(ctx, zones: pl.DataFrame, key: str, how: dict, where: str) -> np.ndarray:
    """The origin zones: all with weight above 0, or a weighted draw of size of them."""
    weight = how.get("weight")
    if weight is None:
        w = np.ones(zones.height)
    elif weight not in zones.columns:
        raise SpecError(f"{where}: origins: weight: zones have no column {weight!r}")
    else:
        w = zones[weight].fill_null(0).cast(pl.Float64).to_numpy()
    ids = zones[key].to_numpy()
    size = int(how.get("size") or 0)
    if size == 0 or size >= int((w > 0).sum()):
        return np.sort(ids) if weight is None else np.sort(ids[w > 0])
    u = ctx.draw("disaggregate_origins", ids)  # weighted draw without replacement: smallest -log(u)/w
    with np.errstate(divide="ignore"):
        score = np.where(w > 0, -np.log(u) / w, np.inf)
    return np.sort(ids[np.argsort(score, kind="stable")[:size]])


def _sample_size(value, n_zones: int, where: str) -> int:
    v = float(value)
    if v < 0:
        raise SpecError(f"{where}: destinations: must be 0, a share below 1 or a number of zones")
    return round(v * n_zones) if 0 < v < 1 else int(v)


def _copy_zones(ctx, sandbox, zone_entity: str) -> None:
    """The zones as this project has them, with the columns steps attached."""
    e = ctx.declarations.entities[zone_entity]
    raw = ctx.snapshot.raw(zone_entity)
    sandbox.world.add(zone_entity, raw)
    view = ctx.table(zone_entity)
    links = {lk.name for lk in ctx.declarations.links.values() if lk.source == zone_entity}
    extra = [c for c in view.columns if c not in raw.columns and c not in e.derived and c not in links]
    if extra:
        sandbox.attach(zone_entity, view.select(e.key, *extra))


def _proto_population(
    ctx, sandbox, templates: dict, link, origins: np.ndarray, mine: np.ndarray, where: str
) -> dict[str, pl.DataFrame]:
    """The templates copied into the origin zones `mine`, in the sandbox. Returns, for each
    table, its new keys and the made-up household each belongs to. The keys are those that the
    row has among all the origins, since the draws go by them."""
    at = np.flatnonzero(np.isin(origins, mine))
    decl = ctx.declarations
    read = {}
    for name, rel in templates.items():
        if name not in decl.entities:
            raise SpecError(f"{where}: templates: {name} is not a table entities.yaml declares")
        path = ctx.file(rel)
        if path is None:
            raise SpecError(f"{where}: templates: {rel} is not in the package, beside the file that names it")
        read[name] = pl.read_csv(Path(path), comment_prefix="#", infer_schema_length=None)
    order = _order(decl, read, link.source, where)
    owner: dict[str, pl.DataFrame] = {}
    new_key: dict[str, pl.DataFrame] = {}  # (origin, template key) -> new key
    for name in order:
        e, t = decl.entities[name], read[name]
        if e.key not in t.columns:
            raise SpecError(f"{where}: templates: {name} needs its key column {e.key!r}")
        tlinks = {lk.name: lk for lk in decl.links.values() if lk.source == name and lk.name in t.columns}
        unknown = [c for c in t.columns if c != e.key and c not in e.attrs and c not in tlinks]
        if unknown:
            raise SpecError(f"{where}: templates: {name} has columns {unknown} the table does not declare")
        if t[e.key].is_duplicated().any():
            raise SpecError(f"{where}: templates: {name} repeats keys in {e.key!r}")
        rows = pl.concat([t.with_columns(pl.lit(z).alias(ORIGIN)) for z in mine])
        keys = (at[:, None] * t.height + np.arange(1, t.height + 1, dtype=np.int64)).ravel()
        rows = rows.with_columns(pl.Series("_new", keys))
        new_key[name] = rows.select(ORIGIN, pl.col(e.key).alias("_tkey"), "_new")
        if name == link.source:
            rows = rows.with_columns(pl.col("_new").alias(HOUSEHOLD))
        for lk in tlinks.values():
            target = new_key[lk.target].rename({"_tkey": lk.name, "_new": f"_to_{lk.name}"})
            rows = rows.with_columns(pl.col(lk.name).cast(pl.Int64)).join(
                target, on=[ORIGIN, lk.name], how="left", maintain_order="left"
            )
            if rows[f"_to_{lk.name}"].null_count():
                raise SpecError(f"{where}: templates: {name}.{lk.name} names keys {lk.target} has no template for")
            if HOUSEHOLD not in rows.columns and lk.target in owner:
                up = owner[lk.target].select(pl.col("key").alias(f"_to_{lk.name}"), HOUSEHOLD)
                rows = rows.join(up, on=f"_to_{lk.name}", how="left", maintain_order="left")
        if HOUSEHOLD not in rows.columns:
            raise SpecError(f"{where}: templates: {name} has no link up to {link.source}")
        table = rows.select(pl.col("_new").alias(e.key), *[c for c in t.columns if c in e.attrs])
        links = {link.name: rows[ORIGIN]} if name == link.source else {}
        links |= {lk: rows[f"_to_{lk}"] for lk in tlinks}
        sandbox.world.add_rows(name, table, links)
        owner[name] = rows.select(pl.col("_new").alias("key"), HOUSEHOLD, ORIGIN)
    return owner


def _order(decl, read: dict, top: str, where: str) -> list[str]:
    """The templates, each after the ones its link columns point to."""
    order: list[str] = []
    todo = dict(read)
    while todo:
        ready = [
            n
            for n, t in todo.items()
            if all(
                lk.target in order or lk.target not in read
                for lk in decl.links.values()
                if lk.source == n and lk.name in t.columns
            )
        ]
        if not ready:
            raise SpecError(f"{where}: templates: {sorted(todo)} point to each other in a loop")
        for n in sorted(ready, key=lambda n: n != top):
            order.append(n)
            del todo[n]
    return order


def _means(decl, sandbox, opts, hh_entity, owner, per_household, where) -> pl.DataFrame:
    """Each made-up group's mean over its persons: a row for each origin zone and values of merge_on."""
    merge_on = [str(c) for c in opts.get("merge_on") or []]
    columns = list(opts["columns"])
    proto = sandbox.view(hh_entity)
    hk = decl.entities[hh_entity].key
    missing = [c for c in merge_on if c not in proto.columns]
    if missing:
        raise SpecError(f"{where}: merge_on: {hh_entity} has no columns {missing}")
    groups = owner[hh_entity].rename({"key": hk}).join(proto.select(hk, *merge_on), on=hk)
    for df in per_household:
        groups = groups.join(df, on=HOUSEHOLD, how="left")
    # each made-up person counts once, as in ActivitySim's merge over its persons table
    members = [
        n
        for n in owner
        if n != hh_entity and any(lk.source == n and lk.target == hh_entity for lk in decl.links.values())
    ]
    weight = (
        owner[members[0]].group_by(HOUSEHOLD).len("_w") if len(members) == 1 else groups.select(HOUSEHOLD, _w=pl.lit(1))
    )
    groups = groups.join(weight, on=HOUSEHOLD, how="left").with_columns(pl.col("_w").fill_null(0))
    by = [ORIGIN, *merge_on]
    return groups.group_by(by).agg(
        pl.when(pl.col("_w").filter(pl.col(c).is_not_null()).sum() > 0)
        .then((pl.col(c) * pl.col("_w")).sum() / pl.col("_w").filter(pl.col(c).is_not_null()).sum())
        .alias(c)
        for c in columns
    )


def _merge(ctx, opts, hh_entity, link, origins, means, where) -> None:
    """The means onto the project's households, each from the origin zone nearest its home."""
    decl = ctx.declarations
    hk = decl.entities[hh_entity].key
    merge_on, columns = [str(c) for c in opts.get("merge_on") or []], list(opts["columns"])
    real = ctx.table(hh_entity)
    for c in merge_on:
        if c not in real.columns:
            raise SpecError(f"{where}: merge_on: the project's {hh_entity} have no column {c!r}")
    undeclared = [c for c in columns if c not in decl.entities[hh_entity].attrs]
    if undeclared:
        raise SpecError(f"{where}: columns: {hh_entity} must declare {undeclared} to hold them")
    homes = real[link.name].drop_nulls().unique().cast(pl.Int64).to_numpy()
    nearest = _nearest(ctx, homes, origins, opts["nearest"], where)
    out = (
        real.select(hk, *merge_on, pl.col(link.name).cast(pl.Int64).alias("_home"))
        .join(nearest, on="_home", how="left")
        .join(means.with_columns(pl.col(c).cast(real[c].dtype) for c in merge_on), on=[ORIGIN, *merge_on], how="left")
        .select(hk, *columns)
    )
    ctx.world.update(hh_entity, out)


def _nearest(ctx, zones: np.ndarray, origins: np.ndarray, how: dict, where: str) -> pl.DataFrame:
    """Each home zone's nearest origin zone by the skim (itself when it is an origin)."""
    if "skim" not in how:
        raise SpecError(f"{where}: nearest: names the skim, e.g. {{skim: DIST, period: MD}}")
    if not len(origins):
        return pl.DataFrame({"_home": zones, ORIGIN: np.full(len(zones), -1)})
    skims, pick, away = ctx.skims, zones.copy(), np.flatnonzero(~np.isin(zones, origins))
    n = max(1, CELLS // len(skims.zone_ids))  # with 24,000 small zones, every pair at once is gigabytes
    for i in range(0, max(len(away), 1), n):  # once at least, which says that there is no such skim
        part = away[i : i + n]
        d = skims.block(str(how["skim"]), how.get("period"), skims.positions(zones[part]), skims.positions(origins))
        pick[part] = origins[np.argmin(d, axis=1)]
    return pl.DataFrame({"_home": zones, ORIGIN: pick})
