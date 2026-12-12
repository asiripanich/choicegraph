"""A tour of the choice log on the small example city.

    python examples/urban/choice_log_tour.py

Every model writes its choices to one log. Columns such as a tour's mode are
views of it, and questions ("why did these firms pick the CBD?") are asked of it.
"""

import tempfile
from pathlib import Path

import polars as pl

import choicegraph

HERE = Path(__file__).parent
pl.Config(
    tbl_rows=8,
    tbl_hide_dataframe_shape=True,
    tbl_hide_column_data_types=True,
    fmt_str_lengths=20,
    float_precision=3,
    tbl_width_chars=100,
)

cg = choicegraph.open(HERE, households=600, firms=400)
cg.simulate(years="2026-2027")  # base year 2025 (travel), then 2026-2027 all packages
log = cg.log

print("1. One row per choice. Columns:", ", ".join(log.frame.columns))
print(log.frame.filter(pl.col("model") == "tour_mode").head(3))
print(log.frame.filter(pl.col("model") == "firm_location").head(2))

print("\n2. Tour mode is a view of the log, not a stored column:")
mode = log.view("tour_mode", year=2026, name="tour_mode")
print(mode.head(4))
print(log.where(model="tour_mode", year=2026).shares().select("label", "weight", "share").head(4))

print("\n3. Queries. Work tours to zone 412 in 2026, by mode (log joined to the tours of that year):")
tours = cg.world.snapshot(2026).table("tours").select("tour_id", "home_zone", "dest_zone")
to_412 = mode.join(tours, left_on="key", right_on="tour_id").filter(pl.col("dest_zone") == 412)
print(to_412.group_by("tour_mode").len().sort("len", descending=True).head(4))
print(
    "   Firms that chose a building in zone 412 in 2027:",
    cg.log.where(model="firm_location", year=2027, chosen_zone=412).count(),
)

print("\n4. explain(): each term's pull toward the chosen option, averaged over the choices")
print("  ", log.where(model="firm_location", year=2027, chosen_zone=412).explain())
print("  ", log.where(model="tour_mode", year=2026, option="walk").explain(top=3))
print(log.where(model="tour_mode", year=2026, option="walk").explain().terms.head(4))

print("\n5. Fractional run: one row per segment and option, weight = segment weight x probability")
fr = choicegraph.open(HERE, packages=["travel"], households=600, segment_size=50)
fr.simulate(years="2025", mode="fractional", base=False)
seg = fr.log.frame.filter(pl.col("model") == "tour_mode")
print(fr.log.view("tour_mode", year=2025).filter(pl.col("key") == seg["key"][0]))
print(f"   {seg['key'].n_unique()} segment rows, {seg.height} log rows, total weight {seg['weight'].sum():.0f}")

print("\n6. Size and storage")
per_year = log.frame.group_by("year").len().sort("year")
print("   choices per year:", dict(per_year.iter_rows()))
print(
    f"   in memory: choices {log.frame.estimated_size('mb'):.2f} MB, reasons {log.reasons.estimated_size('mb'):.2f} MB "
    f"({log.reasons.height:,} reason rows)"
)
with tempfile.TemporaryDirectory() as d:
    log.save(d)
    for f in sorted(Path(d).iterdir()):
        print(f"   {f.name}: {f.stat().st_size / 1e3:.0f} kB")
