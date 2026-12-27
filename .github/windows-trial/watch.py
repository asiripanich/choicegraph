"""Run a command and measure it from outside: seconds, and the memory of its processes together, each second.

    python watch.py OUT.csv COMMAND ...

promised_gb: Windows' private bytes (what it has promised, touched or not), on Linux the same as touched_gb.
touched_gb: private memory that is in RAM (Windows' private working set, Linux' anonymous memory).
"""

import ctypes
import subprocess
import sys
import time

import psutil

WINDOWS = sys.platform == "win32"
if WINDOWS:
    from ctypes import wintypes

    class Counters(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS_EX2
        _fields_ = [
            ("size", wintypes.DWORD),
            ("faults", wintypes.DWORD),
            *[(f"a{i}", ctypes.c_size_t) for i in range(8)],
            ("private", ctypes.c_size_t),
            ("private_working_set", ctypes.c_size_t),
            ("shared_commit", ctypes.c_uint64),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]

    class Machine(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("load", wintypes.DWORD), *[(n, ctypes.c_uint64) for n in "tacdefg"]]


def held(pid: int) -> tuple[int, int]:
    if not WINDOWS:
        try:
            with open(f"/proc/{pid}/status") as f:
                kb = next((int(line.split()[1]) for line in f if line.startswith("RssAnon:")), 0)
        except OSError:
            kb = 0
        return kb * 1024, kb * 1024
    found = Counters(size=ctypes.sizeof(Counters))
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return 0, 0
    ok = kernel.K32GetProcessMemoryInfo(handle, ctypes.byref(found), found.size)
    kernel.CloseHandle(handle)
    return (found.private, found.private_working_set) if ok else (0, 0)


def commit_free() -> float:
    if not WINDOWS:
        return float("nan")
    m = Machine(size=ctypes.sizeof(Machine))
    kernel.GlobalMemoryStatusEx(ctypes.byref(m))
    return m.d / 1e9


if __name__ == "__main__":
    out, command = sys.argv[1], sys.argv[2:]
    began = time.perf_counter()
    process = subprocess.Popen(command)
    rows = []
    while process.poll() is None:
        try:
            top = psutil.Process(process.pid)
            pids = [process.pid] + [p.pid for p in top.children(recursive=True)]
        except psutil.Error:
            pids = []
        each = [held(p) for p in pids]
        rows.append(
            (
                time.perf_counter() - began,
                len(pids),
                sum(e[0] for e in each) / 1e9,
                sum(e[1] for e in each) / 1e9,
                max((e[0] for e in each), default=0) / 1e9,
                psutil.virtual_memory().available / 1e9,
                commit_free(),
            )
        )
        time.sleep(1)
    took = time.perf_counter() - began
    with open(out, "w") as f:
        f.write("seconds,processes,promised_gb,touched_gb,largest_promised_gb,available_gb,commit_free_gb\n")
        f.writelines(",".join(f"{v:.3f}" for v in r) + "\n" for r in rows)
    if rows:
        most = max(rows, key=lambda r: r[2])
        print(
            f"WATCH exit {process.returncode}, {took:.1f} s; peak promised {most[2]:.2f} GB at {most[0]:.0f} s in "
            f"{most[1]} processes; peak touched {max(r[3] for r in rows):.2f} GB; "
            f"least memory free on the machine {min(r[5] for r in rows):.2f} GB, least left to promise {min(r[6] for r in rows):.2f} GB",
            flush=True,
        )
    sys.exit(process.returncode)
