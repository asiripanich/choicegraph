"""Chart: tour mode choice step time by setup, one panel per population size."""

import csv

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

rows = list(csv.DictReader(open("results/summary.csv")))
setups = [
    ("ActivitySim lite legacy", "ActivitySim, no sharrow", "#257de0"),
    ("ActivitySim lite sharrow", "ActivitySim + sharrow", "#f47230"),
    ("stmchoice lite snapshot", "stmchoice as copied", "#00b894"),
    ("stmchoice lite tuned", "stmchoice + 2 fixes", "#f2a600"),
]
scales = [("x1", "9k tours"), ("x10", "91k tours"), ("x40", "363k tours")]
fig, axes = plt.subplots(1, 3, figsize=(11, 3.4), sharey=True)
for ax, (sc, title) in zip(axes, scales):
    vals = [float(next(r for r in rows if r["setup"] == s and r["scale"] == sc)["step_s_median"]) for s, _, _ in setups]
    y = range(len(setups))[::-1]
    ax.barh(list(y), vals, color=[c for *_, c in setups], height=0.62, edgecolor="white", linewidth=2)
    for yi, v in zip(y, vals):
        ax.text(v + max(vals) * 0.02, yi, f"{v:.2f} s", va="center", fontsize=9, color="#191919")
    ax.set_title(title, fontsize=10, color="#191919", loc="left")
    ax.set_xlim(0, max(vals) * 1.3)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.spines["left"].set_color("#cccccc")
    ax.spines["bottom"].set_color("#cccccc")
    ax.tick_params(colors="#666666", labelsize=8)
    ax.grid(axis="x", color="#eeeeee")
    ax.set_axisbelow(True)
axes[0].set_yticks(list(range(len(setups))[::-1]), [lab for _, lab, _ in setups], fontsize=9, color="#191919")
fig.suptitle(
    "Tour mode choice step time, same 7-mode model (median of 3 runs, 1 thread, lower is better)",
    fontsize=11,
    color="#191919",
    x=0.01,
    ha="left",
)
fig.tight_layout()
fig.savefig("results/step_time.png", dpi=160)
print("results/step_time.png")
