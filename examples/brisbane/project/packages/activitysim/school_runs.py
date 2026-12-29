"""Who of the home drives the children to school. The models school_ride_there and school_ride_back choose it for each child. The steps
here stand around them: who goes to which school, who may drive whom, which children share a car, and when it leaves.

../../../survey.py finds the children and the parents of the survey by the same rule (`may_drive`)."""

from __future__ import annotations

import numpy as np
import polars as pl

PARENT = 31  # years older than the child, about
CHILDREN = 3  # in one car, the youngest of the home: as many as the extension's escort steps know
# numbered as `chauf1` to `chauf3` of school_escort_alts.csv
RIDES = ["NOBODY", "P1_WAY", "P1_ONLY", "P2_WAY", "P2_ONLY"]


def siblings(step) -> None:
    """Children of a home often go to one school. Whether each goes where the next older one does is drawn from the survey's shares."""
    kids = step.table("persons").filter((pl.col("age") < 18) & (pl.col("school_segment") >= 0))
    kids = kids.sort("household", "age", "person_id", descending=[False, True, False])
    kids = kids.with_columns(pl.col("school_segment").cast(pl.Int64)).with_columns(
        elder=pl.col("school_segment").shift(1).over("household")
    )
    shares = pl.read_csv(step.file(step.options["shares"]))
    share = kids.join(shares, on=["elder", "school_segment"], how="left", maintain_order="left")["share"]
    same = step.draw("siblings", kids["person_id"]).ravel() < share.fill_null(0).to_numpy()
    lead = np.maximum.accumulate(np.where(same, 0, np.arange(len(kids))))  # the oldest of those who go to one school
    step.world.link("persons.school_zone_id", kids["person_id"], kids["school_zone_id"].gather(lead))


def school_times(step) -> None:
    """A school day that starts and ends later or earlier than now. By 30 minutes, the pupils who follow the bell leave one half hour
    later or earlier. By 15, only those who leave late, or early, enough in theirs. How many of each is counted in the survey, who is
    drawn, and is the same in every scenario."""
    kind = pl.col("school_segment").replace_strict({1: "primary", 2: "high"}, default=None, return_dtype=pl.String)
    here = step.table("school_times").unpivot(["primary", "high"], index="zone_id", variable_name="kind")
    people = step.table("persons").with_columns(zone_id="school_zone_id", kind=kind).join(here, on=["zone_id", "kind"])
    people = people.select("person_id", "school_segment", minutes=pl.col("school_later") + pl.col("value"))
    people = people.filter(pl.col("minutes") != 0)
    if people.is_empty():
        return
    moves = pl.read_csv(step.file(step.options["moves"]))
    known = moves["minutes"].unique().sort().to_list()
    if other := set(people["minutes"].unique()) - set(known):
        raise ValueError(f"a school day can move by {known} minutes, and not by {sorted(other)}")
    tours = step.table("tours").filter((pl.col("tour_category") == "mandatory") & (pl.col("tour_type") == "school"))
    tours = tours.join(people, left_on="person", right_on="person_id").sort("person", "start", "tour_id")
    for way, at in (("there", "start"), ("back", "end")):
        of_way = moves.filter(pl.col("way") == way).rename({"half_hour": at}).drop("way")
        mine = tours.with_columns(draw=pl.Series(step.draw(f"school_times.{way}", tours["tour_id"]).ravel()))
        mine = mine.join(of_way, on=["school_segment", at, "minutes"])
        mine = mine.sort("tour_id", pl.col("half_hours").abs(), descending=[False, True])
        mine = mine.filter(pl.col("draw") < pl.col("share").cum_sum().over("tour_id")).unique(
            "tour_id", keep="first", maintain_order=True
        )
        tours = tours.join(mine.select("tour_id", "half_hours"), on="tour_id", how="left", maintain_order="left")
        tours = tours.with_columns(pl.col(at) + pl.col("half_hours").fill_null(0)).drop("half_hours")
    # who goes to school twice a day keeps a half hour that would run into the other tour
    before, after = pl.col("end").shift(1).over("person"), pl.col("start").shift(-1).over("person")
    begin, end = pl.col("start"), pl.col("end")
    tours = tours.filter((begin <= end) & (begin >= before).fill_null(True) & (end <= after).fill_null(True))
    step.world.update("tours", tours.select("tour_id", "start", "end", duration=pl.col("end") - pl.col("start")))


def may_drive(people: pl.DataFrame, tours: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """The children under 18 who go to school today, and nowhere else for work or school, the youngest of each home first (`run_rank`),
    with the next `younger` one. And the two adults of each of these homes who may drive them: of those with a licence who don't study
    today, the nearest to a parent's age. `people` has the home, age and licence of each `person_id`, `tours` whose each is."""
    study = tours.filter((pl.col("tour_category") == "mandatory") & (pl.col("tour_type") == "school"))
    school = study.filter(pl.col("tour_count") == 1).select("person_id", school="destination")
    kids = people.filter(pl.col("age") < 18).join(school, on="person_id").sort("home", "age", "person_id")
    before = lambda of: pl.col(of).shift(1).over("home")
    kids = kids.with_columns(
        run_rank=pl.int_range(1, pl.len() + 1, dtype=pl.Int64).over("home"),
        younger=before("person_id"),
        same_school=(pl.col("school") == before("school")).fill_null(False),
    )
    youngest = kids.filter(pl.col("run_rank") == 1).select("home", youngest="age")
    adults = people.filter((pl.col("age") >= 18) & pl.col("licence")).join(study, on="person_id", how="anti")
    far = (pl.col("age") - pl.col("youngest") - PARENT).abs()
    adults = adults.join(youngest, on="home").sort("home", far, "person_id")
    adults = adults.group_by("home", maintain_order=True).agg("person_id")
    nth = lambda k: pl.col("person_id").list.get(k, null_on_oob=True).alias(f"chauf{k + 1}")
    return kids.select("person_id", "home", "run_rank", "same_school", "younger"), adults.select("home", nth(0), nth(1))


def school_run_people(step) -> None:
    """The children who go to school today, the youngest first, and the two adults of each home who may drive them."""
    people = step.table("persons").select("person_id", "age", "licence", home="household")
    kids, parents = may_drive(people, step.table("tours").rename({"person": "person_id"}))
    none = pl.lit(None, pl.String)  # each round of the two models reads what the rounds before gave the younger ones
    every = people.select("person_id", ride_there=none, ride_back=none)
    step.attach("persons", every.join(kids.drop("home", "younger"), on="person_id", how="left"))
    link(step, "persons.younger", kids["person_id"], kids["younger"])
    for parent in ("chauf1", "chauf2"):
        link(step, f"households.{parent}", parents["home"], parents[parent])


def link(step, name: str, rows: pl.Series, to: pl.Series) -> None:
    known = to.is_not_null()
    step.world.link(name, rows.filter(known), to.filter(known))


def school_run_cars(step) -> None:
    """Children who go with the same parent the same way share the car: it leaves in the half hour of the youngest in it. This writes the
    cars as a row of `escort_alts` for each home and way, which school_escort_tours reads, and the half hours that a parent's work has to fit."""
    homes = step.table("households")
    tours = step.table("tours").filter((pl.col("tour_category") == "mandatory") & (pl.col("tour_type") == "school"))
    kids = step.table("persons").filter(pl.col("run_rank") <= CHILDREN)
    kids = kids.join(tours.select("tour_id", "start", "end", person_id="person"), on="person_id")
    ride = lambda way: pl.col(way).replace_strict(RIDES, list(range(len(RIDES))), default=0, return_dtype=pl.Int64)
    keep = "person_id", "household", "run_rank", "tour_id", "start", "end"
    kids = kids.select(*keep, there=ride("ride_there"), back=ride("ride_back"))
    kids = hours_in_cars(kids.sort("household", "run_rank"))
    step.world.update("tours", kids.select("tour_id", "start", "end", duration=pl.col("end") - pl.col("start")))

    for k in range(1, CHILDREN + 1):
        one = kids.filter(pl.col("run_rank") == k)
        step.world.link(f"households.child{k}", one["household"], one["person_id"])
    for way, name in (("there", "outbound_cond"), ("back", "inbound")):
        cars = kids_in_cars(kids, way).join(step.table("escort_alts"), on=CARS, how="left")
        step.world.link(f"households.school_escorting_{name}", cars["household"], cars["Alt"])
    step.attach(
        "persons", step.table("persons").select("person_id").join(hours(kids, homes), on="person_id", how="left")
    )


def hours_in_cars(kids: pl.DataFrame) -> pl.DataFrame:
    """The half hours of the children, the youngest of each home first: a car has those of the youngest in it. But it fetches nobody
    before the last of them has gone to school, nor before the same parent has taken the others there, and who comes home alone has gone
    there before too."""
    of_car = pl.col("start").first().over("household", "there")
    kids = kids.with_columns(start=pl.when(pl.col("there") > 0).then(of_car).otherwise("start"))
    took = kids.filter(pl.col("there") > 0).group_by("household", back="there").agg(took=pl.col("start").first())
    kids = kids.join(took, on=["household", "back"], how="left", maintain_order="left")
    car = ["household", "back"]
    of_car = pl.max_horizontal(pl.col("end", "took").first().over(car), pl.col("start").max().over(car))
    alone = pl.max_horizontal("start", "end")
    kids = kids.with_columns(end=pl.when(pl.col("back") > 0).then(of_car).otherwise(alone))
    return kids.drop("took")


CARS = [f"{of}{k}" for of in ("chauf", "bundle") for k in range(1, CHILDREN + 1)]


def kids_in_cars(kids: pl.DataFrame, way: str) -> pl.DataFrame:
    """Of each home, who drives its first, second and third child that way (`chauf1` to `chauf3`), and in which car (`bundle1` to
    `bundle3`): one for each parent and errand, numbered by the youngest child in it. 0 for nobody."""
    first = (pl.col(way) > 0) & pl.struct("household", way).is_first_distinct()
    kids = kids.with_columns(car=first.cum_sum().over("household"))
    kids = kids.with_columns(car=pl.when(pl.col(way) > 0).then(pl.col("car").first().over("household", way)))
    nth = lambda of, k: pl.col(of).filter(pl.col("run_rank") == k).first().fill_null(0).cast(pl.Int64)
    wide = [
        nth(of, k).alias(f"{name}{k}")
        for of, name in ((way, "chauf"), ("car", "bundle"))
        for k in range(1, CHILDREN + 1)
    ]
    return kids.group_by("household", maintain_order=True).agg(wide)


def hours(kids: pl.DataFrame, homes: pl.DataFrame) -> pl.DataFrame:
    """Of each parent who drives a child: the half hour that they leave for work with one (`drop_off`), that they leave work to bring one home
    (`pick_up`), and of the tours that are only for it (`run_out`, `run_in`), and how many are in the car on the way to work or home."""
    runs = pl.concat(
        kids.filter(pl.col(way) > 0).select("household", way=pl.lit(way), ride=way, at=hour)
        for way, hour in (("there", "start"), ("back", "end"))
    ).join(homes.select("chauf1", "chauf2", household="household_id"), on="household")
    parent = pl.when(pl.col("ride") <= 2).then("chauf1").otherwise("chauf2")
    there, on_way = pl.col("way") == "there", pl.col("ride") % 2 == 1
    at = lambda which: pl.col("at").filter(which)
    return runs.group_by(person_id=parent).agg(
        drop_off=at(there & on_way).min(),
        pick_up=at(~there & on_way).max(),
        run_out=at(there & ~on_way).min(),
        run_in=at(~there & ~on_way).max(),
        way_kids=pl.max_horizontal((there & on_way).sum(), (~there & on_way).sum()).cast(pl.Int64),
    )


def one_stop_a_school(step) -> None:
    """The escort steps drop each child in turn, also two at one school. The way from a school to the same school is no trip."""
    half = ["tour", "outbound"]
    trips = step.table("trips").filter("school_escort").sort(*half, "trip_num")
    # a parent's first trip of the way there, and a child's, starts at home
    from_school = pl.when("outbound").then(pl.col("trip_num") > 1).otherwise(pl.col("num_escortees") > 0)
    again = from_school & (pl.col("origin") == pl.col("destination")) & pl.col("purpose").is_in(["escort", "school"])
    trips = trips.with_columns(again=again)
    if not trips["again"].any():
        return
    stop = (~pl.col("again")).cum_sum().over(half)
    # the child who gets out at such a second stop goes to school on the trip that led to the first
    trips = trips.with_columns(stop=stop).with_columns(own=(pl.col("purpose") == "school").any().over(*half, "stop"))
    purpose = pl.when(pl.col("outbound") & pl.col("own")).then(pl.lit("school")).otherwise("purpose")
    gone, trips = trips.filter("again"), trips.with_columns(purpose=purpose).filter(~pl.col("again"))
    step.world.remove("trips", gone["trip_id"].to_numpy())
    trips = trips.with_columns(
        trip_num=pl.int_range(1, pl.len() + 1, dtype=pl.Int64).over(half), trip_count=pl.len().over(half).cast(pl.Int64)
    )
    step.world.update("trips", trips.select("trip_id", "purpose", "trip_num", "trip_count"))
    left = step.table("trips").filter(pl.col("tour").is_in(gone["tour"].unique().implode()))
    stops = left.group_by("tour").agg(out=pl.col("outbound").sum() - 1, back=(~pl.col("outbound")).sum() - 1)
    stops = stops.select(tour_id="tour", stop_frequency=pl.format("{}out_{}in", "out", "back"))
    step.world.update("tours", stops)
