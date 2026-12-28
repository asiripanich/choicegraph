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

    # models/tour_mode_choice.yaml
    with: {pnr: {modes: [DRIVE_TRN_PNR], spaces: pnr_spaces, full: pnr_lot_full}}
"""

from __future__ import annotations

import numpy as np
import polars as pl

from choicegraph.extend import ChoiceResult, Kind, SpecError, extension_model, positions
from choicegraph.extensions.activitysim.location import merge_results

from . import household_cars, settings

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


def options(model, given, decl) -> dict:
    settings.takes(given, ("pnr", "cars"), "pnr: (park and ride lot capacity) and cars: (the household's cars, shared)")
    if "cars" in given:
        return {"cars": household_cars.options(given["cars"], model)}
    if "pnr" not in given:
        return {}
    lots = given["pnr"] or {}
    if not isinstance(lots, dict):
        raise SpecError(f"with: pnr: maps modes, spaces and full to their values, not {lots!r}")
    unknown = sorted(set(lots) - set(_PNR))
    pnr = {**_PNR, **lots}
    if unknown or not (pnr["modes"] and pnr["spaces"] and pnr["full"]):
        raise SpecError(
            "pnr: needs modes, spaces and full, and takes max_iterations, tolerance, "
            "resample and sample_rate" + (f"; unknown: {unknown}" if unknown else "")
        )
    for key in ("spaces", "full"):
        settings.name(f"pnr: {key}:", pnr[key])
    modes, have = pnr["modes"], list(model.alternative_names)
    if not isinstance(modes, list):
        raise SpecError(f"pnr: modes: lists the park and ride modes, such as [{modes}], not {modes!r}")
    for wrong in settings.not_among("pnr: modes:", modes, have, "one of the model's alternatives"):
        raise SpecError(wrong)  # its tours would fill no lot
    if pnr["resample"] not in ("latest", "random"):
        raise SpecError(f"pnr.resample is latest or random, not {pnr['resample']!r}")
    for name in ("max_iterations", "tolerance", *(["sample_rate"] if pnr["sample_rate"] is not None else [])):
        if isinstance(pnr[name], bool) or not isinstance(pnr[name], int | float):
            raise SpecError(f"pnr.{name} is a number, not {pnr[name]!r}")
    return {"pnr": pnr}


def mode(step, model, compiled):
    where = f"{model.name} (kind activitysim.mode)"
    opts = step.options
    prepared = step.prepare(model)
    if "cars" in opts:
        return household_cars.share(step, model, compiled, prepared, opts["cars"])
    if "pnr" not in opts:
        return prepared.run(compiled)
    return _Capacity(step, model, compiled, prepared, opts["pnr"], where).run()


def writes(model, options) -> list[str]:
    """The tours' lot, when full lots send tours to another, for lint and the graph."""
    if "cars" in options:
        return [f"{model.choosers}.{c}" for c in (household_cars.AVAILABLE, household_cars.CAR)]
    return [f"{model.choosers}.{extension_model(LOT_MODEL)['link']}"] if "pnr" in options else []


def reads(model, options) -> list[str]:
    if "cars" in options:
        return [
            f"{model.choosers}.start",
            f"{model.choosers}.end",
            f"{model.choosers}.person",
            "persons.household",
            f"households.{options['cars']['owned']}",
        ]
    if "pnr" not in options:
        return []
    lots = options["pnr"]
    choosers = (f"{model.choosers}.{c}" for c in (extension_model(LOT_MODEL)["link"], "start"))
    return [*choosers, f"zones.{lots['spaces']}", f"zones.{lots['full']}"]


def call_inputs(call, shadow) -> dict:
    """A call computes utilities for the tours' mode choice on the tables as they stand: the lots the tables
    hold (a finished run's are the last ones), and not the rounds of lot capacity."""
    if "pnr" in (call.step.options.get("with") or {}):
        call.note(
            f"{call.spec.name} has park and ride lot capacity; the call computes utilities for the mode choice "
            f"with each tour's lot as the tables hold it, not the rounds that moved tours off full lots"
        )
    return {}


def meets(model, options: dict) -> str | None:
    """Households meet at a park and ride lot's capacity."""
    return "park and ride lot capacity" if "pnr" in options else None


def micro(model, options) -> str:
    return "lot capacity counts each tour at one lot" if "pnr" in options else ""


KIND = Kind(
    run=mode, options=options, writes=writes, reads=reads, plain=True, call_inputs=call_inputs, meets=meets, micro=micro
)


class _Capacity:
    def __init__(self, step, model, compiled, prepared, pnr, where):
        self.step, self.model, self.compiled, self.prepared, self.pnr = step, model, compiled, prepared, pnr
        choosers = prepared.rows
        decl = step.declarations
        lots = [s for s in decl.packages[step.step.package].steps if s.options.get("use") == LOT_MODEL]
        if len(lots) != 1:
            raise SpecError(f"{where}: pnr: reruns the package's {LOT_MODEL} step; the package has {len(lots)}")
        # its tables have the columns that the lots' spec reads, and this step's those of the mode choice
        self.lots, self.lot_model, self.lot_compiled = step.other_step(f"{lots[0].package}.{lots[0].label}")
        self.zones = self.lot_model.alternatives_from
        self.link = decl.link(model.choosers, lots[0].options["link"])
        self.key = decl.entities[model.choosers].key
        if "start" not in choosers.columns:
            raise SpecError(f"{where}: pnr: needs the tours' start, to know which tours came last")
        self.start = choosers.select(self.key, "start")  # which tours came last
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
        rows = self.prepared.rows
        result = final = self.prepared.run(self.compiled)
        self.first = lots = self._lots(rows)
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
                rows.filter(pl.col(self.key).is_in(again[self.key].implode()))
                .drop(self.link.name)
                .join(lots, on=self.key, how="left", maintain_order="left")
            )
            result = self.prepared.with_rows(tours).run(self.compiled, stream=f"{name}_{i}")
            final = merge_results(final, result)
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
            .join(self.start, on=self.key, how="left")
            .filter(pl.col("lot").is_not_null())
        )

    def _count(self, lots: pl.Series) -> np.ndarray:
        return np.bincount(positions(self.zone_ids, lots.to_numpy()), minlength=len(self.zone_ids))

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
        stream = self.step.streams.step(f"{self.lot_model.name}.resample_{i}")
        u = stream.uniform(at_full[self.key].to_numpy().astype(np.int64))[:, 0]
        return at_full.filter(pl.Series(u >= 1 - at_full["rate"].to_numpy())).select(self.key, "lot")

    def _choose_lots(self, keys: pl.Series, full: np.ndarray, i: int) -> pl.DataFrame:
        """key, lot: each tour's new lot, chosen with the full lots flagged; none for
        every tour when every lot with spaces is full."""
        if full[self.capacity > 0].all():
            return pl.DataFrame({self.key: keys, self.link.name: None}, schema=self.first.schema)
        step, flag = self.step, self.pnr["full"]
        zones = self.lots.table(self.zones).with_columns(
            pl.col(self.zkey).is_in(pl.Series(self.zone_ids[full]).implode()).cast(pl.Int64).alias(flag)
        )
        name = f"{self.lot_model.name}_{i}"
        tours = self.lots.table(self.lot_model.choosers).filter(pl.col(self.key).is_in(keys.implode()))
        res = step.run(
            self.lot_model,
            self.lot_compiled,
            tours,
            table=lambda e: zones if e == self.zones else self.lots.table(e),
            stream=name,
        )
        step.record(res, name)
        chosen = pl.DataFrame({self.key: res.keys.astype(np.int64), self.link.name: res.options.astype(np.int64)})
        return pl.DataFrame({self.key: keys.cast(pl.Int64)}).join(chosen, on=self.key, how="left")

    def _write(self, lots: pl.DataFrame) -> None:
        """The tours' lot link, for the tours whose lot changed."""
        was = self.first.rename({self.link.name: "was"})
        moved = lots.join(was, on=self.key).filter(pl.col(self.link.name).ne_missing(pl.col("was")))
        has = moved.filter(pl.col(self.link.name).is_not_null())
        world = self.step.world
        if has.height:
            world.link(self.link.id, has[self.key].to_numpy(), has[self.link.name].to_numpy())
        none = moved.filter(pl.col(self.link.name).is_null())[self.key]
        if none.len():
            world.unlink(self.link.id, none.to_numpy())
