"""Random road networks, and when the tests that compare with AequilibraE run, for the tests of the aequilibrae extension."""

import importlib.util
import sys

import numpy as np
import pytest

needs_aequilibrae = pytest.mark.skipif(
    sys.platform != "linux" and importlib.util.find_spec("aequilibrae") is None,
    reason="the development environment has AequilibraE on Linux alone",
)


def random_roads(seed: int, n_zones: int, n_nodes: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The ends of each link, and the zones. Streets between points near each other, some one way, some doubled; a link or two
    between each zone and points near it, for a few zones only out of it or into it; and a few links from zone to zone."""
    r = np.random.default_rng(seed)
    at = r.random((n_zones + n_nodes, 2))
    far = ((at[:, None] - at[None]) ** 2).sum(axis=2) + 9 * np.eye(len(at))
    road = np.arange(len(at)) >= n_zones
    near = np.argsort(far[:, road], axis=1) + n_zones  # each node's points, the nearest first
    streets = np.array([(v, u) for v in np.flatnonzero(road) for u in near[v, :3]])
    zonal = np.array([(z, u) for z in range(n_zones) for u in near[z, : r.integers(1, 3)]])
    links = np.concatenate(
        [
            streets,
            streets[r.random(len(streets)) < 0.7][:, ::-1],
            streets[:9],
            zonal[r.random(len(zonal)) < 0.95],
            zonal[r.random(len(zonal)) < 0.95][:, ::-1],
            r.permutation(n_zones)[:6].reshape(3, 2),
        ]
    )
    ids = r.permutation(5 * len(at))[: len(at)] + 1
    links = ids[r.permutation(links)]
    return links[:, 0], links[:, 1], ids[:n_zones]
