"""`choicegraph run` with a profile of the steps named in PROFILE_STEPS.

    PROFILE_STEPS=trip_destination,trip_mode_choice python benchmarks/kernels/profile_steps.py run PROJECT --option ...

Takes the arguments of the choicegraph command. After each named step it prints the
choicegraph functions the step spent its time in, by cumulative time, then the ten
functions with the most time of their own. The profiler slows Python loops more than
NumPy calls, so read the shares, and take the seconds from an unprofiled run's steps.csv.
"""

import cProfile
import io
import os
import pstats
import sys

from choicegraph import cli
from choicegraph.core import project
from choicegraph.core.steps.steps import ModelStep, PythonStep

STEPS = set(os.environ.get("PROFILE_STEPS", "").split(","))
WIDTH = 170


def _name(step) -> str:
    target = step.target
    if isinstance(step, ModelStep):
        return target.rsplit("/", 1)[-1].removesuffix(".yaml")
    if isinstance(step, PythonStep):
        return target.rsplit(".", 1)[-1].split(":")[-1]
    return f"od_matrices.{target}"


def _table(profile: cProfile.Profile, order: str, *restrict) -> str:
    text = io.StringIO()
    pstats.Stats(profile, stream=text).sort_stats(order).print_stats(*restrict)
    lines = text.getvalue().splitlines()
    start = next((i for i, line in enumerate(lines) if "ncalls" in line), 0)
    return "\n".join(line[:WIDTH] for line in lines[start:] if line.strip())


_run_step = project.Project._run_step


def _profiled(self, pkg, step, mode):
    if _name(step) not in STEPS:
        return _run_step(self, pkg, step, mode)
    profile = cProfile.Profile()
    profile.enable()
    try:
        return _run_step(self, pkg, step, mode)
    finally:
        profile.disable()
        print(f"\n== {_name(step)}: choicegraph functions by cumulative time")
        print(_table(profile, "cumulative", r"choicegraph/(?!core/project|core/reporting/progress)", 30))
        print(f"== {_name(step)}: most time of their own")
        print(_table(profile, "tottime", 10), flush=True)


project.Project._run_step = _profiled  # type: ignore[method-assign]  # a benchmark wrapper, not library code

if __name__ == "__main__":
    sys.exit(cli.main(sys.argv[1:]))
