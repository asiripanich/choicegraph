"""Chart: full load time (cold, warm) and disk size per format, 5,000 zones x 60 matrices."""

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

R = {}
for f in ["results/results.jsonl", "results/feather_lz4_rerun.jsonl"]:
    for l in open(f):
        r = json.loads(l)
        if not r.get("error"):
            R[(r["format"], r["test"], r["mode"])] = r
order = [
    ("omx_default", "OMX as written today\n(float64, gzip)"),
    ("omx_f32_gzip", "OMX float32, gzip,\nrow chunks"),
    ("parquet", "Parquet (zstd)"),
    ("feather_lz4", "Feather (lz4)"),
    ("zarr_zstd", "Zarr (zstd)"),
    ("zarr_lz4", "Zarr (lz4)"),
    ("omx_f32_raw", "OMX float32,\nno compression"),
    ("feather", "Feather, no compression"),
    ("omx_f32_contig", "HDF5 contiguous\n(memory-mapped)"),
    ("npy", "float32 .npy\n(memory-mapped)"),
]
fig, axes = plt.subplots(1, 3, figsize=(14, 5.2), sharey=True)
y = range(len(order))
labels = [l for _, l in order]
for ax, (test, title) in zip(
    axes, [("full_all", "Load all 60 matrices (s)"), ("gather_10k", "10,000 tour lookups, 12 skims (s)")]
):
    cold = [R[(f, test, "cold")]["seconds"] for f, _ in order]
    warm = [R[(f, test, "warm")]["seconds"] for f, _ in order]
    ax.set_xlim(0, 60)
    ax.barh([i + 0.2 for i in y], cold, 0.4, color="#4a7ab5", label="cold (from disk)")
    ax.barh([i - 0.2 for i in y], warm, 0.4, color="#9cc0e6", label="warm (in OS cache)")
    for i, (c, w) in enumerate(zip(cold, warm)):
        ax.text(c + 0.5, i + 0.2, f"{c:.1f}", va="center", fontsize=8)
    ax.set_title(title, fontsize=11)
    ax.grid(axis="x", alpha=0.3)
axes[0].legend(loc="center right", fontsize=9)
disk = [R[(f, "open", "cold")]["disk_gb"] for f, _ in order]
axes[2].barh(list(y), disk, 0.6, color="#b5a24a")
for i, d in enumerate(disk):
    axes[2].text(d + 0.05, i, f"{d:.1f}", va="center", fontsize=8)
axes[2].set_title("Size on disk (GB)", fontsize=11)
axes[2].grid(axis="x", alpha=0.3)
axes[0].set_yticks(list(y))
axes[0].set_yticklabels(labels, fontsize=9)
fig.suptitle("Skim formats at 5,000 zones x 60 matrices (6 GB as float32), one process, local SSD", fontsize=12)
fig.tight_layout()
fig.savefig("results/skim_formats.png", dpi=130)
