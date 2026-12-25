"""New Python processes: how a run starts them, wherever it was started from; and whether a process is still going.

A process that `multiprocessing` spawns runs the caller's script again before it does its work. A script that starts a run
and has no `if __name__ == "__main__":` around it would start the run over in every one of them, over the first run's
folder. Nothing here needs what the script defines (a step's code comes from the project or an installed extension), so
`SPAWN` starts its processes without it.

A command (`python -m`, `python -c`) puts the current folder first on the path, where a file of the project named like a
module of Python's own (random.py) would be imported for it. `python` leaves it out, unless this process has it too.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from multiprocessing.context import SpawnContext, SpawnProcess
from pathlib import Path
from typing import Any

_one_at_a_time = threading.Lock()  # kernels are compiled from a thread of their own


@contextmanager
def _script_hidden() -> Iterator[None]:
    """While a process starts: `__main__` without what says which script to run again."""
    main = sys.modules["__main__"]
    with _one_at_a_time:
        was: dict[str, Any] = {k: main.__dict__[k] for k in ("__spec__", "__file__") if k in main.__dict__}
        main.__spec__ = None
        main.__dict__.pop("__file__", None)
        try:
            yield
        finally:
            main.__dict__.update(was)


class _Process(SpawnProcess):
    @staticmethod
    def _Popen(process_obj):
        with _script_hidden():
            return SpawnProcess._Popen(process_obj)


class _Context(SpawnContext):
    Process = _Process


SPAWN = _Context()  # spawned, never forked: the Numba and Polars thread pools do not survive a fork


def python(*args: str) -> list[str]:
    """The command of a new Python process: `python("-m", "choicegraph", "run")`."""
    here = getattr(sys.modules["__main__"], "__spec__", None) is not None and not sys.flags.safe_path  # python -m
    return [sys.executable, *([] if here else ["-P"]), *args]


def alive(pid: int) -> bool:
    """Whether a process of this id is going on this machine."""
    if sys.platform == "win32":  # where os.kill(pid, 0) presses Ctrl-C
        from . import win32

        return win32.alive(pid)
    try:
        os.kill(pid, 0)
    except PermissionError:  # another user's
        return True
    except OSError:
        return False
    return True


def began_at(pid: int) -> tuple[bool, float | None]:
    """Whether a process has ended (and only waits for its parent to look), and when it began, in seconds since 1970
    (None where the system does not say)."""
    try:
        if sys.platform == "win32":
            from . import win32

            return False, win32.began_at(pid)
        if sys.platform == "linux":
            said = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
            fields = said.rpartition(")")[2].split()  # from the third field, its state
            up = time.clock_gettime(time.CLOCK_BOOTTIME)
            return fields[0] in "ZX", time.time() - up + int(fields[19]) / os.sysconf("SC_CLK_TCK")
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "stat=", "-o", "lstart="],
            capture_output=True, encoding="utf-8", check=True, timeout=5, env={**os.environ, "LC_ALL": "C"},
        ).stdout.split(maxsplit=1)  # fmt: skip
        return out[0].startswith("Z"), time.mktime(time.strptime(out[1].strip(), "%a %b %d %H:%M:%S %Y"))
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return False, None
