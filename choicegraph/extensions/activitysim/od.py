"""The od kind: each tour's origin and destination, chosen together (ActivitySim's
tour_od_choice, from SANDAG's cross-border model).

The project's spec is a destination choice among zones (alternatives_from: zones)
whose `od` block reads the origin from a chooser column, `od: {orig: chooser.origin}`.
The kind runs it once for each origin zone, with that zone in the column, so its terms
read the origin with `orig.x`, the origin-destination skims with `od.x` and the tour
mode logsum from that origin; each tour then chooses among every (origin, destination)
pair. With `sample:` the pairs are sampled as ActivitySim does: the sample model is run
for every origin, each tour draws sample.size pairs from all of them at once, and the
model computes utilities for the drawn pairs only, each with the correction for how often it was drawn.
A tour that can go nowhere from one origin takes a pair of another; a tour with no pair at all stops the run.

The origins are the zones where the zones column `origins` is true or above 0 (SANDAG's
ORIG_FILTER, original_MAZ > 0, as a zones column). The choice sets the tours' links
`origin` and `destination` and is logged as `<origin>_<destination>`, ActivitySim's
od_id. With `home`, each tour's household also moves to its tour's origin (the
households link of that name; a household with more than one tour takes its first
tour's origin), as ActivitySim gives the cross-border households the port of entry as
their home zone. The step's with: names the options:

    with: {origins: is_port_of_entry, origin: origin, destination: destination, home: home_zone_id}
"""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import polars as pl

from choicegraph.extend import (
    METHOD,
    SAMPLE_KEY,
    WORKING_COPIES,
    ChoiceResult,
    DataError,
    Kind,
    SpecError,
    combine,
    logsumexp,
    never,
    pick,
    pick_counts,
    pick_with_errors,
    softmax,
)

from . import settings

_OPTS = {"origins": None, "origin": "origin", "destination": "destination", "home": None}


def options(model, given, decl) -> dict:
    says = (
        "origins (a zones column, true or above 0 where a tour may start), "
        "origin and destination (the tours links to set) and home (a households link)"
    )
    settings.takes(given, _OPTS, says, needs=("origins",))
    opts = {**_OPTS, **given}
    for key in ("origins", "origin", "destination", *(["home"] if opts["home"] is not None else [])):
        settings.name(f"with: {key}:", opts[key])
    ends = {"origin": "tours", "destination": "tours"} | ({"home": "households"} if opts["home"] else {})
    for name, table in ends.items():
        link = decl.link(table, opts[name])
        if link is None or link.target != "zones":
            raise SpecError(f"with: {name}: {opts[name]!r} must name a {table} link to zones")
    return opts


def od(step, model, compiled):
    where = f"{model.name} (kind activitysim.od)"
    opts = step.options
    spec = compiled.spec
    orig = spec.od.get("orig")
    if spec.alternatives_from != "zones" or getattr(orig, "ns", None) != "chooser":
        raise SpecError(
            f"{where}: the spec chooses among zones (alternatives_from: zones) from od: {{orig: chooser.x}}"
        )
    if spec.nests:
        raise SpecError(f"{where}: the pairs are one multinomial logit, so the spec has no nests")
    decl = step.declarations
    zones = step.table("zones")
    zkey = decl.entities["zones"].key
    if opts["origins"] not in zones.columns:
        raise SpecError(f"{where}: with: origins: {opts['origins']!r} is not a zones column")
    flag = zones[opts["origins"]]
    origins = zones.filter(flag if flag.dtype == pl.Boolean else flag > 0)[zkey]
    if not len(origins):
        raise SpecError(f"{where}: no zone has {opts['origins']} set, so no tour can start anywhere")

    # a bind is one origin's pairs: a tour with none of them open may have a pair of another origin
    for m in (compiled, *compiled.submodels.values()):
        m.allow_stranded = True
    prepared = step.prepare(model)
    J = zones.height
    alt_ids = np.asarray(zones[zkey].to_numpy())
    O = len(origins)
    pair_keys = _pair_keys(np.repeat(origins, J), np.tile(alt_ids, O), where) if METHOD.get() == "eet" else None
    sample_draws = step.streams.step(f"{model.name}.sample") if spec.sample else None
    draws = step.streams.step(f"{model.name}")
    if spec.sample and spec.sample.method == "poisson":
        raise SpecError(
            f"{model.name}: this kind draws its origin and destination pairs with replacement; "
            f"take method: poisson out of the spec's sample:"
        )
    # a tour's utilities are one row of every origin and destination pair, held in a few working copies
    per_tour = 8 * O * J * (WORKING_COPIES + (2 if spec.sample else 0))
    parts = []
    for choosers, data in prepared.row_chunks(per_tour):
        choosers = choosers.filter(pl.Series(compiled.keeps(data, choosers)))
        if choosers.height:
            parts.append(_choose(compiled, data, choosers, origins, J, sample_draws, draws, pair_keys))
    if not parts:
        return None
    result = combine(parts, spec)
    stranded = result.keys[~np.isfinite(result.logsum)]
    if stranded.size:
        raise DataError(f"{where}: {stranded.size} tours have no available pair, e.g. {stranded[:5].tolist()}")
    ids = result.keys
    o, d = origins.to_numpy()[result.options // J], alt_ids[result.options % J]

    world = step.world
    world.link(decl.link("tours", opts["origin"]).id, ids, o)
    world.link(decl.link("tours", opts["destination"]).id, ids, d)
    if opts["home"]:
        _move_home(step, decl.link("households", opts["home"]), ids, o)
    labels, options = np.unique(np.char.add(np.char.add(o.astype(str), "_"), d.astype(str)), return_inverse=True)
    return replace(result, options=options.ravel(), labels=labels.tolist())


def writes(model, options) -> list[str]:
    """The tours' ends and, with home:, the households' home zone, for check and the graph."""
    home = [f"households.{options['home']}"] if options["home"] else []
    return [f"tours.{options['origin']}", f"tours.{options['destination']}", *home]


def reads(model, options) -> list[str]:
    home = ["tours.person", "persons.household"] if options["home"] else []
    return [f"zones.{options['origins']}", *home]


KIND = Kind(
    run=od,
    options=options,
    writes=writes,
    reads=reads,
    meets=never,
    micro="each tour moves to one origin and destination",
)


def _choose(compiled, data, choosers, origins: pl.Series, J: int, sample_draws, draws, pair_keys) -> ChoiceResult:
    """One chunk of tours chooses among the pairs of every origin and the J destinations: an option is its pair's
    place, origin by origin, and a tour with no available pair has a logsum of -inf. Every draw is keyed by tour,
    so the choices are the same for any chunk."""
    spec, O = compiled.spec, len(origins)
    at = [choosers.with_columns(pl.lit(o, origins.dtype).alias(spec.od["orig"].name)) for o in origins]
    ids = np.asarray(choosers[data.id_column(spec.choosers)].to_numpy()).astype(np.int64)
    picks = None
    if spec.sample:  # draw the pairs from every origin at once
        sampler = compiled.submodels[SAMPLE_KEY]
        Q = softmax(np.hstack([sampler.bind(data, df, apply_filter=False).utilities() for df in at]))
        k = min(spec.sample.size, Q.shape[1])
        counts = pick_counts(Q, sample_draws.uniform(ids, k))
        counts[~Q.any(axis=1)] = 0  # a tour with no pair to draw from drew the first pair, which is no draw
        picks = (counts, Q)
        del Q
    U = np.empty((len(ids), O * J))
    for i, df in enumerate(at):
        cols = slice(i * J, (i + 1) * J)
        if picks is None:
            U[:, cols] = compiled.bind(data, df, apply_filter=False).utilities()
        else:  # this origin's drawn pairs, for the tours that drew one
            counts, prob = picks[0][:, cols], picks[1][:, cols]
            rows = np.asarray(counts.any(axis=1))
            U[:, cols] = -np.inf
            if rows.any():
                b = compiled.bind(
                    data, df.filter(pl.Series(rows)), apply_filter=False, picks=(counts[rows], prob[rows])
                )
                U[rows, cols] = b.utilities()
    del picks, at
    P, margin = softmax(U), None
    if pair_keys is not None:  # an error per tour and pair, keyed by the pair's origin and destination
        j, margin = pick_with_errors(U, ids, pair_keys, draws)
    else:
        j = pick(P, draws.uniform(ids)[:, 0])
    prob, ones = P[np.arange(len(ids)), j], np.ones(len(ids))
    return ChoiceResult(spec.name, spec.choosers, ids, j, prob, logsumexp(U), ones, "micro", margin=margin)


def _move_home(step, home, tour_ids: np.ndarray, origin: np.ndarray) -> None:
    """Each tour's household to its tour's origin; a household's first tour decides."""
    decl = step.declarations
    snap = step.snapshot
    tours = snap.columns("tours", set()).select(pl.col(decl.entities["tours"].key).alias("tour"), "person")
    persons = snap.columns("persons", set()).select(pl.col(decl.entities["persons"].key).alias("person"), "household")
    first = (
        pl.DataFrame({"tour": tour_ids, "zone": origin})
        .join(tours, on="tour", how="left")
        .join(persons, on="person", how="left")
        .sort("tour")
        .unique("household", keep="first")
    )
    if first["household"].null_count():
        raise SpecError(f"{home.name}: some tours have no person in a household")
    step.world.link(home.id, first["household"].to_numpy(), first["zone"].to_numpy())


def _pair_keys(origins: np.ndarray, destinations: np.ndarray, where: str) -> np.ndarray:
    """The draw key of each origin and destination pair: the origin's zone id in the high
    32 bits and the destination's in the low 32, so a pair keeps its error whatever other
    pairs a scenario adds, drops or reorders. Zone ids are whole numbers below 2**32."""
    o, d = np.asarray(origins), np.asarray(destinations)
    if o.dtype.kind not in "iu" or d.dtype.kind not in "iu":
        raise SpecError(f"{where}: zone ids must be whole numbers to key origin and destination pairs")
    if len(o) and (min(o.min(), d.min()) < 0 or max(o.max(), d.max()) >= 1 << 32):
        raise SpecError(f"{where}: zone ids must be between 0 and 2**32 - 1 to key origin and destination pairs")
    return (o.astype(np.uint64) << np.uint64(32)) | d.astype(np.uint64)
