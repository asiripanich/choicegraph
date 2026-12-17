"""Road assignment with AequilibraE: the supply half of a demand and supply loop.

The extension declares the links table (entities.yaml), reads a network into it
(network.read_links) and ships two steps (steps.STEPS): `aequilibrae.free_flow` writes the skims
of the empty roads and `aequilibrae.assign` assigns a loop's trip matrices to the links and writes
the congested times back as a skim version. A project's own aequilibrae package lists them,
with the periods, the classes, the delay function and the names of the skims:

    - use: aequilibrae.assign
      with: {matrices: road_trips, periods: {AM: 4}, classes: models/classes.yaml#classes, ...}

AequilibraE is an optional dependency: install choicegraph[aequilibrae]. It has
wheels for Linux and Windows; on a Mac, run in a Linux container.
"""

from .network import clip_links, read_links
from .steps import STEPS

__all__ = ["STEPS", "clip_links", "read_links"]
