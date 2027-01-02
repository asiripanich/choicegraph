"""Run one command and record its time and memory:
time_command.py [--kill-above-gb GB] [--max-cpu-ratio R] OUT.json CWD COMMAND...

Samples the memory of the command and everything it starts every 0.1 s (resident set
size, so memory-mapped skim pages count while they are in memory), and keeps the
command's output lines with the second each one appeared. It only reads /proc or
`ps`, so it needs nothing installed. Single-threaded libraries by default (set
BENCH_THREADS to change that; BENCH_THREADS=all sets none, so the command's own core
rules apply), because the benchmark compares code, not core counts.

Two checks mark a run as failed in OUT.json (`"failed": "over 16 GB"`) and exit 1:

- `--kill-above-gb GB`: when the summed resident memory of the command and everything
  it started passes GB, the whole tree is stopped (SIGTERM, then SIGKILL). macOS has no
  hard memory cap (RLIMIT_RSS is ignored), so this stands in for one. Resident memory
  counts memory-mapped skim pages while they are in memory (about 3 GB on the full
  MTC region), which choicegraph's own summed peak per phase leaves out; both are
  reported, never mixed.
- `--max-cpu-ratio R`: after the run, CPU time (user + system, all children) divided by
  wall time must be at most R. A run meant to use one core passes at 1.05.
"""

import argparse
import json
import os
import resource
import signal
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


def tree(root: int) -> tuple[set[int], int]:
    """The pids of root and everything it started, and their summed resident bytes."""
    table = _proc_table()
    family, grew = {root}, True
    while grew:
        grew = False
        for pid, (parent, _) in table.items():
            if parent in family and pid not in family:
                family.add(pid)
                grew = True
    return family, sum(table[pid][1] for pid in family if pid in table)


def tree_rss(root: int) -> int:
    return tree(root)[1]


def stop_tree(proc: subprocess.Popen, pids: set[int], wait: float = 5.0) -> None:
    """SIGTERM every process of the tree, give the command `wait` seconds to exit, then SIGKILL the whole tree."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in pids:
            try:
                os.kill(pid, sig)
            except OSError:
                pass  # already gone
        if sig == signal.SIGTERM:
            deadline = time.monotonic() + wait
            while proc.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--kill-above-gb", type=float, default=None, help="stop the run when its tree's resident memory passes this"
    )
    ap.add_argument(
        "--max-cpu-ratio", type=float, default=None, help="fail the run when CPU time / wall time is above this"
    )
    ap.add_argument("out_json")
    ap.add_argument("cwd")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args()
    out_json, cwd, cmd = args.out_json, args.cwd, args.cmd
    env = dict(os.environ)
    threads = os.environ.get("BENCH_THREADS", "1")
    for name in THREAD_VARS:
        if threads == "all":  # the command decides: no variable is set, and an inherited one is dropped
            env.pop(name, None)
        else:
            env[name] = threads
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
    peak, memory, failed = 0, [], None
    while proc.poll() is None:
        family, rss = tree(proc.pid)
        peak = max(peak, rss)
        memory.append((round(time.perf_counter() - t0, 2), round(rss / 1e9, 4)))
        if args.kill_above_gb is not None and rss / 1e9 > args.kill_above_gb:
            failed = f"over {args.kill_above_gb:g} GB"
            print(
                f"harness: {rss / 1e9:.2f} GB resident in the process tree, above {args.kill_above_gb:g} GB: stopping it",
                flush=True,
            )
            stop_tree(proc, family)
            break
        time.sleep(interval)
    proc.wait()
    wall = time.perf_counter() - t0
    reader.join()
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    cpu = usage.ru_utime + usage.ru_stime
    if failed is None and args.max_cpu_ratio is not None and cpu / wall > args.max_cpu_ratio:
        failed = f"cpu/wall {cpu / wall:.2f} above {args.max_cpu_ratio:g}"
    unit = 1 if sys.platform == "darwin" else 1024  # ru_maxrss is bytes on macOS, KB on Linux
    result = {
        "cmd": cmd,
        "rc": proc.returncode,
        "wall_s": wall,
        "cpu_s": cpu,
        "cpu_wall": cpu / wall,
        "failed": failed,
        "maxrss_gb": usage.ru_maxrss * unit / 1e9,
        "peak_sampled_gb": peak / 1e9,
        "load_before": load_before,
        "load_after": os.getloadavg(),
        "memory": memory,
        "lines": lines,
    }
    with open(out_json, "w") as f:
        json.dump(result, f)
    print(
        f"rc={proc.returncode} wall={wall:.1f}s cpu={cpu:.1f}s cpu/wall={cpu / wall:.2f} peak={peak / 1e9:.2f}GB"
        + (f" FAILED: {failed}" if failed else "")
    )
    if failed:
        return 1
    return proc.returncode or 0


if __name__ == "__main__":
    sys.exit(main())
