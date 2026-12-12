"""Keyed random streams and turning draws into choices."""
import numpy as np
import pytest

import choicegraph.rng as rng
from choicegraph.rng import RandomStreams, pick, pick_counts


def _corr(a, b):
    return abs(np.corrcoef(a, b)[0, 1])


def test_streams_are_independent_across_seeds_models_and_keys():
    ids = np.arange(20_000)
    base = RandomStreams(0).step("m@2025").uniform(ids, 2)
    tol = 4 / np.sqrt(len(ids))                       # four standard errors
    assert _corr(base[:, 0], base[:, 1]) < tol        # draw index
    assert _corr(base[:-1, 0], base[1:, 0]) < tol     # neighbouring keys
    assert _corr(RandomStreams(0).step("other@2025").uniform(ids)[:, 0], base[:, 0]) < tol
    for s in (1, 2, 7):                               # no ActivitySim-style overlap: seed s, key p is not seed 0, key p + s
        shifted = RandomStreams(s).step("m@2025").uniform(ids)[:, 0]
        assert _corr(shifted, base[:, 0]) < tol
        assert _corr(shifted[:-s], base[s:, 0]) < tol


def test_pick_takes_the_first_alternative_whose_running_share_passes_the_draw():
    P = np.array([[1.0, 1.0, 2.0], [0.0, 3.0, 1.0], [0.0, 0.0, 5.0]])
    assert pick(P, [0.2, 0.2, 0.99]).tolist() == [0, 1, 2]
    assert pick(P, [0.25, 0.75, 0.0]).tolist() == [1, 2, 2]    # on a boundary: the next one
    counts = pick_counts(P, np.array([[0.1, 0.3, 0.9], [0.5, 0.6, 0.7], [0.0, 0.5, 0.9]]))
    assert counts.tolist() == [[1, 1, 1], [0, 3, 0], [0, 0, 3]]


@pytest.mark.slow
def test_parallel_kernel_gives_the_numpy_answer(monkeypatch):
    g = np.random.default_rng(3)
    P = g.random((3_000, 400))
    P[g.random(P.shape) < 0.4] = 0                    # unavailable alternatives
    P[0] = 0                                          # no alternative at all: column 0, as numpy's argmax
    U = RandomStreams(1).step("s").uniform(np.arange(len(P)), 30)
    monkeypatch.setattr(rng, "PARALLEL_PICK_MIN", 10**12)
    with np.errstate(invalid="ignore"):
        want_one, want_many = pick(P, U[:, 0]), pick_counts(P, U)
    monkeypatch.setattr(rng, "PARALLEL_PICK_MIN", 0)
    assert np.array_equal(pick(P, U[:, 0]), want_one)
    assert np.array_equal(pick_counts(P, U), want_many)
