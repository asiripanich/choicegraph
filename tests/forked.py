"""The processes of a run in blocks, started faster: forked from one that has imported choicegraph, on Linux.

choicegraph spawns them (choicegraph.machine.start_process): each starts Python again and imports Polars, Numba and choicegraph, which
in the tests' small projects takes several times as long as its work. A fork server has done that once for all those of a
test process. It has run nothing, so no thread pool of Polars or Numba is there to break as it forks, and a process gets
nothing from it but the modules: its environment, its folder, its console and its work come from the test, as when it is
spawned.

What it hides is a process that needs something it does not import itself, and it can lose the exit code of one that dies: the
fork server passes that on, and Python says 255 when it hears none. So Windows and macOS spawn in the tests too, and
on Linux the tests that take the fixture `spawned` (conftest.py) do, and a command that a test starts in a new Python."""

import os
import sys

from choicegraph.machine import start_process

IMPORTED = ["choicegraph.core.parallel.blocks", "choicegraph.extensions.activitysim.steps", "numba"]


class _Process(start_process._Process):
    def __getstate__(self):  # as it is sent; the fork server has the environment and the console of when it started
        from multiprocessing.reduction import DupFd  # which Windows does not have

        return {**self.__dict__, "environment": dict(os.environ), "console": {n: DupFd(n) for n in (1, 2)}}

    @staticmethod
    def _Popen(process_obj):
        from multiprocessing.popen_forkserver import Popen

        with start_process._script_hidden():
            return Popen(process_obj)

    def run(self):
        os.environ.clear()
        os.environ.update(self.environment)
        for number, theirs in self.console.items():
            os.dup2(theirs.detach(), number)
        super().run()


def use() -> None:
    """From now on, this process forks what it would spawn."""
    if sys.platform == "linux":
        import multiprocessing.forkserver

        multiprocessing.forkserver.set_forkserver_preload(IMPORTED)
        start_process._Context.Process = _Process
