"""What only Windows is asked in its own way: whether a process is alive, and memory. The modules beside this one call it."""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes

assert sys.platform == "win32"  # imported there alone; mypy reads the rest with --platform win32

_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.OpenProcess.restype = wintypes.HANDLE
_kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
_kernel.CloseHandle.argtypes = [wintypes.HANDLE]

_SYNCHRONIZE, _QUERY = 0x00100000, 0x1000  # to wait for a process, and to ask what it uses
_STILL_GOING = 0x102  # WAIT_TIMEOUT: the wait of 0 ms was over before the process was
_ACCESS_DENIED = 5


class _ProcessMemory(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS_EX
    _fields_ = [
        ("size", wintypes.DWORD),
        ("page_faults", wintypes.DWORD),
        *[(name, ctypes.c_size_t) for name in ("peak_resident", "resident")],
        *[(f"pool_{i}", ctypes.c_size_t) for i in range(4)],
        *[(name, ctypes.c_size_t) for name in ("pagefile", "peak_pagefile", "private")],
    ]


class _MachineMemory(ctypes.Structure):  # MEMORYSTATUSEX
    _fields_ = [
        ("size", wintypes.DWORD),
        ("percent", wintypes.DWORD),
        *[(name, ctypes.c_uint64) for name in ("total", "free", "commit_limit", "commit_free")],
        *[(f"virtual_{i}", ctypes.c_uint64) for i in range(3)],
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
    """Whether a process of this id is going (`spawn.alive`)."""
    with _process(pid, _SYNCHRONIZE) as handle:
        if not handle:
            return ctypes.get_last_error() == _ACCESS_DENIED  # another user's
        return _kernel.WaitForSingleObject(handle, 0) == _STILL_GOING


def process_memory(pid: int) -> tuple[int, int, int] | None:
    """Bytes of a process: its private memory now, what it holds in memory with the files mapped there, and the most its
    private memory has been. Private memory is what Windows has promised the process, whether it was touched or not: a
    program is refused more once the promises to all of them reach the machine's memory and page file."""
    found = _ProcessMemory(size=ctypes.sizeof(_ProcessMemory))
    with _process(pid, _QUERY) as handle:
        if not handle or not _kernel.K32GetProcessMemoryInfo(handle, ctypes.byref(found), found.size):
            return None
    return found.private, found.resident, found.peak_pagefile


def machine_memory() -> tuple[int, int]:
    """Bytes the machine has, and those free for new work: memory nobody uses or that only keeps files, and no more than
    Windows still has to promise."""
    found = _MachineMemory(size=ctypes.sizeof(_MachineMemory))
    if not _kernel.GlobalMemoryStatusEx(ctypes.byref(found)):
        raise ctypes.WinError(ctypes.get_last_error())
    return found.total, min(found.free, found.commit_free)
