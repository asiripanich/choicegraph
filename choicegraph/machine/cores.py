"""`--cores N` (and `cores:` in local.yaml): how many cores a run may use, in threads and in processes.

macOS cannot pin a process to cores, so the cap is made in two places: every thread pool a run starts is sized to N
(Numba, OpenMP, BLAS, Polars and the rest, by their environment variables), and every count of processes (blocks at
once, `--workers`, the shared phase, kernel compiling, skim conversion) is taken from `available()` and not from the
machine. The pools are fixed when their libraries are imported, so the command restarts itself once with the
variables set (`apply`); the restarted run and every process it starts inherit them.

This module imports nothing heavy: it runs before the libraries it caps.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys

from ..errors import SpecError
from .start_process import python

ENV = "CHOICEGRAPH_CORES"  # the cap, for this process and the processes it starts (also settable by hand)
POOLS = (  # the variables that size a thread pool; a cap sets every one of them
    "NUMBA_NUM_THREADS",
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "POLARS_MAX_THREADS",
    "RAYON_NUM_THREADS",
)


def _allowed() -> int:
    if sys.platform == "linux":
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1


_MACHINE = _allowed()  # asked once, before OpenMP can hold this thread to one core (OMP_PROC_BIND)


def machine() -> int:
    """The cores the machine has for this process: on Linux a container's set of cores, a batch scheduler or taskset may
    hold it to some of them. A limit on processor time (docker run --cpus) is not looked at."""
    return _MACHINE


def capped() -> bool:
    """True when the cores were limited (`--cores`, `cores:` or CHOICEGRAPH_CORES) below what the machine has."""
    return _cap() is not None


def _cap() -> int | None:
    raw = os.environ.get(ENV, "").strip()
    return min(int(raw), machine()) if raw.isdigit() and int(raw) >= 1 else None


def available() -> int:
    """The cores this run may use: the cap, else every core the machine has for it. Every count of threads or processes
    starts from this, never from os.cpu_count()."""
    cap = _cap()
    return cap if cap is not None else machine()


def threads() -> int:
    """The threads this process may use: its share of `available()` where blocks run side by side, which each
    block cuts Numba's threads to when it starts."""
    numba = sys.modules.get("numba")
    return numba.get_num_threads() if numba else available()


def parse(value: object, where: str) -> int | None:
    """`--cores` or `cores:` as a number of cores, at least 1; None when not given."""
    if value is None:
        return None
    text = str(value).strip()
    if isinstance(value, bool) or isinstance(value, float) or not text.isdigit() or int(text) < 1:
        raise SpecError(f"{where}: cores is the number of cores the run may use, a whole number from 1, not {value!r}")
    return int(text)


def pools(n: int) -> dict[str, str]:
    """The environment that sizes every thread pool to `n` and records the cap for the processes started later."""
    return {**dict.fromkeys(POOLS, str(n)), ENV: str(n)}


def share_numba_threads() -> bool:
    """Whether a process cuts Numba's threads to its share of the cores: unless the user fixed NUMBA_NUM_THREADS
    themselves (a cap sets it too, and that one is cut further among blocks alive together)."""
    return "NUMBA_NUM_THREADS" not in os.environ or capped()


def apply(wanted: int | None, restart: list[str] | None) -> tuple[int | None, str | None]:
    """Put the cap `wanted` in force: (the exit code if this process was replaced by a restarted one, a note).

    `wanted` above the machine's cores is lowered to them, and the note says so. None leaves the run as it is
    (a CHOICEGRAPH_CORES already in the environment still applies). A process whose pools are already sized to the cap
    does nothing. `restart`: the arguments of the command (None when called from Python, e.g. tests: the variables are
    set and Numba's threads lowered, but a Polars pool already started stays as it was)."""
    if wanted is None:
        wanted = _cap()
        if wanted is None:
            return None, None
    note = None
    if wanted > machine():
        of = "" if machine() == os.cpu_count() else " for this process"
        note = f"cores: this machine has {machine()}{of}, so the run uses {machine()}, not {wanted}"
        wanted = machine()
    env = pools(wanted)
    if all(os.environ.get(k) == v for k, v in env.items()):
        return None, note
    if wanted == os.cpu_count() and ENV not in os.environ:  # all of them: nothing to cap
        return None, note
    os.environ.update(env)
    if restart is None:
        if sys.modules.get("numba"):
            import numba

            numba.set_num_threads(max(1, min(numba.get_num_threads(), wanted)))
        return None, note
    sys.stdout.flush()
    # the pools of the libraries imported so far are fixed: start over with the cap
    return _start_over(python("-m", "choicegraph", *restart)), None


def _start_over(argv: list[str]) -> int:
    """Run the command `argv` in the place of this process. Returns only on Windows, with the command's exit code."""
    if sys.platform != "win32":
        os.execv(argv[0], argv)
    from . import win32

    signal.signal(signal.SIGINT, signal.SIG_IGN)  # both hear Ctrl-C; the command answers it and says how it ended
    command = subprocess.Popen(argv)
    with win32.heeding(lambda: win32.ask_to_stop(command.pid) or win32.end(command.pid)):  # which it alone hears
        return command.wait()
