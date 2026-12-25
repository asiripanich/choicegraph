"""Road and transit assignment: the supply half of a demand and supply loop.

The extension declares the links table (entities.yaml), reads a network into it
(network.read_links) and ships three steps (steps.STEPS): `aequilibrae.free_flow` writes the skims
of the empty roads, `aequilibrae.assign` assigns a loop's trip matrices to the links and writes
the congested times back as a skim version (equilibrium.py, on the least-cost paths of paths.py), and
`aequilibrae.transit_assign` puts riders on the transit lines (transit.py, on the optimal strategies of
hyperpaths.py). A project's own aequilibrae package lists them,
with the periods, the classes, the delay function and the names of the skims:

    # models/assign.yaml
    with: {matrices: road_trips, periods: {AM: 4}, classes: classes.yaml#classes, ...}

The extension has the name of AequilibraE, whose assignments it once called. The tests still compare ours with them.
"""

from .network import clip_links, read_links
from .steps import STEPS

__all__ = ["STEPS", "clip_links", "read_links"]
