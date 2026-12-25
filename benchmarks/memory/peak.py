"""Peak own memory inside each step of a choicegraph run, and where it rises.

A sampler thread reads /proc/self/statm every 20 ms (own = resident - shared pages, so the
memory-mapped skims are left out). For every step it prints

  PEAK <step> <seconds> before <GB> peak <GB> (+rise) after <GB> [gc <GB> trim <GB>]

and, for a step that rises by more than 0.2 GB, a memory trail for each function that was
running while memory rose by more than 60 MB:

  <file> <function>   +rise   L<line> <own when the line was first seen> > <highest own on it> ...

A line's first number is what everything before it had reached, so the rise belongs to the
lines before it and to the line itself up to its second number. Polars and kernel memory
are seen (tracemalloc sees neither); --trace STEPS adds tracemalloc for NumPy and Python.

    uv run python benchmarks/memory/peak.py PROJECT DATA SKIMS HOUSEHOLDS OUT [--probe] [--teardown] [--trace a,b]
    uv run python benchmarks/memory/peak.py --slope OUT_A,OUT_B     # KB per household from two sizes

It measures the checkout it sits in (benchmarks/memory/measure.py makes the project).
--slope: no run; reads the peaks.json of two runs at different sizes and prints each step's
rise at both and the KB of peak own memory it adds per household.
PROJECT: a region project (benchmarks/kernels/region_project.py builds one). DATA, SKIMS: the
region's data folder and skim store. HOUSEHOLDS: a number, or all. Linux only.
--probe: after each step also own after gc.collect() and after malloc_trim(0).
--teardown: at the end, the inventory by holder and what the process gives back as each is dropped.
Run warm (a first run compiles kernels and adds about 0.6 GB that is not the model's).
"""

import argparse
import gc
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def slope(a: str, b: str) -> None:
    """Each step's peak at two sizes (two OUT folders) and the KB per household between them."""
    runs = [json.loads((Path(p) / "peaks.json").read_text()) for p in (a, b)]
    hh = [r["counts"]["households"] for r in runs]
    print(f"{'step':42s} {hh[0]:>9,d} {hh[1]:>9,d}  KB/household")
    for x, y in zip(runs[0]["rows"], runs[1]["rows"]):
        px, py = x["peak"] - x["before"], y["peak"] - y["before"]
        print(
            f"{x['step']:42s} {px / 1e9:8.2f}G {py / 1e9:8.2f}G  {(y['peak'] - x['peak']) / 1e3 / (hh[1] - hh[0]):8.1f}"
        )


if "--slope" in sys.argv:
    slope(*sys.argv[sys.argv.index("--slope") + 1].split(","))
    raise SystemExit

ap = argparse.ArgumentParser()
ap.add_argument("project")
ap.add_argument("data")
ap.add_argument("skims")
ap.add_argument("households")
ap.add_argument("out", type=Path)
ap.add_argument("--gc", action="store_true", help="gc.collect() before each step, so a step starts from what is held")
ap.add_argument(
    "--probe", action="store_true", help="after each step: own, own after gc.collect(), own after malloc_trim(0)"
)
ap.add_argument("--trace", default="", help="steps to trace NumPy/Python allocations in (tracemalloc), comma-separated")
ap.add_argument("--teardown", action="store_true")
ap.add_argument("--interval", type=float, default=0.02)
ap.add_argument("--option", action="append", default=[])
args = ap.parse_args()
sys.path.insert(0, str(REPO))
spec = importlib.util.spec_from_file_location("measure", REPO / "benchmarks/memory/measure.py")
measure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(measure)

import ctypes

libc = ctypes.CDLL("libc.so.6")
PAGE = os.sysconf("SC_PAGE_SIZE")


def own() -> int:
    with open("/proc/self/statm") as f:
        p = f.read().split()
    return (int(p[1]) - int(p[2])) * PAGE


import tracemalloc

TRACE = {x for x in args.trace.split(",") if x}
tr = {"on": False, "max": 0, "snap": None, "own_at": 0}
state = {"step": "(load)", "max": 0, "stack": None, "t_max": 0.0, "samples": 0}
main_id = threading.main_thread().ident
stop = False
seen = {}  # (id(frame), name) -> record: own at entry, highest own, the lines it was seen on with own then
trails = []


def sampler():
    while not stop:
        v = own()
        state["samples"] += 1
        fr = sys._current_frames().get(main_id)
        chain = []
        while fr is not None:
            if "choicegraph" in fr.f_code.co_filename:
                chain.append(fr)
            fr = fr.f_back
        alive = set()
        for f in chain:
            k = (id(f), f.f_code.co_name)
            alive.add(k)
            e = seen.get(k)
            if e is None:
                seen[k] = e = {
                    "fn": f"{Path(f.f_code.co_filename).name} {f.f_code.co_name}",
                    "entry": v,
                    "max": v,
                    "trail": [[f.f_lineno, v, v]],
                }
            elif e["trail"][-1][0] != f.f_lineno:
                e["trail"].append([f.f_lineno, v, v])
            if v > e["max"]:
                e["max"] = v
            if v > e["trail"][-1][2]:
                e["trail"][-1][2] = v
        for k in [k for k in seen if k not in alive]:
            e = seen.pop(k)
            if e["max"] - e["entry"] > 60e6:
                trails.append(e)
        if v > state["max"]:
            state["max"] = v
            state["t_max"] = time.perf_counter()
            state["stack"] = [
                f"{Path(f.f_code.co_filename).name}:{f.f_lineno} {f.f_code.co_name}" for f in reversed(chain)
            ][-12:]
        del chain, fr
        if tr["on"]:
            cur, _ = tracemalloc.get_traced_memory()
            if cur > tr["max"] * 1.08 + 5e6:
                tr["max"] = cur
                tr["snap"] = tracemalloc.take_snapshot()
                tr["own_at"] = v
        time.sleep(args.interval)


th = threading.Thread(target=sampler, daemon=True)
th.start()

args.out.mkdir(parents=True, exist_ok=True)
options = {"inputs_dir": args.data, "skims_dir": args.skims}
if args.households != "all":
    options["sample"] = args.households
for o in args.option:
    k, v = o.split("=", 1)
    options[k] = v
project = measure.make_project(args.project, args.out / "run", options)
project.log._stream_to(tempfile.mkdtemp(prefix="cg-log-"))
rows = []
original = project._run_logged


def run_logged(pkg, i, mode):
    if args.gc:
        gc.collect()
    label = pkg.steps[i].label
    before = own()
    state.update(step=label, max=before, stack=None, t_max=time.perf_counter(), samples=0)
    if label in TRACE:
        tracemalloc.start(18)
        tr.update(on=True, max=0, snap=None)
    t = time.perf_counter()
    result = original(pkg, i, mode)
    seconds = time.perf_counter() - t
    after = own()
    if label in TRACE:
        tr["on"] = False
        cur, peak_traced = tracemalloc.get_traced_memory()
        print(
            f"  TRACE {label}: own +{(state['max'] - before) / 1e9:.2f} GB; traced NumPy/Python peak {peak_traced / 1e9:.2f} GB, at best snapshot {tr['max'] / 1e9:.2f} GB (own then +{(tr['own_at'] - before) / 1e9:.2f})"
        )
        if tr["snap"] is not None:
            for st in tr["snap"].statistics("traceback")[:9]:
                if st.size < 4e6:
                    break
                frames = [f"{Path(f.filename).name}:{f.lineno}" for f in st.traceback if "choicegraph" in f.filename][
                    -7:
                ]
                print(f"     {st.size / 1e6:8.1f} MB x{st.count:<5d} " + " < ".join(reversed(frames)))
        tracemalloc.stop()
        tr["snap"] = None
    probe = {}
    if args.probe:
        n = gc.collect()
        g = own()
        libc.malloc_trim(0)
        probe = {"collected": n, "after_gc": g, "after_trim": own()}
    rows.append(
        {
            "step": label,
            "seconds": round(seconds, 2),
            "before": before,
            "peak": max(state["max"], after),
            "after": after,
            "at": round(state["t_max"] - t, 2),
            "samples": state["samples"],
            "stack": state["stack"],
            **probe,
        }
    )
    r = rows[-1]
    time.sleep(0.05)
    mine = sorted(trails, key=lambda e: e["entry"] - e["max"])[:14]
    trails.clear()
    r["trails"] = mine
    if (r["peak"] - before) > 0.2e9:
        for e in mine:
            if "project.py _run" in e["fn"] or "simulate" in e["fn"]:
                continue
            steps_ = [f"L{l} {a / 1e9:.2f}>{m / 1e9:.2f}" for l, a, m in e["trail"]]
            keep = [
                steps_[i]
                for i in range(len(steps_))
                if i == 0
                or i == len(steps_) - 1
                or abs(e["trail"][i][1] - e["trail"][i - 1][1]) > 25e6
                or e["trail"][i][2] - e["trail"][i][1] > 25e6
            ]
            print(f"     {e['fn']:44s} +{(e['max'] - e['entry']) / 1e9:.2f}  " + " ".join(keep[:16]))
    print(
        f"  PEAK {label:42s} {seconds:6.1f}s before {before / 1e9:5.2f} peak {r['peak'] / 1e9:5.2f} (+{(r['peak'] - before) / 1e9:5.2f}) after {after / 1e9:5.2f}"
        + (
            f" gc {probe['after_gc'] / 1e9:5.2f} trim {probe['after_trim'] / 1e9:5.2f} ({probe['collected']} objs)"
            if probe
            else ""
        ),
        flush=True,
    )
    return result


project._run_logged = run_logged
t0 = time.perf_counter()
project.simulate(mode="micro")
stop = True
print(f"  TOTAL {time.perf_counter() - t0:.1f}s end own {own() / 1e9:.2f}", flush=True)
counts = {n: project.world.snapshot().raw(n).height for n in project.world._rows}
(args.out / "peaks.json").write_text(json.dumps({"rows": rows, "counts": counts}, indent=1))
if args.teardown:
    h = measure.held(project)
    print(
        "  HELD", json.dumps({k: round(v / 1e6, 1) for k, v in h.items()}), "total MB", round(sum(h.values()) / 1e6, 1)
    )
    print("  SMAPS", json.dumps({k: round(v / 1e6) for k, v in measure.smaps().items()}))
    import collections

    reg = collections.Counter()
    for line in open("/proc/self/smaps"):
        p = line.split()
        if len(p) >= 5 and "-" in p[0] and not p[0].endswith(":"):
            name = p[5] if len(p) > 5 else "(anon)"
        elif p and p[0] == "Private_Dirty:":
            key = (
                name
                if name in ("(anon)", "[heap]", "[stack]")
                else ("numba/llvm" if "llvm" in name or "numba" in name else "files")
            )
            reg[key] += int(p[1])
    print("  PRIVATE DIRTY MB", {k: round(v / 1024) for k, v in reg.items()})
    measure.teardown(project, args.out)
print("  DIGEST", json.dumps(measure.digest(project)))
