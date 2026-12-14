"""The roads of the MTC loop: AequilibraE assigns the drivers' trips to MTC's network."""

from choicegraph.extensions.aequilibrae import assign_roads


def free_flow(step):
    """The skims of the empty roads, so that every model reads skims of one network."""
    assign_roads(step)


def assign(step):
    assign_roads(step)
