"""Capture the output that docs/quickstart.md shows, from a real run of examples/mtc_loop.

    python docs/capture_mtc_loop.py MTC_DATA LINKS CACHE_DIR OUT_DIR

MTC_DATA is the data folder of `activitysim create -e prototype_mtc`, and LINKS the
road network made by benchmarks/aequilibrae/network.py. The docs build can't do this
itself, because it needs the data, the download and about two minutes, so the output is
kept in docs/mtc_loop_output/ and made again with this script when the example changes.

It also draws network.svg: the roads' PM congestion in the first pass, and how much each
link's time moved from one pass to the next. The assignment overwrites its
assignment/links.parquet every pass, so the run is watched and each version copied as it
appears. That needs the network's nodes (CACHE_DIR, where network.py downloaded them).
"""

import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import polars as pl

HOUSEHOLD = 72220  # the one whose reasons project.yaml keeps
ROOT = Path(__file__).resolve().parents[1]
LOOPS = 'cg.load("runs/mtc_loop").log.loops.select("iteration", "demand_change", "trips", "skim_change", "gap", "converged")'


def main(data: Path, links: Path, cache: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:

        def shell(name: str, shown: str, argv: list[str], watch: bool = False) -> str:
            proc = subprocess.Popen(argv, cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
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
                line for line in done.stdout.splitlines() if "Warning" not in line and not line.startswith("  return ")
            )
            (out / f"{name}.txt").write_text(
                (shown + "\n" + text.replace(f"{ROOT}/", "").replace(f"{tmp}/", "")).rstrip() + "\n"
            )
            return done.stdout

        def command(name: str, *args: str, shown: str | None = None, watch: bool = False) -> None:
            real = [str(ROOT / a) if a.startswith("examples/") else a for a in args]
            shell(
                name,
                "$ choicegraph " + " ".join(shown.split() if shown else args),
                [sys.executable, "-m", "choicegraph", *real],
                watch,
            )

        project = "examples/mtc_loop"
        command("lint", "lint", project)
        command(
            "run",
            "run", project, "--option", f"data_dir={data}", "--option", f"links={links}", "--out", "runs/mtc_loop",
            shown=f"run {project} --option data_dir=/tmp/asim/prototype_mtc/data --option links=network/links.parquet --out runs/mtc_loop",
            watch=True,
        )  # fmt: skip
        lines = (out / "run.txt").read_text().splitlines()
        first = next(i for i, line in enumerate(lines) if line.startswith("  pass 1 done")) + 1
        last = max(i for i, line in enumerate(lines) if ", pass " in line)
        (out / "run-short.txt").write_text("\n".join([*lines[:first], "  ...", *lines[last:]]) + "\n")
        (out / "run.txt").unlink()
        shell("loops", f">>> import choicegraph as cg\n>>> {LOOPS}", [sys.executable, "-c", f"import choicegraph as cg; print({LOOPS})"])  # fmt: skip
        command("explain-shares", "explain", "runs/mtc_loop", "tour_mode_choice", "--shares")
        command("explain-household", "explain", "runs/mtc_loop", "tour_mode_choice", "--where", f"household={HOUSEHOLD}", "--top", "3")  # fmt: skip
        summary = (Path(tmp) / "runs" / "mtc_loop" / "summaries" / "trips_by_mode_count.csv").read_text()
        (out / "summary.txt").write_text("$ cat runs/mtc_loop/summaries/trips_by_mode_count.csv\n" + summary)
        passes = sorted((Path(tmp) / "passes").glob("*.parquet"))
        (out / "network.svg").write_text(draw_network(passes, links, cache))


def _copy_passes(tmp: Path, stop: threading.Event) -> None:
    """Keep each version of the assignment's links table, for as long as the run goes on."""
    source, seen = tmp / "runs" / "mtc_loop" / "assignment" / "links.parquet", 0.0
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


# One blue ramp for how full the roads are, blue to red either side of grey for a change in time (the
# data-viz skill's default palette); all drawn on a white surface.
BLUES = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#1b64be", "#0e3d7e"]
DIVERGING = ["#0e3d7e", "#2370cd", "#84b9f3", "#efefef", "#f2a3a3", "#ec4647", "#a31d1e"]
INK, MUTED, GRID = "#191919", "#666666", "#d9d9d9"


def draw_network(passes: list[Path], links: Path, cache: Path) -> str:
    """Four maps of the roads that the sample's drivers load: the PM peak's volume over capacity in the
    first pass, then the change in each link's PM time since the pass before (the first against empty roads)."""
    sys.path.insert(0, str(ROOT / "benchmarks" / "aequilibrae"))
    import network

    nodes = network.read_dbf(cache / "freeflow_nodes.dbf")
    corner = {int(n): (x, y) for n, x, y in nodes.select("N", "X", "Y").iter_rows()}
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
    pad = 0.04 * max(np.ptp(xs), np.ptp(ys))
    x0, x1 = np.percentile(xs, 1) - pad, np.percentile(xs, 99) + pad
    y0, y1 = np.percentile(ys, 1) - pad, np.percentile(ys, 99) + pad
    inside = (
        (ends[:, [0, 2]].max(1) >= x0) & (ends[:, [0, 2]].min(1) <= x1)
        & (ends[:, [1, 3]].max(1) >= y0) & (ends[:, [1, 3]].min(1) <= y1)
    )  # fmt: skip
    times = [roads["free_flow_time"].to_numpy()] + [p["time"].to_numpy() for p in pm]
    changes = [times[k] - times[k - 1] for k in range(1, len(times))]
    tops = [max(float(np.percentile(np.abs(c)[inside & loaded], 99)), 0.001) for c in changes]  # each map's own scale
    vc = pm[0]["volume_to_capacity"].to_numpy()
    panels = [("Pass 1: PM peak, volume over capacity", None)] + [
        (f"Pass {k}: change in PM time " + ("since empty roads" if k == 1 else f"since pass {k - 1}"), changes[k - 1])
        for k in range(1, len(pm) + 1)
    ]
    width, height, gap = 380.0, 330.0, 16.0
    scale = min(width / (x1 - x0), height / (y1 - y0))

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

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total:.0f} {2 * pitch - 14:.0f}" font-family="system-ui, sans-serif">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
    ]
    for i, (title, change) in enumerate(panels):
        out.append(f'<g transform="translate({cell(i)[0]:.0f},{cell(i)[1] + 46:.0f})">')
        out.append(f'<text y="-26" font-size="13" font-weight="600" fill="{INK}">{title}</text>')
        if change is None:
            note = f"the {loaded.sum():,} links that carry cars, over the rest of the roads"
        else:
            moved = change[inside & loaded]
            note = f"mean {np.abs(moved).mean():.3f} min, largest {np.abs(moved).max():.2f} min"
        out.append(f'<text y="-10" font-size="11" fill="{MUTED}">{note}</text>')
        out.append(f'<rect width="{width}" height="{height}" fill="#ffffff" stroke="{GRID}"/>')
        out.append(f'<clipPath id="c{i}"><rect width="{width}" height="{height}"/></clipPath>')
        out.append(f'<g clip-path="url(#c{i})" stroke-linecap="round">')
        strokes = {(GRID, 0.6): [segment(k) for k in np.flatnonzero(inside & ~loaded)]}  # the other roads, for context
        for k in np.flatnonzero(inside & loaded):
            if change is None:
                strokes.setdefault((BLUES[min(int(vc[k] / 0.25), len(BLUES) - 1)], 1.6), []).append(segment(k))
            else:
                step = int(round(np.clip(change[k] / tops[i - 1], -1, 1) * 3)) + 3
                strokes.setdefault((DIVERGING[step], 1.6 if step != 3 else 0.8), []).append(segment(k))
        out += paths(strokes)
        out.append("</g></g>")
    for i in range(len(panels)):
        out.append(
            f'<g transform="translate({cell(i)[0]:.0f},{cell(i)[1] + height + 46 + 18:.0f})" font-size="10" fill="{MUTED}">'
        )
        if i == 0:
            out.append('<text y="22" font-size="11">Volume over capacity</text>')
            for j, colour in enumerate(BLUES):
                out.append(f'<rect x="{130 + j * 28}" width="26" height="12" fill="{colour}"/>')
                out.append(f'<text x="{130 + j * 28}" y="26">{j * 0.25:g}{"+" if j == len(BLUES) - 1 else ""}</text>')
        else:
            top = tops[i - 1]
            out.append('<text y="22" font-size="11">Change in minutes</text>')
            for j, colour in enumerate(DIVERGING):
                out.append(f'<rect x="{130 + j * 28}" width="26" height="12" fill="{colour}"/>')
            for j in (0, 3, 6):
                out.append(f'<text x="{143 + j * 28}" y="26" text-anchor="middle">{(j - 3) * top / 3:+.3g}</text>')
        out.append("</g>")
    out.append("</svg>")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    main(*(Path(a).resolve() for a in sys.argv[1:5]))
