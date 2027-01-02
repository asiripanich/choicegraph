"""What only Windows is asked in its own way: whether a process is alive, how to stop it, memory, and to add to a file. The
modules beside this one call it."""

from __future__ import annotations

import ctypes
import msvcrt
import os
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from ctypes import wintypes

assert sys.platform == "win32"  # imported there alone; mypy reads the rest with --platform win32

_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.OpenProcess.restype = wintypes.HANDLE
_kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel.WaitForMultipleObjects.restype = wintypes.DWORD
_kernel.WaitForMultipleObjects.argtypes = [
    wintypes.DWORD,
    ctypes.POINTER(wintypes.HANDLE),
    wintypes.BOOL,
    wintypes.DWORD,
]
_kernel.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
_kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
_kernel.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
_kernel.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel.CreateEventW.restype = _kernel.OpenEventW.restype = wintypes.HANDLE
_kernel.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
_kernel.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_kernel.SetEvent.argtypes = [wintypes.HANDLE]
_kernel.CreateFileW.restype = wintypes.HANDLE
_kernel.CreateFileW.argtypes = [
    wintypes.LPCWSTR,
    *[wintypes.DWORD] * 2,
    ctypes.c_void_p,
    *[wintypes.DWORD] * 2,
    wintypes.HANDLE,
]
_kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
_kernel.GetSystemTimes.argtypes = [ctypes.POINTER(wintypes.FILETIME)] * 3

_SYNCHRONIZE, _QUERY = 0x00100000, 0x1000  # to wait for a process, and to ask what it uses
_STILL_GOING = 0x102  # WAIT_TIMEOUT: the wait of 0 ms was over before the process was
_ACCESS_DENIED = 5
_SET_EVENT, _FOR_EVER = 0x0002, 0xFFFFFFFF
_APPEND = 0x0004 | 0x0080 | _SYNCHRONIZE  # to write at the end of a file and nowhere else, and to ask its size
_ALL_SHARE, _MADE_IF_NEEDED, _NORMAL = 0x7, 4, 0x80
_SINCE_1601 = 11_644_473_600  # seconds from 1601, where Windows starts to count, to 1970
_OF_PROCESSES = 0x2  # TH32CS_SNAPPROCESS


class _ProcessMemory(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS_EX2, whose last two an older Windows does not know
    _fields_ = [
        ("size", wintypes.DWORD),
        ("page_faults", wintypes.DWORD),
        *[(name, ctypes.c_size_t) for name in ("peak_resident", "resident")],
        *[(f"pool_{i}", ctypes.c_size_t) for i in range(4)],
        *[(name, ctypes.c_size_t) for name in ("pagefile", "peak_pagefile", "private")],
        ("private_resident", ctypes.c_size_t),
        ("shared_commit", ctypes.c_uint64),
    ]


_BEFORE_2023 = _ProcessMemory.private_resident.offset  # the size of PROCESS_MEMORY_COUNTERS_EX


class _MachineMemory(ctypes.Structure):  # MEMORYSTATUSEX
    _fields_ = [
        ("size", wintypes.DWORD),
        ("percent", wintypes.DWORD),
        *[(name, ctypes.c_uint64) for name in ("total", "free", "commit_limit", "commit_free")],
        *[(f"virtual_{i}", ctypes.c_uint64) for i in range(3)],
    ]


class _Listed(ctypes.Structure):  # PROCESSENTRY32W
    _fields_ = [
        ("size", wintypes.DWORD),
        ("usage", wintypes.DWORD),
        ("pid", wintypes.DWORD),
        ("heap", ctypes.c_size_t),
        ("module", wintypes.DWORD),
        ("threads", wintypes.DWORD),
        ("parent", wintypes.DWORD),
        ("priority", ctypes.c_long),
        ("flags", wintypes.DWORD),
        ("name", wintypes.WCHAR * 260),
    ]


class _PowerStatus(ctypes.Structure):  # SYSTEM_POWER_STATUS
    _fields_ = [
        ("mains", ctypes.c_ubyte),  # 0: on battery, 1: on mains, 255: not known
        ("battery", ctypes.c_ubyte),
        ("percent", ctypes.c_ubyte),
        ("saver", ctypes.c_ubyte),
        *[(name, wintypes.DWORD) for name in ("left", "full")],
    ]


@contextmanager
def _process(pid: int, right: int) -> Iterator[int | None]:
    """A handle on the process; None when there is none of that id, or it is not ours to ask."""
    handle = _kernel.OpenProcess(right, False, pid)
    try:
        yield handle
    finally:
        if handle:
            _kernel.CloseHandle(handle)


def alive(pid: int) -> bool:
    """Whether a process of this id is going (`start_process.alive`)."""
    with _process(pid, _SYNCHRONIZE) as handle:
        if not handle:
            return ctypes.get_last_error() == _ACCESS_DENIED  # another user's
        return _kernel.WaitForSingleObject(handle, 0) == _STILL_GOING


def began_at(pid: int) -> float | None:
    """When the process began, in seconds since 1970; None when it is not ours to ask."""
    began, *others = (wintypes.FILETIME() for _ in range(4))
    with _process(pid, _QUERY) as handle:
        if not handle or not _kernel.GetProcessTimes(handle, ctypes.byref(began), *map(ctypes.byref, others)):
            return None
    return ((began.dwHighDateTime << 32) + began.dwLowDateTime) / 1e7 - _SINCE_1601


def _is_of_python(pid: int) -> bool:
    """Whether the program that a process runs is `sys.executable`."""
    name = ctypes.create_unicode_buffer(32_768)  # the longest path there is
    size = wintypes.DWORD(len(name))
    with _process(pid, _QUERY) as handle:
        if not handle or not _kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)):
            return False
    try:
        return os.path.samefile(name.value, sys.executable)
    except OSError:  # a program in a folder that we may not read
        return False


def _known_as() -> list[int]:
    """The ids by which others know this process: its own, and that of the python.exe of a virtual environment, which
    starts the real Python and waits for it. Whoever started this process was given that one."""
    own, parent = os.getpid(), os.getppid()
    return [own, parent] if _is_of_python(parent) and not _is_of_python(own) else [own]


def _asked_by(pid: int) -> str:
    """The name of the event that asks a process to stop."""
    return f"Local\\choicegraph-stop-{pid}"


@contextmanager
def heeding(stop: Callable[[], object]) -> Iterator[None]:
    """In the block, `stop()` each time another process asks this one to stop (`ask_to_stop`)."""
    over = _kernel.CreateEventW(None, True, False, None)  # its own: a block inside this one listens to the same asking
    asked = [_kernel.CreateEventW(None, False, False, _asked_by(pid)) for pid in _known_as()]
    events = (wintypes.HANDLE * (1 + len(asked)))(over, *asked)

    def heed() -> None:
        while 0 < _kernel.WaitForMultipleObjects(len(events), events, False, _FOR_EVER) < len(events):
            stop()

    listens = threading.Thread(target=heed, name="choicegraph-stop", daemon=True)
    listens.start()
    try:
        yield
    finally:
        _kernel.SetEvent(over)
        listens.join()
        for event in events:
            _kernel.CloseHandle(event)


def ask_to_stop(pid: int) -> bool:
    """Ask a process to stop. False when it does not listen."""
    event = _kernel.OpenEventW(_SET_EVENT, False, _asked_by(pid))
    if not event:
        return False
    try:
        return bool(_kernel.SetEvent(event))
    finally:
        _kernel.CloseHandle(event)


def end(pid: int) -> bool:
    """End a process and those it started. False when it is over, or not ours."""
    return subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True).returncode == 0


def process_memory(pid: int) -> tuple[int, int] | None:
    """Bytes of a process: its private memory that is in the machine's memory, and all that it holds there, with the files
    mapped into it. Windows also promises a process memory that it never touches (0.3 GB to one that has only loaded its
    libraries), which takes no room and is not counted. A Windows from before September 2023 does not tell the two apart:
    it refuses the longer question or leaves its answer at 0, and there private memory is all that was promised."""
    found = _ProcessMemory()
    with _process(pid, _QUERY) as handle:
        for size in (ctypes.sizeof(found), _BEFORE_2023) if handle else ():
            found.size = size
            if _kernel.K32GetProcessMemoryInfo(handle, ctypes.byref(found), size):
                return found.private_resident or found.private, found.resident
    return None


def machine_memory() -> tuple[int, int]:
    """Bytes the machine has, and those free for new work: memory nobody uses or that only keeps files, and no more than
    Windows still has to promise."""
    found = _MachineMemory(size=ctypes.sizeof(_MachineMemory))
    if not _kernel.GlobalMemoryStatusEx(ctypes.byref(found)):
        raise ctypes.WinError(ctypes.get_last_error())
    return found.total, min(found.free, found.commit_free)


def at_the_end(path: str, flags: int) -> int:
    """An opener for `open(path, "a")` that puts each write at the end the file has then (shared_log)."""
    handle = _kernel.CreateFileW(path, _APPEND, _ALL_SHARE, None, _MADE_IF_NEEDED, _NORMAL, None)
    if handle == ctypes.c_void_p(-1).value:
        code = ctypes.get_last_error()
        raise OSError(0, ctypes.FormatError(code), path, code)
    return msvcrt.open_osfhandle(handle, os.O_NOINHERIT)


def parents() -> dict[int, int]:
    """Every process that is going, with the id of the one that started it."""
    listing = _kernel.CreateToolhelp32Snapshot(_OF_PROCESSES, 0)
    if listing in (None, wintypes.HANDLE(-1).value):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = _Listed(size=ctypes.sizeof(_Listed))
        found = {}
        there = _kernel.Process32FirstW(listing, ctypes.byref(entry))
        while there:
            found[entry.pid] = entry.parent
            there = _kernel.Process32NextW(listing, ctypes.byref(entry))
        return found
    finally:
        _kernel.CloseHandle(listing)


def on_battery() -> bool:
    status = _PowerStatus()
    return bool(_kernel.GetSystemPowerStatus(ctypes.byref(status))) and status.mains == 0


def processor_times() -> tuple[float, float]:
    """Seconds the processors have been idle, and seconds in all, added over the cores since Windows started."""
    idle, kernel, user = (wintypes.FILETIME() for _ in range(3))
    if not _kernel.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        raise ctypes.WinError(ctypes.get_last_error())
    seconds = [((t.dwHighDateTime << 32) + t.dwLowDateTime) / 1e7 for t in (idle, kernel, user)]
    return seconds[0], seconds[1] + seconds[2]  # the kernel's time holds the idle time
