"""The participation kind: who goes on each joint tour (ActivitySim's joint_tour_participation).

For every joint tour (tours with tour_category 'joint'), each member of the
household of the tour's person is a candidate, unless the tour's composition
rules them out (adults only, children only; persons.adult says which). The
kind adds the candidates as joint_tour_participants rows, keyed tour_id * 100 + PNUM
as in ActivitySim, linked to the tour and the person, and runs the project's
spec on them (unit: joint_tour_participants; its prepare: block can reach person.,
tour. and person.household. columns, and time_window_overlaps.participant_overlaps).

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

import contextlib
import functools
import itertools

import numpy as np
import polars as pl

from choicegraph.extend import (
    MOST,
    NOT_OBSERVED,
    TOO_LARGE,
    WORKING_COPIES,
    Kind,
    Larger,
    LeftOut,
    Party,
    SpecError,
    blank_keys,
    never,
    positions,
)

from . import settings

TABLE = "joint_tour_participants"
DRAWN_AGAIN = "the chances are those of one draw, and a party that does not fit its tour's composition is drawn again"
MAX_PNUM = 100  # ActivitySim's MAX_PARTICIPANT_PNUM


def options(model, given, decl) -> dict:
    says = "participate (the alternative that means taking part), max_iterations and, if wanted, force"
    needs = ("participate", "max_iterations")
    settings.takes(given, (*needs, "force"), says, needs)
    settings.whole(given, "max_iterations")
    settings.yes_no(given, "force")
    if str(given["participate"]) not in map(str, model.alternative_names):
        raise SpecError(f"participate: {given['participate']!r} is not an alternative of the spec")
    return {"force": False, **given, "participate": str(given["participate"])}


def participation(step, model, compiled):
    where = f"{model.name} (kind activitysim.participation)"
    opts = step.options
    if model.choosers != TABLE:
        raise SpecError(f"{where}: the spec's unit is {TABLE}, the candidates this kind makes")
    cand = _with_candidates(step)
    if not cand.height:
        return None
    yes = [str(a) for a in model.alternative_names].index(opts["participate"])
    redraw = _until_parties_fit(cand, yes, opts["max_iterations"], model.name, where, force=opts["force"])
    result = step.run(
        model,
        compiled,
        step.table(model.choosers).sort("participant_id"),  # each tour's candidates next to each other
        redraw=redraw,
        together="tour",  # a party is drawn again as a whole
    )
    _keep_participants(step, cand, result.keys[result.options == yes])
    return result


def _with_candidates(step) -> pl.DataFrame:
    """The candidates, which become the rows of joint_tour_participants."""
    cand = candidates(step)
    links = {"tour": cand["tour_id"], "person": cand["person_id"]}
    step.world.add_rows(TABLE, cand.select("participant_id"), links)
    return cand


def before(step, model, compiled) -> list[str]:
    """Every candidate again, for a call on its own: a run leaves those who went."""
    now = step.table(TABLE)
    if now.height:
        step.world.remove(TABLE, now[step.key(TABLE)].to_numpy())
    _with_candidates(step)
    return []


def again(step, model, compiled, keys):
    """The candidates of these tours, each with the draws that settled the party of its tour."""
    opts, rows = step.options, step.table(TABLE).sort("participant_id")
    if keys is not None:
        asked = rows.filter(pl.col("participant_id").is_in(keys.implode()))["tour"]
        rows = rows.filter(pl.col("tour").is_in(asked.implode()))
    cand = candidates(step)
    yes = [str(a) for a in model.alternative_names].index(opts["participate"])
    fit = _until_parties_fit(cand, yes, opts["max_iterations"], model.name, model.name, opts["force"])
    for bound in step.model_chunks(compiled, model, rows, together="tour"):
        yield bound.within(Larger(errors=functools.partial(_last_draws, bound, fit, step.streams), note=DRAWN_AGAIN))


def _last_draws(bound, fit, streams, stream) -> np.ndarray:
    """The draws of each candidate in the round that settled its tour's party (_until_parties_fit)."""
    U, draws = bound.utilities(), bound.errors(stream)

    def redraw(name, rows):
        draws[rows] = bound.errors(streams.step(name), rows)
        return (U[rows] + draws[rows]).argmax(axis=1)

    with contextlib.suppress(SpecError):  # a tour with no party that fits: the run stopped there
        fit(redraw, (U + draws).argmax(axis=1), bound.ids.astype(np.int64), bound.probabilities())
    return draws


def group(model, decl) -> str:
    """The table whose rows choose: a tour, its party."""
    return "tours"


def together(step, model, compiled, observed):
    """The joint tours of a survey with the parties their households can make and the one that went, for `choicegraph
    estimate` (Party in choicegraph.extend). A run draws the candidates apart and again until the party fits the
    composition, which is a choice among the parties that fit, each with the sum of its candidates' utilities."""
    names = [str(a) for a in model.alternative_names]
    if len(names) != 2 or model.filter is not None:
        raise SpecError(f"{model.name}: a fit needs a spec with two alternatives and no filter:")
    yes = names.index(step.options["participate"])
    seen = step.table(TABLE)
    went = seen.select(pl.col("tour").alias("tour_id"), pl.col("person").alias("person_id")).drop_nulls().unique()
    if seen.height:
        step.world.remove(TABLE, seen[step.key(TABLE)].to_numpy())
    cand = candidates(step)
    sizes = cand.group_by("tour_id").len()
    strange = went.join(cand, on=["tour_id", "person_id"], how="anti")["tour_id"].unique()
    for why, lost in (
        (NOT_OBSERVED, sizes.join(went, on="tour_id", how="anti")["tour_id"]),
        ("someone went whom the composition or the household of the tour rules out", strange),
        (TOO_LARGE, sizes.filter(pl.col("len") > int(np.log2(MOST)))["tour_id"]),
    ):
        gone = cand.filter(pl.col("tour_id").is_in(lost.implode()))["tour_id"].unique().sort()
        if len(gone):
            yield LeftOut(gone.to_numpy(), why)
            cand = cand.filter(~pl.col("tour_id").is_in(gone.implode()))
    if not cand.height:
        return
    step.world.add_rows(TABLE, cand.select("participant_id"), {"tour": cand["tour_id"], "person": cand["person_id"]})
    cand = cand.join(went.with_columns(went=True), on=["tour_id", "person_id"], how="left")
    cand = cand.select(
        pl.col("participant_id").alias(step.key(TABLE)),
        "tour_id",
        pl.col("went").fill_null(False),
        pl.col("adult").cast(pl.Boolean).alias("adult_"),
        (pl.col("composition") == "mixed").alias("mixed"),
    )
    most = max(cand["tour_id"].value_counts()["count"].to_list())
    per = 8 * (WORKING_COPIES * 2**most // most + 64)
    key = step.key(TABLE)
    prepared = step.prepare(model, step.table(TABLE).sort(key))
    for rows, data in prepared.row_chunks(per, together="tour"):
        rows = rows.join(cand, on=key, how="left", maintain_order="left")
        blank = np.zeros(rows.height, bool)
        tour = rows["tour"].to_numpy()
        for column, of in blank_keys(compiled, data, rows, TABLE).items():
            lost = np.setdiff1d(tour[of], tour[blank])
            if len(lost):
                yield LeftOut(lost, f"of a candidate, {column} is empty")
            blank |= np.isin(tour, lost)
        rows = rows.filter(~pl.Series(blank))
        if rows.height:
            yield from _parties(compiled.bind(data, rows, skip_stranded=True, past_blanks=True), rows, yes)


def _parties(bound, rows: pl.DataFrame, yes: int):
    """The parties of these tours, whose candidates are next to each other in `rows`."""
    tour, adult, went = (rows[c].to_numpy() for c in ("tour", "adult_", "went"))
    starts = np.flatnonzero(np.r_[True, tour[1:] != tour[:-1]])
    sizes, U = np.diff(np.r_[starts, len(tour)]), bound.utilities()
    for s in np.unique(sizes).tolist():
        first = starts[sizes == s]
        at = first[:, None] + np.arange(s)
        takes = np.array(list(itertools.product(range(2), repeat=s)), dtype=np.int8)
        goes = takes == yes
        fit = _allows(
            rows["mixed"].to_numpy()[first][:, None], goes.sum(axis=1)[None, :], adult[at] @ goes.T.astype(int)
        )
        total = sum(U[at[:, i]][:, takes[:, i]] for i in range(s))
        chosen = (went[at] == (yes == 1)) @ (1 << np.arange(s - 1, -1, -1))  # as itertools.product counts them
        labels = [" ".join(str(i + 1) for i in np.flatnonzero(g)) or "nobody" for g in goes]
        yield Party(tour[first], at, bound, takes, labels, np.where(fit, total, -np.inf), chosen)


def writes(model, options) -> list[str]:
    """The participants and what it sets on their tours, for check and the graph."""
    return [TABLE, "tours.number_of_participants", "tours.person", "tours.participants"]


def reads(model, options) -> list[str]:
    tours, persons = ("tour_category", "composition", "person"), ("adult", "PNUM", "household")
    return [*(f"tours.{c}" for c in tours), *(f"persons.{c}" for c in persons)]


KIND = Kind(
    run=participation,
    options=options,
    writes=writes,
    reads=reads,
    meets=never,
    together=together,
    group=group,
    before=before,
    again=again,
    micro="a party is drawn until it fits its composition",
)


def candidates(step) -> pl.DataFrame:
    """participant_id, tour_id, person_id, adult, composition: each eligible member of each joint tour."""
    decl = step.declarations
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
    return _allows(mixed, n, adults)[at]


def _allows(mixed, n, adults):
    """Whether a party of n people, so many of them adults, fits its composition."""
    return (~mixed & (n > 1)) | (mixed & (adults > 0) & (n > adults))


def _until_parties_fit(cand, yes: int, max_iterations: int, name: str, where: str, force: bool = False):
    candidate = cand["participant_id"].to_numpy()
    tour_all, adult_all = cand["tour_id"].to_numpy(), cand["adult"].to_numpy().astype(bool)
    comp_all = cand["composition"].to_numpy()

    def redraw(again, j, ids, P):
        rows = positions(candidate, ids)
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
    decl = step.declarations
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
