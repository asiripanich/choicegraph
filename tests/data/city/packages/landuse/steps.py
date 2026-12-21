"""Python steps of the land use package."""

import polars as pl


def vacant_floorspace(firms: pl.DataFrame, buildings: pl.DataFrame) -> pl.DataFrame:
    """Floorspace each building has left once firms that move have gone (a table
    step: a table of this run only, since buildings do not declare vacant_floorspace)."""
    staying = firms.filter(~pl.col("relocating"))
    used = staying.group_by(pl.col("building").alias("bldg_id")).agg(
        (pl.col("space_need") * pl.col("weight")).sum().alias("used")
    )
    b = buildings.join(used, on="bldg_id", how="left").with_columns(pl.col("used").fill_null(0.0))
    return b.select("bldg_id", (pl.col("floorspace") - pl.col("used")).clip(0).alias("vacant_floorspace"))


def post_rents(step, result):
    """The asking rent after the choice: 5% more where a building was full (its shadow price held
    firms back), 3% less where a building had room and nobody chose it."""
    if result.capacity is None or not len(result.alt_ids):
        return
    b = step.table("buildings").filter(pl.col("bldg_id").is_in(pl.Series(result.alt_ids).implode()))
    held = pl.DataFrame(
        {"bldg_id": result.alt_ids, "full": result.capacity.constants < -1e-6, "demand": result.capacity.demand}
    )
    b = b.join(held, on="bldg_id").with_columns(
        pl.when(pl.col("full"))
        .then(pl.col("price") * 1.05)
        .when(pl.col("demand") < 1e-6)
        .then(pl.col("price") * 0.97)
        .otherwise(pl.col("price"))
        .alias("new_price")
    )
    b = b.filter((pl.col("new_price") - pl.col("price")).abs() > 1e-9)
    if b.height:
        step.world.update("buildings", b.select("bldg_id", pl.col("new_price").alias("price")))
