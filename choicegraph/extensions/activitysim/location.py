"""The location kind: school and workplace location, with ActivitySim's shadow pricing
when the spec asks for it (shadow_pricing.yaml, abm/tables/shadow_pricing.py).

Without shadow prices the kind is a plain destination choice, run as any model step runs.
With `method:` in the spec's shadow_pricing: block the choosers choose, then, up to
max_iterations - 1 times, the prices are updated from how many chose each zone and
the choosers choose again, until the fit is good enough. The block also
says what each zone should attract (supply:, per segment and zone, ActivitySim's
target) and which chooser column holds the segment (segment:). The three methods
balance it as balance: match does:

    shadow_pricing:
      method: simulation
      max_iterations: 10
      fail_threshold: 1
      segment: chooser.school_segment
      supply: where(chooser.school_segment == 3, dest.TOTENR_univ, dest.AGE0519)

The three methods of ActivitySim:

- ctramp: each zone's size term is multiplied by a factor, starting at 1, which
  becomes factor * (1 + (target / modelled - 1) * damping) each iteration (kept where
  no one chose the zone). The target is the size term, and the spec's size term must
  read log(1 + target) with coefficient 1, as ActivitySim's specs do: the factor
  then adds log(1 + factor * target) - log(1 + target) to the utility.
- daysim: a utility adjustment, starting at 0, moved by log(goal / modelled), where
  the goal is the target held within daysim_percent_tolerance and
  daysim_absolute_tolerance of what was modelled.
- simulation: zones whose share of the choices is above their share of the target
  close (an adjustment of -999, never reopened), and some of the choosers there
  choose again: each with chance 1 - target share / modelled share. Only they run
  again; segments with the same target count together. Micro mode only.

The adjustments go in the utilities of the model and of its sample model, and are
explained as the term shadow_price. The step's result carries the prices and the fit by
segment and zone (result.shadow), and a saved run keeps them in state/shadow_prices/.

ctramp and daysim compare each zone's count with its target scaled to the segment's
choosers (SCALE_SIZE_TABLE), so they fit a sample of households too; scale_targets: false
compares the targets as given. Every iteration uses the same draws, so the choices depend
on the prices and the utilities alone. They start from saved prices where there are any:

- in a loop's later iterations, the prices of the iteration before;
- else the prices of the run folder that the project's shadow_prices option names
  (LOAD_SAVED_SHADOW_PRICES);
- else, in a scenario's run (run --scenario, not --cold), the prices of its base run, for each
  zone whose target is the same in the scenario.

A segment or zone with no saved price starts as in a cold start. From saved prices at most
max_iterations_saved iterations run (max_iterations unless given).

The simulation method always starts afresh: its closed zones say where the last run's
choosers had to leave, not what a zone is worth, and most zones end closed.

`keep:` stores, on the choosers, a logsum of the spec's logsums: at the zone each one chose
(ActivitySim's MODE_CHOICE_LOGSUM_COLUMN_NAME), for later models to read:

    with: {keep: {workplace_modechoice_logsum: tour_mode_choice}}

`logsum_as:` stores the model's own logsum (the log of the sum over the zones of exp(utility) the chooser
faced; ActivitySim's DEST_CHOICE_LOGSUM_COLUMN_NAME) in a column of the choosers:

    with: {logsum_as: workplace_location_logsum}
"""

from __future__ import annotations

import dataclasses
import warnings
from pathlib import Path

import numpy as np
import polars as pl

from choicegraph.extend import (
    WORKING_COPIES,
    BoundModel,
    ChoiceResult,
    DataError,
    Kind,
    Layout,
    ShadowPrices,
    Solve,
    SpecError,
    expected,
    same_targets,
)

from . import settings

CLOSED = -999.0  # the simulation method's adjustment for a closed zone
METHODS = ("ctramp", "daysim", "simulation")  # ActivitySim's; the core's expected method runs here too
_SP = {
    "method": "ctramp",
    "max_iterations": 5,
    "max_iterations_saved": None,  # from saved prices; None: max_iterations
    "scale_targets": True,
    "size_threshold": 10,
    "target_threshold": 20,
    "percent_tolerance": 5,
    "fail_threshold": 10,
    "damping": 1.0,
    "daysim_absolute_tolerance": 50,
    "daysim_percent_tolerance": 10,
}
_AMOUNTS = (
    "size_threshold",
    "target_threshold",
    "percent_tolerance",
    "fail_threshold",
    "daysim_absolute_tolerance",
    "daysim_percent_tolerance",
)


def location(step, model, compiled):
    where = f"{model.name} (kind activitysim.location)"
    opts = step.options
    keep = opts.get("keep") or {}
    as_column = opts.get("logsum_as")
    if (keep or as_column) and step.mode != "micro":
        raise SpecError(f"{where}: keep: and logsum_as: store a value for each chooser, so they run in micro mode")
    prepared = step.prepare(model)
    final = _simulate(step, model, compiled, prepared, step.step.options.get("shadow_pricing"), where)
    values = {}
    if keep and len(final.keys):
        values = {column: _logsum_at(step, compiled, prepared, final, name) for column, name in keep.items()}
    if as_column and len(final.keys):  # ActivitySim's DEST_CHOICE_LOGSUM_COLUMN_NAME: the model's own logsum
        values[str(as_column)] = final.logsum
    if values:
        step.keep_columns(model, final.keys, values)
    return final


def shadow_term(method: str, values: np.ndarray, target: np.ndarray) -> np.ndarray:
    """The utility term a method's prices stand for (ctramp's are size factors)."""
    return np.log1p(values * target) - np.log1p(target) if method == "ctramp" else values


def call_inputs(call, shadow):
    """What a call on this step binds besides the spec: the prices the run settled on."""
    return expected.call_inputs(call, shadow, term=shadow_term)


def writes(model, options) -> list[str]:
    """The columns `keep:` and `logsum_as:` store on the choosers, for lint and the graph."""
    columns = [*(options.get("keep") or {}), *([str(options["logsum_as"])] if options.get("logsum_as") else [])]
    return [f"{model.choosers}.{c}" for c in columns]


def meets(model, options: dict) -> str | None:
    """Households meet in shadow pricing: each round adds up every chooser's zone."""
    return "shadow pricing" if "shadow_pricing" in options else None


def check(model, options) -> None:
    """The step's with: and how it finds shadow prices, for lint and before the step runs."""
    settings.takes(
        {k: v for k, v in options.items() if k != "shadow_pricing"}, ("keep", "logsum_as"), "keep: and logsum_as: only"
    )
    keep = options.get("keep") or {}
    if not isinstance(keep, dict):
        raise SpecError(
            f"with: keep: says which of the spec's logsums goes in which column, e.g. "
            f"{{workplace_modechoice_logsum: tour_mode_choice}}, not {keep!r}"
        )
    for name in keep.values():
        if name not in model.logsums:
            raise SpecError(f"with: keep: {name!r} is not one of the spec's logsums: {sorted(model.logsums)}")
    if "shadow_pricing" not in options:
        return
    given = options["shadow_pricing"] or {}
    if not isinstance(given, dict):
        raise SpecError("shadow_pricing: is a mapping, e.g. {method: simulation}")
    if model.shadow_pricing is None:
        raise SpecError("shadow_pricing: needs a shadow_pricing block (supply:, segment:) in the spec")
    if given.get("method") == expected.METHOD:  # the core's method, with the core's options
        Solve.parse(given, model.name)
        return
    if model.shadow_pricing.balance != "match":
        raise SpecError(
            f"shadow_pricing: ActivitySim's methods match each zone's share (balance: match); "
            f"balance: {model.shadow_pricing.balance} needs method: expected"
        )
    sp = {**_SP, **given}
    unknown = sorted(set(sp) - set(_SP))
    if unknown:
        raise SpecError(f"shadow_pricing: takes {sorted(_SP)}; unknown: {unknown}")
    if sp["method"] not in METHODS:
        raise SpecError(f"shadow_pricing: method is one of {(*METHODS, expected.METHOD)}, not {sp['method']!r}")
    damping = sp["damping"]
    if isinstance(damping, bool) or not isinstance(damping, int | float) or not 0 < damping <= 1:
        raise SpecError(f"shadow_pricing: damping is above 0 and at most 1, not {damping!r}")
    if not isinstance(sp["scale_targets"], bool):
        raise SpecError(f"shadow_pricing: scale_targets is true or false, not {sp['scale_targets']!r}")
    for key in ("max_iterations", "max_iterations_saved"):
        n = sp[key]
        if (isinstance(n, bool) or not isinstance(n, int) or n < 0) and not (n is None and _SP[key] is None):
            raise SpecError(f"shadow_pricing: {key} is a whole number, 0 or more, not {n!r}")
    for key in _AMOUNTS:
        x = sp[key]
        if isinstance(x, bool) or not isinstance(x, int | float) or not x >= 0:
            raise SpecError(f"shadow_pricing: {key} is a number, 0 or more, not {x!r}")


KIND = Kind(run=location, writes=writes, plain=True, call_inputs=call_inputs, meets=meets, check=check)


def _logsum_at(step, compiled, prepared, final: ChoiceResult, name: str) -> np.ndarray:
    """Sub-model `name`'s logsum for each chooser at the zone it chose."""
    key, to = step.project.declarations.entities[compiled.spec.choosers].key, compiled.submodels[name].spec.od["dest"]
    chosen = pl.DataFrame({key: final.keys, to.name: final.options})
    rows = chosen.select(key).join(prepared.rows, on=key, how="left", maintain_order="left")
    # a chooser's logsum is one row of the sub-model's alternatives and its terms: in chunks of the step's chunk_mb
    per_row = 8 * len(compiled.submodels[name].spec.alternative_names) * (2 * WORKING_COPIES)
    return np.concatenate(
        [
            BoundModel(compiled, data, part, build=False)._submodel_logsum(name, False)
            for part, data in prepared.with_rows(rows).row_chunks(per_row, replace=chosen)
        ]
    )


def _simulate(step, model, compiled, prepared, solve: dict | None, where) -> ChoiceResult:
    """solve: how the spec's shadow prices are found; None for a run without them."""
    zones = model.alternatives_from
    if solve is None:
        return _choose(compiled, prepared, zones)
    if solve["method"] == expected.METHOD:  # the core's method, with the core's options
        return expected.solve(step, model, compiled, Solve.parse(solve, model.name), prepared)
    sp = {**_SP, **solve}
    if sp["method"] == "simulation" and step.mode != "micro":
        raise SpecError(f"{where}: the simulation method chooses again for some choosers, so it runs in micro mode")
    return _ShadowPricing(step, compiled, prepared, zones, sp).run()


def _choose(compiled, prepared, zones, *, shadow=None, stream=None) -> ChoiceResult:
    """The model on the prepared rows, as a plain destination step runs it."""
    return prepared.run(compiled, entity=zones, shadow=shadow, stream=stream)


class _ShadowPricing:
    def __init__(self, step, compiled, prepared, zones, sp):
        self.step, self.compiled, self.prepared, self.zones, self.sp = step, compiled, prepared, zones, sp
        self.method = sp["method"]
        self.key = step.project.declarations.entities[compiled.spec.choosers].key
        ids, labels, targets, bound = self._scan()
        self.segment_ids, self.segment_labels = ids, labels  # each kept chooser's segment, by key
        self.team = step.project._team
        # in a run split across workers every worker has the same segments and targets: a worker with
        # no chooser of a segment has zeros for its target, and the others have the target itself
        self.segments = tuple(sorted(set().union(*self.team.gather("shadow segments", set(labels.tolist())))))
        self.zone_ids = np.asarray(bound.alt_ids)
        self.target = np.zeros((len(self.segments), len(self.zone_ids)))  # (segments, zones), as given
        for i, segment in enumerate(self.segments):
            if segment in targets:
                self.target[i] = targets[segment]
        if not self.team.alone:
            self.target = np.max(self.team.gather("shadow targets", self.target), axis=0)
        # ctramp: size factors, else utility adjustments
        self.values = np.full(self.target.shape, 1.0 if self.method == "ctramp" else 0.0)
        self.history: list[dict] = []
        self.iterations = int(sp["max_iterations"])
        saved = self._saved()
        if saved is not None:
            self._start_from(saved)
            if sp["max_iterations_saved"] is not None:
                self.iterations = int(sp["max_iterations_saved"])

    def _scan(self):
        """Each kept chooser's shadow price segment and each segment's target, one chunk of choosers at a
        time: (keys sorted, their segments, target by segment, a bound model for the zones)."""
        compiled = self.compiled
        keys, labels, targets, bound = [], [], {}, None
        for choosers, data in self.prepared.row_chunks(1024):
            kept = choosers.filter(pl.Series(compiled.keeps(data, choosers)))
            bound = BoundModel(compiled, data, kept, build=False)
            part = bound.shadow_segments().astype(str)
            keys.append(np.asarray(bound.ids, np.int64))
            labels.append(part)
            new = tuple(dict.fromkeys(part.tolist()) - targets.keys())
            if new:
                for segment, row in zip(new, bound.shadow_supply_rows(new), strict=True):
                    targets[segment] = row
        ids, text = np.concatenate(keys), np.concatenate(labels)
        order = np.argsort(ids)
        return ids[order], text[order], targets, bound

    # ---- saved prices ----------------------------------------------------
    def _saved(self) -> pl.DataFrame | None:
        """The prices to start from: the loop's iteration before, else the run folder that
        the shadow_prices option names, else (a scenario's run) the base run's."""
        step, name = self.step, self.compiled.spec.name
        folder = step.project.options.get("shadow_prices")
        if self.method == "simulation":
            if folder:
                warnings.warn(f"{name}: the simulation method starts afresh and does not read {folder}", stacklevel=2)
            return None
        before = step.iteration_before(name)
        if before is not None:
            return before.shadow
        if not folder:
            return self._base_prices()
        path = Layout.of(step.project.decl.root / Path(folder)).shadow / f"{name}.parquet"
        if not path.exists():
            raise DataError(f"{name}: the shadow_prices option names {folder}, which has no {path}")
        saved = pl.read_parquet(path)
        methods = saved["method"].unique().to_list()
        if methods and methods != [self.method]:
            raise DataError(f"{name}: {path} holds prices of the method {methods[0]}, and this step uses {self.method}")
        return saved

    def _base_prices(self) -> pl.DataFrame | None:
        """A scenario's run: the base run's prices of this model and method (core.warm.base_prices), for the
        zones whose target is the same in the scenario; the rest start afresh."""
        base = getattr(self.step.project, "_warm_prices", None)
        path = None if base is None else Path(base) / f"{self.compiled.spec.name}.parquet"
        if path is None or not path.exists():
            return None
        saved = pl.read_parquet(path)
        if saved["method"].unique().to_list() != [self.method]:  # the base solved it another way: start afresh
            return None
        scaled = bool(self.sp["scale_targets"])
        return same_targets(saved, self.segments, self.zone_ids, self.target, scaled=scaled)

    def _start_from(self, saved: pl.DataFrame) -> None:
        seg = {s: i for i, s in enumerate(self.segments)}
        pos = {int(z): j for j, z in enumerate(self.zone_ids.tolist())}
        for s, z, v in saved.select("segment", "zone", "value").iter_rows():
            if s in seg and z in pos:
                self.values[seg[s], pos[z]] = v

    # ---- the loop --------------------------------------------------------
    def run(self) -> ChoiceResult:
        name = self.compiled.spec.name
        final = _choose(self.compiled, self.prepared, self.zones, shadow=self._prices())
        for i in range(2, self.iterations + 1):
            modelled = self._modelled(final)
            if self._converged(modelled, i - 1):
                break
            again = self._update(final, modelled, i)
            if again is None:  # everyone chooses again, on the same draws
                final = _choose(self.compiled, self.prepared, self.zones, shadow=self._prices())
            elif self.team.sum("shadow: choosers to move", len(again)):
                if again:  # this worker's share of them
                    res = _choose(
                        self.compiled,
                        self.prepared.only(again),
                        self.zones,
                        shadow=self._prices(),
                        stream=f"{name}_{i}",
                    )
                    final = merge_results(final, res)
            else:  # the simulation method has no one left to move
                break
        else:
            self._converged(self._modelled(final), self.iterations)
        self.step.record_shadow(
            name,
            self.method,
            [
                {
                    "round": h["iteration"],
                    "zones_off": h["zones_failing"],
                    "worst_gap": h["worst_gap"],
                    "converged": h["converged"],
                }
                for h in self.history
            ],
        )
        return dataclasses.replace(final, shadow=self._frame(self._modelled(final)))

    def _prices(self) -> ShadowPrices:
        """The adjustments as utility terms, for the engine."""
        return ShadowPrices(self.zone_ids, self.segments, shadow_term(self.method, self.values, self.target))

    def _modelled(self, result: ChoiceResult) -> np.ndarray:
        """Choices by segment and zone (weights in fractional mode)."""
        seg = {s: i for i, s in enumerate(self.segments)}
        pos = {int(z): j for j, z in enumerate(self.zone_ids.tolist())}
        out = np.zeros(self.target.shape)
        rows = np.array([seg[s] for s in self._segment_of(result.keys).tolist()], np.int64)
        cols = np.array([pos[int(z)] for z in result.options.tolist()], np.int64)
        np.add.at(out, (rows, cols), np.asarray(result.weight, float))
        return self.team.sum("shadow: modelled", out)  # every worker's choosers

    def _segment_of(self, keys: np.ndarray) -> np.ndarray:
        """The shadow price segment of each of these choosers."""
        return self.segment_labels[np.searchsorted(self.segment_ids, keys)]

    def _goal(self, modelled: np.ndarray) -> np.ndarray:
        """What each zone should attract: the target, scaled to each segment's choosers
        unless the step says not to. The size term keeps the target as given."""
        if self.method == "simulation" or not self.sp["scale_targets"]:
            return self.target
        have, want = modelled.sum(axis=1, keepdims=True), self.target.sum(axis=1, keepdims=True)
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where((have > 0) & (want > 0), self.target * have / want, self.target)

    # ---- convergence (check_fit) -------------------------------------------
    def _converged(self, modelled: np.ndarray, iteration: int) -> bool:
        D, M = self._goal(modelled), modelled
        tol = float(self.sp["percent_tolerance"]) / 100.0
        S, Z = D.shape
        if self.method != "simulation":
            with np.errstate(divide="ignore", invalid="ignore"):
                rel = np.abs(D - M) / M
            rel = np.where(D >= float(self.sp["size_threshold"]), rel, 0.0)
            gap = float(np.nan_to_num(rel, nan=0.0, posinf=np.inf).max(initial=0.0))
            rel = np.where(rel > tol, rel, 0.0)  # nan (0 / 0) passes, as in ActivitySim
            fails = int((rel > 0).sum())
            max_fail = float(self.sp["fail_threshold"]) / 100.0 * S * Z
            ok = fails <= max_fail
        else:
            rel = np.full((S, Z), np.nan)
            for s in range(S):
                d, m = D[s], self._together(M, s)
                with np.errstate(divide="ignore", invalid="ignore"):
                    r = (d / d.sum()) / (m / m.sum())
                    r = np.where((d <= float(self.sp["target_threshold"])) | (np.abs(1 - r) < tol), 0.0, r)
                rel[s] = r
            # the worst segment of each zone; with no choosers there are no segments
            worst = np.nan_to_num(rel).max(axis=0, initial=0.0)
            fails = int((worst > 0).sum())
            off = np.nan_to_num(rel) > 0
            gap = float(np.abs(1 - rel[off]).max(initial=0.0))  # how far the worst share is from its target's
            ok = fails <= np.ceil(float(self.sp["fail_threshold"]) / 100.0 * Z)
        self.history.append({"iteration": iteration, "zones_failing": fails, "worst_gap": gap, "converged": bool(ok)})
        return bool(ok)

    def _together(self, M: np.ndarray, s: int) -> np.ndarray:
        """Segment s's choices, with those of the segments that share its target."""
        same = [t for t in range(len(self.segments)) if np.array_equal(self.target[t], self.target[s])]
        return M[same].sum(axis=0)

    # ---- the update (update_shadow_prices) ---------------------------------
    def _update(self, final: ChoiceResult, modelled: np.ndarray, i: int):
        """New prices; the keys of the choosers who choose again (None: all of them)."""
        D, M = self._goal(modelled), modelled
        if self.method == "ctramp":
            d = float(self.sp["damping"])
            with np.errstate(divide="ignore", invalid="ignore"):
                new = self.values * (1 + (D / M - 1) * d)
            self.values = np.where(M > 0, new, self.values)
            return None
        if self.method == "daysim":
            pct = float(self.sp["daysim_percent_tolerance"]) / 100.0
            ab = float(self.sp["daysim_absolute_tolerance"])
            goal = np.where(
                M > D,
                np.minimum(M, np.minimum(D * (1 + pct), D + ab)),
                np.maximum(M, np.maximum(D * (1 - pct), D - ab)),
            )
            self.values = self.values + np.log(np.maximum(goal, 0.01) / np.maximum(M, 1))
            return None
        return self._resample(final, M, i)

    def _resample(self, final: ChoiceResult, M: np.ndarray, i: int) -> list:
        tol = float(self.sp["percent_tolerance"]) / 100.0
        pos = {int(z): j for j, z in enumerate(self.zone_ids.tolist())}
        at = np.array([pos[int(z)] for z in final.options.tolist()], np.int64)  # each chooser's zone, as a column
        of = self._segment_of(final.keys)
        again: list = []
        stream = self.step.project.streams.step(f"{self.compiled.spec.name}.shadow_{i}")
        for s, seg in enumerate(self.segments):
            d, m = self.target[s], self._together(M, s)
            with np.errstate(divide="ignore", invalid="ignore"):
                ratio = (d / d.sum()) / (m / m.sum())
            ratio = np.where(np.isfinite(ratio), ratio, 0.0)
            new = np.where(ratio <= 1 + tol, CLOSED, 0.0)
            self.values[s] = np.where(self.values[s] == CLOSED, CLOSED, new)
            if (self.values[s] == CLOSED).all():  # no open zone left for the segment
                continue
            rate = 1 - ratio
            movable = (self.values[s] == CLOSED) & (rate > tol) & ~(d <= float(self.sp["target_threshold"]))
            mine = (of == seg) & movable[at]
            if not mine.any():
                continue
            ids = final.keys[mine].astype(np.int64)
            u = stream.uniform(ids)[:, 0]
            r = rate[at[mine]]
            again += ids[u >= 1 - r].tolist()
        return again

    def _frame(self, modelled: np.ndarray) -> pl.DataFrame:
        """The prices and the fit, by segment and zone."""
        S, Z = self.values.shape
        last = self.history[-1] if self.history else {"iteration": 1, "converged": False}
        return pl.DataFrame(
            {
                "segment": np.repeat(np.asarray(self.segments, dtype=object), Z).astype(str),
                "zone": np.tile(self.zone_ids, S),
                "method": np.full(S * Z, self.method),
                "target": self._goal(modelled).ravel(),
                "modelled": modelled.ravel(),
                "value": self.values.ravel(),
                "iterations": np.full(S * Z, last["iteration"]),
                "converged": np.full(S * Z, last["converged"]),
            }
        )


def merge_results(final: ChoiceResult, again: ChoiceResult) -> ChoiceResult:
    """final with the rows of the choosers who chose again taken from again.
    Everything else final carries (alternatives, capacity, alt_ids, groups, shadow) stays."""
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
    return dataclasses.replace(final, options=options, prob=prob, logsum=logsum, reasons=reasons, margin=margin)
