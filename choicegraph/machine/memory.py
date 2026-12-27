"""What the system says of memory: what a process holds now and has held at most, and what the machine has and has free.
Every platform's own way to ask is in here (Windows' calls in win32.py); an answer is None where the system does not say.

A process's own memory is without the parts of files that are in memory, mostly memory-mapped
skims that other runs on the machine share. Its peak is the most of that own memory the process has
held (a sampler thread on Linux and Windows, the system's lifetime maximum on macOS). On macOS, own memory can be far too
high: it counts memory the program has freed and the system keeps for it, unless the run
starts with MallocLargeCache=0. On Linux, and probably on macOS, it also counts memory Polars'
allocator has freed and not yet returned (about a third between steps at 50,000 households);
benchmarks/memory/ reports what is held. docs/performance.md says how to have it returned.
"""

from __future__ import annotations

import ctypes
import gc
import multiprocessing
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

from ..errors import SpecError

if sys.platform == "win32":
    from . import win32


# ----------------------------------------------------------------------------------------- a process
class _MacUsage(ctypes.Structure):  # rusage_info_v4 in macOS's sys/resource.h (flavor 4)
    _fields_ = [
        ("uuid", ctypes.c_uint8 * 16),
        *[(name, ctypes.c_uint64) for name in ("user", "system", "idle_wakeups", "wakeups", "pageins", "wired")],
        ("resident", ctypes.c_uint64),
        *[(name, ctypes.c_uint64) for name in ("footprint", "start", "exit")],
        *[(f"v1_{i}", ctypes.c_uint64) for i in range(6)],  # children's times, pageins, elapsed
        *[(f"v2_{i}", ctypes.c_uint64) for i in range(2)],  # disk io
        *[(f"v3_{i}", ctypes.c_uint64) for i in range(9)],  # cpu time by QoS, billed and serviced system time
        ("logical_writes", ctypes.c_uint64),
        ("lifetime_max_footprint", ctypes.c_uint64),
        *[(f"v4_{i}", ctypes.c_uint64) for i in range(6)],
    ]


class Memory(NamedTuple):
    """Bytes the process holds; None where the system doesn't say."""

    own: int | None = None  # without the files mapped into memory
    total: int | None = None  # with them
    peak: int | None = None  # the most own has been (not counting the mapped files)


def _mac_usage(pid: int) -> _MacUsage | None:
    usage = _MacUsage()
    if ctypes.CDLL(None).proc_pid_rusage(pid, 4, ctypes.byref(usage)) == 0:
        return usage
    return None


def own_bytes(pid: int) -> int | None:
    """Own memory of a process now: macOS's footprint; on Linux its anonymous resident memory (resident minus the
    parts of files and shared memory, which is what the skims are); on Windows its private memory that is in RAM."""
    if sys.platform == "win32":
        found = win32.process_memory(pid)
        return None if found is None else found[0]
    if sys.platform == "darwin":
        usage = _mac_usage(pid)
        return None if usage is None else int(usage.footprint)
    try:
        with open(f"/proc/{pid}/status", encoding="utf-8") as f:
            for line in f:
                if line.startswith("RssAnon:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return None


_SAMPLE_SECONDS = 0.05
_mine: dict = {"peak": 0, "thread": None}


def _watch_self() -> None:
    """Start, once in this process, the thread that keeps the most own memory it has held (Linux has no such
    counter without the mapped files, and Windows' also counts memory that was never touched; macOS has one, and `memory`
    reads it)."""
    if sys.platform == "darwin" or _mine["thread"] is not None:
        return

    def loop() -> None:
        pid = os.getpid()
        while True:
            now = own_bytes(pid) or 0
            if now > _mine["peak"]:
                _mine["peak"] = now
            time.sleep(_SAMPLE_SECONDS)

    _mine["thread"] = t = threading.Thread(target=loop, name="choicegraph-memory", daemon=True)
    t.start()


class PeakWatch:
    """The most own memory the processes alive together held: this one and its children, summed at each sample.
    `with PeakWatch() as w:` then `w.peak` (bytes, or None where the system does not say)."""

    def __init__(self) -> None:
        self.peak: int | None = None
        self._stop = threading.Event()

    def _total(self) -> int | None:
        pids = [os.getpid()] + [p.pid for p in multiprocessing.active_children() if p.pid]
        held = [own_bytes(pid) for pid in pids]
        return None if held[0] is None else sum(h or 0 for h in held)

    def _loop(self) -> None:
        while not self._stop.wait(_SAMPLE_SECONDS):
            now = self._total()
            if now is not None and now > (self.peak or 0):
                self.peak = now

    def __enter__(self) -> "PeakWatch":
        self._thread = threading.Thread(target=self._loop, name="choicegraph-peak", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join()


def memory() -> Memory:
    _watch_self()
    own = total = peak = None
    if sys.platform == "win32":
        held = win32.process_memory(os.getpid())
        if held is not None:
            own, total = held
            _mine["peak"] = max(_mine["peak"], own)
            peak = _mine["peak"]
    elif sys.platform == "darwin":
        usage = _mac_usage(os.getpid())
        if usage is not None:
            own, total, peak = int(usage.footprint), int(usage.resident), int(usage.lifetime_max_footprint)
    else:
        try:
            with open("/proc/self/statm", encoding="utf-8") as f:
                _, resident, shared = (int(x) * os.sysconf("SC_PAGE_SIZE") for x in f.read().split()[:3])
            own, total = resident - shared, resident
            _mine["peak"] = max(_mine["peak"], own)
            peak = _mine["peak"]
        except OSError:  # a Unix without /proc
            pass
    return Memory(own, total, peak)


# ----------------------------------------------------------------------------------------- the machine
def machine_gb() -> float | None:
    """The memory this process may use, GB: the machine's, or the container's limit when that is lower."""
    if sys.platform == "win32":
        return win32.machine_memory()[0] / 1e9
    try:
        total = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1e9
    except (ValueError, OSError, AttributeError):
        return None
    for limit in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            text = Path(limit).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if text.isdigit():
            total = min(total, int(text) / 1e9)
    return total


def _file_cache(stat: Path) -> int:
    """Bytes of the container's use that are cache of files, which the system drops when a program needs the memory (not
    shared memory, nor what is locked): of memory.stat, where version 1 of cgroups gives a container's as total_...; 0
    when it does not say."""
    try:
        said = dict(line.split() for line in stat.read_text(encoding="utf-8").splitlines())
        return sum(int(said.get(f"total_{name}", said.get(name, 0))) for name in ("inactive_file", "active_file"))
    except (OSError, ValueError):
        return 0


def available_gb() -> float | None:
    """The memory free for new work right now, GB, as the OS reports it as available (page cache that can be
    dropped counts), and within the container's limit when there is one. None when it cannot be read."""
    if sys.platform == "win32":
        return win32.machine_memory()[1] / 1e9
    try:  # Linux
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                free = int(line.split()[1]) * 1024 / 1e9
                break
        else:
            free = None
    except (OSError, ValueError, IndexError):
        free = None
    if free is not None:
        for limit, used in (
            ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
            ("/sys/fs/cgroup/memory/memory.limit_in_bytes", "/sys/fs/cgroup/memory/memory.usage_in_bytes"),
        ):
            try:
                cap = Path(limit).read_text(encoding="utf-8").strip()
                if cap.isdigit() and int(cap) < 1 << 60:
                    held = int(Path(used).read_text(encoding="utf-8").strip())
                    held -= min(held, _file_cache(Path(used).with_name("memory.stat")))
                    free = min(free, (int(cap) - held) / 1e9)
            except (OSError, ValueError):
                continue
        return max(free, 0.0)
    try:  # macOS: free, file-backed (the cache that can be dropped) and purgeable pages; "inactive" holds app memory
        out = subprocess.run(["vm_stat"], capture_output=True, encoding="utf-8", timeout=5, check=True).stdout
        found = re.search(r"page size of (\d+) bytes", out)
        if found is None:
            return None
        size = int(found.group(1))
        pages = 0
        for name in ("Pages free", "File-backed pages", "Pages purgeable"):
            m = re.search(rf"{name}:\s+(\d+)", out)
            pages += int(m.group(1)) if m else 0
        return pages * size / 1e9
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return None


def parse_memory(value, where: str) -> float | None:
    """`memory:` of local.yaml, or `--memory`, as GB of own memory: a number above 0 (`16`), `16GB`, or a percent
    of the machine's memory (`80%`). None when not given."""
    if value is None:
        return None
    bad = SpecError(
        f"{where}: memory: is GB of memory for the run (16 or 16GB) or a percent of the machine's memory (80%), "
        f"a number above 0, not {value!r}"
    )
    percent = False
    if isinstance(value, str):
        text = value.strip().lower().replace(" ", "")
        if text.endswith("%"):
            percent, text = True, text[:-1]
        elif text.endswith("gb"):
            text = text[:-2]
        try:
            value = float(text)
        except ValueError:
            raise bad from None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        raise bad
    if percent:
        total = machine_gb()
        if total is None:
            raise SpecError(f"{where}: memory: {value:g}% needs the machine's memory, which cannot be read; give GB")
        return total * value / 100
    return float(value)


@contextmanager
def no_garbage_collection() -> Iterator[None]:
    """Inside the block Python does not look for garbage: for code that makes many objects and keeps nearly all of
    them, where looking through them again and again finds nothing and takes a good part of the time."""
    was = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if was:
            gc.enable()
