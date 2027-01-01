import polars as pl

import choicegraph as cg

cg.run("my_city")
changes = [cg.run("my_city", scenario=name) for name in ("dearer_driving", "free_transit")]

found = cg.compare("my_city", changes)
modes = found.summaries["trips_by_mode_count"].filter(pl.col("sum_base") > 500)
print(modes.select("run", "trip_mode", "sum_base", "sum_change", "sum_low", "sum_high"))
