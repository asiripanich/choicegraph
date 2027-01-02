"""Work that takes long or much memory, in a Python of its own: its memory goes back once it is done, and it ends when nobody waits
for it any more. A module with such work has a function `main` that leaves the answer in a file, and says

    if __name__ == "__main__":
        separate_process.answer(main)

A browser tab has no processes. There the same function works in the Python that asks, to its end.
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable

from ...errors import ChoicegraphError, SpecError
from ...machine.start_process import python

PROCESSES = sys.platform != "emscripten"  # whether this machine starts any
WHY = "error: "


def work(module: str, asked: list, given_up: Callable[[], bool]) -> bool:
    """Call `main` of a module with what is asked, which JSON can hold. False when it was given up; a SpecError says why it failed."""
    if not PROCESSES:
        try:
            importlib.import_module(module).main(*asked)
        except (ChoicegraphError, OSError) as exc:
            raise SpecError(_said(exc)) from exc
        return True
    with tempfile.TemporaryFile("w+", encoding="utf-8") as asks, tempfile.TemporaryFile("w+", encoding="utf-8") as out:
        json.dump(asked, asks)
        asks.seek(0)
        child = subprocess.Popen(python("-m", module), stdin=asks, stdout=out, stderr=subprocess.STDOUT)
        try:
            while child.poll() is None:
                if given_up():
                    return False
                time.sleep(0.05)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
        if child.returncode:
            out.seek(0)
            said = out.read().strip().splitlines() or [f"it ended with code {child.returncode}"]
            raise SpecError(said[-1].removeprefix(WHY))
    return True


def answer(main: Callable[..., object]) -> None:
    """The other end of `work`, in the new process."""
    try:
        main(*json.load(sys.stdin))
    except (ChoicegraphError, OSError) as exc:
        sys.exit(WHY + _said(exc))


def _said(exc: Exception) -> str:
    return " ".join(str(exc).split())
