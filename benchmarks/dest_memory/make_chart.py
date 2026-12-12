"""Peak private memory of destination choice, before and after (results/*.jsonl).
usage: python make_chart.py   ->  results/dest_memory.png"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).parent
BEFORE, AFTER = "#257de0", "#f47230"  # categorical slots 1 and 2
INK, INK2 = "#191919", "#666666"

# (label, before MB, after MB, before is an estimate); from results/baseline.jsonl and after.jsonl
rows = [
    ("Micro, 1,000 tours, 5,000 zones", 5227, 123, False),
    ("Micro, 100,000 tours, 5,000 zones", None, 155, False),
    ("Fractional, 2,000 rows, 2,000 zones", 2542, 945, False),
    ("Fractional, 2,000 rows, 5,000 zones\n(after: float64 output in memory)", 15830, 4938, True),
    ("Same, float32 output in memory", None, 2554, False),
    ("Same, float32 output written to disk", None, 172, False),
]

fig, ax = plt.subplots(figsize=(9, 5.2), dpi=150)
h = 0.36
for i, (label, b, a, est) in enumerate(rows):
    y = len(rows) - 1 - i
    if b is not None:
        ax.barh(y + h / 2, b, h - 0.04, color=BEFORE, hatch="//" if est else None, edgecolor="white", linewidth=0)
        ax.text(
            b * 1.08,
            y + h / 2,
            f"{b / 1024:.1f} GB" + (" (computed, would not fit in 15 GB)" if est else ""),
            va="center",
            fontsize=8,
            color=INK,
        )
    ax.barh(y - h / 2 if b is not None else y, a, h - 0.04, color=AFTER)
    ax.text(
        a * 1.08,
        (y - h / 2) if b is not None else y,
        f"{a / 1024:.2f} GB" if a < 1024 else f"{a / 1024:.1f} GB",
        va="center",
        fontsize=8,
        color=INK,
    )
ax.set_yticks(range(len(rows)))
ax.set_yticklabels([r[0] for r in rows][::-1], fontsize=8, color=INK)
ax.set_xscale("log")
ax.set_xlim(80, 200_000)
ax.set_xticks([100, 1000, 10_000, 100_000])
ax.set_xticklabels(["0.1 GB", "1 GB", "10 GB", "100 GB"], fontsize=8, color=INK2)
ax.set_xlabel("Peak private memory during destination choice (log scale)", fontsize=8, color=INK2)
for s in ("top", "right", "left"):
    ax.spines[s].set_visible(False)
ax.spines["bottom"].set_color("#cccccc")
ax.tick_params(axis="y", length=0)
ax.grid(axis="x", color="#eeeeee", linewidth=0.8)
ax.set_axisbelow(True)
from matplotlib.patches import Patch

ax.legend(
    handles=[Patch(color=BEFORE, label="Before"), Patch(color=AFTER, label="After")],
    loc="upper right",
    frameon=False,
    fontsize=8,
)
ax.set_title("Destination choice memory, before and after", fontsize=10, color=INK, loc="left")
fig.tight_layout()
fig.savefig(HERE / "results" / "dest_memory.png")
