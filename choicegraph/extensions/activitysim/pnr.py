"""The mode kind: tour mode choice, with park and ride lot capacity when the step asks
for it (ActivitySim's tour_mode_choice with park_and_ride_lot_choice's
ITERATE_WITH_TOUR_MODE_CHOICE).

Without with: the kind is a plain choice, run as any model step runs. With
`with: {pnr: ...}` the tours choose a mode, then, up to max_iterations - 1 times:

1. Each lot counts the tours that just chose a park and ride mode (`modes`) through
   it. A lot is full once that count reaches `tolerance` of its capacity: the zones
   column `spaces` times `sample_rate` (the share of households the run sampled, unless
   the step gives its own), rounded up.
2. Some tours at full lots give up their lot: at each lot over capacity, as many as
   it is over, latest start first (`resample: latest`); or each with chance
   (count - capacity) / count (`resample: random`). Their lots count them no more.
3. Those tours choose a lot again with the project's park_and_ride_lot_choice spec,
   reading the zones column `full` as 1 at the full lots (the project gives it as 0,
   for the first choice; the spec makes a full lot unavailable). When every lot with
   spaces is full they get none.
4. They choose a mode again, through the new lot (the mode spec makes the park and
   ride modes unavailable to a tour with no lot).

It stops early when no tour gives up its lot. Each tour's last lot goes in the tours'
lot link (park_and_ride_lot_choice's link:), its last mode in the step's as:. The lot
reruns are logged as park_and_ride_lot_choice_1, _2 and so on; each rerun draws from
its own stream, so a tour that chooses again can choose otherwise. With method: eet a
rerun keeps the model's one stream instead: the tour keeps its error terms, so it takes
the best lot that is left and changes mode only if the new lot makes another mode best.

    - use: activitysim.tour_mode_choice
      spec: models/tour_mode_choice.yaml
      with: {pnr: {modes: [DRIVE_TRN_PNR], spaces: pnr_spaces, full: pnr_lot_full}}
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.core.choice import ChoiceResult, run_named
from choicegraph.core.extensions import extension_model
from choicegraph.spec import SpecError

LOT_MODEL = "activitysim.park_and_ride_lot_choice"
_PNR = {
    "modes": None,
    "spaces": None,
    "full": None,
    "max_iterations": 5,
    "tolerance": 0.95,
    "resample": "latest",
    "sample_rate": None,  # the run's own: the share of households it sampled
}


def mode(step, model, compiled):
    where = f"{model.name} (kind activitysim.mode)"
    opts = step.step.options.get("with") or {}
    if set(opts) - {"pnr"}:
        raise SpecError(f"{where}: with: takes pnr: (park and ride lot capacity) only")
    choosers = step.choosers(model)
    if "pnr" not in opts:
        return _choose(step, compiled, choosers)
    pnr = {**_PNR, **(opts["pnr"] or {})}
    unknown = sorted(set(pnr) - set(_PNR))
    if unknown or not (pnr["modes"] and pnr["spaces"] and pnr["full"]):
        raise SpecError(
            f"{where}: pnr: needs modes, spaces and full, and takes max_iterations, tolerance, "
            f"resample and sample_rate" + (f"; unknown: {unknown}" if unknown else "")
        )
    if pnr["resample"] not in ("latest", "random"):
        raise SpecError(f"{where}: pnr.resample is latest or random, not {pnr['resample']!r}")
    if step.mode != "micro":
        raise SpecError(f"{where}: lot capacity counts each tour at one lot, so it runs in micro mode only")
    return _Capacity(step, model, compiled, choosers, pnr, where).run()


def _choose(step, compiled, choosers, *, table=None, entity=None, name=None) -> ChoiceResult:
    """run_named as a plain model step runs it; with name, drawn from that stream. With
    error terms the model keeps its one stream, so a tour that chooses again keeps its
    errors and takes the best lot that is left."""
    data = step.snapshot.context(compiled.spec.choosers, choosers=choosers, table=table or step.table)
    return run_named(
        compiled,
        data,
        choosers,
        year=step.year,
        streams=step.project.streams,
        kind=step.mode,
        entity=entity,
        stream=name,
    )


def writes(model, options) -> dict[str, list[str]]:
    """The tours' lot, when full lots send tours to another, for lint and the graph."""
    return {model.choosers: [extension_model(LOT_MODEL)["link"]]} if "pnr" in options else {}


def reads(model, options) -> dict[str, list[str]]:
    if "pnr" not in options:
        return {}
    return {model.choosers: [extension_model(LOT_MODEL)["link"], "start"], "zones": [options["pnr"]["spaces"]]}


mode.writes, mode.reads = writes, reads  # type: ignore[attr-defined]  # function attributes, read by core.graph via getattr


class _Capacity:
    def __init__(self, step, model, compiled, choosers, pnr, where):
        self.step, self.model, self.compiled, self.choosers, self.pnr = step, model, compiled, choosers, pnr
        decl = step.project.declarations
        lots = [s for s in decl.packages[step.step.package].steps if s.options.get("use") == LOT_MODEL]
        if len(lots) != 1:
            raise SpecError(f"{where}: pnr: reruns the package's {LOT_MODEL} step; the package has {len(lots)}")
        self.lot_model, self.lot_compiled = step.project.compiled(lots[0])
        self.zones = self.lot_model.alternatives_from
        self.link = decl.link(model.choosers, lots[0].options["link"])
        self.key = decl.entities[model.choosers].key
        if "start" not in choosers.columns:
            raise SpecError(f"{where}: pnr: needs the tours' start, to know which tours came last")
        zones = step.table(self.zones)
        self.zkey = decl.entities[self.zones].key
        for col in (pnr["spaces"], pnr["full"]):
            if col not in zones.columns:
                raise SpecError(f"{where}: pnr: names {col!r}, which is not a {self.zones} column")
        spaces = zones[pnr["spaces"]].fill_null(0).cast(pl.Float64).to_numpy()
        self.zone_ids = zones[self.zkey].to_numpy().astype(np.int64)
        given = pnr["sample_rate"]
        rate = step.project.sample_rate(model.choosers) if given is None else float(given)
        self.capacity = np.ceil(np.clip(np.nan_to_num(spaces), 0, None) * rate).astype(np.int64)
        self.occupancy = np.zeros(len(self.zone_ids), np.int64)
        self.modes = [str(m) for m in pnr["modes"]]

    def run(self) -> ChoiceResult:
        name = self.model.name
        result = final = _choose(self.step, self.compiled, self.choosers)
        lots = self._lots(self.choosers)
        for i in range(1, int(self.pnr["max_iterations"])):
            parked = self._parked(result, lots)
            self.occupancy += self._count(parked["lot"])
            full = (self.capacity > 0) & (self.occupancy >= np.ceil(self.capacity * float(self.pnr["tolerance"])))
            again = self._give_up(parked, full, i)
            if not again.height:
                break
            self.occupancy -= self._count(again["lot"])
            lots = lots.update(self._choose_lots(again[self.key], full, i), on=self.key, include_nulls=True)
            tours = (
                self.choosers.filter(pl.col(self.key).is_in(again[self.key].implode()))
                .drop(self.link.name)
                .join(lots, on=self.key, how="left", maintain_order="left")
            )
            result = _choose(self.step, self.compiled, tours, name=f"{name}_{i}")
            final = _merge(final, result)
        self._write(lots)
        return final

    def _lots(self, df: pl.DataFrame) -> pl.DataFrame:
        return df.select(self.key, pl.col(self.link.name).cast(pl.Int64))

    def _parked(self, result: ChoiceResult, lots: pl.DataFrame) -> pl.DataFrame:
        """The tours that just chose a park and ride mode through a lot: key, lot, start."""
        assert result.labels is not None
        chose = pl.Series(result.labels, dtype=pl.String).gather(result.options).is_in(self.modes)
        return (
            pl.DataFrame({self.key: result.keys.astype(np.int64)})
            .filter(chose)
            .join(lots.rename({self.link.name: "lot"}), on=self.key, how="left")
            .join(self.choosers.select(self.key, "start"), on=self.key, how="left")
            .filter(pl.col("lot").is_not_null())
        )

    def _count(self, lots: pl.Series) -> np.ndarray:
        order = np.argsort(self.zone_ids)
        pos = order[np.searchsorted(self.zone_ids, lots.to_numpy().astype(np.int64), sorter=order)]
        return np.bincount(pos, minlength=len(self.zone_ids))

    def _give_up(self, parked: pl.DataFrame, full: np.ndarray, i: int) -> pl.DataFrame:
        """key, lot: the tours at full lots that choose a lot again."""
        state = pl.DataFrame({"lot": self.zone_ids, "over": self.occupancy - self.capacity, "count": self.occupancy})
        at_full = parked.filter(pl.col("lot").is_in(pl.Series(self.zone_ids[full]).implode())).join(
            state, on="lot", how="left"
        )
        if self.pnr["resample"] == "latest":
            ranked = at_full.sort(["lot", "start", self.key], descending=[False, True, False]).with_columns(
                pl.int_range(1, pl.len() + 1).over("lot").alias("rank")
            )
            return ranked.filter(pl.col("rank") <= pl.col("over")).select(self.key, "lot")
        rate = (pl.col("over") / pl.col("count")).clip(0, 1).fill_nan(0)
        at_full = at_full.with_columns(rate.alias("rate"))
        stream = self.step.project.streams.step(f"{self.lot_model.name}.resample_{i}@{self.step.year}")
        u = stream.uniform(at_full[self.key].to_numpy().astype(np.int64))[:, 0]
        return at_full.filter(pl.Series(u >= 1 - at_full["rate"].to_numpy())).select(self.key, "lot")

    def _choose_lots(self, keys: pl.Series, full: np.ndarray, i: int) -> pl.DataFrame:
        """key, lot: each tour's new lot, chosen with the full lots flagged; none for
        every tour when every lot with spaces is full."""
        if full[self.capacity > 0].all():
            return pl.DataFrame({self.key: keys, self.link.name: None}, schema=self._lots(self.choosers).schema)
        step, flag = self.step, self.pnr["full"]
        zones = step.table(self.zones).with_columns(
            pl.col(self.zkey).is_in(pl.Series(self.zone_ids[full]).implode()).cast(pl.Int64).alias(flag)
        )
        tours = step.choosers(self.lot_model).filter(pl.col(self.key).is_in(keys.implode()))
        name = f"{self.lot_model.name}_{i}"
        res = _choose(
            step,
            self.lot_compiled,
            tours,
            table=lambda e: zones if e == self.zones else step.table(e),
            entity=self.zones,
            name=name,
        )
        step.log.record(
            run=step.project.run_id,
            year=step.year,
            model=name,
            chooser=res.chooser,
            keys=res.keys,
            options=res.options,
            prob=res.prob,
            logsum=res.logsum,
            weight=res.weight,
            labels=res.labels,
            alternatives=res.alternatives,
            kind=res.kind,
            reasons=res.reasons,
            margin=res.margin,
        )
        chosen = pl.DataFrame({self.key: res.keys.astype(np.int64), self.link.name: res.options.astype(np.int64)})
        return pl.DataFrame({self.key: keys.cast(pl.Int64)}).join(chosen, on=self.key, how="left")

    def _write(self, lots: pl.DataFrame) -> None:
        """The tours' lot link, for the tours whose lot changed."""
        was = self._lots(self.choosers).rename({self.link.name: "was"})
        moved = lots.join(was, on=self.key).filter(pl.col(self.link.name).ne_missing(pl.col("was")))
        has = moved.filter(pl.col(self.link.name).is_not_null())
        world, year = self.step.world, self.step.year
        if has.height:
            world.link(self.link.id, has[self.key].to_numpy(), has[self.link.name].to_numpy(), year)
        none = moved.filter(pl.col(self.link.name).is_null())[self.key]
        if none.len():
            world.unlink(self.link.id, none.to_numpy(), year)


def _merge(final: ChoiceResult, again: ChoiceResult) -> ChoiceResult:
    """final with the rows of the tours that chose again taken from again."""
    pos = {int(k): r for r, k in enumerate(final.keys)}
    rows = np.array([pos[int(k)] for k in again.keys], np.int64)
    options, prob, logsum = final.options.copy(), final.prob.copy(), final.logsum.copy()
    options[rows], prob[rows], logsum[rows] = again.options, again.prob, again.logsum
    reasons = final.reasons
    if reasons is not None and again.reasons is not None:
        kept = reasons.filter(~pl.col("key").is_in(pl.Series(again.keys).implode()))
        reasons = pl.concat([kept, again.reasons], how="vertical_relaxed")
    margin = final.margin
    if margin is not None and again.margin is not None:  # method: eet
        margin = margin.copy()
        margin[rows] = again.margin
    return ChoiceResult(
        final.model,
        final.chooser,
        final.keys,
        options,
        prob,
        logsum,
        final.weight,
        final.kind,
        labels=final.labels,
        reasons=reasons,
        margin=margin,
    )
