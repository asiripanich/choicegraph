"""Keyed random streams and turning draws into choices."""

import numpy as np
import pytest

import choicegraph.random_draws as rng
from choicegraph.random_draws import (
    NestKeys,
    RandomStreams,
    alt_keys,
    nest_keys,
    pick,
    pick_counts,
    pick_with_errors,
    sample_rows,
)


def _corr(a, b):
    return abs(np.corrcoef(a, b)[0, 1])


def test_streams_are_independent_across_seeds_models_and_keys():
    ids = np.arange(20_000)
    base = RandomStreams(0).step("m").uniform(ids, 2)
    tol = 4 / np.sqrt(len(ids))  # four standard errors
    assert _corr(base[:, 0], base[:, 1]) < tol  # draw index
    assert _corr(base[:-1, 0], base[1:, 0]) < tol  # neighbouring keys
    assert _corr(RandomStreams(0).step("other").uniform(ids)[:, 0], base[:, 0]) < tol
    for s in (1, 2, 7):  # no ActivitySim-style overlap: seed s, key p is not seed 0, key p + s
        shifted = RandomStreams(s).step("m").uniform(ids)[:, 0]
        assert _corr(shifted, base[:, 0]) < tol
        assert _corr(shifted[:-s], base[s:, 0]) < tol


def test_pick_takes_the_first_alternative_whose_running_share_passes_the_draw():
    P = np.array([[1.0, 1.0, 2.0], [0.0, 3.0, 1.0], [0.0, 0.0, 5.0]])
    assert pick(P, [0.2, 0.2, 0.99]).tolist() == [0, 1, 2]
    assert pick(P, [0.25, 0.75, 0.0]).tolist() == [1, 2, 2]  # on a boundary: the next one
    counts = pick_counts(P, np.array([[0.1, 0.3, 0.9], [0.5, 0.6, 0.7], [0.0, 0.5, 0.9]]))
    assert counts.tolist() == [[1, 1, 1], [0, 3, 0], [0, 0, 3]]


@pytest.mark.slow
def test_parallel_kernel_gives_the_numpy_answer(monkeypatch):
    g = np.random.default_rng(3)
    P = g.random((3_000, 400))
    P[g.random(P.shape) < 0.4] = 0  # unavailable alternatives
    P[0] = 0  # no alternative at all: column 0, as numpy's argmax
    U = RandomStreams(1).step("s").uniform(np.arange(len(P)), 30)
    monkeypatch.setattr(rng, "PARALLEL_PICK_MIN", 10**12)
    with np.errstate(invalid="ignore"):
        want_one, want_many = pick(P, U[:, 0]), pick_counts(P, U)
    monkeypatch.setattr(rng, "PARALLEL_PICK_MIN", 0)
    assert np.array_equal(pick(P, U[:, 0]), want_one)
    assert np.array_equal(pick_counts(P, U), want_many)


def _sample_case():
    g = np.random.default_rng(5)
    Q = g.random((40, 300))
    Q[g.random(Q.shape) < 0.4] = 0  # unavailable alternatives
    Q[0] = 0  # no alternative at all: column 0, drawn once
    Q /= np.where(Q.sum(axis=1, keepdims=True) > 0, Q.sum(axis=1, keepdims=True), 1)
    row = g.integers(0, len(Q), 1_000)  # many choosers share a row
    k = np.where(row == 0, 1, g.integers(1, 13, len(row)))
    return Q, row, RandomStreams(1).step("s").uniform(np.arange(len(row)), 12), k


def test_sample_rows_draws_what_pick_counts_draws_and_holds_only_that():
    Q, row, U, k = _sample_case()
    with np.errstate(invalid="ignore"):
        at, counts, prob = sample_rows(Q, row, U, k)
        want = np.stack([pick_counts(Q[row[i : i + 1]], U[i : i + 1, : k[i]])[0] for i in range(len(row))])
    got = np.zeros_like(want)
    np.add.at(got, (np.arange(len(row))[:, None], at), counts)
    assert np.array_equal(got, want) and (counts.sum(axis=1) == k).all()
    held = counts > 0
    assert np.array_equal(prob[held], Q[row[:, None], at][held]) and not prob[~held].any() and not at[~held].any()
    # in table order, each zone once
    assert all((np.diff(a[h]) > 0).all() for a, h in zip(at, held, strict=True))


@pytest.mark.slow
def test_sample_rows_kernel_gives_the_numpy_answer(monkeypatch):
    Q, row, U, k = _sample_case()
    monkeypatch.setattr(rng, "PARALLEL_PICK_MIN", 10**12)
    with np.errstate(invalid="ignore"):
        want = sample_rows(Q, row, U, k)
    monkeypatch.setattr(rng, "PARALLEL_PICK_MIN", 0)
    for a, b in zip(sample_rows(Q, row, U, k), want, strict=True):
        assert np.array_equal(a, b)


# ---------------------------------------------------------------- explicit error terms
def test_a_draw_belongs_to_its_chooser_and_its_key_and_to_nothing_else():
    s = RandomStreams(3).step("m")
    ids = np.arange(50)
    assert (s.uniform(ids, 4) == s.uniform(ids, np.arange(4))).all()  # a count is the keys 0 to k - 1
    all_, some = s.uniform(ids, np.array([7, 900, 12, 5])), s.uniform(ids[::-1], np.array([12, 7]))
    assert (some[::-1] == all_[:, [2, 0]]).all()  # whatever the other columns, their order and the rows
    names = alt_keys(["drive", "walk", "bike"])
    assert names.dtype == np.uint64 and len(set(names.tolist())) == 3
    assert (alt_keys(["bike", "drive"]) == names[[2, 0]]).all()  # a name's key is its own
    assert alt_keys(np.array([17, 4])).tolist() == [17, 4]  # a table's rows keep their ids


def test_error_terms_choose_with_the_logit_shares():
    s = RandomStreams(1).step("m")
    n = 200_000
    u = np.array([0.0, 1.0, -0.5, -np.inf, 0.3])
    idx, margin = pick_with_errors(np.tile(u, (n, 1)), np.arange(n), alt_keys(list("abcde")), s)
    shares = np.bincount(idx, minlength=5) / n
    expected = np.exp(u) / np.exp(u).sum()
    assert shares[3] == 0 and np.abs(shares - expected).max() < 0.004  # about 3.5 standard errors
    assert (margin > 0).all() and np.isfinite(margin).all()
    one, m1 = pick_with_errors(np.zeros((3, 1)), np.arange(3), alt_keys(["a"]), s)
    assert one.tolist() == [0, 0, 0] and np.isinf(m1).all()
    lone, m2 = pick_with_errors(np.array([[-np.inf, 2.0, -np.inf]]), [9], alt_keys(list("abc")), s)
    assert lone.tolist() == [1] and np.isinf(m2).all()


def test_error_terms_keep_a_choice_when_other_alternatives_come_and_go():
    s = RandomStreams(2).step("m")
    n, keys = 5_000, alt_keys(np.arange(100, 140))
    U = np.random.default_rng(0).normal(size=(n, 40))
    full, margin = pick_with_errors(U, np.arange(n), keys, s)
    # a sample of the alternatives that holds the winner picks the winner
    kept = np.random.default_rng(1).random((n, 40)) < 0.3
    kept[np.arange(n), full] = True
    sampled, m = pick_with_errors(np.where(kept, U, -np.inf), np.arange(n), keys, s)
    assert (sampled == full).all() and (m >= margin).all()
    # the columns in another order, and the rows: the same alternative wins
    order, rows = np.random.default_rng(2).permutation(40), np.random.default_rng(3).permutation(n)
    again, _ = pick_with_errors(U[rows][:, order], rows, keys[order], s)
    assert (order[again] == full[rows]).all()
    # a better alternative 5 only pulls choosers to itself
    better = U.copy()
    better[:, 5] += 0.5
    moved = pick_with_errors(better, np.arange(n), keys, s)[0]
    assert (moved != full).any() and (moved[moved != full] == 5).all()


@pytest.mark.slow
def test_error_term_kernel_gives_the_numpy_answer(monkeypatch):
    s = RandomStreams(4).step("m")
    U = np.random.default_rng(0).normal(size=(3_000, 30))
    U[np.random.default_rng(1).random(U.shape) < 0.2] = -np.inf
    U[7] = -np.inf  # a row with nothing available
    ids, keys = np.arange(3_000) * 11, alt_keys(np.arange(30))
    idx, margin = pick_with_errors(U, ids, keys, s)
    monkeypatch.setattr(rng, "PARALLEL_PICK_MIN", 0)
    kidx, kmargin = pick_with_errors(U, ids, keys, s)
    assert (kidx == idx).all()
    np.testing.assert_allclose(kmargin, margin, rtol=0, atol=1e-12)


# ---------------------------------------------------------------- nested error terms
# auto{da, sr}, transit{bus, rail{lrt, hvy}}, walk at the root; columns da sr bus lrt hvy walk
PARENT, LEAF = [-1, -1, 1], [0, 0, 1, 2, 2, -1]
MU = [0.72, 0.6, 0.3]


def _nested_shares(u):
    """The nested logit probabilities of the tree above, written out."""
    m_auto, m_transit, m_rail = MU
    rail = m_rail * np.logaddexp(u[3] / m_rail, u[4] / m_rail)
    transit = m_transit * np.logaddexp(u[2] / m_transit, rail / m_transit)
    auto = m_auto * np.logaddexp(u[0] / m_auto, u[1] / m_auto)
    root = np.logaddexp.reduce([auto, transit, u[5]])
    p_auto, p_transit = np.exp(auto - root), np.exp(transit - root)
    p_rail = p_transit * np.exp((rail - transit) / m_transit)
    return np.array(
        [
            p_auto * np.exp((u[0] - auto) / m_auto),
            p_auto * np.exp((u[1] - auto) / m_auto),
            p_transit * np.exp((u[2] - transit) / m_transit),
            p_rail * np.exp((u[3] - rail) / m_rail),
            p_rail * np.exp((u[4] - rail) / m_rail),
            np.exp(u[5] - root),
        ]
    )


def _nests(n):
    return NestKeys(PARENT, np.tile(MU, (n, 1)), nest_keys(["auto", "transit", "rail"]), LEAF)


def test_nested_error_terms_choose_with_the_nested_logit_shares():
    s = RandomStreams(5).step("m")
    n = 160_000
    u = np.array([0.4, -0.2, 0.1, 0.5, 0.3, -0.6])
    keys = alt_keys(["da", "sr", "bus", "lrt", "hvy", "walk"])
    idx, margin = pick_with_errors(np.tile(u, (n, 1)), np.arange(n), keys, s, _nests(n))
    shares = np.bincount(idx, minlength=6) / n
    assert np.abs(shares - _nested_shares(u)).max() < 0.0045  # about 3.5 standard errors
    assert (margin > 0).all()
    # with every scale at 1 the nests do nothing: the plain logit choices
    flat = NestKeys(PARENT, np.ones((n, 3)), nest_keys(["auto", "transit", "rail"]), LEAF)
    plain = pick_with_errors(np.tile(u, (n, 1)), np.arange(n), keys, s)[0]
    assert (pick_with_errors(np.tile(u, (n, 1)), np.arange(n), keys, s, flat)[0] == plain).all()
    # a better bus pulls choosers only to bus, and mostly from its own nest
    better = u.copy()
    better[2] += 0.4
    moved = pick_with_errors(np.tile(better, (n, 1)), np.arange(n), keys, s, _nests(n))[0]
    went = moved != idx
    assert went.any() and (moved[went] == 2).all()
    from_rail = np.isin(idx[went], [3, 4]).mean()
    assert from_rail > (shares[3] + shares[4]) / (1 - shares[2]) + 0.05  # more than rail's share of the rest


@pytest.mark.slow
def test_nested_error_term_kernel_gives_the_numpy_answer(monkeypatch):
    s = RandomStreams(6).step("m")
    n = 4_000
    U = np.random.default_rng(0).normal(size=(n, 6))
    U[np.random.default_rng(1).random(U.shape) < 0.2] = -np.inf
    mu = np.random.default_rng(2).uniform(0.2, 1.0, size=(n, 3))
    mu[:, 2] *= mu[:, 1]  # rail sits in transit: no larger than it
    mu[::7] = 1.0
    nests = NestKeys(PARENT, mu, nest_keys(["auto", "transit", "rail"]), LEAF)
    keys = alt_keys(["da", "sr", "bus", "lrt", "hvy", "walk"])
    idx, margin = pick_with_errors(U, np.arange(n), keys, s, nests)
    monkeypatch.setattr(rng, "PARALLEL_PICK_MIN", 0)
    kidx, kmargin = pick_with_errors(U, np.arange(n), keys, s, nests)
    assert (kidx == idx).all()
    np.testing.assert_allclose(kmargin, margin, rtol=0, atol=1e-9)


@pytest.mark.slow
def test_error_term_bound_test_matches_full_evaluation_across_extreme_spreads(monkeypatch):
    s = RandomStreams(7).step("m")
    g = np.random.default_rng(7)
    U = g.normal(0.0, 25.0, size=(2_000, 80))
    U[g.random(U.shape) < 0.2] = -np.inf
    U[0] = -np.inf
    U[1] = -np.inf
    U[1, 3] = 5.0
    U[2] = -np.inf
    U[2, :7] = [0.0, 0.0, -36.7367, -36.7368, -36.7369, -36.74, -40.0]
    ids, keys = np.arange(len(U)) * 13, alt_keys(np.arange(U.shape[1]))
    idx, margin = pick_with_errors(U, ids, keys, s)
    monkeypatch.setattr(rng, "PARALLEL_PICK_MIN", 0)
    kidx, kmargin = pick_with_errors(U, ids, keys, s)
    assert (kidx == idx).all()
    np.testing.assert_allclose(kmargin, margin, rtol=0, atol=1e-12)

    # Near-1 draw regression: alt key 10537790077361823440 yields r == _BELOW_ONE for id=0
    # in RandomStreams(7).step("m"), exercising both -_MAX_GUMBEL_BOUND and Sterbenz exactness.
    edge_keys = np.array([0, 1, 10537790077361823440], dtype=np.uint64)
    edge_U = np.array([[0.67008208, 0.24299907, -36.4]])
    edge_ids = np.array([0], dtype=np.int64)
    monkeypatch.setattr(rng, "PARALLEL_PICK_MIN", 10**12)
    want_edge, want_edge_m = pick_with_errors(edge_U, edge_ids, edge_keys, s)
    monkeypatch.setattr(rng, "PARALLEL_PICK_MIN", 0)
    got_edge, got_edge_m = pick_with_errors(edge_U, edge_ids, edge_keys, s)
    assert (got_edge == want_edge).all()
    np.testing.assert_allclose(got_edge_m, want_edge_m, rtol=0, atol=1e-12)

    # Nested logit with extreme utility spreads and small nest scales.
    n = 2_000
    U_nl = g.normal(0.0, 25.0, size=(n, 6))
    U_nl[g.random(U_nl.shape) < 0.2] = -np.inf
    U_nl[0] = -np.inf
    mu = g.uniform(0.05, 1.0, size=(n, 3))
    mu[:, 2] *= mu[:, 1]
    nests = NestKeys(PARENT, mu, nest_keys(["auto", "transit", "rail"]), LEAF)
    nl_keys = alt_keys(["da", "sr", "bus", "lrt", "hvy", "walk"])
    monkeypatch.setattr(rng, "PARALLEL_PICK_MIN", 10**12)
    want_nl, want_nl_m = pick_with_errors(U_nl, np.arange(n), nl_keys, s, nests)
    monkeypatch.setattr(rng, "PARALLEL_PICK_MIN", 0)
    got_nl, got_nl_m = pick_with_errors(U_nl, np.arange(n), nl_keys, s, nests)
    assert (got_nl == want_nl).all()
    np.testing.assert_allclose(got_nl_m, want_nl_m, rtol=0, atol=1e-9)
