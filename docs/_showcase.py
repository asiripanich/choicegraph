"""What a user sees, made at docs build time: the output of the commands on the example
city and charts of its results, so the pages always show what the code does today.

conf.py calls `build()`, which runs the example project:

    examples/travel_loop   one year, demand and supply repeated until they agree

Everything lands in docs/_generated/showcase/:

    lint.txt, graph.txt, run.txt, ...        a command and what it printed
    mode-shares.html                         bar chart of the year's tour modes
    convergence.html                         line chart of the loop settling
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
        command("coefficients", "coefficients", "examples/travel_loop/packages/travel/models/tour_mode.yaml", "asc")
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
        command("explain-option", "explain", "runs/travel", "tour_mode", "--where", "option=train", "--top", "3")
        (out / "run-folder.txt").write_text(_tree(runs / "travel", "runs/travel"))
        summary = (runs / "travel" / "summaries" / "mode_share.csv").read_text()
        (out / "summary.txt").write_text("$ cat runs/travel/summaries/mode_share.csv\n" + summary)
        shares = _mode_shares(one_year)
        loops = one_year.log.loops

    (out / "mode-shares.html").write_text(_figure(_bars(shares, f"Work tours by mode, {BASE_YEAR}")))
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


def _mode_shares(saved) -> dict[str, float]:
    """{mode: share of the run's tours}, read from the saved run's choice log."""
    table = saved.log.where(model="tour_mode").shares().sort("share", descending=True)
    return dict(zip(table["label"].to_list(), table["share"].to_list()))


def _tree(folder: Path, name: str) -> str:
    """The saved run's folders and files."""
    lines = [f"{name}/"]

    def walk(path: Path, indent: str) -> None:
        for entry in sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name)):
            lines.append(f"{indent}{entry.name}{'/' if entry.is_dir() else ''}")
            if entry.is_dir():
                walk(entry, indent + "  ")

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
