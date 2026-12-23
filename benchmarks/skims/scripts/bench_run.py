"""One whole run (or several at once) of `choicegraph run` with its memory measured, for float32 vs compact skims.

    python bench_run.py --store STORE --data DATA --cache KERNELS --out RUN PROJECT [PROJECT ...]
        [--evict STORE ...] [--prewarm] [--until STEP] [--households N] [--label L]

Starts `choicegraph run` once for each PROJECT folder at the same time (different folders can
hold different seeds), all on STORE, and samples once a second until they end:
    * the machine's used memory (MemTotal - MemAvailable), its peak;
    * each process's RSS and PSS (/proc/PID/smaps_rollup), the last sample of each and the peak RSS;
    * after the run, the bytes of STORE's files that sit in the page cache (mincore).
Before it starts, the files of every --evict store leave the page cache (posix_fadvise), and
--prewarm reads STORE's files into it, so that a run starts warm or cold as asked. A run that
leaves the machine under 600 MB available is killed (and says so) before the kernel does it.
Writes OUT/bench.json (OUT is the run folder of the first project; the others add _2, _3).
"""

import argparse
import ctypes
import json
import mmap
import os
import subprocess
import sys
import time
from pathlib import Path

PAGE = mmap.PAGESIZE


def files(store: Path) -> list[Path]:
    return sorted(p for p in store.iterdir() if p.is_file())


def evict(store: Path) -> None:
    for p in files(store):
        fd = os.open(p, os.O_RDONLY)
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(fd)


def prewarm(store: Path) -> float:
    t = time.perf_counter()
    buf = bytearray(16 << 20)
    for p in files(store):
        with open(p, "rb", buffering=0) as fh:
            while fh.readinto(buf):
                pass
    return time.perf_counter() - t


def resident_bytes(store: Path) -> tuple[int, int]:
    """(bytes of the store's files in the page cache, bytes of the files), by mincore."""
    libc = ctypes.CDLL(None, use_errno=True)
    libc.mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
    resident = total = 0
    for p in files(store):
        size = p.stat().st_size
        total += size
        if not size:
            continue
        with open(p, "rb") as fh:
            m = mmap.mmap(
                fh.fileno(), size, access=mmap.ACCESS_COPY
            )  # private: pages are not touched, and ctypes may view it
            view = ctypes.c_char.from_buffer(m)
            pages = (size + PAGE - 1) // PAGE
            vec = (ctypes.c_ubyte * pages)()
            if libc.mincore(ctypes.addressof(view), size, vec) != 0:
                raise OSError(ctypes.get_errno(), "mincore")
            resident += sum(v & 1 for v in vec) * PAGE
            del view
            m.close()
    return min(resident, total), total


def smaps(pid: int) -> dict[str, int]:
    out = {}
    try:
        for line in open(f"/proc/{pid}/smaps_rollup"):
            k, _, v = line.partition(":")
            if v.strip().endswith("kB"):
                out[k] = int(v.split()[0]) * 1024
        for line in open(f"/proc/{pid}/status"):
            if line.startswith(("VmHWM", "VmRSS")):
                out[line.split(":")[0]] = int(line.split()[1]) * 1024
    except OSError:
        pass
    return out


def available() -> tuple[int, int, int]:
    """(used memory: MemTotal - MemAvailable, MemAvailable, and everything not free: used plus the page cache)."""
    info = {}
    for line in open("/proc/meminfo"):
        k, _, v = line.partition(":")
        info[k] = int(v.split()[0]) * 1024
    return info["MemTotal"] - info["MemAvailable"], info["MemAvailable"], info["MemTotal"] - info["MemFree"]


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("projects", nargs="+", type=Path)
    cli.add_argument("--store", type=Path, required=True, help="the skim store: a folder named skims")
    cli.add_argument("--data", type=Path, required=True)
    cli.add_argument("--cache", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--evict", type=Path, action="append", default=[])
    cli.add_argument("--prewarm", action="store_true")
    cli.add_argument("--until")
    cli.add_argument("--households", type=int)
    cli.add_argument("--label", default="")
    a = cli.parse_args()
    for store in a.evict:
        evict(store)
    warm_s = prewarm(a.store) if a.prewarm else 0.0
    base_used, _, base_all = available()
    env = {**os.environ, "CHOICEGRAPH_CACHE": str(a.cache)}
    procs = []
    for k, project in enumerate(a.projects):
        out = a.out if k == 0 else a.out.with_name(f"{a.out.name}_{k + 1}")
        cmd = [
            "choicegraph", "run", str(project), "--inputs-dir", str(a.data), "--skims-dir", str(a.store.parent),
            "--option", "save.reasons=none", "--out", str(out),
        ]  # fmt: skip
        if a.until:
            cmd += ["--until", a.until]
        if a.households:
            cmd += ["--sample", str(a.households)]
        log = open(f"{out}.log", "w")
        procs.append((subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env), out))
    start = time.perf_counter()
    peak_used, peak_all, last, hwm, killed = 0, 0, {}, {}, False
    ends: dict[int, float] = {}
    while len(ends) < len(procs):
        for p, _ in procs:
            if p.pid not in ends and p.poll() is not None:
                ends[p.pid] = time.perf_counter() - start
        used, avail, everything = available()
        peak_used, peak_all = max(peak_used, used), max(peak_all, everything)
        for p, _ in procs:
            if p.poll() is None:
                s = smaps(p.pid)
                if s:
                    last[p.pid] = s
                    hwm[p.pid] = max(hwm.get(p.pid, 0), s.get("Rss", 0), s.get("VmHWM", 0))
        if avail < 600 << 20 and not killed:
            killed = True
            for p, _ in procs:
                p.kill()
        time.sleep(1.0)
    res, total = resident_bytes(a.store)
    result = {
        "label": a.label, "store": str(a.store), "processes": len(procs), "households": a.households,
        "wall_s": [round(ends[p.pid], 1) for p, _ in procs], "exit": [p.returncode for p, _ in procs],
        "killed_for_memory": killed,
        "machine_used_peak_gb": round((peak_used) / 1e9, 2), "machine_used_before_gb": round(base_used / 1e9, 2),
        "machine_with_cache_peak_gb": round(peak_all / 1e9, 2), "machine_with_cache_before_gb": round(base_all / 1e9, 2),
        "prewarm_s": round(warm_s, 1),
        "peak_rss_gb": [round(hwm.get(p.pid, 0) / 1e9, 2) for p, _ in procs],
        "end_rss_gb": [round(last.get(p.pid, {}).get("Rss", 0) / 1e9, 2) for p, _ in procs],
        "end_pss_gb": [round(last.get(p.pid, {}).get("Pss", 0) / 1e9, 2) for p, _ in procs],
        "end_pss_file_gb": [round(last.get(p.pid, {}).get("Pss_File", 0) / 1e9, 2) for p, _ in procs],
        "end_pss_anon_gb": [round(last.get(p.pid, {}).get("Pss_Anon", 0) / 1e9, 2) for p, _ in procs],
        "store_bytes": total, "store_resident_bytes": res,
    }  # fmt: skip
    a.out.parent.mkdir(parents=True, exist_ok=True)
    Path(f"{a.out}_bench.json").write_text(json.dumps(result, indent=1))
    print(json.dumps(result))
    sys.exit(max(p.returncode or 0 for p, _ in procs))
