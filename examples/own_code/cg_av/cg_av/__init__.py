"""cg_av: an extension for choicegraph with one model kind, `av.target_share`.

A choice that must come out with a given share, such as the share of households that own an autonomous
vehicle (SANDAG ABM3's av_ownership). ActivitySim reaches the share by running the model again and again, moving
one coefficient each time. This kind does the same work once: it computes the utilities, solves for the
coefficient that makes the *expected* share equal the target, and then chooses a single time, with the run's own
draws.

A project's step names the kind and its settings:

    - model: models/av_ownership.yaml
      kind: av.target_share
      as: {av_ownership: owns_av}
      with: {target: 0.10, constant: coef_av_target_share, tolerance: 0.001}

`target` is the share of the choosers that choose the spec's first alternative. `constant` is the coefficient the
spec adds to that alternative alone (one row of its coefficients file, with a value under the first alternative's
column); the kind moves it. `tolerance` is how close the expected share (the sum of the probabilities) is solved to
the target. The share that comes out is the expected one plus the noise of drawing: about the square root of
p(1 - p) / n.

Households meet in this step (its share is of all of them), so a run in blocks runs it in the shared phase.
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import polars as pl

from choicegraph.core.choice import ChoiceResult
from choicegraph.core.extensions import Kind
from choicegraph.spec import SpecError

__all__ = ["KINDS", "solve_shift"]

logger = logging.getLogger("choicegraph.run")

WITH = {"target": None, "constant": None, "tolerance": 0.001}
ALTERNATIVE = "alt"  # the coefficient table's column that names the alternative of a cell


def _options(model: Any, given: dict[str, Any] | None) -> dict[str, Any]:
    """The step's `with:` checked: target (0 to 1), constant (a coefficient of the spec) and tolerance."""
    where = f"{model.name} (kind av.target_share)"
    given = given or {}
    if not isinstance(given, dict):
        raise SpecError(f"{where}: with: is a mapping, such as {{target: 0.10, constant: coef_av_target_share}}")
    unknown = sorted(set(given) - set(WITH))
    if unknown:
        raise SpecError(f"{where}: with: takes target, constant and tolerance, not {unknown}")
    missing = [k for k in ("target", "constant") if k not in given]
    if missing:
        raise SpecError(f"{where}: with: needs {' and '.join(missing)}:")
    target, constant = given["target"], given["constant"]
    tolerance = given.get("tolerance", WITH["tolerance"])
    if isinstance(target, bool) or not isinstance(target, (int, float)) or not 0 <= target <= 1:
        raise SpecError(f"{where}: target: is a share from 0 to 1, not {target!r}")
    if not isinstance(constant, str) or not constant:
        raise SpecError(f"{where}: constant: names a coefficient of the spec, not {constant!r}")
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or not 0 < tolerance < 1:
        raise SpecError(f"{where}: tolerance: is a share above 0 and below 1, not {tolerance!r}")
    if model.nests or model.alternatives_from or len(model.alternative_names) < 2:
        raise SpecError(f"{where}: the spec chooses among two or more named alternatives, with no nests")
    if constant not in model.parameter_names():
        raise SpecError(f"{where}: constant: {constant!r} is not a coefficient the spec reads")
    return {"target": float(target), "constant": constant, "tolerance": float(tolerance)}


def solve_shift(gap: np.ndarray, weight: np.ndarray, target: float, tolerance: float) -> tuple[float, float]:
    """The number to add to the utility of the first alternative so that its weighted mean probability is the
    target, and that mean. `gap` is each chooser's utility of the first alternative less the logsum of the others
    (-inf when it is unavailable, +inf when nothing else is). The mean rises with the shift, so a bisection finds it."""
    total = float(weight.sum())
    if not total:
        raise SpecError("av.target_share: there are no choosers to reach a share of")

    def share(shift: float) -> float:
        with np.errstate(invalid="ignore"):
            p = 0.5 * (1.0 + np.tanh(0.5 * (gap + shift)))  # the logistic function, stable at both ends
        return float(weight @ np.nan_to_num(p)) / total

    reach = float(np.abs(gap[np.isfinite(gap)]).max(initial=0.0)) + 60.0  # past it every probability is ~0 or ~1
    low, high = -reach, reach
    lo, hi = share(low), share(high)
    if not lo - tolerance <= target <= hi + tolerance:
        raise SpecError(
            f"av.target_share: the target {target:.4f} cannot be reached; whatever the constant, "
            f"the share of the first alternative is between {lo:.4f} and {hi:.4f} "
            "(some choosers cannot choose it, or can choose nothing else)"
        )
    mid, found = 0.0, 0.0
    for _ in range(200):
        mid = 0.5 * (low + high)
        found = share(mid)
        if abs(found - target) <= tolerance * 1e-3 or high - low < 1e-12:
            break
        if found < target:
            low = mid
        else:
            high = mid
    return mid, found


def target_share(step: Any, model: Any, compiled: Any) -> ChoiceResult:
    options = _options(model, step.step.options.get("with"))
    where = f"{model.name} (kind av.target_share)"
    table = compiled.coefficients
    cells = table.filter(pl.col("name") == options["constant"])
    first = model.alternative_names[0]
    if cells.height != 1 or cells["index"][0] != "" or cells[ALTERNATIVE][0] != first:
        raise SpecError(
            f"{where}: constant: {options['constant']!r} is one row of the coefficients file with a value under the "
            f"column {first} (the alternative the target is the share of), and no index"
        )
    prepared = step.prepare(model)
    gaps: list[np.ndarray] = []
    weights: list[np.ndarray] = []
    for bound in step.model_chunks(compiled, model, terms=False):  # a chunk of the choosers at a time
        names = [str(a) for a in bound.alt_names]
        U = np.asarray(bound.utilities(), dtype=np.float64)
        at = names.index(first)
        rest = np.delete(U, at, axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            top = rest.max(axis=1)
            others = top + np.log(np.exp(rest - np.where(np.isfinite(top), top, 0.0)[:, None]).sum(axis=1))
            gaps.append(np.where(np.isneginf(top), np.inf, U[:, at] - others))
        chooser = bound.choosers
        weights.append(
            chooser["weight"].to_numpy().astype(np.float64) if "weight" in chooser.columns else np.ones(bound.n)
        )
        del bound
    gap, weight = np.concatenate(gaps), np.concatenate(weights)
    shift, expected = solve_shift(gap, weight, options["target"], options["tolerance"])
    start = float(cells["value"][0])
    solved = table.with_columns(
        pl.when(pl.col("name") == options["constant"]).then(start + shift).otherwise(pl.col("value")).alias("value")
    )
    result = prepared.run(compiled.with_coefficients(solved))
    chosen = np.asarray(result.labels)[result.options] == first
    got = float(result.weight[chosen].sum() / result.weight.sum()) if len(chosen) else float("nan")
    logger.info(
        "      %s: %s %.4f -> %.4f; expected share %.4f, chosen %.4f (target %.4f)",
        model.name,
        options["constant"],
        start,
        start + shift,
        expected,
        got,
        options["target"],
    )
    return result


def meets(model: Any, step_options: dict[str, Any]) -> str:
    """The share is of all the choosers together (`step_options` is the whole step, `with:` in it)."""
    _options(model, step_options.get("with"))
    return f"a target share of all {model.choosers}"


def reads_and_writes(model: Any, options: dict[str, Any]) -> dict[str, list[str]]:
    """Nothing besides the spec's own columns and the choice; checking the settings here (`options` is the step's
    `with:`) makes lint refuse a bad one."""
    _options(model, options)
    return {}


KINDS = {
    "target_share": Kind(run=target_share, reads=reads_and_writes, writes=reads_and_writes, plain=True, meets=meets)
}
