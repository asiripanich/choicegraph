import polars as pl

import choicegraph as cg

done = cg.study("my_city", "fuel_and_time")

free = pl.col("scenario") == "free_transit beside base"
modes = done.ranges["trips_by_mode_count"].filter(free, pl.col("value") == "sum")
modes = modes.sort("high", descending=True).head(3)
print(modes.select("trip_mode", "project", "low", "high", "moved_by", "share"))
