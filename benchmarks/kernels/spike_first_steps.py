"""Spike of the plan's steps A1 and A2 (docs/plans/numba-coverage.md), as patches at run time.

    python benchmarks/kernels/spike_first_steps.py run PROJECT --option ...

Takes the arguments of the choicegraph command. It changes three things and nothing in the
package, so the numbers in results/ can be made again:

1. A row value held as Python objects (a column with nulls, read through `not` or
   `where`) counts as numbers when every value is one. Without this the trip mode
   logsum kernel is refused on prototype_mtc.
2. A sub-model's logsums for rows that carry their own origin and destination (the
   logsum_inputs: path, and a sub-model that is not scored per destination) run in its
   compiled kernel: each row is a pair of itself and its own destination.
3. A step whose reasons nobody keeps (log.reasons=none, or none of a chunk's choosers
   in the sample) does not work the terms out a second time for them.

Delete this file in the pull request that lands step A2.
"""

import sys

import numpy as np

from choicegraph import cli, engine, logsum_plan
from choicegraph.spec import Ref

ROWS = 2**18  # rows a kernel call takes at once
SCORED = {"kernel": 0, "numpy": 0}

_as_floats = logsum_plan._as_floats
_logsums_in_blocks = engine.BoundModel._logsums_in_blocks
_contrasts = engine.BoundModel.contrasts


def as_floats(value, n, tree):
    a = np.asarray(value)
    if a.dtype.kind == "O":
        try:
            value = a.astype(float)
        except (TypeError, ValueError):
            pass
    return _as_floats(value, n, tree)


def logsums_in_blocks(self, sub, n, rows_of, unit=None):
    dest = sub.spec.od.get("dest")
    if n >= engine.KERNEL_MIN_PAIRS and isinstance(dest, Ref) and dest.ns == "chooser":
        out = np.empty(n)
        for i in range(0, n, ROWS):
            part = slice(i, min(i + ROWS, n))
            frame = rows_of(part)
            zone_ids, zone = np.unique(frame[dest.name].to_numpy(), return_inverse=True)
            scores = sub.kernel_logsums(self.ctx, frame, np.arange(frame.height), zone_ids, zone.ravel(), unit=unit)
            if scores is None:
                break
            out[part] = scores
        else:
            SCORED["kernel"] += n
            return out
    SCORED["numpy"] += n
    return _logsums_in_blocks(self, sub, n, rows_of, unit)


def contrasts(self, P, rows, cols):
    return {} if len(rows) == 0 else _contrasts(self, P, rows, cols)


logsum_plan._as_floats = as_floats
engine.BoundModel.contrasts = contrasts  # type: ignore[method-assign]  # a spike, patched at run time
engine.BoundModel._logsums_in_blocks = logsums_in_blocks  # type: ignore[method-assign]  # a spike, patched at run time

if __name__ == "__main__":
    code = cli.main(sys.argv[1:])
    print(f"rows of sub-model logsums: {SCORED['kernel']:,} in a kernel, {SCORED['numpy']:,} in NumPy")
    sys.exit(code)
