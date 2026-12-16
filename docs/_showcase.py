"""What a user sees, made at docs build time: the output of the commands on the example
city and charts of its results, so the pages always show what the code does today.

conf.py calls `build()`, which runs two projects:

    examples/travel_loop   one year, demand and supply repeated until they agree
    examples/urban         land use, demography and travel, 2026 to 2040

Everything lands in docs/_generated/showcase/:

    lint.txt, graph.txt, run.txt, ...        a command and what it printed
    mode-shares.html                         bar chart of the year's tour modes
    convergence.html                         line chart of the loop settling
    mode-shares-by-year.html                 line chart of tour mode shares over the years
    workflow.html, loop.html, run-flow.html  the diagrams in docs/_static/, ready to include

The charts are drawn here as SVG, so the docs need no plotting library. A page takes
one in with `{raw} html` and `:file:`, which puts the SVG in the page itself: its
colours are CSS variables set in docs/_static/showcase.css, so it follows furo's light
and dark themes, and hovering over a bar or a point shows its value.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from html import escape
from pathlib import Path

BASE_YEAR = 2025  # the year examples/travel_loop runs
LATER_YEAR = 2031  # a year of examples/urban to ask about
SERIES = 7  # colours in showcase.css: --cg-series-1 ... --cg-series-7
LOOPS = 'cg.load("runs/travel").log.loops.select("iteration", "demand_change", "trips", "skim_change", "converged")'


def build(docs: Path, root: Path) -> None:
    import choicegraph as cg

    out = docs / "_generated" / "showcase"
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        runs = Path(tmp) / "runs"

        def shell(name: str, shown: str, argv: list[str]) -> str:
            """Run ARGV from the temporary folder and write SHOWN and the output to NAME.txt."""
            done = subprocess.run(argv, cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if done.returncode:
                raise RuntimeError(f"{shown} failed:\n{done.stdout}")
            text = (shown + "\n" + done.stdout).replace(f"{root}/", "").replace(f"{tmp}/", "")
            (out / f"{name}.txt").write_text(text.rstrip() + "\n")
            return done.stdout

        def command(name: str, *args: str) -> None:
            """`choicegraph ARGS`, with paths as a user in the repository would type them."""
            real = [str(root / a) if a.startswith("examples/") else a for a in args]
            shell(name, "$ choicegraph " + " ".join(args), [sys.executable, "-m", "choicegraph", *real])

        # one year, demand and supply repeated until they agree
        project = "examples/travel_loop"
        command("lint", "lint", project)
        command("graph", "graph", project, "-o", "travel.html")
        command(
            "coefficients", "coefficients", "examples/urban/packages/travel/models/tour_mode.yaml", "asc"
        )  # the loop shares it
        command("run", "run", project, "--out", "runs/travel")
        lines = (out / "run.txt").read_text().splitlines()
        first = next(i for i, line in enumerate(lines) if line.startswith("  pass 1 done")) + 1
        last = max(i for i, line in enumerate(lines) if ", pass " in line)
        (out / "run-short.txt").write_text("\n".join([*lines[:first], "  ...", *lines[last:]]) + "\n")
        steps = (runs / "travel" / "steps.csv").read_text().splitlines()
        (out / "steps.txt").write_text("\n".join(["$ head -5 runs/travel/steps.csv", *steps[:5]]) + "\n")
        shell("loops", f">>> import choicegraph as cg\n>>> {LOOPS}", [sys.executable, "-c", f"import choicegraph as cg; print({LOOPS})"])  # fmt: skip
        command("explain-shares", "explain", "runs/travel", "tour_mode", "--shares")
        command("explain-analytic", "explain", "runs/travel", "tour_mode", "--shares", "--analytic", "--by", "period")
        one_year = cg.load(runs / "travel")
        household, tour = _a_household(one_year)
        command("explain-household", "explain", "runs/travel", "tour_mode", "--where", f"household={household}", "--top", "3")  # fmt: skip
        command("explain-tour", "explain", "runs/travel", "tour_mode", "--where", f"key={tour}")
        (out / "run-folder.txt").write_text(_tree(runs / "travel", "runs/travel"))
        summary = (runs / "travel" / "summaries" / "mode_share.csv").read_text()
        (out / "summary.txt").write_text("$ cat runs/travel/summaries/mode_share.csv\n" + summary)
        year_shares = _mode_shares(one_year, runs / "travel")[BASE_YEAR]
        loops = one_year.log.loops

        # three packages, year after year
        command("run-years", "run", "examples/urban", "--out", "runs/urban", "-q")
        command("explain-zone", "explain", "runs/urban", "firm_location", "--year", str(LATER_YEAR), "--where", "chosen_zone=412")  # fmt: skip
        shares = _mode_shares(cg.load(runs / "urban"), runs / "urban")

    modes = list(year_shares)  # largest first; a mode keeps its colour in both charts
    colour = {mode: i % SERIES + 1 for i, mode in enumerate(modes)}
    (out / "mode-shares.html").write_text(_figure(_bars(year_shares, f"Work tours by mode, {BASE_YEAR}")))
    (out / "mode-shares-by-year.html").write_text(_figure(_lines(shares, modes, colour)))
    changes = dict(zip(loops["iteration"].to_list(), loops["demand_change"].to_list()))
    (out / "convergence.html").write_text(_figure(_convergence(changes, _until(root / "examples" / "travel_loop"))))
    for diagram in ("workflow", "loop", "mtc-cycle", "run-flow", "code-map"):
        (out / f"{diagram}.html").write_text(_figure((docs / "_static" / f"{diagram}.svg").read_text()))


def _until(project: Path) -> float:
    """The stopping rule of the project's loop."""
    import yaml

    steps = yaml.safe_load((project / "packages" / "travel" / "package.yaml").read_text())["steps"]
    return next(float(s["loop"]["until"]["demand_change"]) for s in steps if "loop" in s)


def _a_household(saved) -> tuple[int, int]:
    """A household with three work tours, and one of those tours: something for
    `explain --where household=...` to show whatever the example's data is today."""
    tours = saved.log.where(model="tour_mode", year=BASE_YEAR)
    for household in saved.view("households", BASE_YEAR)["hh_id"].to_list():
        keys = tours.where(household=household).frame["key"].to_list()
        if len(keys) == 3:
            return household, min(keys)
    raise RuntimeError(f"no household of the example city has three tours in {BASE_YEAR}")


def _mode_shares(saved, run: Path) -> dict[int, dict[str, float]]:
    """{year: {mode: share of that year's tours}}, read from the saved run's choice log."""
    log = saved.log
    years = sorted(int(p.name.split("=")[1]) for p in (run / "log" / "choices").glob("year=*"))
    out = {}
    for year in years:
        table = log.where(model="tour_mode", year=year).shares().sort("share", descending=True)
        out[year] = dict(zip(table["label"].to_list(), table["share"].to_list()))
    return out


def _tree(folder: Path, name: str) -> str:
    """The saved run's folders and files, with one year of the choice log opened."""
    lines = [f"{name}/"]

    def walk(path: Path, indent: str) -> None:
        entries = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name))
        years = [p for p in entries if p.name.startswith("year=")]
        if len(years) > 2:  # one folder per year: show the first and count the rest
            entries = [p for p in entries if p not in years[1:]]
        for entry in entries:
            lines.append(f"{indent}{entry.name}{'/' if entry.is_dir() else ''}")
            if entry.is_dir():
                walk(entry, indent + "  ")
        if len(years) > 2:
            lines.append(f"{indent}... {len(years) - 1} more years")

    walk(folder, "  ")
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
    width, row, left, right, top = 640, 30, 110, 60, 34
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
            f'<path class="cg-bar" d="{bar}"><title>{escape(mode)}: {share:.1%} of work tours</title></path>',
            f'<text class="cg-value" x="{left + w + 8:.1f}" y="{y + 13}">{share:.1%}</text>',
        ]
    height = top + len(shares) * row
    body.append(f'<line class="cg-axis" x1="{left}" y1="{top - 6}" x2="{left}" y2="{height - 6}"/>')
    summary = ", ".join(f"{mode} {share:.0%}" for mode, share in shares.items())
    return _svg(width, height, f"{title}: {summary}", body)


def _lines(shares: dict[int, dict[str, float]], modes: list[str], colour: dict[str, int]) -> str:
    """One line per mode over the years, named at its right end."""
    width, height, left, right, top, bottom = 640, 320, 44, 120, 34, 30
    years = sorted(shares)
    ceiling = max(max(year.values()) for year in shares.values())
    ticks = [t / 20 for t in range(0, int(ceiling * 20) + 2)]  # every 5%
    y_max = ticks[-1]

    def x(year: int) -> float:
        return left + (width - left - right) * (year - years[0]) / (years[-1] - years[0])

    def y(share: float) -> float:
        return top + (height - top - bottom) * (1 - share / y_max)

    body = [f'<text class="cg-title" x="0" y="16">Share of work tours by mode, {years[0]} to {years[-1]}</text>']
    for tick in ticks:
        body += [
            f'<line class="cg-grid" x1="{left}" y1="{y(tick):.1f}" x2="{x(years[-1]):.1f}" y2="{y(tick):.1f}"/>',
            f'<text class="cg-tick" x="{left - 8}" y="{y(tick) + 4:.1f}" text-anchor="end">{tick:.0%}</text>',
        ]
    for year in years:
        if (year - years[0]) % 5 == 0 or year == years[-1]:
            body.append(f'<text class="cg-tick" x="{x(year):.1f}" y="{height - 8}" text-anchor="middle">{year}</text>')

    ends = {mode: y(shares[years[-1]].get(mode, 0.0)) for mode in modes}
    label_y = _spread(ends, gap=15, low=top, high=height - bottom)
    for mode in modes:
        points = [(x(year), y(shares[year].get(mode, 0.0))) for year in years]
        path = " ".join(f"{'M' if i == 0 else 'L'}{px:.1f},{py:.1f}" for i, (px, py) in enumerate(points))
        cls = f"cg-s{colour[mode]}"
        body.append(f'<path class="cg-line {cls}" d="{path}"/>')
        end_x, end_y = points[-1]
        body += [
            f'<line class="cg-leader" x1="{end_x + 4:.1f}" y1="{end_y:.1f}" x2="{end_x + 14:.1f}" y2="{label_y[mode]:.1f}"/>',
            f'<circle class="cg-dot {cls}" cx="{end_x + 20:.1f}" cy="{label_y[mode]:.1f}" r="4"/>',
            f'<text class="cg-label" x="{end_x + 29:.1f}" y="{label_y[mode] + 4:.1f}">{escape(mode)}</text>',
        ]
    for mode in modes:  # hover targets on top of every line
        for year in years:
            share = shares[year].get(mode, 0.0)
            body.append(
                f'<circle class="cg-hit cg-s{colour[mode]}" cx="{x(year):.1f}" cy="{y(share):.1f}" r="7">'
                f"<title>{escape(mode)}, {year}: {share:.1%}</title></circle>"
            )
    last = ", ".join(f"{mode} {shares[years[-1]].get(mode, 0.0):.0%}" for mode in modes)
    return _svg(width, height, f"Tour mode shares by year. In {years[-1]}: {last}", body)


def _convergence(changes: dict[int, float | None], until: float) -> str:
    """How far demand moved in each iteration of the loop, against the loop's until:."""
    width, height, left, right, top, bottom = 640, 260, 44, 120, 34, 30
    moved = {k: v for k, v in changes.items() if v is not None}  # the first iteration has nothing before it
    last = max(changes)
    step = 0.1
    y_max = step * (int(max(moved.values()) / step) + 1)

    def x(iteration: int) -> float:
        return left + (width - left - right) * (iteration - 1) / max(last - 1, 1)

    def y(change: float) -> float:
        return top + (height - top - bottom) * (1 - change / y_max)

    body = ['<text class="cg-title" x="0" y="16">Share of trips that moved, by iteration of the loop</text>']
    for i in range(int(round(y_max / step)) + 1):
        tick = i * step
        body += [
            f'<line class="cg-grid" x1="{left}" y1="{y(tick):.1f}" x2="{x(last):.1f}" y2="{y(tick):.1f}"/>',
            f'<text class="cg-tick" x="{left - 8}" y="{y(tick) + 4:.1f}" text-anchor="end">{tick:.0%}</text>',
        ]
    for iteration in changes:
        body.append(
            f'<text class="cg-tick" x="{x(iteration):.1f}" y="{height - 8}" text-anchor="middle">{iteration}</text>'
        )
    body += [
        f'<line class="cg-rule" x1="{left}" y1="{y(until):.1f}" x2="{x(last):.1f}" y2="{y(until):.1f}"/>',
        f'<text class="cg-label" x="{x(last) + 10:.1f}" y="{y(until) + 4:.1f}">until: {until:.0%}</text>',
    ]
    points = [(x(k), y(v)) for k, v in moved.items()]
    path = " ".join(f"{'M' if i == 0 else 'L'}{px:.1f},{py:.1f}" for i, (px, py) in enumerate(points))
    body.append(f'<path class="cg-line cg-s1" d="{path}"/>')
    for (k, v), (px, py) in zip(moved.items(), points):
        body.append(
            f'<circle class="cg-point cg-s1" cx="{px:.1f}" cy="{py:.1f}" r="4">'
            f"<title>iteration {k}: {v:.1%} of trips moved</title></circle>"
        )
    first, final = next(iter(moved.values())), moved[last]
    label = f"Demand change fell from {first:.0%} in iteration 2 to {final:.1%} in iteration {last}; the loop stops under {until:.0%}"
    return _svg(width, height, label, body)


def _spread(wanted: dict[str, float], gap: float, low: float, high: float) -> dict[str, float]:
    """Label heights as near to `wanted` as they can be while staying `gap` apart."""
    order = sorted(wanted, key=lambda k: wanted[k])
    placed: dict[str, float] = {}
    previous = low - gap
    for name in order:
        placed[name] = previous = max(wanted[name], previous + gap)
    overflow = previous - high
    if overflow > 0:  # push back up from the bottom
        following = high + gap
        for name in reversed(order):
            placed[name] = following = min(placed[name], following - gap)
    return placed
