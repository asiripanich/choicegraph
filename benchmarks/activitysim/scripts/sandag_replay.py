"""Check each SANDAG ABM3 model against ActivitySim, choice by choice, without running ActivitySim.

SANDAG's example repository holds the tables ActivitySim wrote after every step of a run on
100 households. ActivitySim draws each chooser's random numbers from a generator seeded with
the chooser's id and the step's name, so its draws can be made again here. For each model this
script:

1. sets the project's tables to what they were in ActivitySim before the step,
2. works out choicegraph's probabilities from them,
3. makes the choices with ActivitySim's own draws, and
4. compares them with the choices ActivitySim made.

Equal probabilities give equal choices, so one that differs points at a difference in the
model, not at chance. Models are checked one by one: a difference in one never reaches the next.

    python benchmarks/activitysim/scripts/sandag_replay.py PATH_TO_SANDAG_REPO [--store SKIMS] [--model NAME]
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

import h5py
import numpy as np
import polars as pl

import choicegraph
from choicegraph.core.project import StepContext
from choicegraph.engine import SAMPLE_KEY
from choicegraph.spec import Ref

PROJECT = Path(choicegraph.__file__).parent / "extensions/activitysim/projects/sandag"
REFERENCE = "test/regress/reference-pipeline-hh100.parquetpipeline"
YEAR = 2022


# ---------------------------------------------------------------- ActivitySim's random numbers
def _hash32(s: str) -> int:
    return int(hashlib.md5(s.encode()).hexdigest(), 16) & 0xFFFFFFFF


def uniform(channel: str, step: str, ids, skip: int = 0) -> np.ndarray:
    """One uniform draw per row of a table (channel), as ActivitySim makes it in a step,
    after the row's first `skip` draws."""
    prng, base = np.random.RandomState(), _hash32(channel) + _hash32(step)
    out = np.empty(len(ids))
    for k, i in enumerate(ids):
        prng.seed((base + int(i)) % (1 << 32))
        out[k] = prng.rand(skip + 1)[skip]
    return out


def normals(channel: str, step: str, ids, n: int, skip: int = 0) -> np.ndarray:
    """n standard normal draws per row, (rows, n): ActivitySim makes all the lognormal draws of a
    preprocessor at once (assign.py), one after the other from the same seeded generator."""
    prng, base = np.random.RandomState(), _hash32(channel) + _hash32(step)
    out = np.empty((len(ids), n))
    for k, (i, done) in enumerate(zip(ids, np.broadcast_to(skip, len(ids)), strict=True)):
        prng.seed((base + int(i)) % (1 << 32))
        prng.rand(done)
        out[k] = prng.normal(size=n)
    return out


def wait_draws(channel: str, step: str, ids, skip: int = 0) -> dict[str, np.ndarray]:
    """The ride-hail draws of ABM3's mode choice preprocessor: taxi, ride-hail, then shared
    ride-hail, each at the origin and the destination (choicegraph has no use for the last two).
    The six move the offset of later draws on by six."""
    names = ("orig_taxi_draw", "dest_taxi_draw", "orig_tnc_draw", "dest_tnc_draw")
    return dict(zip(names, normals(channel, step, ids, 6, skip).T, strict=False))


def choose(probabilities: np.ndarray, u: np.ndarray) -> np.ndarray:
    """The first alternative whose cumulative probability reaches the draw."""
    return (np.cumsum(probabilities, axis=1) < u[:, None]).sum(axis=1).clip(max=probabilities.shape[1] - 1)


# ---------------------------------------------------------------- the reference run
class Reference:
    def __init__(self, repo: Path):
        self.root, self.data = repo / REFERENCE, repo / "data"
        self.steps = pl.read_parquet(self.root / "checkpoints.parquet")["checkpoint_name"].to_list()

    def skim(self, file: str, name: str, zones: np.ndarray) -> np.ndarray:
        """A skim between large zones, as the repository has it."""
        with h5py.File(self.data / file, "r") as f:
            ids = {int(z): i for i, z in enumerate(next(iter(f["lookup"].values())))}
            at = [ids[int(z)] for z in zones]
            return f["data"][name][:][np.ix_(at, at)]

    def table(self, name: str, step: str, before: bool = False) -> pl.DataFrame | None:
        """A table as it was after a step, or just before it."""
        last = self.steps.index(step) + (0 if before else 1)
        for s in reversed(self.steps[:last]):
            path = self.root / name / f"{s}.parquet"
            if path.exists():
                return pl.read_parquet(path)
        return None


LINKS = {  # table: {reference column: link}
    "households": {},
    "persons": {"workplace_zone_id": "work_zone", "school_zone_id": "school_zone"},
    "vehicles": {"household_id": "household"},
    "tours": {"person_id": "person", "destination": "destination", "parent_tour_id": "parent_tour"},
    "tour_participants": {"tour_id": "tour", "person_id": "person"},
    "escort_bundles": {"household_id": "household", "chauf_id": "chauffeur", "chauf_tour_id": "chauffeur_tour"},
    "trips": {"tour_id": "tour", "person_id": "person", "origin": "origin", "destination": "destination"},
}
TABLES = {"tour_participants": "joint_tour_participants"}  # ActivitySim's name, where it differs
ROWS = ("vehicles", "tours", "tour_participants", "escort_bundles", "trips")  # tables whose rows models make


class _Draws:
    """Random numbers worked out by a function of the stream's name, the ids and how many."""

    def __init__(self, draws, name: str = ""):
        self.draws, self.name = draws, name

    def step(self, name: str) -> _Draws:
        return _Draws(self.draws, name)

    def uniform(self, ids, k=1) -> np.ndarray:
        return self.draws(self.name, ids, k)


class Replay:
    def __init__(self, repo: Path, store: Path):
        self.ref = Reference(repo)
        ids = self.ref.root / "households" / "initialize_households.parquet"
        self.cg = choicegraph.open(
            PROJECT, data_dir=str((repo / "data").resolve()), skim_store=str(store), households=str(ids.resolve())
        )
        self.packages = self.cg.declarations.packages
        for s in self.packages["activitysim"].steps:  # zone columns, checked on their own
            if s.kind == "python" and "zones" in str(s.options.get("writes")) or "accessibility_" in str(s.label):
                self.cg._run_step(self.packages["activitysim"], s, YEAR, "micro")
        self._draws()

    def _draws(self) -> None:
        """ActivitySim's random columns of the population: e-bikes and time factors."""
        world = self.cg.world
        hh = self.ref.table("households", "initialize_households")
        world.update(
            "households",
            hh.select("household_id", ebike_draw=pl.when("ebike_owner").then(0.0).otherwise(1.0)),
            YEAR,
        )
        per = self.ref.table("persons", "initialize_households")

        def draw(column, sd):  # the normal draw that gives this time factor
            v = np.log(1 + sd * sd)
            return (pl.col(column).log() + v / 2) / np.sqrt(v)

        world.update(
            "persons",
            per.select(
                "person_id",
                time_factor_work_draw=draw("time_factor_work", 0.7),
                time_factor_nonwork_draw=draw("time_factor_nonwork", 0.6),
            ),
            YEAR,
        )
        logsums = self.ref.table("disaggregate_accessibility", "initialize_households")
        logsums = logsums.join(per.select("person_id", "household_id"), on="person_id")
        world.update("households", logsums.drop("person_id").group_by("household_id").mean(), YEAR)

    def before(self, step: str) -> None:
        """Set the tables to what they were in ActivitySim just before a step: the columns
        choicegraph stores, the links and the rows made so far. Columns it derives are left to it."""
        world = self.cg.world
        for name in LINKS:
            df = self.ref.table(TABLES.get(name, name), step, before=True)
            if df is None:
                continue
            e = self.cg.declarations.entities[name]
            stored = [c for c in df.columns if c in e.attrs or c == e.key]
            rows = df.select(stored)
            if name in ROWS:
                rows = self._rows[name](df) if name in self._rows else df
                if name == "tours":
                    rows = self._tours(df, step)
                rows = rows.with_columns(pl.lit(None).alias(c) for c in e.attrs if c not in rows.columns)
                rows = rows.select([e.key, *e.attrs])
                new = ~pl.col(e.key).is_in(world.snapshot(YEAR).raw(name)[e.key].to_list())
                for put, some in ((world.add, rows.filter(new)), (world.update, rows.filter(~new))):
                    if some.height:
                        put(name, some, YEAR)
            else:
                world.update(name, rows, YEAR)
            for column, link in LINKS[name].items():
                if column in df.columns:
                    to = df.filter(pl.col(column) > 0)
                    world.link(f"{name}.{link}", to[e.key].to_numpy(), to[column].to_numpy(), YEAR)
        self._link_bundles(step)

    def _link_bundles(self, step: str) -> None:
        """The school escort trips' bundle: the one of their tour and direction."""
        bundles, trips = (self.ref.table(t, step, before=True) for t in ("escort_bundles", "trips"))
        if bundles is None or trips is None:
            return
        tours = pl.concat_list(
            pl.col("chauf_tour_id").cast(pl.Int64), pl.col("school_tour_ids").str.split("_").cast(pl.List(pl.Int64))
        )
        bundles = bundles.select("bundle_id", pl.col("school_escort_direction").cast(pl.String), tour_id=tours)
        trips = trips.select("trip_id", "tour_id", pl.col("school_escort_direction").cast(pl.String))
        trips = trips.join(bundles.explode("tour_id"), on=["tour_id", "school_escort_direction"])
        self.cg.world.link("trips.bundle", trips["trip_id"].to_numpy(), trips["bundle_id"].to_numpy(), YEAR)

    @property
    def _rows(self):
        return {"vehicles": self._vehicles, "trips": self._trips, "escort_bundles": self._bundles}

    @staticmethod
    def _bundles(df: pl.DataFrame) -> pl.DataFrame:
        df = df.with_columns(pl.col(pl.Categorical).cast(pl.String))
        return df.rename({"school_escort_direction": "direction"})

    @staticmethod
    def _vehicles(df: pl.DataFrame) -> pl.DataFrame:
        kind = pl.col("vehicle_type").cast(pl.String).str.split("_")
        return df.with_columns(
            body_type=kind.list.get(0), age=kind.list.get(1).cast(pl.Int64), fuel_type=kind.list.get(2)
        )

    @staticmethod
    def _trips(df: pl.DataFrame) -> pl.DataFrame:
        return df.with_columns(
            pl.col(pl.Categorical).cast(pl.String),
            direction=pl.when("outbound").then(pl.lit("out")).otherwise(pl.lit("in")),
            school_escort=pl.col("school_escort_direction").cast(pl.String).ne("null").fill_null(False),
        )

    def _tours(self, df: pl.DataFrame, step: str) -> pl.DataFrame:
        """What a mile costs in each tour's vehicles: the mean of its type, as in ABM3. And which
        way a pure escort tour takes children, as escorting.tours notes it."""
        vehicles = self.ref.table("vehicles", step, before=True)
        df = df.with_columns(pl.col(pl.Categorical).cast(pl.String))
        if "school_esc_inbound" in df.columns:
            df = df.with_columns(
                school_escort_direction=pl.coalesce(
                    pl.when(pl.col("tour_type") == "escort", pl.col(c) == "pure_escort").then(pl.lit(way))
                    for c, way in (("school_esc_outbound", "outbound"), ("school_esc_inbound", "inbound"))
                )
            )
        if vehicles is None or "vehicle_occup_1" not in df.columns:
            return df
        kinds = vehicles.group_by(pl.col("vehicle_type").cast(pl.String)).agg(pl.col("auto_operating_cost").mean())
        cost = dict(kinds.iter_rows())
        return df.with_columns(
            pl.col(c)
            .replace_strict(cost, default=None, return_dtype=pl.Float64)
            .alias(c.replace(".", "_") + "_auto_operating_cost")
            for c in ("vehicle_occup_1", "vehicle_occup_2", "vehicle_occup_3.5")
        )

    def python(self, target: str) -> None:
        """Run a Python step of the project."""
        pkg = self.packages["activitysim"]
        step = next(s for s in pkg.steps if s.kind == "python" and s.target == target)
        self.cg._run_step(pkg, step, YEAR, "micro")

    def run(self, label: str, draws) -> None:
        """Run a step whole, as the project runs it, with draws(stream name, ids, k) in place of
        choicegraph's random numbers: k draws for each id, one row an id."""
        pkg = self.packages["activitysim"]
        step = next(s for s in pkg.steps if s.label == label)
        streams, self.cg.streams = self.cg.streams, _Draws(draws)
        try:
            self.cg._run_step(pkg, step, YEAR, "micro")
        finally:
            self.cg.streams = streams

    def bind(self, label: str, draws=None, picks=None, only=None):
        """A model bound to the tables as they are. draws: chooser columns in place of random ones,
        worked out from the choosers' ids. picks: from the bound sample model, the sample and the
        random columns that go with it. only: these choosers."""
        pkg = self.packages["activitysim"]
        step = next(s for s in pkg.steps if s.label == label)
        model, compiled = self.cg.model(step)
        ctx, snap = StepContext(self.cg, pkg, step, YEAR, "micro"), self.cg.world.snapshot(YEAR)
        choosers = self.cg._prepare(model, ctx, snap)
        if draws is not None:
            ids = choosers[self.cg.declarations.entities[model.choosers].key].to_numpy()
            choosers = choosers.with_columns(pl.Series(name, v) for name, v in draws(ids).items())
        data = snap.context(model.choosers, choosers=choosers, table=ctx.table)
        if model.alternatives_from and model.alternatives_from not in data.tables:
            e = self.cg.declarations.entities[model.alternatives_from]
            data = data.with_table(e.name, ctx.table(e.name), e.key)
        if picks is not None or only is not None:
            choosers = choosers.filter(pl.Series(compiled.keeps(data, choosers)))
        if only is not None:
            choosers = choosers.filter(pl.col(self.cg.declarations.entities[model.choosers].key).is_in(only))
        if picks is not None:
            counts, prob, columns = picks(compiled.submodels[SAMPLE_KEY].bind(data, choosers, apply_filter=False))
            choosers, picks = choosers.with_columns(pl.Series(n, v) for n, v in columns.items()), (counts, prob)
        bound = compiled.bind(data, choosers, picks=picks)
        return model, np.asarray(bound.ids), bound


def plain(step_name: str, column: str, label: str | None = None, table: str = "persons"):
    """A check of a model with one choice per row: ActivitySim's step, and the column it fills."""

    def check(run: Replay, model: str) -> tuple[int, int]:
        run.before(step_name)
        spec, ids, bound = run.bind(model)
        p = bound.probabilities()
        names = np.array([str(a.name) for a in spec.alternatives])
        ours = names[choose(p, uniform(table, step_name, ids))]
        key = run.cg.declarations.entities[table].key
        theirs = run.ref.table(table, step_name).select(key, column)
        got = theirs.join(pl.DataFrame({key: ids, "ours": ours}), on=key, how="left")
        if label is not None:
            got = got.with_columns(pl.col("ours").eq(label).fill_null(False))
        else:
            got = got.with_columns(pl.col(column).cast(pl.String).replace("", None))
        return len(ids), got.filter(pl.col("ours").ne_missing(pl.col(column))).height

    return check


def two_zone_picks(
    zones: pl.DataFrame,
    sample,
    size: np.ndarray,
    closed: np.ndarray,
    rand,
    draws: int = 30,
    shut: np.ndarray | None = None,
):
    """ActivitySim's sample for a destination model with two zone levels, from the sample model
    bound by choicegraph: draw large zones by their summed size, then in each a small zone by its
    size. size and closed (by shadow pricing) are (choosers, small zones); rand(i, n) gives n
    uniform draws of chooser i. Returns the times each small zone was drawn, the probability
    ActivitySim corrects for, and how many draws each chooser used. shut: the large
    zones closed to each chooser; ActivitySim then draws among all of them, also those of no size."""
    taz, at = np.unique(zones["TAZ"].to_numpy(), return_inverse=True)
    order = np.lexsort((zones["zone_id"].to_numpy(), at))  # small zones by large zone, then number
    U = sample.utilities() - np.log1p(size)  # what distance adds is the same across a large zone
    counts, prob, used = np.zeros(size.shape, dtype=np.int64), np.ones(size.shape), np.zeros(len(size), dtype=int)
    for i in range(len(size)):
        total = np.bincount(at, weights=size[i], minlength=len(taz))
        open_size = np.where(closed[i], 0, size[i])
        left = np.bincount(at, weights=open_size, minlength=len(taz))
        kept = np.flatnonzero(total > 0)
        dist = np.full(len(taz), -np.inf)
        np.maximum.at(dist, at[size[i] > 0], U[i, size[i] > 0])
        if shut is not None:
            dist[shut[i]] = -np.inf
        u = np.where(left[kept] > 0, dist[kept] + np.log1p(total[kept]), -np.inf)
        p = np.exp(u - u.max())
        p /= p.sum()
        n = min(draws, len(kept)) if shut is None else draws
        used[i] = 2 * n
        r = rand(i, 2 * n)
        drawn = np.sort(np.searchsorted(np.cumsum(p), r[:n], side="right").clip(max=len(kept) - 1))
        for k, u2 in zip(drawn, r[n:], strict=True):
            small = order[(at[order] == kept[k]) & (size[i][order] > 0)]
            q = open_size[small] / left[kept[k]]
            j = int(np.argmax(np.cumsum(q) - u2 > 0))
            counts[i, small[j]] += 1
            prob[i, small[j]] = p[k] * q[j]
    return counts, prob, used


def mode(step_name: str):
    """A check of a tour mode choice: the logsums and the choices."""

    def check(run: Replay, model: str) -> tuple[int, int]:
        run.before(step_name)
        spec, ids, bound = run.bind(model, draws=lambda ids: wait_draws("tours", step_name, ids))
        names = np.array([str(a.name) for a in spec.alternatives])
        ours = names[choose(bound.probabilities(), uniform("tours", step_name, ids, skip=6))]
        theirs = run.ref.table("tours", step_name).with_columns(pl.col(pl.Categorical).cast(pl.String))
        got = pl.DataFrame({"tour_id": ids, "ours": ours, "logsum": bound.logsums()}).join(theirs, on="tour_id")
        off = (got["logsum"] - got["mode_choice_logsum"]).abs()
        print(f"  logsums differ by at most {off.max():.2g}, by over 0.001 for {(off > 1e-3).sum()}")
        # after its tour mode choice ABM3 gives escorted children's school tours their chauffeur's mode
        esc = [c for c in ("school_esc_outbound", "school_esc_inbound") if c in got.columns]
        forced = pl.any_horizontal(pl.col(c).cast(pl.String).is_not_null() for c in esc) if esc else pl.lit(False)
        differ = got.filter((pl.col("ours") != pl.col("tour_mode")) | (off > 1e-3))
        escorted = differ.filter((pl.col("tour_type") == "school") & forced).height
        if escorted:
            print(f"  {escorted} escorted children's school tours take their chauffeur's mode instead, not counted")
        return len(ids), differ.height - escorted

    return check


def vehicles(run: Replay, model: str) -> tuple[int, int]:
    """Vehicle allocation: the vehicle of each tour at each occupancy level, one draw a level,
    and what a mile costs in it."""
    step = "vehicle_allocation"
    run.before(step)
    levels = {"1": "1", "2": "2", "3_5": "3.5"}

    def draws(name, ids, k):
        skip = list(levels).index(name.removeprefix(f"{model}_").split("@")[0])
        return uniform("tours", step, ids, skip)[:, None]

    run.run(model, draws)
    ours = run.cg.view("tours", YEAR).select("tour_id", pl.col("^vehicle_occup_.*$"))
    theirs = run._tours(run.ref.table("tours", step), step)
    n = differ = 0
    for k, level in levels.items():
        a, b = f"vehicle_occup_{k}", f"vehicle_occup_{level}"
        got = ours.select("tour_id", ours=a, cost=f"{a}_auto_operating_cost")
        got = got.join(theirs.select("tour_id", b, theirs_cost=f"{a}_auto_operating_cost"), on="tour_id")
        off = (pl.col("cost").fill_null(0) - pl.col("theirs_cost").fill_null(0)).abs() > 1e-6
        n, differ = n + got.height, differ + got.filter(pl.col("ours").ne_missing(pl.col(b)) | off).height
    return n, differ


def schedule(step_name: str):
    """A check of a tour scheduling model: the half hours each tour starts and ends in, with one
    draw a tour."""

    def check(run: Replay, model: str) -> tuple[int, int]:
        run.before(step_name)
        run.run(model, lambda name, ids, k: uniform("tours", step_name, ids)[:, None])
        ours = run.cg.view("tours", YEAR).select("tour_id", ours_start="start", ours_end="end")
        was = run.ref.table("tours", step_name, before=True).select("tour_id", was="start")
        got = run.ref.table("tours", step_name).select("tour_id", "start", "end")
        got = got.join(was, on="tour_id", how="left").join(ours, on="tour_id", how="left")
        got = got.filter(pl.col("was").is_null())  # the tours this step schedules
        same = pl.col("start").eq_missing(pl.col("ours_start")) & pl.col("end").eq_missing(pl.col("ours_end"))
        return got.height, got.filter(~same).height

    return check


def tour_destination(step_name: str, logsum: str = "destination_logsum", samples: int = 30):
    """A check of a tour destination model with ActivitySim's own two-zone sample: the logsum over
    the zones drawn and the zone chosen."""

    def check(run: Replay, model: str) -> tuple[int, int]:
        run.before(step_name)
        zones = run.cg.world.snapshot(YEAR).table("zones")
        used = {}

        def picks(sample):
            ids = np.asarray(sample.ids)
            table = sample.compiled.coefficients.filter(pl.col("name").str.starts_with("size_"))
            columns = [n.removeprefix("size_") for n in table["name"]]
            size = zones.select(columns).to_numpy().astype(float) @ table["value"].to_numpy()
            size = np.broadcast_to(size, (len(ids), len(size)))
            prng, base = np.random.RandomState(), _hash32("tours") + _hash32(step_name)

            def rand(i: int, n: int) -> np.ndarray:
                prng.seed((base + int(ids[i])) % (1 << 32))
                return prng.rand(n)

            counts, prob, done = two_zone_picks(zones, sample, size, np.zeros(size.shape, bool), rand, samples)
            used.update(zip(ids.tolist(), done.tolist(), strict=True))
            return counts, prob, wait_draws("tours", step_name, ids, done)

        _, ids, bound = run.bind(model, picks=picks)
        u = np.array([uniform("tours", step_name, [i], skip=used[int(i)] + 6)[0] for i in ids])
        ours = zones["zone_id"].to_numpy()[choose(bound.probabilities(), u)]
        got = pl.DataFrame({"tour_id": ids, "ours": ours, "logsum": bound.logsums()})
        got = got.join(run.ref.table("tours", step_name).select("tour_id", "destination", theirs=logsum), on="tour_id")
        off = (got["logsum"] - got["theirs"]).abs()
        print(f"  logsums differ by at most {off.max():.2g}, by over 0.001 for {(off > 1e-3).sum()}")
        return len(ids), got.filter((pl.col("ours") != pl.col("destination")) | (off > 1e-3)).height

    return check


def stops(run: Replay, model: str) -> tuple[int, int]:
    """Stop frequency: the stops each tour makes, and the trips made from them, with the school
    escort trips in place of the escorted half tours' own."""
    step = "stop_frequency"
    run.before(step)
    run.run(model, lambda name, ids, k: uniform("tours", step, ids)[:, None])
    run.python("escorting.trips")
    ours = run.cg.view("tours", YEAR).select("tour_id", ours=pl.col("stop_frequency").cast(pl.String))
    tours = run.ref.table("tours", step).select("tour_id", pl.col("stop_frequency").cast(pl.String))
    differ = tours.join(ours, on="tour_id", how="left").filter(pl.col("ours").ne_missing(pl.col("stop_frequency")))
    columns = ["tour", "direction", "trip_num", "trip_count", "school_escort", "escort_participants"]
    ends = [pl.when("school_escort").then(c).fill_null(0).cast(pl.Int64) for c in ("origin", "destination")]
    people = pl.col("escort_participants").fill_null("")
    trips = run._trips(run.ref.table("trips", step)).rename({"tour_id": "tour"})
    # a child picked up at school who went there alone starts the trip home at home, not at school,
    # in ActivitySim (create_escortee_trips looks for the trip before it)
    astray = pl.col("school_escort") & (pl.col("origin") == pl.col("destination"))
    print(f"  {trips.filter(astray).height} trips home from school start at home in ActivitySim, put right here")
    schools = run.ref.table("tours", step).select(tour="tour_id", school="destination")
    trips = trips.join(schools, on="tour").with_columns(origin=pl.when(astray).then("school").otherwise("origin"))
    made = run.cg.world.snapshot(YEAR).table("trips")
    # what each trip is for, when it is not a stop's: trip_purpose draws those
    given = pl.col("school_escort") | (pl.col("trip_num") == pl.col("trip_count"))
    columns.append(pl.when(given).then("purpose").cast(pl.String).alias("purpose"))
    trips = trips.join(run.ref.table("trips", "trip_purpose").select("trip_id", "purpose"), on="trip_id")
    made, trips = (set(t.with_columns(people).select(*columns, *ends).iter_rows()) for t in (made, trips))
    print(f"  {len(trips)} trips made, {len(trips ^ made)} not the same")
    return tours.height, differ.height + len(trips ^ made)


def purpose(run: Replay, model: str) -> tuple[int, int]:
    """The purpose of each stop."""
    run.before("trip_purpose")
    spec, ids, bound = run.bind(model)
    names = np.array([str(a.name) for a in spec.alternatives])
    ours = names[choose(bound.probabilities(), uniform("trips", "trip_purpose", ids))]
    theirs = run.ref.table("trips", "trip_purpose").select("trip_id", pl.col("purpose").cast(pl.String))
    got = pl.DataFrame({"trip_id": ids, "ours": ours}).join(theirs, on="trip_id")
    return len(ids), got.filter(pl.col("ours") != pl.col("purpose")).height


def _redo(bound, values: dict) -> None:
    """Work out a bound model's utilities again with these values in place of what it read."""
    bound._cache = dict(values)
    bound.X, bound.fixed, bound.avail = bound._design()


def mode_logsums_of_abm3(bound, on: dict[str, np.ndarray]) -> None:
    """Make a bound trip destination model take its mode logsums as ABM3 does: what it reads of the
    zones is where the trip starts and the half tour ends, also where the stop is one of the two,
    and the leg on from the stop has ride-hail draws of its own (on)."""
    rows, cols = np.nonzero(bound.picks)
    logsums = {}
    choosers = bound.choosers[rows]
    ends = {"orig": choosers["origin"].to_numpy(), "dest": choosers["tour_leg_dest"].to_numpy()}
    stop = pl.Series(bound.alt_ids[cols])
    for name, columns in (
        ("trip_mode_out", {"destination": stop}),
        ("trip_mode_on", {"origin": stop, **{k: pl.Series(v[rows]) for k, v in on.items()}}),
    ):
        sub = bound.compiled.submodels[name]
        pairs = choosers.with_columns(v.alias(k) for k, v in columns.items())
        leg = sub.bind(bound.ctx, pairs, apply_filter=False, unit="trips")
        refs = [ref for ref in sub.spec.requires() if ref.ns in ends]
        _redo(leg, {(ref, False): bound.ctx.zone_values(ref.name, ends[ref.ns]) for ref in refs})
        logsum = np.zeros((bound.n, bound.J))
        logsum[rows, cols] = leg.logsums()
        logsums[Ref("logsum", name), True] = logsum
    _redo(bound, logsums)


def trip_destination(run: Replay, model: str) -> tuple[int, int]:
    """Trip destination, stop by stop from where ActivitySim's stop before was, with its own
    two-zone sample: the logsum over the zones drawn and the zone chosen, once the mode logsums
    read the zones ABM3's do."""
    step = "trip_destination"
    run.before(step)
    theirs = run.ref.table("trips", step)
    zones = run.cg.world.snapshot(YEAR).table("zones")
    taz, at = np.unique(zones["TAZ"].to_numpy(), return_inverse=True)
    large = np.zeros(zones["zone_id"].max() + 1, dtype=int)  # the large zone of each small one
    large[zones["zone_id"].to_numpy()] = at
    bike = run.ref.skim("traffic_skims_AM.omx", "BIKE_LOGSUM", taz)
    used = {}

    def picks(sample):
        ids = np.asarray(sample.ids)
        table = sample.compiled.coefficients.filter(pl.col("name").str.starts_with("size_"))
        size = np.zeros((len(ids), zones.height))
        for name in table["name"].unique():
            weights = dict(table.filter(pl.col("name") == name).select("index", "value").iter_rows())
            weight = np.array([weights.get(p, weights.get("*")) for p in sample.choosers["purpose"]], dtype=float)
            size += weight[:, None] * zones[name.removeprefix("size_")].to_numpy()[None, :]
        prng, base = np.random.RandomState(), _hash32("trips") + _hash32(step)

        def rand(i: int, k: int) -> np.ndarray:
            prng.seed((base + int(ids[i])) % (1 << 32))
            return prng.rand(k)

        # ABM3 closes large zones to bicycle tours by its skims between large zones
        c = sample.choosers
        start, end = (large[c[k].to_numpy()] for k in ("origin", "tour_leg_dest"))
        shut = (bike[start] < -300) | (bike.T[end] < -300)
        shut &= (c["tour_mode"] == "BIKE").to_numpy()[:, None]
        counts, prob, done = two_zone_picks(zones, sample, size, np.zeros(size.shape, bool), rand, shut=shut)
        used.update(zip(ids.tolist(), done.tolist(), strict=True))
        return counts, prob, wait_draws("trips", step, ids, done)

    parts = []
    for n in sorted(theirs.filter(pl.col("trip_num") < pl.col("trip_count"))["trip_num"].unique().to_list()):
        now = theirs.filter(pl.col("trip_num") == n)
        run.cg.world.link("trips.origin", now["trip_id"].to_numpy(), now["origin"].to_numpy(), YEAR)
        _, ids, bound = run.bind(model, picks=picks, only=now["trip_id"].to_list())
        skip = np.array([used[int(i)] for i in ids])
        u = np.array([uniform("trips", step, [i], skip=k + 12)[0] for i, k in zip(ids, skip, strict=True)])
        zone = zones["zone_id"].to_numpy()
        ours, logsum = zone[choose(bound.probabilities(), u)], bound.logsums()
        _, _, bound = run.bind(model, picks=picks, only=now["trip_id"].to_list())
        mode_logsums_of_abm3(bound, wait_draws("trips", step, ids, skip + 6))
        like, theirs_like = zone[choose(bound.probabilities(), u)], bound.logsums()
        parts.append(
            pl.DataFrame({"trip_id": ids, "ours": ours, "logsum": logsum, "like": like, "like_logsum": theirs_like})
        )
    got = pl.concat(parts).join(theirs.select("trip_id", "destination", at="destination_logsum"), on="trip_id")
    off = (got["like_logsum"] - got["at"]).abs()
    print(f"  logsums differ by at most {off.max():.2g}, by over 0.001 for {(off > 1e-3).sum()}")
    own, far = got.filter(pl.col("ours") != pl.col("destination")).height, (got["logsum"] - got["at"]).abs()
    print(f"  with each logsum's own two zones {own} stops move and logsums differ by at most {far.max():.2g}")
    return got.height, got.filter((pl.col("like") != pl.col("destination")) | (off > 1e-3)).height


def trip_mode(run: Replay, model: str) -> tuple[int, int]:
    """Trip mode choice: the logsums and the choices."""
    step = "trip_mode_choice"
    run.before(step)
    spec, ids, bound = run.bind(model, draws=lambda ids: wait_draws("trips", step, ids))
    names = np.array([str(a.name) for a in spec.alternatives])
    ours = names[choose(bound.probabilities(), uniform("trips", step, ids, skip=6))]
    theirs = run.ref.table("trips", step).with_columns(pl.col(pl.Categorical).cast(pl.String))
    got = pl.DataFrame({"trip_id": ids, "ours": ours, "logsum": bound.logsums()}).join(theirs, on="trip_id")
    off = (got["logsum"] - got["mode_choice_logsum"]).abs()
    print(f"  logsums differ by at most {off.max():.2g}, by over 0.001 for {(off > 1e-3).sum()}")
    # ABM3 then means to give escorted children their chauffeur's mode, but its merge does the
    # reverse: some chauffeurs' trips take the child's. Here escorting.trip_modes does what was meant
    ride = ["bundle", "origin", "destination", "escort_participants"]
    got = got.join(run.cg.view("trips", YEAR).select("trip_id", "bundle"), on="trip_id")
    child = pl.col("escort_participants") == pl.col("person_id").cast(pl.String)
    kids = got.filter(child).select(*ride, child="ours").unique(ride)
    got = got.join(kids, on=ride, how="left")
    differ = got.filter((pl.col("ours") != pl.col("trip_mode")) | (off > 1e-3))
    swapped = differ.filter(~child & (pl.col("trip_mode") == pl.col("child"))).height
    print(f"  {swapped} chauffeurs' trips take the child's mode in ActivitySim, not counted")
    return len(ids), differ.height - swapped


CHECKS = {
    "av_ownership": plain("av_ownership", "av_ownership", "owns_av", "households"),
    "auto_ownership": plain("auto_ownership_simulate", "auto_ownership", None, "households"),
    "work_from_home": plain("work_from_home", "work_from_home", "work_at_home"),
    "external_worker_identification": plain("external_worker_identification", "is_external_worker", "work_external"),
    "transit_pass_subsidy": plain("transit_pass_subsidy", "transit_pass_subsidy", "subsidy"),
    "transit_pass_ownership": plain("transit_pass_ownership", "transit_pass_ownership", "pass"),
    "transponder_ownership": plain("transponder_ownership", "transponder_ownership", "Pass", "households"),
    "free_parking": plain("free_parking", "free_parking_at_work", "free"),
    "telecommute_frequency": plain("telecommute_frequency", "telecommute_frequency"),
    "telecommute_status": plain("telecommute_status", "is_telecommuting", "telecommuting"),
    "vehicle_allocation": vehicles,
    "tour_mode_choice": mode("tour_mode_choice_simulate"),
    "atwork_subtour_frequency": plain("atwork_subtour_frequency", "atwork_subtour_frequency", None, "tours"),
    "atwork_subtour_destination": tour_destination("atwork_subtour_destination"),
    "atwork_subtour_scheduling": schedule("atwork_subtour_scheduling"),
    "atwork_subtour_mode_choice": mode("atwork_subtour_mode_choice"),
    "stop_frequency": stops,
    "trip_purpose": purpose,
    "trip_destination": trip_destination,
    "trip_mode_choice": trip_mode,
}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("repo", type=Path, help="a clone of ActivitySim/sandag-abm3-example")
    ap.add_argument("--store", type=Path, default=Path("skims"), help="the skim store, made when it isn't there")
    ap.add_argument("--model", action="append", choices=list(CHECKS), help="only these models")
    args = ap.parse_args(argv)
    run, bad = Replay(args.repo.resolve(), args.store.resolve()), 0
    for name in args.model or CHECKS:
        n, differ = CHECKS[name](run, name)
        bad += differ > 0
        print(f"{name:34s} {n:5d} choices  {f'{differ} DIFFER' if differ else 'all equal'}")
    return int(bad > 0)


if __name__ == "__main__":
    sys.exit(main())
