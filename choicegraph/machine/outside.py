"""What can be seen of a run from outside it, for `choicegraph benchmark`: the processes it started, how much of the
skim files is in memory, and whether the machine is fit to time on (mains power, low power mode, swap, what other
programs use). Each process's own memory is `machine.memory.own_bytes`, what a run reports of itself.

An answer is None where the system does not say: Windows does not say what is in the file cache.
"""

from __future__ import annotations

import ctypes
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

if sys.platform == "win32":
    from . import win32

# the command line of a simulation, so that two timed runs never share the machine: the program itself, not a shell
# that only names it
RUNNING = re.compile(
    r"^(\S*[Pp]ython[\d.]*\s+(-[A-Za-z]+\s+)*)?(\S*/)?(choicegraph|activitysim)"
    r"\s+(run|study|calibrate|estimate|tune|find|benchmark)(\s|$)"
)


def _said(*command: str) -> str:
    try:
        return subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


# ------------------------------------------------------------------------------------------------ processes


def _linux_processes() -> dict[int, tuple[int, int]]:
    """pid -> (parent pid, ticks of processor time used so far)."""
    out = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            try:
                with open(f"/proc/{name}/stat", encoding="utf-8", errors="replace") as f:
                    fields = f.read().rsplit(")", 1)[1].split()
                out[int(name)] = (int(fields[1]), int(fields[11]) + int(fields[12]))
            except (OSError, IndexError, ValueError):
                continue
    return out


def family(root: int) -> list[int]:
    """root and every process that it, or one of them, started."""
    if sys.platform == "darwin":
        libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
        buf = (ctypes.c_int32 * 4096)()
        found, todo = [], [root]
        while todo:
            pid = todo.pop()
            found.append(pid)
            n = libproc.proc_listpids(6, pid, buf, ctypes.sizeof(buf))  # 6: the processes with this parent
            todo += [child for child in buf[: max(n, 0) // 4] if child > 0]
        return found
    if sys.platform == "win32":
        parents = win32.parents()
    else:
        parents = {pid: parent for pid, (parent, _) in _linux_processes().items()}
    children: dict[int, list[int]] = {}
    for pid, parent in parents.items():
        children.setdefault(parent, []).append(pid)
    found, todo = [], [root]
    while todo:
        pid = todo.pop()
        found.append(pid)
        todo += [child for child in children.get(pid, []) if child not in found]
    return found


# ------------------------------------------------------------------------------------------------ skim files


class Cached:
    """A file, to ask how much of it is in the file cache and to drop it from there. Linux and macOS."""

    path: Path
    size: int
    _libc: ctypes.CDLL
    _page: int
    _at: int | None
    _pages: ctypes.Array[ctypes.c_char]
    _low_bit: bytes

    def __init__(self, path: Path) -> None:
        if sys.platform == "win32":
            raise OSError("Windows does not say what is in the file cache")
        libc = ctypes.CDLL(None, use_errno=True)
        libc.mmap.restype = ctypes.c_void_p
        libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_long]
        libc.mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_char_p]
        libc.msync.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int]
        self._libc, self.path, self.size = libc, path, path.stat().st_size
        self._page = os.sysconf("SC_PAGE_SIZE")
        fd = os.open(path, os.O_RDONLY)
        try:
            self._at = libc.mmap(None, self.size, 1, 1, fd, 0)  # to read, shared with every process
        finally:
            os.close(fd)
        if self._at in (None, ctypes.c_void_p(-1).value):
            raise OSError(ctypes.get_errno(), f"cannot map {path}")
        self._pages = ctypes.create_string_buffer((self.size + self._page - 1) // self._page)
        self._low_bit = bytes(b & 1 for b in range(256))

    def resident(self) -> int:
        """Bytes of the file that are in memory, each page once however many processes read it."""
        if self._libc.mincore(self._at, self.size, self._pages) != 0:
            raise OSError(ctypes.get_errno(), f"cannot ask what of {self.path} is in memory")
        return min(self._pages.raw.translate(self._low_bit).count(1) * self._page, self.size)

    def drop(self) -> None:
        """Take the file out of the file cache, so that the next read is from the disk."""
        if sys.platform == "darwin":
            self._libc.msync(self._at, self.size, 2)  # MS_INVALIDATE
        elif sys.platform != "win32":
            fd = os.open(self.path, os.O_RDONLY)
            try:
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            finally:
                os.close(fd)


def cached_files(folders: list[Path]) -> list[Cached] | None:
    """Every file of these folders that holds something; None on Windows."""
    if sys.platform == "win32":
        return None
    paths = {p.resolve() for folder in folders for p in Path(folder).rglob("*") if p.is_file()}
    return [Cached(p) for p in sorted(paths) if p.stat().st_size]


# ------------------------------------------------------------------------------------------------ the machine


def on_battery() -> bool:
    if sys.platform == "darwin":
        return "Battery Power" in _said("pmset", "-g", "batt")
    if sys.platform == "win32":
        return win32.on_battery()
    for supply in Path("/sys/class/power_supply").glob("*"):
        try:
            kind = (supply / "type").read_text(encoding="utf-8").strip()
            if kind == "Mains" and (supply / "online").read_text(encoding="utf-8").strip() == "0":
                return True
        except OSError:
            continue
    return False  # a machine that says nothing has no battery


def low_power_mode() -> bool:
    return sys.platform == "darwin" and re.search(r"^\s*lowpowermode\s+1\b", _said("pmset", "-g"), re.M) is not None


def swap_gb() -> float | None:
    """The swap in use."""
    if sys.platform == "darwin":
        used = re.search(r"used = ([\d.]+)M", _said("sysctl", "-n", "vm.swapusage"))
        return float(used[1]) / 1000 if used else None
    if sys.platform == "win32":
        return None
    with open("/proc/meminfo", encoding="utf-8") as f:
        info = dict(line.split(":", 1) for line in f)
    return (int(info["SwapTotal"].split()[0]) - int(info["SwapFree"].split()[0])) * 1024 / 1e9


class Others:
    """The cores that programs outside a run keep busy, since the call before."""

    def __init__(self) -> None:
        self._ticks: dict[int, int] = {}
        self._at = 0.0
        self._windows: tuple[float, float] | None = None

    def busy(self, mine: list[int]) -> tuple[float, str]:
        """(cores busy outside `mine` and this process, the busiest program's name, or ""). The first call takes the
        starting point and says 0. On Windows the whole machine is counted, so it is asked only when nothing of ours
        is running."""
        skip = {*mine, os.getpid()}
        used: dict[int, float] = {}
        names: dict[int, str] = {}
        if sys.platform == "win32":
            idle, total = win32.processor_times()
            before, self._windows = self._windows, (idle, total)
            if before is None or total <= before[1]:
                return 0.0, ""
            share = 1 - (idle - before[0]) / (total - before[1])
            return max(share, 0.0) * (os.cpu_count() or 1), ""
        if sys.platform == "darwin":
            for line in _said("ps", "-Ao", "pid=,%cpu=,comm=").splitlines():
                pid, cpu, command = line.split(None, 2)
                # 0 is the kernel, whose work during a run is mostly the run's own reading of files
                if int(pid) and int(pid) not in skip and not command.endswith("/ps"):
                    used[int(pid)], names[int(pid)] = float(cpu) / 100, command.rsplit("/", 1)[-1]
        else:
            now, per_second = time.monotonic(), os.sysconf("SC_CLK_TCK")
            found = _linux_processes()
            if self._at:
                for pid, (_, ticks) in found.items():
                    if pid not in skip and pid in self._ticks:
                        used[pid] = (ticks - self._ticks[pid]) / per_second / max(now - self._at, 1e-3)
            self._ticks, self._at = {pid: ticks for pid, (_, ticks) in found.items()}, now
        busiest = max(used, key=used.__getitem__, default=None)
        if busiest is not None and busiest not in names:
            try:
                names[busiest] = Path(f"/proc/{busiest}/comm").read_text(encoding="utf-8").strip()
            except OSError:
                pass
        return sum(used.values()), names.get(busiest, "") if busiest is not None else ""


def other_runs() -> list[str]:
    """Command lines of other simulations on this machine (not on Windows, which `ps` cannot be asked on)."""
    if sys.platform == "win32":
        return []
    ours = {os.getpid(), os.getppid()}
    out = []
    for line in _said("ps", "-Ao", "pid=,command=").splitlines():
        pid, _, command = line.strip().partition(" ")
        if pid.isdigit() and int(pid) not in ours and RUNNING.search(command):
            out.append(command.strip())
    return out


def description(memory_bytes: int | None, cores: int) -> str:
    """The machine in words: "Apple M3 Pro laptop, 11 cores, 36 GB, macOS"."""
    chip, kind, system = platform.processor() or platform.machine(), "", platform.system()
    if sys.platform == "darwin":
        chip = _said("sysctl", "-n", "machdep.cpu.brand_string").strip() or chip
        kind = " laptop" if "InternalBattery" in _said("pmset", "-g", "batt") else ""
        system = "macOS"
    elif sys.platform.startswith("linux"):
        try:
            found = re.search(r"model name\s*:\s*(.+)", Path("/proc/cpuinfo").read_text(encoding="utf-8"))
            chip = found[1].strip() if found else chip
        except OSError:
            pass
    memory = "" if memory_bytes is None else f", {memory_bytes / 2**30:.0f} GB"  # as machines are sold
    return f"{chip}{kind}, {cores} cores{memory}, {system}"
