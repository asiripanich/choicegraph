"""The steps of a day the way TASHA makes it, in the order in which they are run. models/ says what each of them reads and writes."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import polars as pl

from choicegraph.extensions.activitysim.tour_cars import share_cars

sys.path.append(str(Path(__file__).parent))  # for the other files of this folder
import day_planner
import household_lifts
import shared_terms

QUARTERS = np.arange(shared_terms.QUARTERS + 1) * 15 + shared_terms.FOUR


class People:
    """The people of the run, their days as planned so far, and which tour each outing is."""

    def __init__(self, step, planned: bool = True):
        homes = step.table("households", {"home_zone_id", "auto_ownership"}).select(
            "household_id", car=pl.col("auto_ownership") > 0
        )
        self.table = step.table("persons").join(
            homes.rename({"household_id": "household"}), on="household", how="left", maintain_order="left"
        )
        self.row = self.table.select("person_id", at=pl.int_range(pl.len()))
        self.home, self.car = self.table["home_zone_id"].to_numpy(), self.table["car"].to_numpy()
        self.days = day_planner.Days(len(self.table))
        self.tour = np.zeros((len(self.table), day_planner.SLOTS), np.int64)
        if planned:
            self._so_far(step)

    def at(self, persons: pl.Series) -> np.ndarray:
        """The rows of these people."""
        ids = pl.DataFrame({"person_id": persons})
        return ids.join(self.row, on="person_id", how="left", maintain_order="left")["at"].to_numpy()

    def _so_far(self, step) -> None:
        ends = pl.col("begins") + pl.col("lasts")
        acts = step.table("activities").sort("tour", "begins").group_by("tour", maintain_order=True).agg(
            begin=pl.col("begins").first(), end=ends.last(), first=pl.col("zone").first(), last=pl.col("zone").last()
        )  # fmt: skip
        tours = step.table("tours", {"leaves", "returns", "tour_category"}).select(
            "tour_id", "person", "leaves", "returns", "tour_category"
        )
        joint = pl.col("tour_category") == "joint"
        also = (
            step.table("joint_tour_participants")
            .select("person", tour_id="tour")
            .join(tours.drop("person"), on="tour_id")
        )
        tours = (
            pl.concat([tours.filter(~joint), also.select(tours.columns)])
            .join(acts, left_on="tour_id", right_on="tour")
            .sort("person", "leaves")
        )
        who = self.at(tours["person"])
        slot = self.days.add(
            who, *(tours[c].to_numpy() for c in ("leaves", "returns", "begin", "end", "first", "last"))
        )
        self.tour[who, slot] = tours["tour_id"].to_numpy()


def shares(step, name: str, edges=None) -> day_planner.Shares:
    return day_planner.Shares(step.file(f"{step.options['shares']}/{name}.csv"), edges)


def draws(step, name: str, keys: np.ndarray, k: int = 1) -> np.ndarray:
    u = step.streams.step(f"tasha.{name}").uniform(keys, k)
    return u[:, 0] if k == 1 else u


def minutes(step, a, b, when, car) -> np.ndarray:
    """From one zone to another at that time of day: by car for people of homes that have one, and for the others on foot or by public
    transport, whichever is quicker. Where both take over 90 minutes, someone will drive them."""
    period = np.asarray(household_lifts.PERIODS)[np.searchsorted(household_lifts.STARTS, when, side="right")]
    by_car = step.skims.lookup("CAR_TIME", a, b, period)
    without = np.flatnonzero(~car)
    a, b, period = a[without], b[without], period[without]
    skim = lambda name: step.skims.lookup(name, a, b, period)
    line = np.where(
        skim("TRANSIT_BOARDS") > 0, skim("TRANSIT_RIDE") + skim("TRANSIT_WAIT") + skim("TRANSIT_WALK"), np.inf
    )
    quick = np.minimum(line, skim("WALK_DIST") * 60 / 4.8)
    by_car[without] = np.where(quick > 90, by_car[without], quick)
    return by_car


def places(step, rows: pl.DataFrame, stream: str) -> np.ndarray:
    """The zone of each of these activities, by the model activity_place."""
    other, model, compiled = step.other_step("activity_place", stream=stream)
    found = other.run(model, compiled, rows.with_columns(pl.col("begins").cast(pl.Float64)))
    found = pl.DataFrame({"activity_id": found.keys, "found": found.options})
    return (
        rows.select("activity_id").join(found, on="activity_id", how="left", maintain_order="left")["found"].to_numpy()
    )


def half_hour(of: str) -> pl.Expr:
    """A half hour as the survey counts them: 8 to 47, what is before with the first and what is after with the last."""
    return (pl.col(of) // 30).cast(pl.Int64).clip(8, 47)


def half_hours(leaves: str = "leaves", homeward: str = "homeward") -> dict[str, pl.Expr]:
    """When a tour leaves home, and when its last trip does, which is what `end` is in the other models too."""
    start, end = half_hour(leaves), half_hour(homeward)
    return {"start": start, "end": end, "duration": end - start}


def school_runs(step, tours: pl.DataFrame, who: pl.DataFrame) -> pl.DataFrame:
    """Which of those who drive, go to work and have a child who goes to school leave for work together with a child (`there`), and which
    are back together with one (`back`), by the survey's shares: a tour to work or school each. The mother comes first, and it matters
    for the next one whether one before them does (`after`)."""
    busy = tours.select("person")
    idle = (
        who.filter("licence").join(busy, on="person", how="anti").select("household", idle=pl.lit(1, pl.Int64)).unique()
    )
    drives = pl.col("licence") & pl.col("car") & ~pl.col("child") & (pl.col("tour_type") == "work")
    parents = tours.filter(drives).select("household", "person", pl.col("mother").cast(pl.Int64)).unique()
    parents = parents.join(tours.filter("child"), on="household", how="semi").join(idle, on="household", how="left")
    parents = parents.sort("household", "mother", "person", descending=[False, True, False]).with_columns(
        pl.col("idle").fill_null(0),
        turn=pl.int_range(pl.len()).over("household"),
        home=pl.col("household").rle_id().cast(pl.Int64),
    )
    one_does = np.zeros(len(parents), bool)  # of a home, by its place among them
    there = np.zeros(len(parents), np.int64)
    u, home = draws(step, "school_runs", parents["person"].to_numpy(), 2), parents["home"].to_numpy()
    for turn in range((parents["turn"].max() or 0) + 1):
        at = np.flatnonzero(parents["turn"].to_numpy() == turn)
        after = np.where(turn == 0, 0, np.where(one_does[home[at]], 1, 2))
        there[at] = shares(step, "school_run_there").draw(parents[at].with_columns(after=pl.Series(after)), u[at, 0])
        one_does[home[at]] |= there[at] == 1
    parents = parents.with_columns(there=pl.Series(there))
    back = shares(step, "school_run_back").draw(parents, u[:, 1])
    return parents.select("person", "there", back=pl.Series(back).cast(pl.Int64))


def near(
    table: day_planner.Shares, rows: pl.DataFrame, i: np.ndarray, time: np.ndarray, u: np.ndarray, out: np.ndarray
) -> None:
    """Draws for tours of parents a number no more than CLOSE minutes from what suits a child. i, time: the row of the parent's tour and
    that number, for each of the children. Of several it is the one that suits the parent best. A tour that none suits keeps its own."""
    low, high = (table.below(rows[i], time + by) for by in (-household_lifts.CLOSE, household_lifts.CLOSE))
    order = np.lexsort((high - low, i))
    best = order[np.flatnonzero(np.diff(i[order], append=-1))]
    best = best[high[best] > low[best]]
    out[i[best]] = table.draw(rows[i[best]], low[best] + u[i[best]] * (high - low)[best])


def work_and_school(step) -> None:
    """When each tour to work or school leaves and is back. When it begins, and when it ends after that, are drawn from the survey's
    shares for people of that kind (shared_terms.SPELLS). Whoever goes twice has time to be at home between. For parents who leave together with a child, or
    are back together with one (school_runs), only the times that agree with the child's count, and for the others only those that don't."""
    people = People(step, planned=False)
    who = people.table.select(
        "household", "car", "age", "licence", "pemploy", "industry", "school_segment", "mother", person="person_id"
    )
    of = pl.col("tour_type")
    tours = (
        step.table("tours").filter(pl.col("tour_category") == "mandatory").join(who, on="person", maintain_order="left")
    )
    tours = tours.sort("household", "person", of != "school", "tour_num").with_columns(
        kind=of, nth=pl.int_range(1, pl.len() + 1).over("person", of), many=pl.len().over("person", of), both=(of.n_unique() > 1).over("person"),
        luck=pl.col("tour_id"), child=(of == "school") & (pl.col("age") < 18),
    )  # fmt: skip
    tours = tours.with_columns(spell=shared_terms.spell())
    # children of a home who go to the same place begin and end together: they draw the same numbers from the same shares
    first = pl.col("luck", "spell").sort_by("school_segment", "tour_id", descending=[True, False]).first()
    first = first.over("household", "destination", "nth", "child")
    tours = tours.with_columns(pl.when("child").then(first).otherwise(pl.col("luck", "spell")))
    tours = tours.join(school_runs(step, tours, who), on="person", how="left", maintain_order="left")
    tours = tours.with_columns(shared_terms.with_child(of == "work"))
    begins, ends = shares(step, "bound_begins", QUARTERS), shares(step, "bound_ends", QUARTERS)
    keys, person, luck = tours["tour_id"].to_numpy(), people.at(tours["person"]), tours["luck"].to_numpy()
    home, place, car = people.home[person], tours["destination"].to_numpy(), people.car[person]
    guess = begins.draw(tours, draws(step, "work_and_school", luck))
    there, back = minutes(step, home, place, guess, car), minutes(step, place, home, guess + 480, car)
    second = np.flatnonzero(np.diff(person, prepend=-1) == 0)  # of the one or two of a person's day
    homes, child = np.r_[starts(tours["household"]), len(tours)], tours["child"].to_numpy()
    at = tours.select("household", "child", "goes", "comes").with_row_index("i")
    pairs = at.filter((pl.col("goes") == 2) | (pl.col("comes") == 2)).join(
        at.filter("child").select("household", c="i"), on="household"
    )
    i, c = pairs["i"].to_numpy(), pairs["c"].to_numpy()  # of each parent, all the children
    goes = tours.select(pl.when(pl.col("nth") == 1).then("goes").otherwise(0)).to_series().to_numpy()
    comes = tours.select(pl.when(pl.col("nth") == pl.col("many")).then("comes").otherwise(0)).to_series().to_numpy()
    begin, end = np.zeros(len(tours)), np.zeros(len(tours))
    when, until = (
        np.ones(len(tours), bool),
        np.ones(len(tours), bool),
    )  # whose begin is still to be drawn, and whose end
    for k in range(step.options["tries"]):
        u = draws(step, f"work_and_school.{k}", luck, 2)
        begin[when] = begins.draw(tours.filter(pl.Series(when)), u[when, 0])
        at = (when & (goes == 2))[i]
        near(begins, tours, i[at], (begin - there)[c[at]] + there[i[at]], u[:, 0], begin)
        timed = tours.with_columns(early=shared_terms.band(pl.lit(pl.Series(begin)), shared_terms.EARLY))
        past = ends.below(timed, begin + day_planner.AT_LEAST)  # it ends after it began
        end[until] = ends.draw(timed.filter(pl.Series(until)), (past + u[:, 1] * (1 - past))[until])
        at = (until & (comes == 2))[i]
        near(ends, timed, i[at], (end + back)[c[at]] - back[i[at]], u[:, 1], end)
        end = np.minimum(end, day_planner.END - back)
        leaves, returns = begin - there, end + back
        along = household_lifts.with_a_child(homes, child, leaves, returns)
        when = (leaves < day_planner.START) | (end < begin) | ((goes > 0) & (along[:, 0] != (goes == 2)))
        when[second] |= leaves[second] < returns[second - 1] + day_planner.AT_HOME
        when[second - 1] |= when[second]  # both are drawn again
        when[second] |= when[second - 1]
        until = when | ((comes > 0) & (along[:, 1] != (comes == 2)))
        if not until.any():
            break
    begin = np.maximum(begin, day_planner.START + there)
    soonest = (
        (end + back)[second - 1] + day_planner.AT_HOME + there[second]
    )  # the few that never fit: right after the first
    begin[second] = np.maximum(begin[second], soonest)
    end = np.maximum(np.minimum(end, day_planner.END - back), begin)
    out = tours.select(
        "tour_id", leaves=pl.Series(begin - there), returns=pl.Series(end + back), homeward=pl.Series(end)
    )
    step.world.update("tours", out.select("tour_id", "leaves", "returns", **half_hours()))
    acts = tours.select("person", activity_type="tour_type", tour="tour_id", zone="destination", together=pl.lit(False))
    acts = acts.with_columns(
        activity_id=pl.Series(step.new_keys("activities", keys)), begins=pl.Series(begin), lasts=pl.Series(end - begin)
    )
    add_activities(step, acts)


def groups(first: np.ndarray, some: np.ndarray, *of: np.ndarray) -> tuple[np.ndarray, ...]:
    """`first` of only these rows, and theirs of the arrays that it points into (see Days.room)."""
    n = first[some + 1] - first[some]
    at = np.repeat(first[some] - (np.cumsum(n) - n), n) + np.arange(n.sum())
    return np.r_[0, np.cumsum(n)], *(x[at] for x in of)


def outings(
    step,
    people: People,
    rows: pl.DataFrame,
    first,
    who,
    name: str,
    begins: day_planner.Shares,
    lasts: day_planner.Shares,
    runs: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """Puts an outing with one activity into the day of each group of people. It draws when the activity begins and how long it takes,
    until there is room. rows: what activity_place reads, and the keys of the two tables of shares. runs: as errand_runs() gives them.
    Gives `begins`, `lasts` and `zone`, empty where there was no room, and the `slot` of the outing in the day of the first of them."""
    keys, person = rows["activity_id"].to_numpy(), who[first[:-1]]
    home, car = people.home[person], people.car[person]
    at = begins.draw(rows, draws(step, f"{name}.0", keys, 2)[:, 0])
    zone = places(step, rows.with_columns(begins=pl.Series(at), previous=pl.Series(home), next=pl.Series(home)), name)
    there, back = minutes(step, home, zone, at, car), minutes(step, zone, home, at, car)
    begin, last = np.full(len(rows), np.nan), np.full(len(rows), np.nan)
    left = np.arange(len(rows))
    for k in range(step.options["tries"]):
        some, u = rows[left], draws(step, f"{name}.{k}", keys[left], 2)
        b = begins.draw(some, u[:, 0])
        l = lasts.draw(some.with_columns(part=shared_terms.band(pl.lit(pl.Series(b)), shared_terms.PARTS)), u[:, 1])
        if runs is not None:
            its = pl.DataFrame({"i": left}).with_row_index("at").join(runs, on="i")
            i, on = its["at"].to_numpy(), left[its["at"]]
            suits = np.where(its["run"] == 1, its["leaves"] + there[on], its["returns"] - back[on] - l[i])
            near(begins, some, i, suits, u[:, 0], b)
        far = (
            step.options["move"] if k + 1 < step.options["tries"] else day_planner.END
        )  # the last time it may go anywhere
        move, less = people.days.room(*groups(first, left, who), b - there[left], b + l + back[left], l, far)
        fits = ~np.isnan(move)
        begin[left[fits]], last[left[fits]] = (b + move)[fits], (l - less)[fits]
        left = left[~fits]
        if not left.size:
            break
    fits = np.flatnonzero(~np.isnan(begin))
    of, them = groups(first, fits, who)
    at = np.repeat(fits, np.diff(of))
    slots = people.days.add(
        them, (begin - there)[at], (begin + last + back)[at], begin[at], (begin + last)[at], zone[at], zone[at]
    )
    slot = np.full(len(rows), -1, np.int64)  # as on_the_way has it, also where Python is 32-bit
    slot[fits] = slots[of[:-1]]
    return pl.DataFrame({"begins": begin, "lasts": last, "zone": zone, "slot": slot})


def on_the_way(
    step, people: People, rows: pl.DataFrame, first, who, slot, before, name: str, lasts: day_planner.Shares
) -> pl.DataFrame:
    """Puts an activity on an outing that is there, `before` its first activity or after its last one. slot: which outing of each of `who`
    it is. The rest is as in outings()."""
    days, keys = people.days, rows["activity_id"].to_numpy()
    lead, its = who[first[:-1]], slot[first[:-1]]
    home, car = people.home[lead], people.car[lead]
    beside = np.where(before, days.first[lead, its], days.last[lead, its])
    at = np.where(before, days.begin[lead, its], days.end[lead, its]).astype(np.float64)
    ends = dict(previous=pl.Series(np.where(before, home, beside)), next=pl.Series(np.where(before, beside, home)))
    zone = places(step, rows.with_columns(begins=pl.Series(at), **ends), name)
    there = minutes(step, np.where(before, home, zone), np.where(before, zone, home), at, car)
    on = minutes(step, np.where(before, zone, beside), np.where(before, beside, zone), at, car)
    last, left = np.full(len(rows), np.nan), np.arange(len(rows))
    timed = rows.with_columns(
        part=shared_terms.band(pl.lit(pl.Series(np.where(before, at - on, at + on))), shared_terms.PARTS)
    )
    for k in range(step.options["tries"]):
        l = lasts.draw(timed[left], draws(step, f"{name}.{k}", keys[left]))
        of, them, its_ = groups(first, left, who, slot)
        got = days.stretch(of, them, its_, before[left], l, there[left], on[left], zone[left])
        fits = got > 0
        last[left[fits]] = got[fits]
        left = left[~fits]
        if not left.size:
            break
    begin = np.where(before, days.begin[lead, its], days.end[lead, its] - last)
    return pl.DataFrame(
        {"begins": np.where(np.isnan(last), np.nan, begin), "lasts": last, "zone": zone, "slot": its.astype(np.int64)}
    )


def together(step) -> None:
    """Where and when several of the home go out together, and for how long: all of them have to be at home before and after. What else
    they do on the way follows once the main activity has its place."""
    people = People(step)
    begins, lasts = shares(step, "joint_begins", QUARTERS), shares(step, "joint_lasts", shared_terms.LENGTHS)
    more, what, front = (shares(step, f"joint_{n}") for n in ("more", "what", "front"))
    tours = step.table("tours", {"tour_type", "tour_category", "tour_num"}).select(
        "tour_id", "person", "tour_type", "tour_category", "tour_num"
    )
    kinds = tours.filter(pl.col("tour_category") == "mandatory").group_by("person").agg(day=busy_with())
    tours = tours.filter(pl.col("tour_category") == "joint").join(kinds, on="person", how="left", maintain_order="left").with_columns(
        pl.col("day").fill_null("none"), purpose="tour_type", activity_type="tour_type", main_purpose="tour_type", together=pl.lit(True)
    )  # fmt: skip
    party = step.table("joint_tour_participants").select("person", tour_id="tour")
    acts = []
    for nth in range(1, 3):  # a home goes out together twice at most
        now = tours.filter(pl.col("tour_num") == nth)
        of = now.select("tour_id").join(party, on="tour_id", maintain_order="left")
        who, ids = people.at(of["person"]), of["tour_id"].to_numpy()
        first = np.r_[np.flatnonzero(np.diff(ids, prepend=-1)), len(ids)]
        key = lambda rows, k: rows.with_columns(
            activity_id=pl.Series(step.new_keys("activities", rows["tour_id"], np.full(len(rows), k)))
        )
        rows = key(now, 1)
        found = outings(step, people, rows, first, who, f"together.{nth}", begins, lasts)
        acts.append(rows.hstack(found))
        fits = np.flatnonzero(found["slot"].to_numpy() >= 0)
        first, who = groups(first, fits, who)
        now, slot = now[fits], people.days.n[who] - 1  # of each of them, the outing just made
        people.tour[who, slot] = np.repeat(now["tour_id"].to_numpy(), np.diff(first))
        n = more.draw(now, draws(step, f"together.{nth}.more", now["tour_id"].to_numpy()))
        for k in range(3):
            some = np.flatnonzero(n > k)
            rows = key(now[some], k + 2)
            u = draws(step, "together.what", rows["activity_id"].to_numpy(), 2)
            of, before = what.draw(rows, u[:, 0]).astype(int), front.draw(rows, u[:, 1]) == 1
            rows = rows.with_columns(
                activity_type=pl.Series(np.array(shared_terms.JOINT)[of], dtype=pl.String)
            ).with_columns(purpose="activity_type")
            found = on_the_way(
                step, people, rows, *groups(first, some, who, slot), before, f"together.{nth}.{k}", lasts
            )
            acts.append(rows.hstack(found))
    acts = pl.concat(acts).filter(pl.col("lasts").is_not_nan())
    main = acts.unique("tour_id", keep="first", maintain_order=True)
    lost = tours.join(main, on="tour_id", how="anti")["tour_id"]  # those that no one hour suits everybody for
    party = party.join(main, on="tour_id", how="semi")
    gone = step.table("joint_tour_participants").filter(pl.col("tour").is_in(lost.implode()))
    step.world.remove("joint_tour_participants", gone["participant_id"])
    step.world.remove("tours", lost)
    step.world.link("tours.destination", main["tour_id"], main["zone"])
    add_activities(step, acts.rename({"tour_id": "tour"}))
    write_times(step, people, main["tour_id"])
    out = np.arange(day_planner.SLOTS) < people.days.n[:, None]
    inside = np.clip(people.days.back, *shared_terms.DAY) - np.clip(people.days.leave, *shared_terms.DAY)
    joint = party.group_by(person_id="person").agg(outings_together=pl.len().cast(pl.Int64))
    away = pl.DataFrame(
        {"person_id": people.table["person_id"], "away": np.where(out, inside, 0.0).sum(axis=1).astype(np.float64)}
    )
    step.world.update(
        "persons",
        away.join(joint, on="person_id", how="left", maintain_order="left").with_columns(
            pl.col("outings_together").fill_null(0)
        ),
    )


def busy_with() -> pl.Expr:
    """What the tours to work or school of a person make of the day (shared_terms.DAYS)."""
    return pl.when((pl.col("tour_type") == "work").any()).then(pl.lit("work")).otherwise(pl.lit("school"))


def add_activities(step, acts: pl.DataFrame) -> None:
    rows = acts.select("activity_id", "activity_type", "together", "begins", "lasts")
    step.world.add_rows("activities", rows, {c: acts[c] for c in ("person", "tour", "zone")})


def write_times(step, people: People, tours: pl.Series) -> None:
    """When these tours leave and are back, from the days of the people."""
    days, at = people.days, np.flatnonzero(np.arange(day_planner.SLOTS) < people.days.n[:, None])
    of = {"leaves": days.leave, "returns": days.back, "homeward": days.end}
    found = pl.DataFrame(
        {"tour_id": people.tour.ravel()[at]} | {c: x.ravel()[at].astype(np.float64) for c, x in of.items()}
    )
    found = found.unique("tour_id", maintain_order=True).filter(pl.col("tour_id").is_in(tours.implode()))
    step.world.update("tours", found.select("tour_id", "leaves", "returns", **half_hours()))


def errand_runs(step, rows: pl.DataFrame, tours: pl.DataFrame, name: str) -> pl.DataFrame:
    """Which outings of those who drive and have the day free (`free`) leave together with a child of the home who goes to school (`run`
    is 1), and which are back together with one (2), by the survey's shares: the row `i` of each, and when the child `leaves` and
    `returns`. One row for each child."""
    run = shares(step, "errand_run").draw(rows, draws(step, f"{name}.run", rows["activity_id"].to_numpy()))
    rows = (
        rows.select("household", "free", run=pl.Series(run).cast(pl.Int64))
        .with_row_index("i")
        .filter(pl.col("free") & (pl.col("run") > 0))
    )
    return rows.join(tours, on="household").select(pl.col("i").cast(pl.Int64), "run", "leaves", "returns")


def with_children(people: People, tours: pl.DataFrame) -> np.ndarray:
    """Of each person, whether the first of these tours leaves together with a child of the home who goes to school, and whether the last
    is back together with one."""
    of = people.table.select("household", "age", person="person_id")
    tours = tours.join(of, on="person").sort("household", "person", "leaves")
    child = ((pl.col("tour_type") == "school") & (pl.col("age") < 18)).alias("child")
    homes = np.r_[starts(tours["household"]), len(tours)]
    along = household_lifts.with_a_child(
        homes, *(tours.select(c).to_series().to_numpy() for c in (child, "leaves", "returns"))
    )
    found, who = np.zeros((len(people.table), 2), bool), people.at(tours["person"])
    found[who[::-1], 0], found[who, 1] = along[::-1, 0], along[:, 1]
    return found


def alone(step) -> None:
    """Puts what each person does alone into their day, one activity after another in the order of shared_terms.OWN: on the way to or from work or
    school, joined to an outing of their own, or as an outing by itself. Which of these, when and how long is drawn from the survey's
    shares. Whoever leaves for work together with a child, or is back together with one, stops nowhere else on that way. Some of those who
    have the day free go out right with a child who leaves for school, or come home with one. One that finds no room is tried in other
    places, and then left out."""
    people = People(step)
    kinds = step.table("own_alts").select(
        own_activities="alt", kinds=pl.concat_list(pl.col(k) for k in shared_terms.OWN)
    )
    did = people.table.filter(pl.col("own_activities") > 0).select("person_id", "age", pl.col("own_activities").cast(pl.Int64)).join(
        kinds.with_columns(pl.col("own_activities").cast(pl.Int64)), on="own_activities", maintain_order="left"
    )  # fmt: skip
    acts = did.with_columns(activity_type=pl.lit(shared_terms.OWN)).explode("kinds", "activity_type")
    acts = (
        acts.select("person_id", "age", activity_type=pl.col("activity_type").repeat_by("kinds"))
        .explode("activity_type")
        .drop_nulls()
    )
    tours = step.table("tours").filter(pl.col("tour_category") == "mandatory")
    kinds = tours.group_by(person_id="person").agg(day=busy_with())
    acts = acts.join(kinds, on="person_id", how="left", maintain_order="left").with_columns(
        pl.col("day").fill_null("none"), person="person_id", purpose="activity_type", together=pl.lit(False), child=pl.col("age") < 18,
        turn=pl.int_range(pl.len()).over("person_id"),
    )  # fmt: skip
    acts = acts.with_columns(
        activity_id=pl.Series(step.new_keys("activities", acts["person_id"], acts["turn"].to_numpy() + 1))
    )
    parent = people.table.select(
        "person_id",
        "household",
        pl.col("mother").cast(pl.Int64),
        drives=pl.col("licence") & pl.col("car") & (pl.col("age") >= 18),
    )
    acts = acts.join(parent, on="person_id", maintain_order="left").with_columns(
        free=pl.col("drives") & (pl.col("day") == "none")
    )
    pupils = people.table.filter(pl.col("age") < 18).select("household", person="person_id")
    pupils = (
        tours.filter(pl.col("tour_type") == "school").join(pupils, on="person").select("household", "leaves", "returns")
    )
    begins, lasts, where = (
        shares(step, "own_begins", QUARTERS),
        shares(step, "own_lasts", shared_terms.LENGTHS),
        shares(step, "own_where"),
    )
    # the first and last outing to work or school, and the last of one's own: -1 for none
    is_bound = np.isin(people.tour, tours["tour_id"].to_numpy()) & (
        np.arange(day_planner.SLOTS) < people.days.n[:, None]
    )
    bound = is_bound.any(axis=1)
    to_work, from_work = (
        np.where(bound, is_bound.argmax(axis=1), -1),
        np.where(bound, day_planner.SLOTS - 1 - is_bound[:, ::-1].argmax(axis=1), -1),
    )
    own, held = np.full(len(people.home), -1), with_children(people, tours)
    done = []
    for turn in range(4):
        rows = acts.filter(pl.col("turn") == turn)
        for chance in range(step.options["places"]):
            if not len(rows):
                break
            name, who = f"alone.{turn}.{chance}", people.at(rows["person"])
            rows = rows.with_columns(already=pl.Series(own[who] >= 0))
            u = draws(step, f"{name}.where", rows["activity_id"].to_numpy())
            at = np.array(shared_terms.WHERE)[where.draw(rows, u).astype(int)]
            at = np.where((at == "there") & held[who, 0], "back", at)
            at = np.where((at == "back") & held[who, 1], np.where(held[who, 0], "alone", "there"), at)
            slot = np.select([at == "there", at == "back", at != "alone"], [to_work[who], from_work[who], own[who]], -1)
            before, joined = (at == "there") | (at == "before"), slot >= 0
            found = []
            for part in (True, False):
                some = np.flatnonzero(joined == part)
                its, them = rows[some].with_columns(joined=pl.lit(part)), who[some]
                one = np.arange(len(some) + 1)
                if part:
                    got = on_the_way(step, people, its, one, them, slot[some], before[some], f"{name}.way", lasts)
                else:
                    runs = errand_runs(step, its, pupils, name)
                    got = outings(step, people, its, one, them, f"{name}.out", begins, lasts, runs)
                    new = got["slot"].to_numpy()
                    fits = new >= 0
                    people.tour[them[fits], new[fits]] = step.new_keys(
                        "tours", its["person"].to_numpy()[fits], np.full(fits.sum(), 10 * turn + chance + 1)
                    )
                    own[them[fits]] = new[fits]
                fits = got["lasts"].to_numpy() > 0
                it = pl.Series(people.tour[them, np.maximum(got["slot"].to_numpy(), 0)])
                found.append(its.hstack(got).with_columns(tour=it).filter(pl.Series(fits)))
            found = pl.concat(found)
            done.append(found)
            rows = rows.join(found.select("activity_id"), on="activity_id", how="anti", maintain_order="left").drop(
                "already"
            )
    done = pl.concat(done)
    new = (
        done.sort("lasts", descending=True)
        .group_by("tour", maintain_order=True)
        .agg(pl.col("person", "activity_type", "zone").first())
    )
    new = new.filter(~pl.col("tour").is_in(tours["tour_id"].implode())).sort("person", "tour")
    rows = new.select(tour_id="tour", tour_category=pl.lit("non_mandatory"), tour_type="activity_type", number_of_participants=pl.lit(1),
                      tour_num=pl.int_range(1, pl.len() + 1).over("person"))  # fmt: skip
    step.world.add_rows("tours", rows, {"person": new["person"], "destination": new["zone"]})
    add_activities(step, done)
    write_times(step, people, pl.concat([tours["tour_id"], new["tour"]]))


def without_a_car(step, trips: pl.DataFrame) -> tuple[pl.DataFrame, float, float]:
    """How each trip can be made without the home's car, by the model trip_way: how good all ways but a lift are together (`ways`), the
    one that is best for this person (`best`) and its utility (`other`), the utility of a lift that costs the driver nothing (`lift`,
    and with the person's error `for_me`), and what it adds when the driver leaves home only for it (`special`; `dear` is as in
    household_lifts.seek). And what each minute of the driver's, and the log of 1 + minutes, add to that of a lift.
    The errors are drawn by the trips' `luck`, the same for those who go together, and `own_luck` of each is the trip's own: the rest
    is what it shares with the other trips of the outing, by `outing_luck`."""
    called, model, compiled = step.other_step("trip_way")
    stream, shared, parts = called.streams.step("trip_way"), called.streams.step("tasha.outing_luck"), []
    trips = trips.with_columns(extra=pl.lit(0.0), special=pl.lit(False))
    for bound in called.model_chunks(compiled, model, trips, variants=[{"may_drive": False}]):
        names, who = np.asarray(bound.alt_names), bound.choosers
        lift, u, own = names == "LIFT", bound.utilities(), who["own_luck"].to_numpy()[:, None]
        luck = shared_terms.shared_luck(shared.uniform(who["outing_luck"].to_numpy(), 2 * len(names)), own)
        errors = own * (luck + stream.gumbel(who["luck"].to_numpy(), len(names)))
        ways, mine = u[:, ~lift], (u + errors)[:, ~lift]
        best = mine.argmax(axis=1)
        parts.append(pl.DataFrame({
            "trip_id": bound.ids, "ways": np.logaddexp.reduce(ways, axis=1), "best": names[~lift][best], "other": mine.max(axis=1),
            "lift": u[:, lift][:, 0], "for_me": (u + errors)[:, lift][:, 0], "study": who["purpose"].is_in(shared_terms.STUDY),
        }))  # fmt: skip
    found = trips.select("trip_id").join(pl.concat(parts), on="trip_id", how="left", maintain_order="left").with_columns(
        special=compiled.parameter("special") + pl.col("study") * compiled.parameter("special_for_study"),
        dear=pl.when("study").then(shared_terms.DEAR[True]).otherwise(shared_terms.DEAR[False]),
    )  # fmt: skip
    return found, compiled.parameter("extra"), compiled.parameter("log_extra")


def with_a_lift(
    ways: pl.DataFrame, extra: np.ndarray, special: np.ndarray, per_minute: float, per_log: float
) -> np.ndarray:
    """How good the ways of a trip without the home's car are with a lift among them that costs the driver `extra` minutes, inf for none.
    special: whether the driver would leave home only for it."""
    some = np.isfinite(extra)
    minutes = np.where(some, extra, 0.0)
    lift = (
        ways["lift"].to_numpy()
        + special * ways["special"].to_numpy()
        + per_minute * minutes
        + per_log * np.log1p(minutes)
    )
    return np.logaddexp(ways["ways"].to_numpy(), np.where(some, lift, -np.inf))


def sum_of_ways(step) -> None:
    """For the survey: how good the ways without a car are over all trips of a tour, without and with a lift."""
    trips = step.table("trips")
    found, *worth = without_a_car(step, trips.with_columns(luck="trip_id", outing_luck="tour", own_luck=pl.lit(1.0)))
    extra = trips["extra"].cast(pl.Float64).fill_null(np.inf).to_numpy()
    helped = with_a_lift(found, extra, trips["special"].to_numpy(), *worth)
    sums = trips.select(tour_id="tour", ways=found["ways"], ways_lift=pl.Series(helped))
    step.attach("tours", sums.group_by("tour_id").agg(pl.col("ways", "ways_lift").sum()))


def what_to_take(step, tours: pl.DataFrame) -> tuple[pl.DataFrame, float]:
    """The utility of what each tour can take from home, with the errors of who makes it, by the model take. And what the ways without a
    car count for in it."""
    called, model, compiled = step.other_step("take")
    stream, parts = called.streams.step("take"), []
    for bound in called.model_chunks(compiled, model, tours):
        u = bound.utilities() + stream.gumbel(bound.choosers["luck"].to_numpy(), len(bound.alt_names))
        parts.append(pl.DataFrame({"tour_id": bound.ids} | {name: u[:, i] for i, name in enumerate(bound.alt_names)}))
    found = tours.select("tour_id").join(pl.concat(parts), on="tour_id", how="left", maintain_order="left")
    return found, compiled.parameter("ways")


def planned(step) -> tuple[pl.DataFrame, ...]:
    """The members, the homes, their tours, what is done on these, and the trips that this takes: one to each activity, and one home.
    All in order, so that a home's tours are rows next to each other, and so are a tour's activities and its trips."""
    # those who have neither work nor school that day are the first who are asked to drive someone
    busy = (
        step.table("tours")
        .filter(pl.col("tour_category") == "mandatory")
        .select(person_id="person", busy=pl.lit(True))
        .unique()
    )
    members = (
        step.table("persons").join(busy, on="person_id", how="left").sort(pl.col("busy").fill_null(False), "person_id")
    )
    bit = pl.lit(2).pow(pl.int_range(pl.len()).over("household")).cast(pl.Int64)
    members = members.select("household", "licence", bit=bit, person="person_id")
    homes = (
        step.table("households")
        .select("household_id", home="home_zone_id", cars=pl.col("auto_ownership").cast(pl.Int64))
        .with_row_index("h")
    )
    can = members.filter("licence").group_by(household_id="household").agg(drivers=pl.col("bit").sum())
    homes = homes.join(can, on="household_id", how="left", maintain_order="left").with_columns(
        pl.col("drivers").fill_null(0)
    )
    party = (
        step.table("joint_tour_participants")
        .join(members, on="person")
        .group_by(tour_id="tour")
        .agg(who=pl.col("bit").sum())
    )
    tours = (
        step.table("tours")
        .drop("may_drive", strict=False)
        .join(members.drop("licence"), on="person")
        .join(party, on="tour_id", how="left")
    )
    tours = tours.join(homes, left_on="household", right_on="household_id").with_columns(who=pl.coalesce("who", "bit"))
    tours = tours.with_columns(may_drive=(pl.col("who") & pl.col("drivers") != 0) & (pl.col("cars") > 0))
    same = lambda key, *of: (
        pl.col(key).min().over("h", *of)
    )  # those of a home who go to one place at the same time go the same way
    tours = (
        tours.with_columns(luck=same("tour_id", "destination", "leaves", "returns"))
        .sort("h", "leaves", "tour_id")
        .with_row_index("t")
    )
    of = tours.select("t", "h", "home", "tour_type", "destination", "leaves", "returns", tour="tour_id", by="person")
    acts = step.table("activities").join(of, on="tour").sort("t", "begins").with_row_index("aim")
    first, last = (pl.col("t").ne_missing(pl.col("t").shift(k)) for k in (1, -1))
    ends, turn = pl.col("begins") + pl.col("lasts"), pl.col("aim").cast(pl.Int64) * 2
    whose = ["t", "h", "tour", pl.col("by").alias("person")]
    there = acts.select(
        *whose, turn=turn, aim=pl.col("aim").cast(pl.Int64), origin=pl.when(first).then("home").otherwise(pl.col("zone").shift(1)),
        destination="zone", leaves=pl.when(first).then("leaves").otherwise(ends.shift(1)), arrives="begins",
    )  # fmt: skip
    back = acts.filter(last).select(
        *whose,
        turn=turn + 1,
        aim=pl.lit(household_lifts.HOME, pl.Int64),
        origin="zone",
        destination="home",
        leaves=ends,
        arrives="returns",
    )
    trips = pl.concat([there, back]).sort("turn").drop("turn")
    nth = np.arange(len(trips)) - np.repeat(starts(trips["t"]), np.diff(np.r_[starts(trips["t"]), len(trips)])) + 1
    trips = trips.with_columns(trip_id=pl.Series(step.new_keys("trips", trips["tour"], nth)))
    trips = trips.with_columns(luck=same("trip_id", "origin", "destination", "leaves"))
    trips = trips.with_columns(outing_luck=pl.col("luck").min().over("t"))
    period = np.asarray(household_lifts.PERIODS)[
        np.searchsorted(household_lifts.STARTS, trips["leaves"].to_numpy(), side="right")
    ]
    look = lambda name: pl.Series(
        step.skims.lookup(name, trips["origin"].to_numpy(), trips["destination"].to_numpy(), period)
    ).cast(pl.Float64)
    far = trips.select("t", car_minutes=look("CAR_TIME"), car_km=look("CAR_DIST"), foot_km=look("WALK_DIST"))
    far = far.group_by("t", maintain_order=True).agg(
        pl.col("car_minutes", "car_km", "foot_km").sum(),
        longest_foot_km=pl.col("foot_km").max(),
        stops=pl.len().cast(pl.Int64) - 1,
    )
    drop = ["car_minutes", "car_km", "foot_km", "longest_foot_km", "stops"]
    return members, homes, tours.drop(drop, strict=False).join(far, on="t", maintain_order="left"), acts, trips


def starts(of: pl.Series | np.ndarray) -> np.ndarray:
    """Where each run of equal values starts."""
    return np.flatnonzero(np.diff(np.asarray(of).astype(np.int64), prepend=-1))


def travel(step) -> None:
    """How everyone gets around. The home shares out its cars: the tours that gain the most by one get it, and no car is in two places at
    once. Each trip of those who take nothing from home goes the way that is best for its person. A lift is one of them, if someone of
    the home can give it at that time: they make the stop for it, and get where they were going later."""
    members, homes, tours, acts, trips = planned(step)
    step.world.update("tours", tours.select("tour_id", "may_drive"))
    own = tours.select(
        "t", own_luck=shared_terms.kind().replace_strict(step.options["own_luck"], return_dtype=pl.Float64)
    )
    columns = ["trip_id", "luck", "outing_luck", "own_luck", "tour", "person", "origin", "destination", "leaves"]
    ways, *worth = without_a_car(step, trips.join(own, on="t", maintain_order="left").select(columns))
    first_trip = np.r_[starts(trips["t"]), len(trips)]
    of_tour = lambda x: np.add.reduceat(x, first_trip[:-1])
    alone = of_tour(ways["ways"].to_numpy())
    rows = tours.with_columns(car_free=pl.lit(True), ways=pl.Series(alone), ways_lift=pl.Series(alone))
    take, count = what_to_take(step, rows)
    with_car, bike, nothing = take["CAR", "PARK_RIDE"].to_numpy(), take["BIKE"].to_numpy(), take["NOTHING"].to_numpy()

    # the days of the homes, so far with nobody in a car
    first_tour = np.searchsorted(tours["h"].to_numpy(), np.arange(len(homes) + 1))
    leaves, returns, who = (tours[c].to_numpy() for c in ("leaves", "returns", "who"))
    has, can = homes["cars"].to_numpy(), homes["drivers"].to_numpy()
    room = np.where((has > 0) & (can > 0), np.diff(first_trip[first_tour]), 0)  # each trip can take one lift
    place = lambda t, c: step.skims.positions(t[c].to_numpy())
    none = np.full(len(tours), household_lifts.NOTHING)
    d = household_lifts.homes(
        place(homes, "home"), has, can, first_tour, who, np.full(len(tours), -1), none, leaves, returns, first_trip, place(trips, "origin"),
        place(trips, "destination"), trips["leaves"].to_numpy(), trips["arrives"].to_numpy(), trips["aim"].to_numpy(), room,
    )  # fmt: skip
    slot, trip = np.flatnonzero(d.tour_row >= 0), np.flatnonzero(d.trip_row >= 0)  # where the tours and trips are in it
    minutes = tuple(np.asarray(step.skims.matrix("CAR_TIME", p)) for p in household_lifts.PERIODS)
    put = lambda x: spread(x, trip, d.go.size)
    of_trip = lambda x: np.repeat(x, np.diff(first_trip))

    # who gets the cars: tours, and lifts that someone at home would give to those who may not drive
    gain = with_car.max(axis=1) - np.maximum(bike, nothing)
    start, away = (x[trip] for x in household_lifts.errands(d, minutes, put(of_trip(~tours["may_drive"].to_numpy()))))
    lift = trips.select(
        "h",
        "luck",
        start=pl.Series(start),
        end=pl.Series(start + away),
        gain=pl.Series(count * lift_gain(ways, away, *worth)),
    )
    lift = (
        lift.filter(pl.col("gain") > 0)
        .group_by("h", "luck")
        .agg(pl.col("start").min(), pl.col("end").max(), pl.col("gain").sum())
    )
    wants = pl.concat([
        tours.select(pl.col("h").cast(pl.Int64), start="leaves", end="returns", gain=pl.Series(gain), t=pl.col("t").cast(pl.Int64)),
        lift.select(pl.col("h").cast(pl.Int64), "start", "end", "gain", t=pl.lit(-1, pl.Int64)),
    ]).sort("h", "start", "end", maintain_order=True)  # fmt: skip
    of = wants["h"].to_numpy()
    got = share_cars(of, has[of], *(wants[c].to_numpy() for c in ("start", "end", "gain")))
    got = np.isin(tours["t"].to_numpy(), wants.filter(pl.Series(got))["t"].to_numpy())
    way = np.where(
        got,
        np.where(with_car[:, 0] >= with_car[:, 1], household_lifts.CAR, household_lifts.STATION),
        household_lifts.NOTHING,
    )
    drivers = can[tours["h"].to_numpy()] & who
    d.way[slot], d.driver[slot] = (
        way,
        np.where(way == household_lifts.CAR, np.log2(np.maximum(drivers & -drivers, 1)).astype(np.int64), -1),
    )
    d.riders[trip] = of_trip(np.where(way == household_lifts.CAR, np.bitwise_count(who), 0))

    # those who can't have a car count on lifts when they choose between a bicycle and nothing
    without = (way == household_lifts.NOTHING) & ~(tours["may_drive"].to_numpy() & (gain <= 0))
    dear = put(ways["dear"].to_numpy())
    extra, _, special = household_lifts.offers(d, minutes, put(of_trip(without)), dear)
    helped = of_tour(with_a_lift(ways, extra[trip], special[trip], *worth))
    nothing = np.where(without, nothing + count * (helped - alone), nothing)
    d.way[slot[(way == household_lifts.NOTHING) & (bike > nothing)]] = household_lifts.BIKE

    ask = np.flatnonzero((d.trip_row >= 0) & (d.way[d.tour] == household_lifts.NOTHING))
    of = np.full(d.go.size, -1)
    of[trip] = trips["h"].to_numpy()
    ask = ask[np.lexsort((d.go[ask], of[ask]))]
    cost = household_lifts.give_lifts(
        d,
        minutes,
        np.searchsorted(of[ask], np.arange(len(homes) + 1)),
        ask,
        dear,
        put(ways["other"].to_numpy()),
        put(ways["for_me"].to_numpy()),
        put(ways["special"].to_numpy()),
        *worth,
    )
    way = ways["best"].to_numpy().astype(object)
    takes = d.way[d.tour[trip]]
    way[(takes == household_lifts.STATION) & ((d.before[trip] < 0) | (d.next[trip] < 0))] = "PARK_RIDE"
    way[takes == household_lifts.BIKE], way[takes == household_lifts.CAR], way[d.on[trip] >= 0] = "BIKE", "CAR", "LIFT"
    household_lifts.on_time(d, put(door_to_door(step, trips, way)))
    write_travel(step, d, members, homes, tours, acts, way, cost)


def door_to_door(step, trips: pl.DataFrame, way: np.ndarray) -> np.ndarray:
    """The minutes that each trip takes the way it is made, nan for one in a car of the home."""
    a, b, at = (trips[c].to_numpy() for c in ("origin", "destination", "leaves"))
    period = np.asarray(household_lifts.PERIODS)[np.searchsorted(household_lifts.STARTS, at, side="right")]
    speed, out = (
        step.declarations.constants.values,
        trips["t"].ne_missing(trips["t"].shift(1)).to_numpy(),
    )  # the first of its tour
    skim = lambda name, some: step.skims.lookup(name, a[some], b[some], period[some])
    found = np.full(len(trips), np.nan)
    for which, times in {
        "WALK": lambda s: skim("WALK_DIST", s) * 60 / speed["walk_kmh"], "BIKE": lambda s: skim("WALK_DIST", s) * 60 / speed["bike_kmh"],
        "WALK_TRANSIT": lambda s: sum(skim(f"TRANSIT_{part}", s) for part in ("RIDE", "WAIT", "WALK")),
        "SCHOOL_BUS": lambda s: skim("CAR_TIME", s) * step.options["school_bus"], "RIDE": lambda s: skim("CAR_TIME", s), "RIDEHAIL": lambda s: skim("CAR_TIME", s),
    }.items():  # fmt: skip
        some = np.flatnonzero(way == which)
        found[some] = times(some)
    for end, some in (("OUT", out), ("BACK", ~out)):  # to and from a station where a car stops
        some = np.flatnonzero(np.isin(way, ["PARK_RIDE", "KISS_RIDE"]) & some)
        found[some] = sum(skim(f"PARK_{end}_{part}", some) for part in ("DRIVE", "RIDE", "WAIT", "WALK"))
    return found


def lift_gain(ways: pl.DataFrame, extra: np.ndarray, per_minute: float, per_log: float) -> np.ndarray:
    """How much better a lift by someone who leaves home for it, and is away for `extra` minutes, is than the best other way, for the
    person of each trip. inf: no lift."""
    minutes = np.where(np.isfinite(extra), extra, 0.0)
    better = (
        ways["for_me"].to_numpy()
        + ways["special"].to_numpy()
        + per_minute * minutes
        + per_log * np.log1p(minutes)
        - ways["other"].to_numpy()
    )
    return np.where(np.isfinite(extra), np.maximum(better, 0.0), 0.0)


def spread(x: np.ndarray, at: np.ndarray, size: int) -> np.ndarray:
    out = np.zeros(size, x.dtype)
    out[at] = x
    return out


def write_travel(step, d, members, homes, tours, acts, ways, cost) -> None:
    """The trips, the tours that members make only to give a lift, and what lifts changed: when tours and activities begin and end. ways:
    how each of the trips that were planned is made."""
    q = household_lifts.in_order(d)
    s, aim, row = d.tour[q], d.aim[q], d.trip_row[q]
    first = starts(s)
    many = np.diff(np.r_[first, len(q)])
    nth = np.arange(len(q)) - np.repeat(first, many)
    # a tour that only gives lifts is one of the driver, for an errand of taking someone
    added = np.flatnonzero(d.tour_row[s[first]] < 0)
    h = np.searchsorted(d.tours_from, s[first[added]], side="right") - 1
    new = pl.DataFrame({"household": homes["household_id"].gather(h), "bit": d.who[s[first[added]]]})
    new = new.join(members, on=["household", "bit"], how="left", maintain_order="left").with_columns(
        k=pl.int_range(1, pl.len() + 1).over("person")
    )
    ids = np.empty(len(first), np.int64)
    ids[d.tour_row[s[first]] >= 0] = tours["tour_id"].to_numpy()
    ids[added] = step.new_keys("tours", new["person"], new["k"].to_numpy())
    person = np.empty(len(first), np.int64)
    person[d.tour_row[s[first]] >= 0] = tours["person"].to_numpy()
    person[added] = new["person"].to_numpy()

    way = np.where(row >= 0, ways[np.maximum(row, 0)], "CAR").astype(object)
    at = np.empty(d.go.size, np.int64)
    at[q] = np.arange(len(q))
    car = np.where(
        d.on[q] >= 0, at[np.maximum(d.on[q], 0)], np.arange(len(q))
    )  # the row of the trip whose driver it is
    tour_id = np.repeat(ids, many)
    trip_id = step.new_keys("trips", tour_id, nth + 1)
    in_car = np.isin(way, ["CAR", "LIFT", "RIDE"])
    people = in_the_car(step, d, tours, ids, first, many, nth, car, way == "RIDE", d.riders[q])
    mode = np.where(in_car, np.asarray(shared_terms.IN_CAR)[people], way).astype(str)

    kind = np.r_[acts["activity_type"].to_numpy(), ["escort", "home"]]  # LIFT and HOME are the last two, from behind
    main = (
        acts.filter((pl.col("activity_type") == pl.col("tour_type")) & (pl.col("zone") == pl.col("destination")))
        .group_by("tour")
        .agg(main=pl.col("aim").first())
    )
    main = (
        pl.DataFrame({"tour": ids})
        .join(main, on="tour", how="left", maintain_order="left")["main"]
        .fill_null(household_lifts.LIFT)
        .to_numpy()
    )
    there = aim == np.repeat(main, many)
    past = np.cumsum(there) - there
    zones = step.skims.zone_ids
    out = pl.DataFrame({
        "trip_id": trip_id, "tour": tour_id, "person": np.repeat(person, many), "origin": zones[d.start[q]], "destination": zones[d.end[q]],
        "outbound": past == np.repeat(past[first], many), "purpose": kind[aim], "leaves": d.go[q].astype(np.float64), "arrives": d.come[q].astype(np.float64),
        "way": way.astype(str), "trip_mode": mode, "extra": cost[q], "driver_trip": np.where(d.on[q] >= 0, trip_id[car], -1), "aim": aim,
    }).with_columns(
        depart=half_hour("leaves"), trip_num=pl.int_range(1, pl.len() + 1).over("tour", "outbound"), trip_count=pl.len().over("tour", "outbound").cast(pl.Int64),
        driver_trip=pl.when(pl.col("driver_trip") >= 0).then("driver_trip"), extra=pl.when(pl.col("extra").is_finite()).then("extra"), until=pl.col("leaves").shift(-1),
    )  # fmt: skip
    done = out.filter(pl.col("aim") >= 0)
    step.world.update("activities", done.select(
        activity_id=acts["activity_id"].gather(done["aim"]), begins="arrives", lasts=(pl.col("until") - pl.col("arrives")).clip(0)
    ))  # fmt: skip

    rank = (
        pl.col("trip_mode")
        .replace_strict({m: i for i, m in enumerate(shared_terms.MODES)}, return_dtype=pl.Int64)
        .min()
    )
    by = out.group_by("tour", maintain_order=True).agg(
        pl.col("person", "leaves").first(), destination=pl.col("destination").first(), returns=pl.col("arrives").last(), homeward=pl.col("leaves").last(),
        tour_mode=rank.replace_strict(dict(enumerate(shared_terms.MODES)), return_dtype=pl.String),
    ).with_columns(**half_hours(), takes=pl.Series(np.asarray(["NOTHING", "CAR", "PARK_RIDE", "BIKE"])[d.way[s[first]]]))  # fmt: skip
    # whoever is driven all the way goes by RIDE, as in ../activitysim: SHARED2 and SHARED3 are the driver's
    driven = pl.col("tour_mode").is_in(shared_terms.IN_CAR) & (pl.col("takes") != "CAR")
    by = by.with_columns(tour_mode=pl.when(driven).then(pl.lit("RIDE")).otherwise("tour_mode"))
    lone = by[added].select(
        tour_id="tour",
        tour_category=pl.lit("non_mandatory"),
        tour_type=pl.lit("escort"),
        number_of_participants=pl.lit(1),
    )
    step.world.add_rows("tours", lone, {"person": by[added]["person"], "destination": by[added]["destination"]})
    step.world.update(
        "tours", by.select("leaves", "returns", "start", "end", "duration", "takes", "tour_mode", tour_id="tour")
    )
    columns = [
        "trip_id",
        "outbound",
        "trip_num",
        "trip_count",
        "purpose",
        "leaves",
        "arrives",
        "depart",
        "way",
        "extra",
        "trip_mode",
    ]
    step.world.add_rows(
        "trips", out.select(columns), {c: out[c] for c in ("tour", "person", "origin", "destination", "driver_trip")}
    )


def in_the_car(step, d, tours, ids, first, many, nth, car, ride, riders) -> np.ndarray:
    """How many people are in the car of each trip, as a place in shared_terms.IN_CAR: those of the home who are, and at times others. That is
    drawn once for all trips of the driver's tour. Whoever drives someone else somewhere has them in the car either there or back."""
    row = d.tour_row[d.tour[household_lifts.in_order(d)][first]]
    kind = np.where(row >= 0, tours["tour_type"].replace("business", "work").to_numpy()[row], "lift").astype(object)
    alone = np.maximum.reduceat(riders, first) == 1
    kind[(kind == "escort") & ~alone] = "lift"
    tour = np.repeat(np.arange(len(first)), many)[car]
    u = draws(step, "travel.people", ids)[tour]
    u = np.where((kind[tour] == "escort") & (nth[car] % 2 == 1), 1 - u, u)
    of = pl.DataFrame(
        {"kind": kind[tour].astype(str), "own": np.where(ride, 0, np.clip(riders[car], 0, 3)).astype(np.int64)}
    )
    return shares(step, "in_the_car").draw(of, u).astype(int)


def trips_from_work(step) -> None:
    """The two trips of each tour from work. ../calibrated's models say only in which half hours they are made. Whoever rides along has one
    driver."""
    tours = step.table("tours").filter(pl.col("tour_category") == "atwork")
    for k, out in enumerate((True, False)):
        trips = tours.select(
            outbound=pl.lit(out), trip_num=pl.lit(1), trip_count=pl.lit(1), purpose="tour_type" if out else pl.lit("work"),
            depart="start" if out else "end", way=pl.col("tour_mode").replace(dict.fromkeys(shared_terms.IN_CAR, "CAR")), trip_mode=pl.col("tour_mode").replace("RIDE", "SHARED2"),
        )  # fmt: skip
        ends = tours["tour_origin"], tours["destination"]
        keys = step.new_keys("trips", tours["tour_id"], np.full(len(tours), k + 1))
        links = {"tour": tours["tour_id"], "person": tours["person"], "origin": ends[1 - out], "destination": ends[out]}
        step.world.add_rows("trips", trips.with_columns(trip_id=pl.Series(keys)), links)
