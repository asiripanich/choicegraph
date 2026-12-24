"""The one input that is not a file as it stands: where each person works, when the run is given it."""

import polars as pl

from choicegraph.core.world.inputs import input_file, read_input


def add_workplaces(world, table, workplaces, inputs_dir):
    """The persons with workplace_zone_id and workplace_location_logsum from the `workplaces` file
    (person_id, workplace_zone_id, workplace_location_logsum; -1 for no work place), until
    workplace location is ported. With no file those columns start empty."""
    if not workplaces:
        return table
    work = read_input(input_file(inputs_dir / workplaces))
    work = work.select("person_id", "workplace_zone_id", "workplace_location_logsum")
    work = work.with_columns(
        workplace_zone_id=pl.when(pl.col("workplace_zone_id") >= 0).then(pl.col("workplace_zone_id"))
    )  # -1: no work place, an empty link here
    return table.join(work, on="person_id", how="left")
