"""Run one command and record its time and memory: harness.py OUT.json CWD COMMAND...

Samples the memory of the command and everything it starts every 0.1 s (resident set
size, so memory-mapped skim pages count while they are in memory), and keeps the
command's output lines with the second each one appeared. It only reads /proc or
`ps`, so it needs nothing installed. Single-threaded libraries by default (set
BENCH_THREADS to change that), because the benchmark compares code, not core counts.
"""

import json
import os
import resource
import subprocess
import sys
import threading
import time

THREAD_VARS = (
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "NUMBA_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
    "POLARS_MAX_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "RAYON_NUM_THREADS",
)


def _proc_table() -> dict[int, tuple[int, int]]:
    """pid -> (parent pid, resident bytes) for every process."""
    table: dict[int, tuple[int, int]] = {}
    if os.path.isdir("/proc/self"):
        page = os.sysconf("SC_PAGE_SIZE")
        for name in os.listdir("/proc"):
            if name.isdigit():
                try:
                    with open(f"/proc/{name}/stat") as f:
                        fields = f.read().rsplit(")", 1)[1].split()
                    table[int(name)] = (int(fields[1]), int(fields[21]) * page)
                except (OSError, IndexError, ValueError):
                    continue
        return table
    out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,rss="], capture_output=True, text=True).stdout
    for line in out.splitlines():
        pid, ppid, rss = line.split()
        table[int(pid)] = (int(ppid), int(rss) * 1024)
    return table


def tree_rss(root: int) -> int:
    table = _proc_table()
    family, grew = {root}, True
    while grew:
        grew = False
        for pid, (parent, _) in table.items():
            if parent in family and pid not in family:
                family.add(pid)
                grew = True
    return sum(table[pid][1] for pid in family if pid in table)


def main() -> int:
    out_json, cwd, *cmd = sys.argv[1:]
    env = dict(os.environ)
    for name in THREAD_VARS:
        env[name] = os.environ.get("BENCH_THREADS", "1")
    env["PYTHONUNBUFFERED"] = "1"
    interval = 0.1 if os.path.isdir("/proc/self") else 0.5
    load_before = os.getloadavg()
    t0 = time.perf_counter()
    proc = subprocess.Popen(
        cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1
    )
    lines: list[tuple[float, str]] = []

    def read() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            lines.append((round(time.perf_counter() - t0, 3), line.rstrip("\n")))

    reader = threading.Thread(target=read)
    reader.start()
    peak, memory = 0, []
    while proc.poll() is None:
        rss = tree_rss(proc.pid)
        peak = max(peak, rss)
        memory.append((round(time.perf_counter() - t0, 2), round(rss / 1e9, 4)))
        time.sleep(interval)
    wall = time.perf_counter() - t0
    reader.join()
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    unit = 1 if sys.platform == "darwin" else 1024  # ru_maxrss is bytes on macOS, KB on Linux
    result = {
        "cmd": cmd,
        "rc": proc.returncode,
        "wall_s": wall,
        "cpu_s": usage.ru_utime + usage.ru_stime,
        "maxrss_gb": usage.ru_maxrss * unit / 1e9,
        "peak_sampled_gb": peak / 1e9,
        "load_before": load_before,
        "load_after": os.getloadavg(),
        "memory": memory,
        "lines": lines,
    }
    with open(out_json, "w") as f:
        json.dump(result, f)
    print(f"rc={proc.returncode} wall={wall:.1f}s cpu={result['cpu_s']:.1f}s peak={peak / 1e9:.2f}GB")
    return proc.returncode or 0


if __name__ == "__main__":
    sys.exit(main())
