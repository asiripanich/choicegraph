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
from types import SimpleNamespace

import numpy as np
import polars as pl

import choicegraph
from choicegraph.core.project import StepContext
from choicegraph.engine import SAMPLE_KEY
from choicegraph.extensions.activitysim.participation import candidates, fits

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
        self.root = repo / REFERENCE
        self.steps = pl.read_parquet(self.root / "checkpoints.parquet")["checkpoint_name"].to_list()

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
    "tours": {"person_id": "person", "destination": "destination"},
}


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
        for name in ("households", "persons", "vehicles", "tours"):
            df = self.ref.table(name, step, before=True)
            if df is None:
                continue
            e = self.cg.declarations.entities[name]
            stored = [c for c in df.columns if c in e.attrs or c == e.key]
            rows = df.select(stored)
            if name in ("vehicles", "tours"):
                rows = self._vehicles(df) if name == "vehicles" else self._tours(df, step)
                rows = rows.with_columns(pl.lit(None).alias(c) for c in e.attrs if c not in rows.columns)
                rows = rows.select([e.key, *e.attrs])
                world.add(name, rows, YEAR)  # in place of those an earlier check made
            else:
                world.update(name, rows, YEAR)
            for column, link in LINKS[name].items():
                if column in df.columns:
                    to = df.filter(pl.col(column) > 0)
                    world.link(f"{name}.{link}", to[e.key].to_numpy(), to[column].to_numpy(), YEAR)
        self._participants(step)

    def _participants(self, step: str) -> None:
        """Who goes on each joint tour, once ActivitySim has chosen them."""
        df, world = self.ref.table("joint_tour_participants", step, before=True), self.cg.world
        if df is None:
            return
        world.add("tour_participants", df.select("participant_id", "participant_num"), YEAR)
        for source, column, target in (
            ("tour_participants.tour", "participant_id", "tour_id"),
            ("tour_participants.person", "participant_id", "person_id"),
            ("tours.participants", "tour_id", "person_id"),
        ):
            world.link(source, df[column].to_numpy(), df[target].to_numpy(), YEAR)

    @staticmethod
    def _vehicles(df: pl.DataFrame) -> pl.DataFrame:
        kind = pl.col("vehicle_type").cast(pl.String).str.split("_")
        return df.with_columns(
            body_type=kind.list.get(0), age=kind.list.get(1).cast(pl.Int64), fuel_type=kind.list.get(2)
        )

    def _tours(self, df: pl.DataFrame, step: str) -> pl.DataFrame:
        """What a mile costs in each tour's vehicles: the mean of its type, as in ABM3."""
        vehicles = self.ref.table("vehicles", step, before=True)
        df = df.with_columns(pl.col(pl.Categorical).cast(pl.String))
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
    zones: pl.DataFrame, sample, size: np.ndarray, closed: np.ndarray, rand, draws: int = 30, unsized=()
):
    """ActivitySim's sample for a destination model with two zone levels, from the sample model
    bound by choicegraph: draw large zones by their summed size, then in each a small zone by its
    size. size and closed (by shadow pricing) are (choosers, small zones); rand(i, n) gives n
    uniform draws of chooser i. unsized: choosers whose large zones ActivitySim draws by distance
    alone. Returns the times each small zone was drawn, the probability
    ActivitySim corrects for, and how many draws each chooser used."""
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
        dist[at[size[i] > 0]] = U[i, size[i] > 0]
        u = np.where(left[kept] > 0, dist[kept] + (0 if i in unsized else np.log1p(total[kept])), -np.inf)
        p = np.exp(u - u.max())
        p /= p.sum()
        n = min(draws, len(kept))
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
        theirs = run.ref.table("tours", step_name).select(
            "tour_id", pl.col("tour_mode").cast(pl.String), "mode_choice_logsum"
        )
        got = pl.DataFrame({"tour_id": ids, "ours": ours, "logsum": bound.logsums()}).join(theirs, on="tour_id")
        off = (got["logsum"] - got["mode_choice_logsum"]).abs()
        print(f"  logsums differ by at most {off.max():.2g}, by over 0.001 for {(off > 1e-3).sum()}")
        return len(ids), got.filter((pl.col("ours") != pl.col("tour_mode")) | (off > 1e-3)).height

    return check


# ---------------------------------------------------------------- joint and non-mandatory tours
def numbered(step_name: str, column: str, table: str):
    """A check of a model that chooses a row of an alternatives table. The rows must be in the
    order ActivitySim had them, and the same people must choose."""

    def check(run: Replay, model: str) -> tuple[int, int]:
        run.before(step_name)
        _, ids, bound = run.bind(model)
        if (np.diff(bound.alt_ids) <= 0).any():
            raise SystemExit(f"{model}: the alternatives are not in file order")
        ours = bound.alt_ids[choose(bound.probabilities(), uniform(table, step_name, ids))]
        key = run.cg.declarations.entities[table].key
        theirs = run.ref.table(table, step_name).select(key, pl.col(column).fill_null(0))
        got = theirs.join(pl.DataFrame({key: ids, "ours": ours}), on=key, how="left")
        return len(ids), got.filter(pl.col("ours").fill_null(0) != pl.col(column)).height

    return check


def participation(run: Replay, model: str) -> tuple[int, int]:
    """Who goes on each joint tour: every candidate draws, and those of the tours whose party does
    not fit draw again, each time with ActivitySim's next draw."""
    step_name = "joint_tour_participation"
    run.before(step_name)
    world = run.cg.world
    cand = candidates(SimpleNamespace(project=run.cg, table=world.snapshot(YEAR).table))
    ids = cand["participant_id"].to_numpy()
    world.add("tour_participants", cand.select("participant_id", pl.lit(None).alias("participant_num")), YEAR)
    world.link("tour_participants.tour", ids, cand["tour_id"].to_numpy(), YEAR)
    world.link("tour_participants.person", ids, cand["person_id"].to_numpy(), YEAR)
    _, bound_ids, bound = run.bind(model)
    cand = pl.DataFrame({"participant_id": bound_ids}).join(cand, on="participant_id", maintain_order="left")
    tour, adult, party = (cand[c].to_numpy() for c in ("tour_id", "adult", "composition"))
    p = bound.probabilities()
    going, todo, rounds = np.zeros(len(tour), dtype=bool), np.unique(tour), 0
    while todo.size:
        again = np.isin(tour, todo)
        u = uniform("joint_tour_participants", step_name, bound_ids[again], skip=rounds)
        going[again] = choose(p[again], u) == 0
        todo, rounds = todo[~fits(tour, adult, party, going, todo)], rounds + 1
    theirs = run.ref.table("joint_tour_participants", step_name)["participant_id"].to_numpy()
    free = ((p > 0) & (p < 1)).all(axis=1)
    print(f"  {free.sum()} candidates were free to go or stay; {rounds} rounds of draws")
    return len(tour), int((going != np.isin(bound_ids, theirs)).sum())


def tour_destination(step_name: str, external: bool = False):
    """A check of a tour destination model with ActivitySim's two-zone sampling: the zone each tour
    chooses and the logsum over its sampled zones, which moves with any of their utilities.
    external: a choice of station, where ABM3's spec has no correction for how often each
    alternative was drawn, so the check takes ours out."""

    def check(run: Replay, model: str) -> tuple[int, int]:
        run.before(step_name)
        zones = run.cg.world.snapshot(YEAR).table("zones")
        prng, base, done = np.random.RandomState(), _hash32("tours") + _hash32(step_name), {}

        def picks(sample):
            table = sample.compiled.coefficients.filter(pl.col("name").str.starts_with("size_"))
            w = {(n[5:], str(i)): float(v) for n, i, v in table.select("name", "index", "value").iter_rows()}
            names = sorted({n for n, _ in w})
            attr = zones.select(names).to_numpy().astype(float)
            types = sample.choosers["tour_purpose"].cast(pl.String).to_list()
            size = np.array([attr @ np.array([w.get((n, t), w.get((n, "*"), 0.0)) for n in names]) for t in types])
            if external:
                size = np.tile(zones["external_nonwork"].to_numpy().astype(float), (len(types), 1))

            def rand(i: int, n: int) -> np.ndarray:
                prng.seed((base + int(sample.ids[i])) % (1 << 32))
                return prng.rand(n)

            unsized = {i for i, t in enumerate(types) if t == "escort" and not external}
            counts, prob, used = two_zone_picks(zones, sample, size, np.zeros(size.shape, bool), rand, unsized=unsized)
            done.update(zip(sample.ids.tolist(), used.tolist(), strict=True))
            prob = np.maximum(counts, 1).astype(float) if external else prob  # log(counts / prob) is 0
            return counts, prob, wait_draws("tours", step_name, sample.ids, used)

        _, ids, bound = run.bind(model, picks=picks)
        u = np.array([uniform("tours", step_name, [i], skip=done[i] + 6)[0] for i in ids.tolist()])
        ours = pl.DataFrame(
            {"tour_id": ids, "ours": bound.alt_ids[choose(bound.probabilities(), u)], "logsum": bound.logsums()}
        )
        theirs = run.ref.table("tours", step_name).select("tour_id", "destination", "destination_logsum")
        got = ours.join(theirs, on="tour_id")
        off = (got["logsum"] - got["destination_logsum"]).abs()
        print(f"  logsums differ by at most {off.max():.2g}, by over 0.001 for {(off > 1e-3).sum()}")
        run.got = got
        return len(ids), got.filter((pl.col("ours") != pl.col("destination")) | (off > 1e-3)).height

    return check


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
    "joint_tour_frequency_composition": numbered(
        "joint_tour_frequency_composition", "joint_tour_frequency_composition", "households"
    ),
    "external_joint_tour_identification": plain(
        "external_joint_tour_identification", "is_external_tour", "external", "tours"
    ),
    "joint_tour_participation": participation,
    "joint_tour_destination": tour_destination("joint_tour_destination"),
    "external_joint_tour_destination": tour_destination("external_joint_tour_destination", external=True),
    "tour_mode_choice": mode("tour_mode_choice_simulate"),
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
