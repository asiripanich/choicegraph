"""Road assignment with AequilibraE: the supply half of a demand and supply loop.

The extension declares the links table (entities.yaml), reads a network into it
(network.read_links) and assigns a loop's trip matrices to it (roads.assign_roads),
which writes the congested times back as a skim version. A project owns the network,
the periods, the classes, the delay function and the names of the skims:

    from choicegraph.extensions.aequilibrae import assign_roads


    def assign(step):
        assign_roads(step)

AequilibraE is an optional dependency: install choicegraph[aequilibrae]. It has
wheels for Linux and Windows; on a Mac, run in a Linux container.
"""

from .network import clip_links, read_links
from .roads import assign_roads

__all__ = ["assign_roads", "clip_links", "read_links"]
