"""Where a generated kernel's compile time goes.

    python benchmarks/kernels/compile_profile.py KERNEL.py

KERNEL.py is a kernel source from the cache folder (CHOICEGRAPH_CACHE/kernels, or
~/.cache/choicegraph/kernels). A copy is compiled without Numba's cache, on made-up
arrays of the right shapes, under a profile; the script prints the seconds and the
Numba passes that took them.
"""

import cProfile
import importlib.util
import io
import pstats
import re
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

PASSES = (
    r"(_runPass|ssa.py.*(reconstruct_ssa|_fix_ssa_vars)|typeinfer.py.*propagate|lowering.py.*\(lower\)"
    r"|codegen.py.*(add_ir_module|_optimize_functions|_optimize_final_module|finalize\))|interpreter.py.*\(interpret\))"
)


def _count(text: str, pattern: str) -> int:
    return max([int(m) for m in re.findall(pattern, text)] or [0]) + 1


if __name__ == "__main__":
    text = Path(sys.argv[1]).read_text().replace("cache=True", "cache=False")
    legs, rows = _count(text, r"S\[(\d+)\]"), _count(text, r"R\[i, (\d+)\]")
    zones, coefs = _count(text, r"Z\[z, (\d+)\]"), _count(text, r"B\[g, (\d+)\]")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "kernel_copy.py"
        path.write_text(text)
        found = importlib.util.spec_from_file_location("kernel_copy", path)
        assert found is not None and found.loader is not None
        module = importlib.util.module_from_spec(found)
        sys.modules["kernel_copy"] = module
        found.loader.exec_module(module)
        skims = []
        for _ in range(legs):  # as the skim store hands them over: float32, read-only
            m = np.ones((5, 5), np.float32)
            m.flags.writeable = False
            skims.append(m)
        ints = lambda n: np.zeros(n, np.int64)  # noqa: E731
        args = (0, 4, ints(4), ints(4), ints(4), ints(5), ints(4))
        args += (np.ones((4, rows)), np.ones((5, zones)), np.ones((1, coefs)), tuple(skims), np.empty(4))
        profile = cProfile.Profile()
        start = time.perf_counter()
        module.logsums(*args)  # the first call compiles; timed once without the profiler's overhead
        plain = time.perf_counter() - start
        profile.enable()
        module.logsums.recompile()
        profile.disable()
    print(f"{text.count(chr(10))} lines, {legs} skims, {rows} row values, {zones} zone values, {coefs} coefficients")
    print(f"compiles in {plain:.1f} s")
    out = io.StringIO()
    pstats.Stats(profile, stream=out).sort_stats("cumulative").print_stats(PASSES, 25)
    lines = out.getvalue().splitlines()
    first = next((i for i, line in enumerate(lines) if "ncalls" in line), 0)
    print("under the profiler (slower; read the shares):")
    print("\n".join(line[:170] for line in lines[first:] if line.strip()))
