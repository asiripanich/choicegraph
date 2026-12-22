"""The participation kind: who goes on each joint tour (ActivitySim's joint_tour_participation).

For every joint tour (tours with tour_category 'joint'), each member of the
household of the tour's person is a candidate, unless the tour's composition
rules them out (adults only, children only; persons.adult says which). The
kind adds the candidates as joint_tour_participants rows, keyed tour_id * 100 + PNUM
as in ActivitySim, linked to the tour and the person, and runs the project's
spec on them (unit: joint_tour_participants; its prepare: block can reach person.,
tour. and person.household. columns, and windows.participant_overlaps).

A tour's draw stands once its party fits the composition: two or more for an
adults or children tour, at least one adult and one child for a mixed tour.
The candidates of the other tours draw again, from the same probabilities,
until every tour fits or max_iterations is reached. The step's with: names
the alternative that means taking part:

    with: {participate: participate, max_iterations: 5000}

With force: true (ActivitySim's FORCE_PARTICIPATION), a tour whose party still does not
fit by then takes every candidate who could go, in place of an error.

Afterwards the joint_tour_participants rows are the participants, numbered 1.. by
person within each tour (participant_num), and they last for the run. Each
tour's person becomes participant 1, tours.number_of_participants counts them,
and tours.participants links each tour to its participants' persons.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.extend import Kind, SpecError, never

from . import settings

TABLE = "joint_tour_participants"
MAX_PNUM = 100  # ActivitySim's MAX_PARTICIPANT_PNUM


def participation(step, model, compiled):
    where = f"{model.name} (kind activitysim.participation)"
    opts = step.step.options.get("with") or {}
    if model.choosers != TABLE:
        raise SpecError(f"{where}: the spec's unit is {TABLE}, the candidates this kind makes")
    if step.mode != "micro":
        raise SpecError(f"{where}: a party is drawn until it fits its composition, so it runs in micro mode only")
    cand = candidates(step)
    if not cand.height:
        return None
    step.world.add(TABLE, cand.select("participant_id", pl.lit(None).alias("participant_num")))
    step.world.link(f"{TABLE}.tour", cand["participant_id"].to_numpy(), cand["tour_id"].to_numpy())
    step.world.link(f"{TABLE}.person", cand["participant_id"].to_numpy(), cand["person_id"].to_numpy())

    labels = [str(a) for a in model.alternative_names]
    if str(opts["participate"]) not in labels:
        raise SpecError(f"{where}: participate: {opts['participate']!r} is not an alternative of the spec")
    yes = labels.index(str(opts["participate"]))
    redraw = _until_parties_fit(
        cand, yes, int(opts["max_iterations"]), model.name, where, force=bool(opts.get("force", False))
    )
    result = step.run(
        model,
        compiled,
        step.table(model.choosers).sort("participant_id"),  # each tour's candidates next to each other
        redraw=redraw,
        together="tour",  # a party is drawn again as a whole
    )
    _keep_participants(step, cand, result.keys[result.options == yes])
    return result


def writes(model, options) -> list[str]:
    """The participants and what it sets on their tours, for lint and the graph."""
    return [TABLE, "tours.number_of_participants", "tours.person", "tours.participants"]


def reads(model, options) -> list[str]:
    tours, persons = ("tour_category", "composition", "person"), ("adult", "PNUM", "household")
    return [*(f"tours.{c}" for c in tours), *(f"persons.{c}" for c in persons)]


def check(model, options) -> None:
    """The step's with:, for lint and before the step runs."""
    says = "participate (the alternative that means taking part), max_iterations and, if wanted, force"
    needs = ("participate", "max_iterations")
    settings.takes(options, (*needs, "force"), says, needs=needs)
    settings.whole(options, "max_iterations", 1)
    settings.yes_no(options, "force")


KIND = Kind(run=participation, writes=writes, reads=reads, meets=never, check=check)


def candidates(step) -> pl.DataFrame:
    """participant_id, tour_id, person_id, adult, composition: each eligible member of each joint tour."""
    decl = step.project.declarations
    tkey, pkey = decl.entities["tours"].key, decl.entities["persons"].key
    tours = step.table("tours").filter(pl.col("tour_category") == "joint")
    persons = step.table("persons")
    for col in ("adult", "PNUM"):
        if col not in persons.columns:
            raise SpecError(f"joint tour participation reads persons.{col}; declare it")
    persons = persons.select(pl.col(pkey).alias("person_id"), "household", "adult", "PNUM")
    home = tours.select(pl.col(tkey).alias("tour_id"), "composition", pl.col("person").alias("point")).join(
        persons.select(pl.col("person_id").alias("point"), "household"), on="point", how="inner"
    )
    c = home.join(persons, on="household", how="inner")
    c = c.filter(
        ~(
            ((pl.col("composition") == "adults") & ~pl.col("adult"))
            | ((pl.col("composition") == "children") & pl.col("adult"))
        )
    )
    if c.height and int(c["PNUM"].max()) >= MAX_PNUM:
        raise SpecError(
            f"joint tour participation keys participants tour_id * {MAX_PNUM} + PNUM, "
            f"so PNUM must stay below {MAX_PNUM}"
        )
    return (
        c.with_columns((pl.col("tour_id") * MAX_PNUM + pl.col("PNUM")).alias("participant_id"))
        .select("participant_id", "tour_id", "person_id", "adult", "composition")
        .sort("participant_id")
    )


def fits(tour: np.ndarray, adult: np.ndarray, composition: np.ndarray, going: np.ndarray, tours: np.ndarray):
    """For each of `tours`, whether the candidates going make a party its composition allows.
    NumPy, not Polars: a retry loop calls this hundreds of times on a few thousand rows, where
    Polars' fixed cost per call is most of the time."""
    wanted, at = np.unique(tours, return_inverse=True)
    place = np.searchsorted(wanted, tour)
    place[place == len(wanted)] = 0
    mine = wanted[place] == tour  # the candidates of the tours asked about
    n = np.bincount(place[mine & going], minlength=len(wanted))
    adults = np.bincount(place[mine & going], weights=adult[mine & going], minlength=len(wanted))
    first = np.full(len(wanted), -1)
    first[place[mine][::-1]] = np.flatnonzero(mine)[::-1]  # a tour's composition: its first candidate's
    mixed = np.zeros(len(wanted), dtype=bool)
    has = first >= 0
    mixed[has] = composition[first[has]] == "mixed"
    ok = (~mixed & (n > 1)) | (mixed & (adults > 0) & (n > adults))
    return ok[at]


def _until_parties_fit(cand, yes: int, max_iterations: int, name: str, where: str, force: bool = False):
    by_id = {k: i for i, k in enumerate(cand["participant_id"].to_numpy())}
    tour_all, adult_all = cand["tour_id"].to_numpy(), cand["adult"].to_numpy().astype(bool)
    comp_all = cand["composition"].to_numpy()

    def redraw(again, j, ids, P):
        rows = np.array([by_id[k] for k in ids])
        tour, adult, comp = tour_all[rows], adult_all[rows], comp_all[rows]
        j = j.copy()
        todo = np.unique(tour)
        rows = np.arange(len(tour))  # the candidates of the tours still to fit: later tries look at these only
        for it in range(1, max_iterations + 1):
            ok = fits(tour[rows], adult[rows], comp[rows], j[rows] == yes, todo)
            todo = todo[~ok]
            if not todo.size:
                return j
            rows = rows[np.isin(tour[rows], todo)]
            j[rows] = again(f"{name}.retry{it}", rows)  # a retry needs new draws: a stream of its own
        if force:  # each candidate still left joins, where taking part is open to them
            j[rows] = np.where(P[rows, yes] > 0, yes, 1 - yes)
            todo = todo[~fits(tour[rows], adult[rows], comp[rows], j[rows] == yes, todo)]
            if not todo.size:
                return j
        raise SpecError(f"{where}: {todo.size} joint tours have no party that fits after {max_iterations} draws")

    return redraw


def _keep_participants(step, cand, going_ids) -> None:
    decl = step.project.declarations
    tkey = decl.entities["tours"].key
    going = cand.filter(pl.col("participant_id").is_in(going_ids)).sort("tour_id", "person_id")
    going = going.with_columns(pl.int_range(1, pl.len() + 1).over("tour_id").alias("participant_num"))
    gone = cand.filter(~pl.col("participant_id").is_in(going_ids))["participant_id"].to_numpy()
    if gone.size:
        step.world.remove(TABLE, gone)  # never alive: candidates who stay home
    step.world.update(TABLE, going.select("participant_id", "participant_num"))
    lead = going.filter(pl.col("participant_num") == 1)
    step.world.link("tours.person", lead["tour_id"].to_numpy(), lead["person_id"].to_numpy())
    step.world.link("tours.participants", going["tour_id"].to_numpy(), going["person_id"].to_numpy())
    n = going.group_by("tour_id").len().rename({"tour_id": tkey, "len": "number_of_participants"})
    step.world.update("tours", n.with_columns(pl.col("number_of_participants").cast(pl.Int64)))
