"""People who choose as one: what a kind says of them on a survey, so that `choicegraph estimate` can fit their model.

A household chooses a pattern of a day for all its members at once, a joint tour the party that goes. Each such group is
one chooser, and its alternatives are the combinations of what its members can take:

    a household of two     MM MN MH NM NN NH HM HN HH     U(MN) = what M gives the first + what N gives the second
                                                                  + the terms of the combination

The kind (`Kind.together`) gives them as `Party`s, one for the groups of each size, and as `LeftOut` those that cannot be
fitted. The utility of a combination is the
sum of a model of the members (`bound`), `terms` that a coefficient of the same file multiplies, and `fixed`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ...engine import BoundModel

MOST = 1 << 12  # combinations of one group, over which it is left out


@dataclass
class LeftOut:
    """Groups that cannot be fitted, and why, as `choicegraph estimate` says it."""

    groups: np.ndarray
    reason: str


@dataclass
class Party:
    """Groups of one size, G of them of s members, with their J combinations."""

    groups: np.ndarray  # the key of each group
    rows: np.ndarray  # (G, s): the place of each of its members in `bound`
    bound: BoundModel  # the model of what a member takes, bound to them past those with no alternative
    takes: np.ndarray  # (J, s): the member alternative that each member takes in a combination
    labels: list[str]  # of the combinations
    utilities: np.ndarray  # (G, J), as a run computes them; -inf: not open to the group, NaN: blank
    chosen: np.ndarray  # (G,): the combination each group was seen to choose, -1: none of them
    terms: dict[str, np.ndarray] = field(default_factory=dict)  # coefficient -> (G, J), what it multiplies
    fixed: np.ndarray | None = None  # (G, J): what else a combination has


NOT_OBSERVED = "no observed choice"
TOO_LARGE = f"their members have more than {MOST:,} combinations of alternatives"
