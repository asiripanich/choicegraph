"""Capture the output that docs/mtc-loop.md shows, from a real run of the whole-region MTC loop.

    python docs/capture_mtc_loop.py WORK OUT_DIR [KEEP_DIR]

WORK is the folder `python examples/mtc/loop-region/build.py WORK --households 50000` made: the project,
and the tables of the road network and its nodes. The docs build can't do this
itself, because it needs the data, the download and about ten minutes, so the output is kept in
docs/mtc_loop_output/ and made again with this script when the example changes.

It keeps the two files of settings of the project, checks it, runs it, explains its choices, and draws the charts and network.svg: the roads'
PM flows in the last pass, and how much each link's time moved from one pass to the next. The assignment
overwrites its outputs/aequilibrae/links.parquet every pass, so the run is watched and each version copied as it
appears.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from html import escape
from pathlib import Path

import numpy as np
import polars as pl
import yaml
from _coloured import coloured  # these two are beside this file
from _look import FONT, token

import choicegraph as cg
from choicegraph.core.reporting.colour import plain

UNTIL = 0.01  # the loop's `until:` in package.yaml
ROOT = Path(__file__).resolve().parents[1]
COLOURS = {**os.environ, "FORCE_COLOR": "1", "TERM": "xterm-256color"}  # the pages show a command's own colours
LOOPS = 'cg.load("WORK/run").log.loops.select("iteration", "demand_change", "trips", "skim_change", "gap", "converged")'


def main(work: Path, out: Path, keep: Path | None = None) -> None:
    out.mkdir(parents=True, exist_ok=True)
    project, links = work / "project", work / "links.parquet"
    settings = yaml.safe_load((project / "project.yaml").read_text(encoding="utf-8"))
    household = settings["save"]["reasons"]["households"][0]
    with tempfile.TemporaryDirectory() as tmp:

        def shell(name: str, shown: str, argv: list[str], watch: bool = False) -> str:
            proc = subprocess.Popen(
                argv, cwd=tmp, env=COLOURS, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8"
            )
            stop = threading.Event()
            watcher = threading.Thread(target=_copy_passes, args=(Path(tmp), stop))
            if watch:  # the run: keep what each pass assigned
                watcher.start()
            output, _ = proc.communicate()
            stop.set()
            if watch:
                watcher.join()
            done = subprocess.CompletedProcess(argv, proc.returncode, output)
            if done.returncode:
                raise RuntimeError(f"{shown} failed:\n{done.stdout}")
            text = "\n".join(
                line
                for line in done.stdout.splitlines()
                if "Warning" not in line and not line.startswith(("  return ", "  val = "))
            )
            for real, nice in (
                (f"{ROOT}/", ""),
                (f"{work}/", "WORK/"),
                (str(work), "WORK"),
                (f"{tmp}/run", "WORK/run"),
                (f"{tmp}/", ""),
            ):
                text = text.replace(real, nice)
            (out / f"{name}.txt").write_text((shown + "\n" + text).rstrip() + "\n", encoding="utf-8")
            return done.stdout

        def command(name: str, *args: str, watch: bool = False) -> None:
            real = [str(project) if a == "WORK/project" else "run" if a == "WORK/run" else a for a in args]
            shell(name, "$ choicegraph " + " ".join(args), [sys.executable, "-m", "choicegraph", *real], watch)

        def explain(name: str, *args: str) -> None:
            """An answer of `explain` in its colours, as the page shows it."""
            real = [sys.executable, "-m", "choicegraph", "explain", "run", "tour_mode_choice", *args]
            lines = subprocess.run(
                real, cwd=tmp, env=COLOURS, stdout=subprocess.PIPE, encoding="utf-8", check=True
            ).stdout.splitlines()
            if name == "explain-analytic":  # one tour type's modes are enough
                lines = [*lines[:12], "  ...", *lines[-2:]]
            shown = " ".join(["$ choicegraph explain WORK/run tour_mode_choice", *args])
            (out / f"{name}.html").write_text(coloured("\n".join([shown, *lines])), encoding="utf-8")

        for name in ("project", "local"):  # the two files of settings that build.py wrote
            text = (project / f"{name}.yaml").read_text(encoding="utf-8")
            text = text.replace(f"{ROOT}/", "").replace(f"{work}/", "WORK/").replace(str(work), "WORK")
            (out / f"region-{name}.yaml").write_text(text, encoding="utf-8")
        command("check", "check", "WORK/project")
        command("run", "run", "WORK/project", "--out", "run", watch=True)
        shown = (out / "run.txt").read_text(encoding="utf-8").splitlines()
        shown[0] = "$ choicegraph run WORK/project --out WORK/run"
        (out / "run.txt").write_text("\n".join(shown) + "\n", encoding="utf-8")
        lines = shown
        first = next(i for i, line in enumerate(lines) if plain(line).startswith("pass 1 done")) + 1
        last = max(i for i, line in enumerate(lines) if re.match(r"-> pass \d+, blocks", plain(line)))
        (out / "run-short.txt").write_text("\n".join([*lines[:first], "...", *lines[last:]]) + "\n", encoding="utf-8")
        (out / "run.txt").unlink()
        shell("loops", f">>> import choicegraph as cg\n>>> {LOOPS}", [sys.executable, "-c", f"import choicegraph as cg; print({LOOPS.replace('WORK/run', 'run')})"])  # fmt: skip
        explain("explain-shares", "--shares")
        explain("explain-household", "--where", f"household={household}")
        saved = cg.load(Path(tmp) / "run")
        tours = saved.log.where(model="tour_mode_choice").where(household=household).frame
        tour = tours.sort("prob")["key"][0]  # the least likely choice has the most to explain
        explain("explain-tour", "--where", f"key={tour}")
        explain("explain-detail", "--where", f"key={tour}", "--detail")
        explain("explain-model")
        explain("explain-option", "--where", "option=WALK")
        explain("explain-what-if-tour", "--where", f"key={tour}", "--what-if")
        explain("explain-what-if", "--where", "option=WALK", "--what-if")
        explain("explain-parking", "--what-if", "parking=2")
        explain("explain-analytic", "--shares", "--analytic", "--by", "tour_type")
        (out / "run-folder.txt").write_text(_tree(Path(tmp) / "run", "WORK/run"), encoding="utf-8")
        steps = (Path(tmp) / "run" / "steps.csv").read_text(encoding="utf-8").splitlines()
        (out / "steps.txt").write_text("\n".join(["$ head -5 WORK/run/steps.csv", *steps[:5]]) + "\n", encoding="utf-8")
        table = saved.log.where(model="tour_mode_choice").shares().sort("share", descending=True)
        (out / "mode-shares.html").write_text(
            _figure(_bars(dict(zip(table["label"], table["share"])), "Tours by mode")), encoding="utf-8"
        )
        loops = saved.log.loops
        changes = dict(zip(loops["iteration"], loops["demand_change"]))
        skims = dict(zip(loops["iteration"], loops["skim_change"]))
        (out / "convergence.html").write_text(_figure(_convergence(changes, skims, UNTIL)), encoding="utf-8")
        seconds = float(
            re.search(r"^done in ([\d.]+) s", plain("\n".join(lines)), re.M).group(1)
        )  # as the run printed it
        (out / "time.html").write_text(_figure(_time_chart(Path(tmp) / "run", seconds)), encoding="utf-8")
        summaries = Path(tmp) / "run" / "outputs" / "activitysim" / "summaries"
        summary = (summaries / "trips_by_mode_count.csv").read_text(encoding="utf-8")
        (out / "summary.txt").write_text(
            "$ cat WORK/run/outputs/activitysim/summaries/trips_by_mode_count.csv\n" + summary, encoding="utf-8"
        )
        passes = sorted((Path(tmp) / "passes").glob("*.parquet"), key=lambda p: int(p.stem))
        if keep:  # to draw the maps again without the run, and to look up the numbers that the page says
            keep.mkdir(parents=True, exist_ok=True)
            shutil.copytree(Path(tmp) / "run", keep / "run", dirs_exist_ok=True)
            for p in passes:
                shutil.copy(p, keep / p.name)
        (out / "network.svg").write_text(draw_network(passes, links), encoding="utf-8")


def _copy_passes(tmp: Path, stop: threading.Event) -> None:
    """Keep each version of the assignment's links table, for as long as the run goes on."""
    source, seen = tmp / "run" / "outputs" / "aequilibrae" / "links.parquet", 0.0
    while not stop.wait(0.3):
        try:
            changed = source.stat().st_mtime
            if changed > seen:
                time.sleep(0.5)  # let the write finish
                (tmp / "passes").mkdir(exist_ok=True)
                shutil.copy(source, tmp / "passes" / f"{len(list((tmp / 'passes').iterdir())) + 1}.parquet")
                seen = changed
        except FileNotFoundError:
            pass


# One violet ramp for how full the roads are; violet to orange either side of grey for less and more time (_static/style.css).
RAMP = [token(f"ramp-{k}") for k in range(1, 7)]
DIVERGING = [token(k) for k in ("ramp-6", "high", "high-soft", "line", "low-soft", "low", "low-deep")]
INK, MUTED, GRID, PAPER = token("ink"), token("mid"), token("line"), token("paper")


def draw_network(passes: list[Path], links: Path) -> str:
    """Four maps of the roads: the change in each link's PM time (from empty roads to the first pass, from the
    first to the second, and from the one before the last to the last), then the last pass's PM peak (each link's
    width is its flow and its colour its volume over capacity)."""
    nodes = pl.read_parquet(links.with_name("nodes.parquet"))
    narrower = float(np.cos(np.radians(nodes["lat"].mean())))  # than a degree of latitude, here
    corner = {n: (lon * narrower, lat) for n, lon, lat in nodes.select("node", "lon", "lat").iter_rows()}
    pm = [pl.read_parquet(p).filter(pl.col("period") == "PM").sort("link_id") for p in passes]
    roads = (
        pl.read_parquet(links)
        .select("link_id", "from_node", "to_node", "free_flow_time")
        .filter(pl.col("link_id").is_in(pm[0]["link_id"].implode()))  # the run keeps the links between its own zones
        .sort("link_id")
    )
    ends = np.array([[*corner[a], *corner[b]] for a, b in roads.select("from_node", "to_node").iter_rows()])
    loaded = np.any([p["volume"].to_numpy() > 0.5 for p in pm], axis=0)
    xs, ys = np.r_[ends[loaded, 0], ends[loaded, 2]], np.r_[ends[loaded, 1], ends[loaded, 3]]
    pad = 0.02 * max(np.ptp(xs), np.ptp(ys))
    x0, x1 = np.percentile(xs, 0.5) - pad, np.percentile(xs, 99.5) + pad
    y0, y1 = np.percentile(ys, 0.5) - pad, np.percentile(ys, 99.5) + pad
    inside = (
        (ends[:, [0, 2]].max(1) >= x0) & (ends[:, [0, 2]].min(1) <= x1)
        & (ends[:, [1, 3]].max(1) >= y0) & (ends[:, [1, 3]].min(1) <= y1)
    )  # fmt: skip
    times = [roads["free_flow_time"].to_numpy()] + [p["time"].to_numpy() for p in pm]
    n = len(pm)
    steps = sorted({1, 2, n} if n > 2 else range(1, n + 1))[:3]  # the change from times[k - 1] to times[k]
    changes = {k: times[k] - times[k - 1] for k in steps}
    tops = {k: max(float(np.percentile(np.abs(c)[inside & loaded], 99)), 0.001) for k, c in changes.items()}
    vc, flow = pm[-1]["volume_to_capacity"].to_numpy(), pm[-1]["volume"].to_numpy()
    flow_top = max(float(np.percentile(flow[inside & loaded], 99)), 1.0)
    panels = [
        (f"Pass {k}: change in PM time " + ("since empty roads" if k == 1 else f"since pass {k - 1}"), changes[k], k)
        for k in steps
    ] + [(f"Pass {n}: PM peak roads", None, 0)]  # the changes settling, in order, then where the roads end up
    scale = 540.0 / max(x1 - x0, y1 - y0)  # the longer side is 540 pixels; the map keeps the region's shape
    width, height, gap = round((x1 - x0) * scale), round((y1 - y0) * scale), 24.0

    def px(x: float, y: float) -> tuple[float, float]:
        return (x - x0) * scale, height - (y - y0) * scale

    def segment(k: int) -> str:
        (ax, ay), (bx, by) = px(*ends[k, :2]), px(*ends[k, 2:])
        return f"M{ax:.0f} {ay:.0f}L{bx:.0f} {by:.0f}"

    def paths(strokes: dict[tuple[str, float], list[str]]) -> list[str]:
        """One path for each colour and width, not one line for each link: the file is a tenth the size."""
        return [
            f'<path d="{"".join(d)}" stroke="{c}" stroke-width="{w}" fill="none"/>' for (c, w), d in strokes.items()
        ]

    total, pitch = 2 * width + gap, height + 110

    def cell(i: int) -> tuple[float, float]:
        return (i % 2) * (width + gap), (i // 2) * pitch  # two maps a row

    drawn = (
        np.hypot(*(np.c_[ends[:, 0] - ends[:, 2], ends[:, 1] - ends[:, 3]] * scale).T) >= 0.5
    )  # at least half a pixel
    seen: set[tuple[int, int]] = set()
    base: list[str] = []
    joins = roads.select("from_node", "to_node").to_numpy()
    for k in np.flatnonzero(inside):
        a, b = int(joins[k, 0]), int(joins[k, 1])
        if (min(a, b), max(a, b)) not in seen:  # a road's two directions are one line
            seen.add((min(a, b), max(a, b)))
            base.append(segment(k))
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total:.0f} {2 * pitch - 14:.0f}" font-family="{FONT}">',
        f'<rect width="100%" height="100%" fill="{PAPER}"/>',
        f'<defs><path id="roads" d="{"".join(base)}" stroke="{GRID}" stroke-width="0.4" fill="none"/></defs>',
    ]  # the roads are drawn once, grey, under each map; a map then draws over them only the links worth a colour
    for i, (title, change, key) in enumerate(panels):
        out.append(f'<g transform="translate({cell(i)[0]:.0f},{cell(i)[1] + 46:.0f})">')
        out.append(f'<text class="cg-title" y="-26">{title}</text>')
        if change is None:
            note = "width is flow, colour is volume over capacity"
        else:
            moved = change[inside & loaded]
            note = f"mean {np.abs(moved).mean():.3f} min, largest {np.abs(moved).max():.2f} min"
        out.append(f'<text y="-10" font-size="12" fill="{MUTED}">{note}</text>')
        out.append(f'<rect width="{width}" height="{height}" fill="{PAPER}" stroke="{GRID}"/>')
        out.append(f'<clipPath id="c{i}"><rect width="{width}" height="{height}"/></clipPath>')
        out.append(f'<g clip-path="url(#c{i})" stroke-linecap="round"><use href="#roads"/>')
        strokes: dict[tuple[str, float], list[str]] = {}
        if change is None:
            order = np.flatnonzero(inside & loaded & drawn & (vc >= 0.25))
            order = order[np.argsort(flow[order])]  # the busiest roads on top
            for k in order:
                colour = RAMP[min(int(vc[k] / 0.25), len(RAMP) - 1)]
                thick = round(0.5 + 2.5 * min(flow[k] / flow_top, 1.0) ** 0.5, 1)
                strokes.setdefault((colour, thick), []).append(segment(k))
        else:
            top = tops[key]
            level = np.round(np.clip(change / top, -1, 1) * 3).astype(int) + 3
            for k in np.flatnonzero(inside & loaded & drawn & (level != 3)):  # a link that moved little keeps its grey
                strokes.setdefault((DIVERGING[level[k]], 1.0), []).append(segment(k))
        out += paths(strokes)
        out.append("</g></g>")
    legend = max(125, width - 212)
    for i, (_, _, key) in enumerate(panels):
        out.append(
            f'<g transform="translate({cell(i)[0]:.0f},{cell(i)[1] + height + 46 + 18:.0f})" font-size="11" fill="{MUTED}">'
        )
        if key == 0:
            out.append('<text y="22" font-size="12">Volume over capacity</text>')
            for j, colour in enumerate(RAMP):
                out.append(f'<rect x="{legend + j * 30}" width="28" height="12" fill="{colour}"/>')
                out.append(f'<text x="{legend + j * 30}" y="26">{j * 0.25:g}{"+" if j == len(RAMP) - 1 else ""}</text>')
        else:
            top = tops[key]
            out.append('<text y="22" font-size="12">Change in minutes</text>')
            for j, colour in enumerate(DIVERGING):
                out.append(f'<rect x="{legend + j * 30}" width="28" height="12" fill="{colour}"/>')
            for j, at, anchor in ((0, 0, "start"), (3, 104, "middle"), (6, 208, "end")):
                out.append(f'<text x="{legend + at}" y="26" text-anchor="{anchor}">{(j - 3) * top / 3:+.3g}</text>')
        out.append("</g>")
    out.append("</svg>")
    return "\n".join(out) + "\n"


def _tree(folder: Path, name: str, depth: int = 2) -> str:
    """The saved run's folders and files, down to `depth` levels."""
    lines = [f"{name}/"]

    def walk(path: Path, indent: str, level: int) -> None:
        for entry in sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name)):
            lines.append(f"{indent}{entry.name}{'/' if entry.is_dir() else ''}")
            if entry.is_dir() and level < depth:
                walk(entry, indent + "  ", level + 1)
            elif entry.is_dir():
                lines[-1] += "  ..."

    walk(folder, "  ", 1)
    return "\n".join(lines) + "\n"


# ---- charts -----------------------------------------------------------------


def _figure(svg: str) -> str:
    return f'<div class="cg-figure">\n{svg}</div>\n'


def _svg(width: int, height: int, label: str, body: list[str]) -> str:
    head = (
        f'<svg class="cg-chart" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'role="img" aria-label="{escape(label)}">'
    )
    return "\n".join([head, *body, "</svg>"]) + "\n"


def _bars(shares: dict[str, float], title: str) -> str:
    """Horizontal bars, largest first, each with its share at the end."""
    width, row, left, right, top = 640, 30, 132, 60, 34
    span = width - left - right
    top_share = max(shares.values())
    body = [f'<text class="cg-title" x="0" y="16">{escape(title)}</text>']
    for i, (mode, share) in enumerate(shares.items()):
        y = top + i * row
        w = max(span * share / top_share, 4)
        r = min(4.0, w)
        bar = f"M{left},{y} h{w - r:.1f} a{r},{r} 0 0 1 {r},{r} v{18 - 2 * r} a{r},{r} 0 0 1 -{r},{r} h-{w - r:.1f} z"
        body += [
            f'<text class="cg-label" x="{left - 10}" y="{y + 13}" text-anchor="end">{escape(mode)}</text>',
            f'<path class="cg-bar" d="{bar}"><title>{escape(mode)}: {share:.1%} of tours</title></path>',
            f'<text class="cg-value" x="{left + w + 8:.1f}" y="{y + 13}">{share:.1%}</text>',
        ]
    height = top + len(shares) * row
    body.append(f'<line class="cg-axis" x1="{left}" y1="{top - 6}" x2="{left}" y2="{height - 6}"/>')
    summary = ", ".join(f"{mode} {share:.0%}" for mode, share in shares.items())
    return _svg(width, height, f"{title}: {summary}", body)


def _convergence(changes: dict[int, float | None], skims: dict[int, float], until: float) -> str:
    """Two panels: the share of car trips that moved (the loop's until:) and the most a skim cell moved."""
    width, height, top, bottom, gap = 640, 262, 64, 30, 56
    last = max(changes)
    panel = (width - gap) / 2

    def nice_step(top_value: float) -> float:
        """The smallest 1, 2 or 5 times a power of ten that puts at most five gridlines above zero."""
        for power in range(-4, 4):
            for base in (1, 2, 5):
                if top_value / (base * 10.0**power) <= 5:
                    return base * 10.0**power
        return top_value

    def panel_body(x0: float, title: str, values: dict[int, float | None], fmt, rule=None) -> list[str]:
        left, right = x0 + 52, x0 + panel - 16
        known = {k: v for k, v in values.items() if v is not None}
        top_value = max([*known.values(), *([rule[0]] if rule else [])])
        step = nice_step(top_value)
        y_max = step * (int(top_value / step - 1e-9) + 1)

        def x(iteration: int) -> float:
            return left + (right - left) * (iteration - 1) / max(last - 1, 1)

        def y(value: float) -> float:
            return top + (height - top - bottom) * (1 - value / y_max)

        out = [f'<text class="cg-label" x="{x0}" y="{top - 22}">{escape(title)}</text>']
        for i in range(int(round(y_max / step)) + 1):
            tick = i * step
            out += [
                f'<line class="cg-grid" x1="{left}" y1="{y(tick):.1f}" x2="{right:.1f}" y2="{y(tick):.1f}"/>',
                f'<text class="cg-tick" x="{left - 8}" y="{y(tick) + 4:.1f}" text-anchor="end">{fmt(tick)}</text>',
            ]
        for iteration in values:
            out.append(
                f'<text class="cg-tick" x="{x(iteration):.1f}" y="{height - 8}" text-anchor="middle">{iteration}</text>'
            )
        if rule:
            out += [
                f'<line class="cg-rule" x1="{left}" y1="{y(rule[0]):.1f}" x2="{right:.1f}" y2="{y(rule[0]):.1f}"/>',
                f'<text class="cg-tick" x="{left + 6:.1f}" y="{y(rule[0]) - 6:.1f}">{escape(rule[1])}</text>',
            ]
        for k, v in values.items():
            if v is None:
                out.append(f'<text class="cg-tick" x="{x(k) + 8:.1f}" y="{y(0) - 8:.1f}">no earlier pass</text>')
        points = [(x(k), y(v)) for k, v in known.items()]
        path = " ".join(f"{'M' if i == 0 else 'L'}{px:.1f},{py:.1f}" for i, (px, py) in enumerate(points))
        out.append(f'<path class="cg-line cg-s1" d="{path}"/>')
        for (k, v), (px, py) in zip(known.items(), points):
            out += [
                f'<circle class="cg-point cg-s1" cx="{px:.1f}" cy="{py:.1f}" r="4"><title>iteration {k}: {fmt(v)}</title></circle>',
                f'<text class="cg-value" x="{px + (-8 if k == last else 8):.1f}" y="{py + (18 if k == last else -8):.1f}"'
                f' text-anchor="{"end" if k == last else "start"}">{fmt(v)}</text>',
            ]
        return out

    body = ['<text class="cg-title" x="0" y="16">How the loop settles, by iteration</text>']
    body += panel_body(
        0,
        "Share of car trips that moved",
        changes,
        lambda v: f"{v:.1%}" if v else "0%",
        (until, f"until: {until:.0%}"),
    )
    body += panel_body(panel + gap, "Most a skim cell moved (minutes)", skims, lambda v: f"{v:.2f}" if v else "0")
    moved = {k: v for k, v in changes.items() if v is not None}
    label = (
        "Two charts by iteration. Car trips that moved: none for iteration 1, which has no earlier pass, then "
        + ", ".join(f"{v:.1%} in iteration {k}" for k, v in moved.items())
        + f"; the loop stops under {until:.0%}. Most a skim cell moved: "
        + ", ".join(f"{v:.2f} minutes in iteration {k}" for k, v in skims.items())
        + "."
    )
    return _svg(width, height, label, body)


def _time_chart(run: Path, total: float) -> str:
    """Where the run's time went: one bar for each pass, models before the assignment, and what comes before the
    loop and after it. A run in blocks adds up right too: a step's own seconds are those of its slowest block."""
    events = [json.loads(line) for line in (run / "progress.jsonl").read_text(encoding="utf-8").splitlines()]
    passes = [e for e in events if e["event"] == "pass"]
    ended = datetime.fromisoformat(json.loads((run / "run.json").read_text(encoding="utf-8"))["ended"])
    after = (ended.replace(tzinfo=None) - datetime.fromisoformat(passes[-1]["at"]).replace(tzinfo=None)).total_seconds()
    supply = (pl.col("package") == "aequilibrae") & pl.col("loop").is_not_null()
    steps = pl.read_csv(run / "steps.csv").filter(supply)
    rows: list[tuple[str, list[tuple[str, float]]]] = []
    rows.append(("Set-up", [("set-up", total - after - sum(e["seconds"] for e in passes))]))
    for e in passes:
        roads = steps.filter(pl.col("iteration") == e["iteration"])["seconds"].sum()
        rows.append((f"Pass {e['iteration']}", [("models", e["seconds"] - roads), ("road assignment", roads)]))
    rows.append(("Outputs", [("outputs", after)]))
    width, row, left, right, top = 640, 30, 90, 70, 58
    span = width - left - right
    longest = max(sum(v for _, v in parts) for _, parts in rows)
    classes = {"set-up": "cg-f-rest", "models": "cg-f1", "road assignment": "cg-f-soft", "outputs": "cg-f-rest"}
    body = [
        f'<text class="cg-title" x="0" y="16">Where {total:.0f} seconds went</text>',
        '<rect class="cg-f1" x="0" y="27" width="12" height="12"/><text class="cg-tick" x="18" y="37">models</text>',
        '<rect class="cg-f-soft" x="86" y="27" width="12" height="12"/><text class="cg-tick" x="104" y="37">road assignment</text>',
        '<rect class="cg-f-rest" x="222" y="27" width="12" height="12"/><text class="cg-tick" x="240" y="37">set-up and outputs</text>',
    ]
    for i, (name, parts) in enumerate(rows):
        y, x = top + i * row, left
        body.append(f'<text class="cg-label" x="{left - 10}" y="{y + 13}" text-anchor="end">{name}</text>')
        for what, seconds in parts:
            w = span * seconds / longest
            body.append(
                f'<rect class="{classes[what]}" x="{x:.1f}" y="{y}" width="{w:.1f}" height="18"><title>{what}: {seconds:.0f} s</title></rect>'
            )
            x += w
        body.append(f'<text class="cg-value" x="{x + 8:.1f}" y="{y + 13}">{sum(v for _, v in parts):.0f} s</text>')
    body.append(f'<line class="cg-axis" x1="{left}" y1="{top - 6}" x2="{left}" y2="{top + len(rows) * row - 6}"/>')
    summary = "; ".join(f"{name} {sum(v for _, v in parts):.0f} s" for name, parts in rows)
    return _svg(width, top + len(rows) * row, f"Where {total:.0f} seconds went: {summary}", body)


if __name__ == "__main__":
    main(*(Path(a).resolve() for a in sys.argv[1:4]))
