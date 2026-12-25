"""ActivitySim's school escorting: who might be escorted to school and by whom, then the
escort tours and trips its three choices (school_escorting_outbound, inbound,
outbound_cond) make, and the way later models keep them. A project lists these steps the
extension ships around the models, in prototype_mtc_extended's order (each says what it reads
and writes, steps.py):

    school_escort_participants   # after mandatory tour scheduling; with: can change who they are (below)
    (the three school_escorting choices)
    school_escort_tours          # after school_escorting_outbound_cond; its file, models/school_escort_tours.yaml, has
                                 # with: {drop_off_order: time_home_to_school, pick_up_order: time_home_to_school_pm},
                                 # persons' car times from home to school
    renumber_tours               # after non_mandatory_tour_frequency
    school_escort_trips          # after stop_frequency
    school_escort_tour_modes     # after tour_mode_choice
    school_escort_trip_modes     # after trip_mode_choice

school_escort_participants (participants below), as ActivitySim's determine_escorting_participants, for each household:

- children to escort: students under 16 (escortee_age_cutoff) with a mandatory day (cdap_activity M), up to 3,
  youngest first (then by person id), linked as households.child1, child2, child3;
- chauffeurs: the household's adults over 18 (chaperone_age_cutoff), up to 2, ranked by
  100 * ptype + 10 * (1 for a man, 2 for a woman) + 1 if over 25 (person_weight, gender_weight and age_weight), highest
  first (then by person id), linked as households.chauf1, chauf2.

The names in brackets are settings under with:, ActivitySim's in small letters, for a project with other numbers.

Only households with a child to escort get links. The links last for the run. The person columns read are the
project's: is_student, age, cdap_activity, ptype and sex.

school_escort_tours (tours) makes the escort_bundles rows from the outbound_cond and inbound choices: the
children a chauffeur takes together, in drop-off order (nearest school first, by the `drop_off_order` column)
or pick-up order (farthest first, by the `pick_up_order` column), with each child's first school tour.
A ride share bundle rides on the chauffeur's first mandatory tour; a pure escort bundle
gets a non-mandatory escort tour of its own, starting (outbound) or ending (inbound) at
the school hours, its other end left to non-mandatory tour scheduling. A drop-off tour's
destination is the last school (the way out visits each school in turn); a pick-up tour's
is the first school, where its way out ends and the pick-ups start. The escorted tours are marked (tours.school_esc_outbound,
school_esc_inbound: ride_share or pure_escort), the chauffeur tours get num_escortees,
and the tours move to the bundle's hours: an outbound bundle's start to the first school
start, an inbound one's end to the last school end. Every tour's hours go into its
person's time windows again, so joint and non-mandatory scheduling see them.

renumber_tours (number_tours) numbers each person's tours again over all of them (tour_num, tour_count,
tour_type_num, tour_type_count), in the order they were made, as ActivitySim does once
non-mandatory tours exist alongside the pure escort tours.

school_escort_trips (trips) puts the bundles' trips (trips.school_escort, linked to their bundle) in place of
the trips stop frequency made on each escorted half tour. The chauffeur drops each child
at school in turn and, on a ride share, goes on to the mandatory tour; on the way back
the chauffeur leaves the mandatory tour (or home), picks each child up and drives home.
Each child's trips follow the car until their own school, or from their own school home.
Every trip of a bundle leaves at the first school start (outbound) or the last school
end (inbound); escort_participants names the children in the car and num_escortees counts
them. Trip purpose, destination and scheduling leave these trips as they are.

school_escort_tour_modes and school_escort_trip_modes (tour_modes, trip_modes) give the escorted children their chauffeur's tour mode and
trip modes.

Where this differs from ActivitySim 1.6.0, on purpose:

- a pure escort pick-up tour of several children has the first school as its destination,
  so its trips join up (home, first school, next school, home); ActivitySim sets the last
  school, and its way out then ends at a school its pick-ups do not start from;
- an escorted tour's duration is end - start after its hours move (ActivitySim keeps the
  old duration);
- a child escorted home only starts the first trip home at school (ActivitySim starts it
  at home);
- trips.num_escortees counts the children in the car, 0 for none (ActivitySim's
  trip mode preprocessor counts 1 for every trip).
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.extend import KEY_ROWS, SpecError
from choicegraph.extensions.activitysim import settings

WHO: dict[str, float] = {  # the with: of participants, ActivitySim's names and numbers (module doc)
    "escortee_age_cutoff": 16,  # escorted children are younger
    "chaperone_age_cutoff": 18,  # chauffeurs are older
    "person_weight": 100,
    "gender_weight": 10,
    "age_weight": 1,
}
CHILDREN, CHAUFFEURS = 3, 2
READS = ("is_student", "age", "cdap_activity", "ptype", "sex")  # the persons columns participants reads
PARTICIPANT_LINKS = [f"households.child{k + 1}" for k in range(CHILDREN)] + [
    f"households.chauf{k + 1}" for k in range(CHAUFFEURS)
]  # what participants writes
TOUR_COUNTS = ("tour_num", "tour_count", "tour_type_num", "tour_type_count")  # what number_tours writes
TRIPS_READS = (  # what trips reads
    "escort_bundles",
    "households.home_zone_id",
    "tours.tour_type",
    "tours.school_escort_direction",
    "tours.school_esc_outbound",
    "tours.school_esc_inbound",
    "trips.outbound",
    "trips.school_escort",
)


ORDERS = {"outbound": "drop_off_order", "inbound": "pick_up_order"}  # direction -> the setting that names its column


def tours_reads(options: dict) -> list[str]:
    """What tours reads: the two persons columns its with: names, the two choices, the tours' columns and the two
    alternatives tables."""
    return [
        *(f"persons.{options[k]}" for k in ORDERS.values()),
        "households.school_escorting_outbound_cond",
        "households.school_escorting_inbound",
        *(f"tours.{c}" for c in ("tour_type", "tour_num", "tour_category", "start", "end", "num_escortees")),
        "escort_alts",
        "tdd_alts",
    ]


def participants_options(given: dict) -> None:
    """Refuse a setting of participants that is not one, or not a number."""
    settings.takes(given, WHO, ", ".join(f"{k}:" for k in WHO))
    for key, value in given.items():
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise SpecError(f"with: {key}: is a number, not {value!r}")


def participants(ctx) -> None:
    who = {**WHO, **ctx.options}
    p = ctx.table("persons")
    missing = [c for c in READS if c not in p.columns]
    if missing:
        raise SpecError(
            f"activitysim.school_escort_participants reads persons columns {missing}; declare them in the project"
        )
    hh = "household"
    p = p.select("person_id", hh, *READS).filter(pl.col(hh).is_not_null())
    children = p.filter(
        pl.col("is_student") & (pl.col("age") < who["escortee_age_cutoff"]) & (pl.col("cdap_activity") == "M")
    )
    homes = children[hh].unique().implode()
    adults = p.filter(pl.col(hh).is_in(homes) & (pl.col("age") > who["chaperone_age_cutoff"]))
    adults = adults.with_columns(
        (
            who["person_weight"] * pl.col("ptype")
            + who["gender_weight"] * pl.when(pl.col("sex") == 1).then(1).otherwise(2)
            + who["age_weight"] * (pl.col("age") > 25).cast(pl.Int64)
        ).alias("_weight")
    ).sort(["_weight", "person_id"], descending=[True, False])
    ranked = {"child": children.sort(["age", "person_id"]), "chauf": adults}
    for role, n in (("child", CHILDREN), ("chauf", CHAUFFEURS)):
        df = ranked[role].with_columns(pl.int_range(pl.len()).over(hh).alias("_rank"))
        for k in range(n):
            got = df.filter(pl.col("_rank") == k)
            name = f"households.{role}{k + 1}"
            if got.height:
                ctx.world.link(name, got[hh].to_numpy(), got["person_id"].to_numpy())


# ---- escort bundles, pure escort tours and the school tours' times (school_escort_tours) ----

STAGES = (("outbound", "school_escorting_outbound_cond"), ("inbound", "school_escorting_inbound"))
TDD = "tdd_alts"  # the start-end alternatives the persons' time windows are over


def _join(col: str) -> pl.Expr:
    return pl.col(col).list.eval(pl.element().cast(pl.Int64).cast(pl.String)).list.join("_")


def _split(col: str) -> pl.Expr:
    return pl.col(col).str.split("_").list.eval(pl.element().cast(pl.Int64))


def _keys(ctx, *names: str) -> list[str]:
    return [ctx.key(n) for n in names]


def tours(ctx) -> None:
    """ActivitySim's school_escorting after its three choices: the bundles, the pure escort
    tours, and the school and chauffeur tours' times moved to the bundles' (module doc)."""
    orders = {direction: ctx.options[k] for direction, k in ORDERS.items()}  # checked by the step's options (steps.py)
    pkey, tkey = _keys(ctx, "persons", "tours")
    persons = ctx.table("persons")
    for direction, column in orders.items():
        if column not in persons.columns:
            raise SpecError(
                f"{ctx.package.name}.{ctx.step.label}: with: {ORDERS[direction]} names persons.{column}, which is not a column"
            )
    tours_now = ctx.table("tours")
    times = persons.select(
        pl.col(pkey).alias("child"), *(pl.col(c).alias(direction) for direction, c in orders.items())
    )
    b = _bundles(ctx, times, tours_now)
    if not b.height:
        return
    pe = _pure_escort_tours(ctx, b)
    b = b.join(pe.select("bundle_id", pl.col(tkey).alias("_pe")), on="bundle_id", how="left").with_columns(
        chauffeur_tour=pl.when(pl.col("escort_type") == "ride_share")
        .then(pl.col("first_mand_tour"))
        .otherwise(pl.col("_pe"))
    )
    rows = b.select(
        "bundle_id",
        "direction",
        "bundle_num",
        "escort_type",
        "num_escortees",
        *(
            _join(c).alias(c)
            for c in ("escortees", "school_destinations", "school_starts", "school_ends", "school_tour_ids")
        ),
    )
    ctx.world.add_rows("escort_bundles", rows, {c: b[c] for c in ("household", "chauffeur", "chauffeur_tour")})
    _move_tours(ctx, b, tkey)
    _fill_windows(ctx, tkey)


def _bundles(ctx, times: pl.DataFrame, tours_now: pl.DataFrame) -> pl.DataFrame:
    """One row per bundle: its household, direction, chauffeur and the children's lists in
    drop-off (pick-up) order; bundle_id as ActivitySim numbers them."""
    hkey, tkey, akey = _keys(ctx, "households", "tours", "escort_alts")
    hh = ctx.table("households")
    alts = ctx.table("escort_alts").rename({f"chauf{i}": f"_chauf{i}" for i in range(1, CHILDREN + 1)})
    long = []
    for direction, link in STAGES:
        d = hh.filter(pl.col(link).is_not_null()).join(alts.rename({akey: link}), on=link, how="inner")
        d = d.filter(pl.col("nbundles") > 0)
        for i in range(1, CHILDREN + 1):
            long.append(
                d.select(
                    pl.col(hkey).alias("household"),
                    "chauf1",
                    "chauf2",
                    pl.col(f"child{i}").alias("child"),
                    pl.col(f"bundle{i}").cast(pl.Int64).alias("bundle_num"),
                    pl.col(f"_chauf{i}").cast(pl.Int64).alias("chauf_type"),
                    pl.lit(i).alias("child_num"),
                    pl.lit(direction).alias("direction"),
                )
            )
    kids = pl.concat(long).filter((pl.col("bundle_num") > 0) & pl.col("child").is_not_null())
    school = tours_now.filter((pl.col("tour_type") == "school") & (pl.col("tour_num") == 1)).select(
        pl.col("person").alias("child"),
        pl.col(tkey).alias("school_tour"),
        pl.col("destination").alias("school_dest"),
        "start",
        "end",
    )
    kids = kids.join(school, on="child", how="inner").join(times, on="child", how="left")
    by_time = pl.when(pl.col("direction") == "outbound").then(pl.col("outbound")).otherwise(-pl.col("inbound"))
    kids = kids.with_columns(_k=by_time).sort(
        ["household", "direction", "bundle_num", "_k", "child_num"], nulls_last=True
    )
    b = kids.group_by(["household", "direction", "bundle_num"], maintain_order=True).agg(
        pl.col("child").alias("escortees"),
        pl.col("school_dest").alias("school_destinations"),
        pl.col("start").alias("school_starts"),
        pl.col("end").alias("school_ends"),
        pl.col("school_tour").alias("school_tour_ids"),
        pl.col("chauf_type").first(),
        pl.col("chauf1").first(),
        pl.col("chauf2").first(),
    )
    b = b.with_columns(
        chauffeur=pl.when((pl.col("chauf_type") + 1) // 2 == 1).then(pl.col("chauf1")).otherwise(pl.col("chauf2")),
        escort_type=pl.when(pl.col("chauf_type") % 2 == 1).then(pl.lit("ride_share")).otherwise(pl.lit("pure_escort")),
        num_escortees=pl.col("escortees").list.len().cast(pl.Int64),
    )
    if b["chauffeur"].null_count() or (b["chauf_type"] < 1).any():
        raise SpecError(
            "activitysim.school_escort_tours: a bundle has children but no chauffeur; check escort_alts and households.chauf1, chauf2"
        )
    mand = tours_now.filter((pl.col("tour_category") == "mandatory") & (pl.col("tour_num") == 1)).select(
        pl.col("person").alias("chauffeur"), pl.col(tkey).alias("first_mand_tour")
    )
    b = b.join(mand, on="chauffeur", how="left")
    if b.filter((pl.col("escort_type") == "ride_share") & pl.col("first_mand_tour").is_null()).height:
        raise SpecError(
            "activitysim.school_escort_tours: a ride share bundle's chauffeur has no mandatory tour to share"
        )
    b = b.sort(["household", pl.col("direction") != "inbound", "bundle_num"])  # inbound before outbound
    return b.with_columns(bundle_id=pl.col("household") * 10 + pl.int_range(1, pl.len() + 1).over("household"))


def _pure_escort_tours(ctx, b: pl.DataFrame) -> pl.DataFrame:
    """Add a tour from home for each pure escort bundle: its chauffeur's, to the last school
    (drop-off) or the first school (pick-up, where the pick-ups start), starting (outbound)
    or ending (inbound) at the school times; end equals start until non-mandatory tour
    scheduling gives the other half its hours."""
    (tkey,) = _keys(ctx, "tours")
    out = pl.col("direction") == "outbound"
    pe = (
        b.filter(pl.col("escort_type") == "pure_escort")
        .with_columns(
            destination=pl.when(out)
            .then(pl.col("school_destinations").list.last())
            .otherwise(pl.col("school_destinations").list.first()),
            start=pl.when(out).then(pl.col("school_starts").list.first()).otherwise(pl.col("school_ends").list.last()),
        )
        .sort(["household", "chauffeur", "start", "bundle_id"])
        .with_columns(
            next_pure_escort_start=pl.col("start").shift(-1).over("chauffeur").fill_null(0),
            tour_num=pl.int_range(1, pl.len() + 1).over("chauffeur"),
            tour_count=pl.len().over("chauffeur"),
        )
    )
    if not pe.height:
        return pe.select("bundle_id", pl.lit(None, pl.Int64).alias(tkey))
    # keyed by chauffeur and the tour's number among the chauffeur's pure escort tours
    pe = pe.with_columns(pl.Series(tkey, ctx.new_keys("tours", pe["chauffeur"].to_numpy(), pe["tour_num"].to_numpy())))
    rows = pe.select(
        tkey,
        tour_type=pl.lit("escort"),
        tour_category=pl.lit("non_mandatory"),
        tour_num=pl.col("tour_num").cast(pl.Int64),
        tour_count=pl.col("tour_count").cast(pl.Int64),
        tour_type_num=pl.col("tour_num").cast(pl.Int64),
        tour_type_count=pl.col("tour_count").cast(pl.Int64),
        start=pl.col("start"),
        end=pl.col("start"),
        duration=pl.lit(0, pl.Int64),
        number_of_participants=pl.lit(1, pl.Int64),
        school_esc_outbound=pl.when(out).then(pl.lit("pure_escort")),
        school_esc_inbound=pl.when(~out).then(pl.lit("pure_escort")),
        num_escortees=pl.col("num_escortees"),
        school_escort_direction=pl.col("direction"),
        next_pure_escort_start=pl.col("next_pure_escort_start"),
    )
    ctx.world.add_rows("tours", rows, {"person": pe["chauffeur"], "destination": pe["destination"]})
    return pe


def _move_tours(ctx, b: pl.DataFrame, tkey: str) -> None:
    """Mark the escorted half tours (school_esc_outbound, school_esc_inbound), set the
    chauffeur tours' num_escortees, and move the tours to the bundles' times: an outbound
    bundle sets its tours' start to the first school start, an inbound one their end to the
    last school end (an end before the start becomes the start)."""
    tours_now = ctx.table("tours")
    kids = b.select("bundle_id", "direction", "escort_type", pl.col("school_tour_ids").alias("tour")).explode("tour")
    chauf = b.select("bundle_id", "direction", "escort_type", pl.col("chauffeur_tour").alias("tour"))
    first_start = b.select("bundle_id", s=pl.col("school_starts").list.first(), e=pl.col("school_ends").list.last())
    tagged = (
        pl.concat([kids, chauf])
        .join(first_start, on="bundle_id")
        .sort([pl.col("escort_type") == "pure_escort", "bundle_id"])
    )
    cols = []
    for direction in ("outbound", "inbound"):
        d = tagged.filter(pl.col("direction") == direction).unique("tour", keep="last", maintain_order=True)
        cols.append(d.select("tour", pl.col("escort_type").alias(f"school_esc_{direction}")))
    times = tagged.sort("bundle_id")
    out_start = times.filter(pl.col("direction") == "outbound").unique("tour", keep="last").select("tour", _start="s")
    in_end = times.filter(pl.col("direction") == "inbound").unique("tour", keep="last").select("tour", _end="e")
    n = (
        b.sort("bundle_id")
        .unique("chauffeur_tour", keep="first")
        .select(pl.col("chauffeur_tour").alias("tour"), pl.col("num_escortees").alias("_n"))
    )
    touched = tagged.select("tour").unique()
    for df in (*cols, out_start, in_end, n):
        touched = touched.join(df, on="tour", how="left")
    now = tours_now.select(pl.col(tkey).alias("tour"), "start", "end", "num_escortees").join(touched, on="tour")
    start = pl.coalesce("_start", "start")
    end = pl.coalesce("_end", "end")
    upd = now.with_columns(start=start, end=pl.max_horizontal(end, start)).select(
        pl.col("tour").alias(tkey),
        "school_esc_outbound",
        "school_esc_inbound",
        pl.coalesce("_n", "num_escortees").cast(pl.Int64).alias("num_escortees"),
        "start",
        "end",
        (pl.col("end") - pl.col("start")).alias("duration"),
    )
    alts = ctx.table(TDD).select("start", "end")
    bad = upd.join(alts, on=["start", "end"], how="anti")
    if bad.height:
        raise SpecError(f"activitysim.school_escort_tours: {bad.height} escorted tours get hours that are not in {TDD}")
    ctx.world.update("tours", upd)


def _fill_windows(ctx, tkey: str) -> None:
    """Write every scheduled tour's hours into its person's windows again, as ActivitySim
    does after escorting, one tour per person at a time (by category and tour_num)."""
    tt = ctx.timetable("persons", TDD)
    (dkey,) = _keys(ctx, TDD)
    alts = ctx.table(TDD).select(dkey, "start", "end")
    t = (
        ctx.table("tours")
        .filter(pl.col("start").is_not_null() & pl.col("end").is_not_null() & pl.col("person").is_not_null())
        .join(alts, on=["start", "end"], how="inner")
    )
    for _, g in t.group_by(["tour_category", "tour_num"], maintain_order=True):
        tt.assign(g["person"].to_numpy(), tt.alt_positions(g[dkey].to_numpy()))


# ---- tour numbers again, once non-mandatory tours exist (renumber_tours) ----


def number_tours(ctx) -> None:
    """ActivitySim's recompute_tour_count_statistics: tour_num and tour_count over each
    person's tours, tour_type_num and tour_type_count over their tours of each type, all
    in the order the tours were made, so pure escort tours count among the others."""
    (tkey,) = _keys(ctx, "tours")
    t = ctx.table("tours").filter(pl.col("person").is_not_null()).sort(tkey)
    if not t.height:
        return
    upd = t.select(
        tkey,
        tour_num=pl.int_range(1, pl.len() + 1).over("person"),
        tour_count=pl.len().over("person"),
        tour_type_num=pl.int_range(1, pl.len() + 1).over("person", "tour_type"),
        tour_type_count=pl.len().over("person", "tour_type"),
    ).with_columns(pl.exclude(tkey).cast(pl.Int64))
    ctx.world.update("tours", upd)


# ---- the school escort trips (school_escort_trips) ----


def trips(ctx) -> None:
    """Put each bundle's trips in place of the trips stop frequency made on the half tours
    it escorts: the chauffeur's (to each school and on to the mandatory tour, or from the
    mandatory tour or home to each school and back home) and each child's (module doc)."""
    hkey, tkey, rkey, bkey = _keys(ctx, "households", "tours", "trips", "escort_bundles")
    b = ctx.table("escort_bundles")
    if not b.height:
        return
    tours_now = ctx.table("tours")
    home = ctx.table("households").select(pl.col(hkey).alias("household"), pl.col("home_zone_id").alias("_home"))
    chauf = tours_now.select(
        pl.col(tkey).alias("chauffeur_tour"),
        pl.col("destination").alias("_work"),
        pl.col("tour_type").alias("_purpose"),
    )
    b = b.join(home, on="household", how="left").join(chauf, on="chauffeur_tour", how="left")
    b = b.with_columns(
        *(
            _split(c).alias(c)
            for c in ("escortees", "school_destinations", "school_starts", "school_ends", "school_tour_ids")
        )
    ).sort(bkey)
    made = [t for row in b.iter_rows(named=True) for t in _bundle_trips(row, bkey)]
    new = pl.DataFrame(made, schema=TRIP_SCHEMA, orient="row")
    # a pure escort inbound tour's way out is its own trips, not the escort trip to the first school
    new = new.join(
        tours_now.select(pl.col(tkey).alias("tour"), "school_escort_direction"),
        on="tour",
        how="left",
        maintain_order="left",
    ).filter(
        pl.col("school_escort_direction").is_null()
        | ((pl.col("school_escort_direction") == "outbound") == pl.col("outbound"))
    )
    new = new.with_columns(
        trip_num=pl.int_range(1, pl.len() + 1).over("tour", "outbound"),
        trip_count=pl.len().over("tour", "outbound"),
    )
    escorted = tours_now.select(pl.col(tkey).alias("tour"), "school_esc_outbound", "school_esc_inbound").filter(
        pl.col("school_esc_outbound").is_not_null() | pl.col("school_esc_inbound").is_not_null()
    )  # a trip of any other tour is not replaced
    old = ctx.table("trips", small=True).select(rkey, "tour", "outbound", "school_escort")  # as stored, three columns
    old = old.join(escorted, on="tour", how="inner")
    gone = old.filter(
        ~pl.col("school_escort").fill_null(False)
        & (
            (pl.col("outbound") & pl.col("school_esc_outbound").is_not_null())
            | (~pl.col("outbound") & pl.col("school_esc_inbound").is_not_null())
        )
    )
    if gone.height:
        ctx.world.remove("trips", gone[rkey].to_numpy())
    # keyed by tour, then outbound trips before inbound, each in trip order
    half = (KEY_ROWS - 1) // 2
    ids = ctx.new_keys(
        "trips",
        new["tour"].to_numpy(),
        np.where(new["outbound"].to_numpy(), 0, half) + new["trip_num"].to_numpy(),
    )
    rows = new.select(
        pl.Series(rkey, ids),
        "outbound",
        pl.col("trip_num").cast(pl.Int64),
        pl.col("trip_count").cast(pl.Int64),
        "purpose",
        failed=pl.lit(False),
        depart=pl.col("depart"),
        school_escort=pl.lit(True),
        escort_participants=pl.col("escort_participants"),
        num_escortees=pl.col("num_escortees"),
    )
    links = ("tour", "person", "origin", "destination", "bundle")
    ctx.world.add_rows("trips", rows, {link: new[link] for link in links})
    _stop_frequency(ctx, tkey, new["tour"].unique())


TRIP_SCHEMA = {
    "tour": pl.Int64,
    "person": pl.Int64,
    "bundle": pl.Int64,
    "outbound": pl.Boolean,
    "purpose": pl.String,
    "origin": pl.Int64,
    "destination": pl.Int64,
    "depart": pl.Int64,
    "escort_participants": pl.String,
    "num_escortees": pl.Int64,
}


def _bundle_trips(r: dict, bkey: str) -> list[tuple]:
    """The bundle's trips in travel order: (tour, person, bundle, outbound, purpose, origin,
    destination, depart, escort_participants, num_escortees)."""
    kids, schools, n = r["escortees"], r["school_destinations"], len(r["escortees"])
    out, home, ride = r["direction"] == "outbound", r["_home"], r["escort_type"] == "ride_share"
    depart = min(r["school_starts"]) if out else max(r["school_ends"])
    made: list[tuple] = []

    def leg(tour, person, steps, origin):
        # steps: (outbound, purpose, destination, children in the car)
        for outbound, purpose, dest, car in steps:
            made.append(
                (tour, person, r[bkey], outbound, purpose, origin, dest, depart, "_".join(map(str, car)), len(car))
            )
            origin = dest

    if out:  # drop-off: to each school in turn, then (ride share) on to the mandatory tour
        steps = [(True, "escort", schools[i], kids[i:]) for i in range(n)]
        if ride:
            steps.append((True, r["_purpose"], r["_work"], []))
        leg(r["chauffeur_tour"], r["chauffeur"], steps, home)
        for k in range(n):
            mine = [(True, "school" if i == k else "escort", schools[i], kids[i:]) for i in range(k + 1)]
            leg(r["school_tour_ids"][k], kids[k], mine, home)
    else:  # pick-up: from the mandatory tour (or home) to each school, then home
        first = not ride  # a pure escort chauffeur's first trip is the way out
        steps = [(first if i == 0 else False, "escort", schools[i], kids[:i]) for i in range(n)]
        steps.append((False, "home", home, kids))
        leg(r["chauffeur_tour"], r["chauffeur"], steps, r["_work"] if ride else home)
        for k in range(n):
            mine = [
                (False, "home" if i == n - 1 else "escort", home if i == n - 1 else schools[i + 1], kids[: i + 1])
                for i in range(k, n)
            ]
            leg(r["school_tour_ids"][k], kids[k], mine, schools[k])
    return made


def _stop_frequency(ctx, tkey: str, tours_changed: pl.Series) -> None:
    """The escorted tours' stop_frequency again, from the trips they now have."""
    t = ctx.table("trips").filter(pl.col("tour").is_in(tours_changed.implode()))
    n = t.group_by("tour").agg(o=pl.col("outbound").sum() - 1, i=(~pl.col("outbound")).sum() - 1)
    upd = n.select(
        pl.col("tour").alias(tkey),
        stop_frequency=pl.format("{}out_{}in", "o", "i"),
    )
    ctx.world.update("tours", upd)


# ---- escorted children travel by their chauffeur's mode (school_escort_tour_modes, school_escort_trip_modes) ----


def tour_modes(ctx) -> None:
    """ActivitySim's force_escortee_tour_modes_to_match_chauffeur: each escorted child's
    school tour takes the mode of the chauffeur tour (the outbound bundle's when both
    directions are escorted)."""
    (tkey,) = _keys(ctx, "tours")
    b = ctx.table("escort_bundles")
    if not b.height:
        return
    modes = ctx.table("tours").select(pl.col(tkey).alias("chauffeur_tour"), "tour_mode")
    m = (
        b.sort(_keys(ctx, "escort_bundles")[0])
        .select("chauffeur_tour", _split("school_tour_ids").alias(tkey))
        .explode(tkey)
        .join(modes, on="chauffeur_tour", how="left")
        .unique(tkey, keep="last", maintain_order=True)
        .select(tkey, "tour_mode")
    )
    ctx.world.update("tours", m)


def trip_modes(ctx) -> None:
    """ActivitySim's force_escortee_trip_modes_to_match_chauffeur: each school escort trip
    of a child takes the mode of the chauffeur's trip of the same bundle that carries the
    same children to the same place."""
    rkey, bkey = _keys(ctx, "trips", "escort_bundles")
    b = ctx.table("escort_bundles").select(pl.col(bkey).alias("bundle"), "chauffeur")
    t = ctx.table("trips").filter(pl.col("school_escort").fill_null(False)).join(b, on="bundle", how="inner")
    on = ["bundle", "destination", "escort_participants"]
    drivers = t.filter(pl.col("person") == pl.col("chauffeur")).select(*on, pl.col("trip_mode").alias("_mode"))
    kids = t.filter(pl.col("person") != pl.col("chauffeur")).join(drivers.unique(on), on=on, how="inner")
    if kids.height:
        ctx.world.update("trips", kids.select(rkey, pl.col("_mode").alias("trip_mode")))
