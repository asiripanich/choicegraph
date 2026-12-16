"""A run in blocks against a run in one piece: memory summed over every live process, time and DIGEST.

    uv run python benchmarks/memory/blocks.py PROJECT DATA SKIMS OUT [--blocks B --at-once K | --workers N] [--option k=v ...]

Runs `choicegraph run PROJECT --out OUT/run [--blocks B --at-once K]` as a child and every 20 ms adds up the own
memory (resident minus shared pages: /proc/PID/statm, so the memory-mapped skims are left out) of the child and every
process it has started. Prints

  PEAK  <GB> at <seconds> s (<what was alive>)     the highest sum over all live processes, and when
  STAGE <name> <GB>                                  the highest sum while that part ran: part 1, part 2 in blocks, part 3,
                                                     and for a loop each pass's parts ("pass 2, part 1 together",
                                                     "pass 2, once": the process that assigns the roads)
  TIME  <seconds>                                    wall time of the whole command
  DIGEST {...}                                       height and row hash of households, persons, tours, trips

The part is read from the command's own lines that start with "-> ", which say which part begins. Without --blocks it
is the run of one piece. Compare the DIGESTs of runs of the same project and households: they must be equal.
Linux only. benchmarks/memory/README.md says how to get DATA and SKIMS.
"""

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PAGE = os.sysconf("SC_PAGE_SIZE")


def own(pid: int) -> int:
    try:
        with open(f"/proc/{pid}/statm") as f:
            _, resident, shared = (int(x) * PAGE for x in f.read().split()[:3])
        return resident - shared
    except (OSError, ValueError):
        return 0


def children(pid: int) -> list[int]:
    found = []
    try:
        for task in os.listdir(f"/proc/{pid}/task"):
            with open(f"/proc/{pid}/task/{task}/children") as f:
                found += [int(x) for x in f.read().split()]
    except OSError:
        pass
    return found


def tree(pid: int) -> list[int]:
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        out.append(p)
        todo += children(p)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("data")
    ap.add_argument("skims")
    ap.add_argument("out", type=Path)
    ap.add_argument("--blocks", type=int)
    ap.add_argument("--at-once", type=int)
    ap.add_argument("--workers", type=int, help="run with --workers N (worker processes over household slices)")
    ap.add_argument("--option", action="append", default=[])
    ap.add_argument("--interval", type=float, default=0.02)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    run = args.out / "run"
    cmd = [
        sys.executable,
        "-m",
        "choicegraph",
        "run",
        args.project,
        "--out",
        str(run),
        "--no-compile",
        "--option",
        f"data_dir={args.data}",
        "--option",
        f"skim_store={args.skims}",
    ]
    for o in args.option:
        cmd += ["--option", o]
    if args.blocks:
        cmd += ["--blocks", str(args.blocks)]
    if args.at_once:
        cmd += ["--at-once", str(args.at_once)]
    if args.workers:
        cmd += ["--workers", str(args.workers)]
    state = {"peak": 0, "at": 0.0, "alive": 0, "stage": "start" if args.blocks else "one piece", "stages": {}}
    stop = threading.Event()
    t0 = time.perf_counter()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=REPO)

    def sample() -> None:
        while not stop.is_set():
            pids = tree(proc.pid)
            total = sum(own(p) for p in pids)
            state["alive"] = len(pids) - 1
            if total > state["peak"]:
                state["peak"], state["at"], state["alive_at"] = total, time.perf_counter() - t0, len(pids) - 1
            s = state["stage"]
            state["stages"][s] = max(state["stages"].get(s, 0), total)
            time.sleep(args.interval)

    threading.Thread(target=sample, daemon=True).start()
    for line in proc.stdout:  # type: ignore[union-attr]
        sys.stdout.write(line)
        if line.startswith("-> "):
            state["stage"] = line[3:].strip()
    proc.wait()
    stop.set()
    wall = time.perf_counter() - t0
    print(
        f"PEAK  {state['peak'] / 1e9:.2f} GB at {state['at']:.0f} s ({state.get('alive_at', 0)} child processes alive)"
    )
    for k, v in state["stages"].items():
        print(f"STAGE {k:10s} {v / 1e9:.2f} GB")
    print(f"TIME  {wall:.0f} s")
    if proc.returncode:
        raise SystemExit(f"the run stopped with code {proc.returncode}")
    sys.path.insert(0, str(REPO))
    spec = importlib.util.spec_from_file_location("measure", REPO / "benchmarks/memory/measure.py")
    measure = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(measure)  # type: ignore[union-attr]
    from choicegraph.core.project import Project

    project = Project.load(run)
    print("DIGEST", json.dumps(measure.digest(project)))


if __name__ == "__main__":
    main()
