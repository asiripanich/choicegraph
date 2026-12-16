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

The origins are the zones where the zones column `origins` is true or above 0 (SANDAG's
ORIG_FILTER, original_MAZ > 0, as a zones column). The choice sets the tours' links
`origin` and `destination` and is logged as `<origin>_<destination>`, ActivitySim's
od_id. With `home`, each tour's household also moves to its tour's origin (the
households link of that name; a household with more than one tour takes its first
tour's origin), as ActivitySim gives the cross-border households the port of entry as
their home zone. The step's with: names the options:

    with: {origins: is_port_of_entry, origin: origin, destination: destination, home: home_zone}
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.core.choice import METHOD, ChoiceResult
from choicegraph.core.extensions import Kind
from choicegraph.engine import SAMPLE_KEY
from choicegraph.rng import pick, pick_counts, pick_with_errors
from choicegraph.spec import SpecError

_OPTS = {"origins": None, "origin": "origin", "destination": "destination", "home": None}


def od(step, model, compiled):
    where = f"{model.name} (kind activitysim.od)"
    opts = {**_OPTS, **(step.step.options.get("with") or {})}
    if set(opts) - set(_OPTS) or not opts["origins"]:
        raise SpecError(
            f"{where}: with: takes origins (a zones column, true or above 0 where a tour may start), "
            f"origin and destination (the tours links to set) and home (a households link)"
        )
    if step.mode != "micro":
        raise SpecError(f"{where}: each tour moves to one origin and destination, so it runs in micro mode only")
    spec = compiled.spec
    orig = spec.od.get("orig")
    if spec.alternatives_from != "zones" or getattr(orig, "ns", None) != "chooser":
        raise SpecError(
            f"{where}: the spec chooses among zones (alternatives_from: zones) from od: {{orig: chooser.x}}"
        )
    if spec.nests:
        raise SpecError(f"{where}: the pairs are one multinomial logit, so the spec has no nests")
    decl = step.project.declarations
    links = {k: decl.link("tours", opts[k]) for k in ("origin", "destination")}
    for k, link in links.items():
        if link is None or link.target != "zones":
            raise SpecError(f"{where}: with: {k}: {opts[k]!r} must name a tours link to zones")
    home = decl.link("households", opts["home"]) if opts["home"] else None
    if opts["home"] and (home is None or home.target != "zones"):
        raise SpecError(f"{where}: with: home: {opts['home']!r} must name a households link to zones")

    zones = step.table("zones")
    zkey = decl.entities["zones"].key
    if opts["origins"] not in zones.columns:
        raise SpecError(f"{where}: with: origins: {opts['origins']!r} is not a zones column")
    flag = zones[opts["origins"]]
    origins = zones.filter(flag if flag.dtype == pl.Boolean else flag > 0)[zkey].to_numpy()
    if not origins.size:
        raise SpecError(f"{where}: no zone has {opts['origins']} set, so no tour can start anywhere")

    choosers = step.choosers(model)
    data = step.snapshot.context(model.choosers, choosers=choosers, table=step.table)
    choosers = choosers.filter(pl.Series(compiled.keeps(data, choosers)))
    if not choosers.height:
        return None
    at = [choosers.with_columns(pl.lit(o).cast(zones[zkey].dtype).alias(orig.name)) for o in origins]
    ids = np.asarray(choosers[data.id_column(model.choosers)].to_numpy()).astype(np.int64)
    n, O = len(ids), len(origins)

    picks = None
    if spec.sample:  # draw the pairs from every origin at once
        if spec.sample.method == "poisson":
            raise SpecError(
                f"{model.name}: this kind draws its origin and destination pairs with replacement; "
                f"take method: poisson out of the spec's sample:"
            )
        sampler = compiled.submodels[SAMPLE_KEY]
        Uq = np.hstack([sampler.bind(data, df, apply_filter=False).utilities() for df in at])
        Q = _softmax(Uq)
        k = min(spec.sample.size, Uq.shape[1])
        draws = step.project.streams.step(f"{model.name}.sample@{step.year}")
        picks = (pick_counts(Q, draws.uniform(ids, k)), Q)

    U = None
    for i, df in enumerate(at):
        if picks is None:
            u = compiled.bind(data, df, apply_filter=False).utilities()
        else:  # this origin's drawn pairs, for the tours that drew one
            cols = slice(i * (picks[0].shape[1] // O), (i + 1) * (picks[0].shape[1] // O))
            counts, prob = picks[0][:, cols], picks[1][:, cols]
            rows = counts.any(axis=1)
            u = np.full(counts.shape, -np.inf)
            if rows.any():
                b = compiled.bind(
                    data, df.filter(pl.Series(rows)), apply_filter=False, picks=(counts[rows], prob[rows])
                )
                u[rows] = b.utilities()
        U = u if U is None else np.hstack([U, u])
    assert U is not None
    J = U.shape[1] // O
    alt_ids = np.asarray(data.table("zones")[zkey].to_numpy())
    stranded = ~np.isfinite(U).any(axis=1)
    if stranded.any():
        raise SpecError(
            f"{where}: {int(stranded.sum())} tours have no available pair, e.g. {ids[stranded][:5].tolist()}"
        )
    P = _softmax(U)
    top = U.max(axis=1)
    logsum = top + np.log(np.exp(U - top[:, None]).sum(axis=1))
    draws = step.project.streams.step(f"{model.name}@{step.year}")
    margin = None
    if METHOD.get() == "eet":  # an error per tour and pair, keyed by the pair's origin and destination
        j, margin = pick_with_errors(U, ids, _pair_keys(np.repeat(origins, J), np.tile(alt_ids, O), where), draws)
    else:
        j = pick(P, draws.uniform(ids)[:, 0])
    o, d = origins[j // J], alt_ids[j % J]
    prob = P[np.arange(n), j]

    world = step.project.world
    world.link(links["origin"].id, ids, o, step.year)
    world.link(links["destination"].id, ids, d, step.year)
    if home is not None:
        _move_home(step, home, ids, o)
    labels, options = np.unique(np.char.add(np.char.add(o.astype(str), "_"), d.astype(str)), return_inverse=True)
    return ChoiceResult(
        model.name,
        model.choosers,
        ids,
        options.ravel(),
        prob,
        logsum,
        np.ones(n),
        "micro",
        labels=labels.tolist(),
        margin=margin,
    )


def writes(model, options) -> dict[str, list[str]]:
    """The tours' ends and, with home:, the households' home zone, for lint and the graph."""
    opts = {**_OPTS, **options}
    tours = {"tours": [opts["origin"], opts["destination"]]}
    return {**tours, "households": [opts["home"]]} if opts["home"] else tours


def reads(model, options) -> dict[str, list[str]]:
    home = {"tours": ["person"], "persons": ["household"]} if options.get("home") else {}
    return {"zones": [options["origins"]], **home}


KIND = Kind(run=od, writes=writes, reads=reads)


def _move_home(step, home, tour_ids: np.ndarray, origin: np.ndarray) -> None:
    """Each tour's household to its tour's origin; a household's first tour decides."""
    decl = step.project.declarations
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
    step.project.world.link(home.id, first["household"].to_numpy(), first["zone"].to_numpy(), step.year)


def _softmax(U: np.ndarray) -> np.ndarray:
    top = U.max(axis=1, keepdims=True)
    E = np.exp(U - np.where(np.isfinite(top), top, 0.0))
    total = E.sum(axis=1, keepdims=True)
    return np.divide(E, total, out=np.zeros_like(E), where=total > 0)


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
