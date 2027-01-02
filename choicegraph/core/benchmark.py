"""`choicegraph benchmark PROJECT`: how long a run of the project takes on this computer, and how much memory it needs.

It compiles the kernels and builds the skim stores first, then times whole runs, one at a time, each started as
`choicegraph run` starts and seen from outside: the time, the own memory of all its processes added up, and how much of
the skim files is in memory, which is dropped before every run. A run on battery, or beside other work, does not count.
The middle run of each figure is the answer. It keeps each run in the folder, so that the same command goes on after a
stop. `choicegraph tune` is the other timing command: it finds how many blocks to run at once, and saves that.
"""

from __future__ import annotations

import hashlib
import json
import os
import statistics
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from ..machine import cores as _cores, interrupt, watch_process
from ..machine.files import delete
from ..machine.memory import machine_gb, own_bytes
from ..machine.start_process import python
from .project import Project
from .reporting.colour import mark, show
from .reporting.text_format import table
from .saved import runs
from .start_run import NotRun, RunRequest, compile_ahead

RESULT = "benchmark.json"
BUSY = 1.0  # cores that other programs may use before the computer is busy
WAIT = 600.0  # seconds it waits for the computer to be quiet
SWAP = 8.0  # GB of new swap: the run does not fit the memory, and its time says nothing
EVERY = 0.05  # seconds between two looks at the run's memory
SLOWLY = 2.0  # seconds between two looks at everything else
MEASURES = {  # key in the result: the line of the table
    "seconds": "time, seconds",
    "own_gb": "memory of its own, GB",
    "skims_gb": "skims in memory, GB",
    "total_gb": "both at one moment, GB",
}


class Uncounted(Exception):
    """A timed run that does not count: it failed, was stopped, or had other work beside it."""


@dataclass
class _Seen:
    """What was seen of one run from outside."""

    own: float = 0.0  # bytes at the peak
    skims: float = 0.0
    total: float = 0.0
    series: list[tuple[float, float]] = field(default_factory=list)  # (seconds, own GB)
    others: list[float] = field(default_factory=list)  # cores other programs used, at each look
    busiest: dict[str, int] = field(default_factory=dict)
    stop: str | None = None  # why the run was stopped


def _watch_own(pid: int, began: float, done: threading.Event, seen: _Seen) -> None:
    """The own memory of the run, often. A thread of its own: a look at the skims can take seconds, and a peak that
    comes and goes meanwhile would not be seen."""
    while not done.is_set():
        now = time.perf_counter() - began
        own = sum(own_bytes(p) or 0 for p in watch_process.family(pid))
        seen.own = max(seen.own, own)
        seen.series.append((round(now, 2), round(own / 1e9, 3)))
        done.wait(EVERY)


def _watch(pid: int, began: float, files: list | None, done: threading.Event, seen: _Seen, anyway: bool) -> None:
    """Looks at the run until it is done: at its own memory in another thread, and at everything else here, less often."""
    own = threading.Thread(target=_watch_own, args=(pid, began, done, seen), daemon=True)
    own.start()
    others = watch_process.Others()
    swapped = watch_process.swap_gb()
    others.busy(watch_process.family(pid))
    while not done.is_set():
        now = time.perf_counter() - began
        if files is not None:
            held = sum(f.resident() for f in files)
            seen.skims = max(seen.skims, held)
            seen.total = max(seen.total, held + sum(own_bytes(p) or 0 for p in watch_process.family(pid)))
        if sys.platform != "win32":  # where the whole machine is counted, the run's own work too
            busy, name = others.busy(watch_process.family(pid))
            seen.others.append(busy)
            if busy > 0.5 and name:
                seen.busiest[name] = seen.busiest.get(name, 0) + 1
        grown = None if swapped is None else (watch_process.swap_gb() or swapped) - swapped
        if not anyway and seen.stop is None:
            if watch_process.on_battery():
                seen.stop = "the computer went on battery"
            elif grown is not None and grown > SWAP:
                seen.stop = f"the computer swapped over {SWAP:.0f} GB"
            if seen.stop:
                interrupt.stop(pid, watch_process.family(pid)[1:], at_once=True)
        done.wait(min(SLOWLY, max(0.2, now / 10)))  # more often at the start, for a short run
    own.join()


def unfit(others: watch_process.Others) -> list[str]:
    """Why this computer can't be timed on now; nothing when it can."""
    found = []
    if watch_process.on_battery():
        found.append("it is on battery")
    if watch_process.low_power_mode():
        found.append("Low Power Mode is on")
    if running := watch_process.other_runs():
        found.append(f"another run is going ({running[0][:80]})")
    others.busy([])
    samples = []
    for _ in range(4):
        time.sleep(1)
        samples.append(others.busy([]))
    busy = statistics.median(cores for cores, _ in samples)
    if busy > BUSY:
        name = samples[-1][1]
        found.append(f"other programs use {busy:.1f} cores{f' ({name} most)' if name else ''}")
    return found


def _ready(anyway: bool, say: Callable[[str], None]) -> list[str]:
    """Wait until the computer is fit to time on, or refuse. With `anyway`, only say what is wrong with it."""
    others, until = watch_process.Others(), time.monotonic() + WAIT
    said = None
    while found := unfit(others):
        if anyway:
            return found
        # battery and Low Power Mode need a person; other work often ends by itself
        needs_you = any("battery" in why or "Low Power" in why for why in found)
        if needs_you or time.monotonic() > until:
            raise NotRun("this computer is not fit to time on; --anyway times it all the same", found)
        if said != found:
            say(mark("quiet", f"  waiting for the computer to be quiet: {'; '.join(found)}"))
            said = found
        time.sleep(20)
    return []


def phases(lines: list[tuple[float, str]], seconds: float) -> list[tuple[str, float, float]]:
    """(name, from, to) of the phases of a run in blocks, from the lines "-> name" that it prints."""
    starts = [(line[3:].strip(), at) for at, line in lines if line.startswith("-> ")]
    ends = [at for _, at in starts[1:]] + [seconds]
    return [(name, round(at, 1), round(end, 1)) for (name, at), end in zip(starts, ends, strict=False)]


def trace(series: list[tuple[float, float]], step: float = 2.0) -> list[float]:
    """The most memory in each `step` seconds."""
    highest: dict[int, float] = {}
    for at, gb in series:
        highest[int(at // step)] = max(gb, highest.get(int(at // step), 0.0))
    return [round(highest.get(i, 0.0), 1) for i in range(max(highest, default=-1) + 1)]


def middle(found: list[dict]) -> dict:
    """The median of each measure over the runs; None for one that was not measured."""
    out = {}
    for key in MEASURES:
        values = [run[key] for run in found]
        out[key] = None if None in values else round(statistics.median(values), 2)
    return out


def _one(command: list[str], folder: Path, number: int, files: list | None, anyway: bool) -> dict:
    """One timed run."""
    for file in files or []:
        file.drop()  # every run starts with the skims on the disk
    target = folder / "run"
    delete(target)
    lines: list[tuple[float, str]] = []
    seen, done = _Seen(), threading.Event()
    log = folder / f"run-{number}.log"
    began = time.perf_counter()
    with open(log, "w", encoding="utf-8") as out:
        process = subprocess.Popen(
            [*command, "--out", str(target)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"},
        )
        watch = threading.Thread(target=_watch, args=(process.pid, began, files, done, seen, anyway), daemon=True)
        watch.start()
        assert process.stdout is not None
        try:
            for line in process.stdout:
                lines.append((time.perf_counter() - began, line))
                out.write(line)
            code = process.wait()
        except BaseException:
            interrupt.stop(process.pid, watch_process.family(process.pid)[1:], at_once=True)
            raise
        finally:
            seconds = time.perf_counter() - began
            done.set()
            watch.join()
    if files is not None:  # what the run read is still in memory, however short it was
        seen.skims = max(seen.skims, sum(f.resident() for f in files))
        seen.total = max(seen.total, seen.skims)
    busy = sum(seen.others) / len(seen.others) if seen.others else 0.0
    why = seen.stop or (None if code == 0 else f"the run failed (exit code {code})")
    if why is None and busy > BUSY and not anyway:
        most = ", ".join(sorted(seen.busiest, key=seen.busiest.__getitem__, reverse=True)[:3])
        why = f"other programs used {busy:.1f} cores during it ({most})"
    if why:
        for _, line in lines[-15:]:
            show(line.rstrip("\n"), sys.stderr)
        raise Uncounted(
            f"run {number} does not count: {why}. Its whole output is in {log}. The runs before it are kept: "
            f"the same command with --out {folder} goes on from them"
        )
    meta = runs.read(target)
    delete(target)
    return {
        "seconds": round(seconds, 1),
        "own_gb": round(seen.own / 1e9, 2),
        "skims_gb": None if files is None else round(seen.skims / 1e9, 2),
        "total_gb": None if files is None else round(seen.total / 1e9, 2),
        "households": meta.get("households"),
        "phases": phases(lines, seconds),
        "trace": trace(seen.series),
    }


def _summary(found: list[dict], answer: dict) -> str:
    heads = [["", *[f"run {i}" for i in range(1, len(found) + 1)], "middle"]]
    rows = []
    for key, name in MEASURES.items():
        if answer[key] is None:
            continue
        form = "{:,.0f}" if key == "seconds" and answer[key] >= 100 else "{:,.1f}"
        rows.append([name, *[form.format(run[key]) for run in found], mark("strong", form.format(answer[key]))])
    return table(heads, rows)


@dataclass(frozen=True)
class Benchmark:
    """What to time. `request` is the run as `choicegraph run` would make it, `flags` the same as flags."""

    request: RunRequest
    flags: tuple[str, ...]
    shown: tuple[str, ...]  # the flags that the result names: no folders, which say where someone keeps their files
    times: int = 3
    out: Path | None = None
    anyway: bool = False


def benchmark(asked: Benchmark, say: Callable[[str], None] = show) -> dict:
    """Time the project `asked.times` times, print the figures and write them to benchmark.json. Returns them."""
    if asked.times < 1:
        raise NotRun("--runs is the number of timed runs, 1 or more")
    request = replace(asked.request, save=False, quiet=True)
    decl = request.decl()
    stamp = datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
    folder = Path(asked.out) if asked.out else decl.root / "benchmarks" / stamp
    name = decl.root.name
    # what a kept run must have in common with the runs still to do
    key = hashlib.sha256(json.dumps([runs.version(), str(decl.root.resolve()), *asked.flags]).encode()).hexdigest()[:16]
    kept: list[dict] = []
    for number in range(1, asked.times + 1):
        file = folder / f"run-{number}.json"
        if not file.exists():
            break
        record = json.loads(file.read_text(encoding="utf-8"))
        if record.pop("key", None) != key:
            raise NotRun(f"{folder} holds a benchmark of another project, version or flags: give another --out")
        kept.append(record)

    say(
        f"{mark('strong', f'benchmark: {name}')}, {asked.times} run{'s' if asked.times > 1 else ''} on this computer; "
        f"Ctrl-C keeps what is done"
    )
    problems: list[str] = []
    if len(kept) < asked.times:
        problems = _ready(asked.anyway, say)
        folder.mkdir(parents=True, exist_ok=True)  # not before: a refusal leaves nothing behind
        background = compile_ahead(replace(request, compile=True)) if request.compile else None
        if background is not None:
            say(mark("quiet", "  compiling the kernels first (not timed)"))
            background.wait()
        project = Project(request.decl(), request.packages, request.options, build=False)
        catalog = project.world.skim_catalog
        catalog.build_stores()
        folders = [*catalog.stores(), *([catalog.small_zones] if catalog.small_zones else [])]
        files = watch_process.cached_files(folders)
        command = python("-m", "choicegraph", "run", str(decl.root), *asked.flags)
        for number in range(len(kept) + 1, asked.times + 1):
            if number > 1:
                problems = sorted({*problems, *_ready(asked.anyway, say)})
            say(f"  run {number} of {asked.times}")
            record = _one(command, folder, number, files, asked.anyway)
            text = json.dumps({"key": key, **record}, indent=1)
            (folder / f"run-{number}.json").write_text(text + "\n", encoding="utf-8")
            skims = "" if record["skims_gb"] is None else f", {record['skims_gb']:.1f} GB of skims in memory"
            say(f"  took {record['seconds']:,.0f} s, {record['own_gb']:.1f} GB of memory of its own{skims}")
            kept.append(record)

    answer = middle(kept)
    by_time = sorted(kept, key=lambda r: r["seconds"])[len(kept) // 2]
    folder.mkdir(parents=True, exist_ok=True)
    memory = machine_gb()
    result = {
        "project": name,
        "households": kept[0]["households"],
        "choicegraph": runs.version(),
        "machine": watch_process.description(None if memory is None else int(memory * 1e9), _cores.machine()),
        "python": sys.version.split()[0],
        "date": datetime.now().date().isoformat(),
        "flags": " ".join(asked.shown),
        **({"not_fit": problems} if problems else {}),
        "middle": answer,
        "runs": [{k: r[k] for k in MEASURES} for r in kept],
        "trace": {"seconds": by_time["seconds"], "step_s": 2, "own_gb": by_time["trace"], "phases": by_time["phases"]},
    }
    (folder / RESULT).write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    say("")
    say(_summary(kept, answer))
    if problems:
        say(mark("bad", f"timed although {'; '.join(problems)}: don't compare these figures with others"))
    say(f"{result['households'] or 0:,} households on {result['machine']}")
    say(f"saved to {mark('next', str(folder / RESULT))}")
    return result
