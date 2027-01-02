"""Turn the runs of run_region.sh into tables and two charts: report.py OUT_DIR

Reads OUT_DIR/meta.json and OUT_DIR/raw/<side>_<cold|runN>.json (from time_command.py) with
the steps.csv each run saved beside it, and writes steps.csv, summary.json, summary.md,
headline.png and step_time.png into OUT_DIR. Run it with matplotlib, for example
`uv run --no-project --with matplotlib python benchmarks/region/report.py OUT_DIR`;
without matplotlib it writes the tables and skips the charts.
"""

import csv
import json
import statistics as st
import sys
from pathlib import Path

SIDES = ("old", "new")
TOP_STEPS = 15  # steps drawn in step_time.png; steps.csv has every step
GREY, BLUE, INK = "#a3a8ae", "#2a6fb0", "#222222"


def read_steps(path: Path) -> list[dict]:
    """One dict per step of a run, named by the step's name; a step that runs again (a loop) gets #2, #3."""
    seen: dict[str, int] = {}
    steps = []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            name = row["name"]
            seen[name] = seen.get(name, 0) + 1
            label = name if seen[name] == 1 else f"{name}#{seen[name]}"
            rows = row.get("rows") or ""
            steps.append(
                {
                    "step": label,
                    "seconds": float(row["seconds"]),
                    "rows": int(float(rows)) if rows else None,
                    "held_gb": float(row["memory_gb"]) if row.get("memory_gb") else None,
                }
            )
    return steps


def load_side(raw: Path, side: str, runs: int) -> dict:
    out: dict = {"warm": [], "cold": None, "failed": []}  # failed: "run2" or "run2 (over 16 GB)"
    for kind in ["cold", *[f"run{i}" for i in range(1, runs + 1)]]:
        f = raw / f"{side}_{kind}.json"
        if not f.exists():
            continue
        r = json.loads(f.read_text())
        if r["rc"] != 0 or r.get("failed"):
            out["failed"].append(f"{kind} ({r['failed']})" if r.get("failed") else kind)
            continue
        steps_file = raw / f"{side}_{kind}_steps.csv"
        r["steps"] = read_steps(steps_file) if steps_file.exists() else []
        r["steps_sum"] = sum(s["seconds"] for s in r["steps"])
        if kind == "cold":
            out["cold"] = r
        else:
            out["warm"].append(r)
    return out


def med(values: list[float]) -> float | None:
    return st.median(values) if values else None


def summarize(side: dict) -> dict:
    warm, cold = side["warm"], side["cold"]
    held = [[s["held_gb"] for s in r["steps"] if s["held_gb"] is not None] for r in warm]
    held = [h for h in held if h]
    return {
        "warm_walls_s": [r["wall_s"] for r in warm],
        "warm_wall_s": med([r["wall_s"] for r in warm]),
        "warm_steps_sum_s": med([r["steps_sum"] for r in warm]),
        "warm_cpu_wall": med([r["cpu_s"] / r["wall_s"] for r in warm]),
        "warm_peak_gb": med([r["peak_sampled_gb"] for r in warm]),
        "warm_maxrss_gb": med([r["maxrss_gb"] for r in warm]),
        "held_mean_gb": med([st.mean(h) for h in held]),
        "held_max_gb": med([max(h) for h in held]),
        "cold_wall_s": cold["wall_s"] if cold else None,
        "cold_peak_gb": cold["peak_sampled_gb"] if cold else None,
        "failed_runs": side["failed"],
    }


def step_table(data: dict) -> list[dict]:
    """Every step of either side, in run order, with its warm median and cold time."""
    order: list[str] = []
    for side in SIDES:
        for r in data[side]["warm"][:1] + ([data[side]["cold"]] if data[side]["cold"] else []):
            for s in r["steps"]:
                if s["step"] not in order:
                    order.append(s["step"])
    rows = []
    for name in order:
        row: dict = {"step": name}
        for side in SIDES:
            warm = [s for r in data[side]["warm"] for s in r["steps"] if s["step"] == name]
            cold = [s for s in (data[side]["cold"] or {"steps": []})["steps"] if s["step"] == name]
            row[f"{side}_warm_s"] = med([s["seconds"] for s in warm])
            row[f"{side}_cold_s"] = cold[0]["seconds"] if cold else None
            row[f"{side}_held_gb"] = med([s["held_gb"] for s in warm if s["held_gb"] is not None])
            row[f"{side}_rows"] = (warm[0]["rows"] if warm else None) or None
        rows.append(row)
    return rows


def threads_text(meta: dict) -> str:
    return "threads left to choicegraph" if meta["threads"] == "all" else f"{meta['threads']} thread(s)"


def run_args_text(meta: dict) -> str:
    args = meta.get("run_args") or ""
    return f"; run arguments `{args}`" if args else ""


def fmt(v: float | None, digits: int = 1) -> str:
    return "-" if v is None else f"{v:.{digits}f}"


def change(old: float | None, new: float | None) -> str:
    if not old or new is None:
        return ""
    pct = round((new / old - 1) * 100)
    return f"{pct:+d}%" if pct else "no change"


def write_markdown(path: Path, meta: dict, s: dict) -> None:
    o, n = s["old"], s["new"]
    lines = [
        f"# {meta['households']} households: {meta['old']['label']} vs {meta['new']['label']}",
        "",
        f"{meta['machine']}; {threads_text(meta)}{run_args_text(meta)}; runs one at a time and interleaved (old, new, old, new ...); "
        f"medians of {meta['runs']} warm runs; the cold run starts with an empty kernel cache.",
        "",
        f"| | {meta['old']['label']} | {meta['new']['label']} | change |",
        "|---|---|---|---|",
    ]
    rows = [
        ("warm run, wall (s)", "warm_wall_s", 1),
        ("sum of step times, warm (s)", "warm_steps_sum_s", 1),
        ("cold first run, wall (s)", "cold_wall_s", 1),
        ("CPU time / wall time, warm", "warm_cpu_wall", 2),
        ("peak process memory, warm (GB)", "warm_peak_gb", 2),
        ("peak process memory, cold (GB)", "cold_peak_gb", 2),
        ("held between steps, mean (GB)", "held_mean_gb", 2),
        ("held between steps, max (GB)", "held_max_gb", 2),
    ]
    for label, key, digits in rows:
        lines.append(f"| {label} | {fmt(o[key], digits)} | {fmt(n[key], digits)} | {change(o[key], n[key])} |")
    for side in SIDES:
        if s[side]["failed_runs"]:
            lines += [
                "",
                f"Failed runs on the {side} side (left out of the medians): {', '.join(s[side]['failed_runs'])}.",
            ]
    lines += [
        "",
        'Peak is the process tree\'s resident memory, sampled every 0.1 s, so skim pages that are memory-mapped count; "held" is '
        "choicegraph's own memory column after each step. Files: steps.csv, summary.json, headline.png, step_time.png, raw/.",
    ]
    path.write_text("\n".join(lines) + "\n")


def charts(out: Path, meta: dict, s: dict, steps: list[dict]) -> None:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib is not installed: wrote the tables, skipped the charts")
        return
    plt.rcParams.update({"font.size": 9, "axes.edgecolor": "#888", "text.color": INK})
    old, new = meta["old"]["label"], meta["new"]["label"]
    o, n = s["old"], s["new"]
    panels = [
        ("Warm run (s)", o["warm_wall_s"], n["warm_wall_s"]),
        ("Cold first run (s)", o["cold_wall_s"], n["cold_wall_s"]),
        ("Peak memory, warm (GB)", o["warm_peak_gb"], n["warm_peak_gb"]),
        ("Held between steps, mean (GB)", o["held_mean_gb"], n["held_mean_gb"]),
    ]
    panels = [p for p in panels if p[1] is not None and p[2] is not None]
    fig, axs = plt.subplots(1, len(panels), figsize=(2.9 * len(panels), 3.4), squeeze=False)
    for ax, (title, a, b) in zip(axs[0], panels, strict=True):
        ax.bar([0, 1], [a, b], color=[GREY, BLUE], width=0.6)
        for x, v in ((0, a), (1, b)):
            ax.text(
                x,
                v,
                f"{v:.0f}" if v >= 20 else f"{v:.2f}" if v < 2 else f"{v:.1f}",
                ha="center",
                va="bottom",
                fontsize=10,
            )
        ax.set_xticks([0, 1], [old, new])
        ax.set_title(f"{title}   {change(a, b)}", fontsize=9, loc="left")
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.set_yticks([])
        ax.set_ylim(0, max(a, b) * 1.18)
    fig.suptitle(
        f"choicegraph, {meta['households']} households, {threads_text(meta)}: "
        f"{old} (grey) and {new} (blue), same machine, medians of {meta['runs']}",
        x=0.01,
        ha="left",
        fontsize=10,
    )
    fig.tight_layout()
    fig.savefig(out / "headline.png", dpi=140)
    plt.close(fig)

    # the slowest steps in run order, and the rest added up in one row: the chart stays readable at 44 steps
    timed = [r for r in steps if r["old_warm_s"] is not None or r["new_warm_s"] is not None]
    big = sorted(timed, key=lambda r: -max(r["old_warm_s"] or 0, r["new_warm_s"] or 0))[:TOP_STEPS]
    shown = [r for r in timed if r in big]
    rest = [r for r in timed if r not in big]
    if rest:
        shown.append(
            {
                "step": f"{len(rest)} other steps, added up",
                "old_warm_s": sum(r["old_warm_s"] or 0 for r in rest),
                "new_warm_s": sum(r["new_warm_s"] or 0 for r in rest),
            }
        )
    fig, ax = plt.subplots(figsize=(9.5, max(3.0, 0.4 * len(shown) + 1.2)))
    for i, r in enumerate(shown):
        y = len(shown) - 1 - i
        a, b = r["old_warm_s"] or 0.0, r["new_warm_s"] or 0.0
        ax.barh(y + 0.19, a, height=0.36, color=GREY)
        ax.barh(y - 0.19, b, height=0.36, color=BLUE)
        ax.text(max(a, b), y, f" {a:.1f} → {b:.1f}", va="center", fontsize=8)
    ax.set_yticks(range(len(shown)), [r["step"] for r in shown][::-1], fontsize=8)
    ax.set_ylim(-0.7, len(shown) - 0.3)
    ax.set_xlabel(f"seconds per step, warm runs (median of {meta['runs']})")
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_title(
        f"Time of the {TOP_STEPS} slowest steps: {old} (grey, total {o['warm_wall_s'] or 0:.0f} s) vs {new} (blue, total {n['warm_wall_s'] or 0:.0f} s)",
        fontsize=10,
        loc="left",
    )
    fig.tight_layout()
    fig.savefig(out / "step_time.png", dpi=130)
    plt.close(fig)


def main() -> int:
    out = Path(sys.argv[1])
    meta = json.loads((out / "meta.json").read_text())
    data = {side: load_side(out / "raw", side, meta["runs"]) for side in SIDES}
    summary = {side: summarize(data[side]) for side in SIDES}
    steps = step_table(data)
    (out / "summary.json").write_text(json.dumps({"meta": meta, **summary}, indent=1))
    cols = ["step"] + [f"{side}_{k}" for k in ("warm_s", "cold_s", "held_gb", "rows") for side in SIDES]
    with open(out / "steps.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows({c: ("" if r.get(c) is None else r[c]) for c in cols} for r in steps)
    write_markdown(out / "summary.md", meta, summary)
    charts(out, meta, summary, steps)
    print((out / "summary.md").read_text())
    return 0


if __name__ == "__main__":
    sys.exit(main())
