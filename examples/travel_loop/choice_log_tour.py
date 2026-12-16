"""A tour of the choice log on the small example city.

    python examples/travel_loop/choice_log_tour.py

Every model writes its choices to one log. Columns such as a tour's mode are
views of it, and questions ("why did these tours go by train?") are asked of it.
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

cg = choicegraph.open(HERE, households=600)
cg.simulate()
log = cg.log

print("1. One row per choice. Columns:", ", ".join(log.frame.columns))
print(log.frame.filter(pl.col("model") == "tour_mode").head(3))

print("\n2. Tour mode is a view of the log, not a stored column:")
mode = log.view("tour_mode", name="tour_mode")
print(mode.head(4))
print(log.where(model="tour_mode").shares().select("label", "weight", "share").head(4))

print("\n3. Queries. Work tours to zone 412 (the CBD), by mode (log joined to the tours):")
tours = cg.world.snapshot(cg.decl.base_year).table("tours").select("tour_id", "home_zone", "dest_zone")
to_412 = mode.join(tours, left_on="key", right_on="tour_id").filter(pl.col("dest_zone") == 412)
print(to_412.group_by("tour_mode").len().sort("len", descending=True).head(4))

print("\n4. explain(): each term's pull toward the chosen option, averaged over the choices")
print("  ", log.where(model="tour_mode", option="walk").explain(top=3))
print(log.where(model="tour_mode", option="walk").explain().terms.head(4))

print("\n5. Size and storage")
print(
    f"   in memory: choices {log.frame.estimated_size('mb'):.2f} MB, reasons {log.reasons.estimated_size('mb'):.2f} MB "
    f"({log.reasons.height:,} reason rows)"
)
with tempfile.TemporaryDirectory() as d:
    log.save(d)
    for f in sorted(Path(d).iterdir()):
        print(f"   {f.name}: {f.stat().st_size / 1e3:.0f} kB")
