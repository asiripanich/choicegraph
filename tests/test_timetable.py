"""Timetable features (tt namespace), round-by-round scheduling and
sub-model logsums per alternative attributes (logsum_inputs)."""

import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]

from choicegraph import DataError, SpecError
from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.spec import parse_spec
from choicegraph.timetable import (
    FEATURES,
    Timetable,
    footprints,
    schedule_rounds,
)

DATA = Path(__file__).parent / "data"


def tdd_alts(first=5, last=23):
    rows = [(s, e) for s in range(first, last + 1) for e in range(s, last + 1)]
    df = pl.DataFrame({"start": [r[0] for r in rows], "end": [r[1] for r in rows]})
    return df.with_row_index("tdd").with_columns(pl.col("tdd").cast(pl.Int64), duration=pl.col("end") - pl.col("start"))


# ---------------------------------------------------------------- timetable object
def test_footprints_follow_activitysim_states():
    fp = footprints([6, 7], [8, 7], np.arange(4, 10))
    assert fp.tolist() == [[0, 0, 2, 7, 4, 0], [0, 0, 0, 6, 0, 0]]


def test_features_equal_activitysim_timetable():
    """Windows and features computed by ActivitySim's TimeTable (core/timetable.py) for 40
    persons with random earlier tours (190 MTC departure-duration alternatives)."""
    ref = np.load(DATA / "timetable_activitysim.npz")
    alts = tdd_alts()
    owners = np.arange(100, 100 + ref["windows"].shape[0])
    tt = Timetable.from_alternatives(alts, owners)
    tt.windows[:] = ref["windows"]
    for name in FEATURES.keys() - {"longest_free"}:  # added later: the next test
        got = tt.feature(name, owners).astype(np.int64)
        assert (got == ref[name].astype(np.int64)).all(), name


def test_longest_free_stretch():
    """Over 5 to 23, what ActivitySim's max_time_block_available counts: every period but the
    middles of tours, and not the padding at either end of the day."""
    alts = tdd_alts()
    tt = Timetable.from_alternatives(alts, [1, 2, 3])
    pos = lambda s, e: int(alts.filter((pl.col("start") == s) & (pl.col("end") == e))["tdd"][0])
    tt.assign([2, 3], [pos(8, 17), pos(12, 22)])  # person 2 is free 5-8 and 17-23, person 3 5-12 and 22-23
    assert tt.feature("longest_free", [2, 1, 3])[:, [0, -1]].tolist() == [[7, 7], [19, 19], [8, 8]]
    tt.assign([2], [pos(19, 22)])  # then 17-19 and 22-23
    assert (tt.feature("longest_free", [2]) == 4).all()


def test_assign_and_fits():
    alts = tdd_alts()
    tt = Timetable.from_alternatives(alts, [1, 2])
    pos = lambda s, e: int(alts.filter((pl.col("start") == s) & (pl.col("end") == e))["tdd"][0])
    tt.assign([1], [pos(8, 12)])
    fits = tt.feature("fits", [1, 2])
    assert fits[1].all()
    assert fits[0, pos(12, 15)] and fits[0, pos(6, 8)]  # may share the start or end hour
    assert not fits[0, pos(9, 10)] and not fits[0, pos(6, 9)] and not fits[0, pos(8, 12)]
    assert tt.feature("ends_at_start", [1])[0, pos(12, 15)]
    assert tt.feature("begins_at_end", [1])[0, pos(6, 8)]
    assert tt.feature("adjacent_before", [1])[0, pos(14, 15)] == 2  # hours 12 (end) and 13
    with pytest.raises(ValueError):
        tt.assign([1, 1], [0, 1])
    with pytest.raises(KeyError):
        tt.feature("fits", [3])


def test_union_and_subtour_mask():
    alts = tdd_alts()
    tt = Timetable.from_alternatives(alts, [1, 2])
    tt.assign([1, 2], [3, 100])
    joint = tt.union([10], [10, 10], [1, 2], tt)
    assert (joint.windows[0] == (tt.windows[0] | tt.windows[1])).all()
    sub = tt.empty_like([7])
    parent = int(alts.filter((pl.col("start") == 9) & (pl.col("end") == 17))["tdd"][0])
    sub.mask_outside([7], [parent])
    fits = sub.feature("fits", [7])[0]
    inside = (alts["start"] >= 9) & (alts["end"] <= 17)
    assert (fits == inside.to_numpy()).all()


# ---------------------------------------------------------------- rounds
def test_schedule_rounds_fills_previous_and_never_overlaps():
    alts = tdd_alts()
    tours = pl.DataFrame({"tour_id": [1, 2, 3, 4], "person_id": [5, 5, 6, 5], "tour_num": [1, 2, 1, 3]})
    tt = Timetable.from_alternatives(alts, [5, 6])
    seen = []

    def choose(df, t):  # earliest alternative that fits, starting after previous end
        seen.append(df.select("tour_id", "start_previous", "end_previous").rows())
        fits = t.feature("fits", df["person_id"].to_numpy())
        ok = fits & (alts["start"].to_numpy()[None, :] >= df["end_previous"].to_numpy()[:, None] + 1)
        return ok.argmax(axis=1)

    res = schedule_rounds(
        tours,
        id_col="tour_id",
        rounds="tour_num",
        owner="person_id",
        previous_by="person_id",
        timetable=tt,
        alts=alts,
        choose=choose,
    )
    assert seen[0] == [(1, 5, 5), (3, 5, 5)]  # first alternative before any choice
    got = dict(zip(res["tour_id"].to_list(), res["alt_pos"].to_list()))
    s, e = alts["start"].to_numpy(), alts["end"].to_numpy()
    assert (s[got[1]], e[got[1]]) == (6, 6) and seen[1] == [(2, 6, 6)]
    assert (s[got[2]], e[got[2]]) == (7, 7) and (s[got[4]], e[got[4]]) == (8, 8)
    assert tt.windows[tt.rows([5])[0]][tt._col[7]] == 6


def test_schedule_rounds_joint_members():
    alts = tdd_alts()
    persons = Timetable.from_alternatives(alts, [1, 2, 3])
    busy = int(alts.filter((pl.col("start") == 5) & (pl.col("end") == 12))["tdd"][0])
    persons.assign([2], [busy])
    first_fit = int(persons.feature("fits", [2])[0].argmax())
    tours = pl.DataFrame({"tour_id": [50], "household_id": [9], "tour_num": [1]})
    members = pl.DataFrame({"owner": [50, 50], "member": [1, 2]})

    def choose(df, t):
        return t.feature("fits", df["tour_id"].to_numpy()).argmax(axis=1)

    res = schedule_rounds(
        tours,
        id_col="tour_id",
        rounds="tour_num",
        owner="tour_id",
        previous_by="household_id",
        timetable=persons,
        alts=alts,
        choose=choose,
        members=members,
    )
    p = res["alt_pos"][0]
    assert p == first_fit  # the union carries person 2's tour
    assert (persons.windows[persons.rows([1])[0]] == persons.fp[p]).all()
    assert (persons.windows[persons.rows([2])[0]] == (persons.fp[busy] | persons.fp[p])).all()
    assert persons.windows[persons.rows([3])[0]].sum() == 0


# ---------------------------------------------------------------- engine
def _ctx(alts, tours, extra=None):
    tables = {"tours": tours, "tdd_alts": alts, **(extra or {})}
    ids = {"tours": "tour_id", "tdd_alts": "tdd", **{k: "tour_id" for k in (extra or {})}}
    return DataContext(tables=tables, ids=ids, relations={})


def _sched_spec(**extra):
    return parse_spec(
        {
            "model": "sched",
            "unit": "tours",
            "alternatives_from": "tdd_alts",
            "alternatives": ["tdd"],
            "utilities": ["p.b_dur * alt.duration", "p.b_adj * tt.adjacent_before"],
            "availability": {"tdd": "tt.fits"},
            **extra,
        }
    )


def test_tt_namespace_in_the_engine():
    alts = tdd_alts()
    tours = pl.DataFrame({"tour_id": [1, 2], "person_id": [5, 6]})
    tt = Timetable.from_alternatives(alts, [5, 6])
    tt.assign([5], [int(alts.filter((pl.col("start") == 8) & (pl.col("end") == 17))["tdd"][0])])
    ctx = _ctx(alts, tours)
    ctx.timetables = {"tt": (tt, "person_id")}
    assert ctx.check(tours, _sched_spec().requires()) == []
    bad = parse_spec(
        {
            "model": "s",
            "unit": "tours",
            "alternatives_from": "tdd_alts",
            "alternatives": ["tdd"],
            "utilities": ["p.b * tt.nonsense"],
        }
    )
    assert any("unknown timetable feature" in m for m in ctx.check(tours, bad.requires()))
    m = compile_model(
        _sched_spec(), coefficients=pl.DataFrame({"name": ["b_dur", "b_adj"], "index": ["", ""], "value": [-0.3, 0.1]})
    )
    b = m.bind(ctx, tours)
    P = b.probabilities()
    fits = tt.feature("fits", [5, 6])
    assert np.allclose(P[~fits], 0) and np.allclose(P.sum(axis=1), 1)
    U = -0.3 * alts["duration"].to_numpy()[None, :] + 0.1 * tt.feature("adjacent_before", [5, 6])
    expect = np.where(fits, np.exp(U), 0)
    assert np.allclose(P, expect / expect.sum(axis=1, keepdims=True))
    ctx.timetables = {}
    with pytest.raises(DataError):
        m.bind(ctx, tours).probabilities()


def test_logsum_inputs_evaluates_the_submodel_per_alternative_combination():
    alts = tdd_alts(5, 8).with_columns(
        period=(pl.col("start") >= 7).cast(pl.Int64), back=(pl.col("end") >= 8).cast(pl.Int64)
    )
    tours = pl.DataFrame({"tour_id": [1, 2], "person_id": [5, 6], "x": [1.0, 2.0]})
    tt = Timetable.from_alternatives(alts, [5, 6])
    sub = compile_model(
        parse_spec(
            {
                "model": "mode",
                "unit": "tours",
                "alternatives": ["a", "b"],
                "utilities": ["is_a * p.ca * chooser.x * chooser.period", "is_b * p.cb * chooser.back"],
                "attributes": {"a": {"is_a": 1}, "b": {"is_b": 1}},
            }
        ),
        coefficients=pl.DataFrame({"name": ["ca", "cb"], "index": ["", ""], "value": [0.5, -1.0]}),
    )
    spec = parse_spec(
        {
            "model": "sched",
            "unit": "tours",
            "alternatives_from": "tdd_alts",
            "alternatives": ["tdd"],
            "utilities": ["p.bl * logsum.mode"],
            "availability": {"tdd": "tt.fits"},
            "logsum_inputs": {"mode": {"period": "alt.period", "back": "alt.back"}},
        }
    )
    m = compile_model(
        spec, coefficients=pl.DataFrame({"name": ["bl"], "index": [""], "value": [1.0]}), submodels={"mode": sub}
    )
    ctx = _ctx(alts, tours)
    ctx.timetables = {"tt": (tt, "person_id")}
    b = m.bind(ctx, tours)
    U = b.utilities()
    x = tours["x"].to_numpy()[:, None]
    per, back = alts["period"].to_numpy()[None, :], alts["back"].to_numpy()[None, :]
    ls = np.log(np.exp(0.5 * x * per) + np.exp(-1.0 * back))
    P = b.probabilities()
    expect = np.exp(ls) / np.exp(ls).sum(axis=1, keepdims=True)
    assert np.allclose(P, expect)
    assert np.allclose(np.where(np.isfinite(U), U, 0), ls)


def test_logsum_inputs_must_name_alternative_columns():
    with pytest.raises(SpecError):
        _sched_spec(logsum_inputs={"mode": {"period": "chooser.period"}})


def test_fits_equals_the_collisions_checked_period_by_period(monkeypatch):
    """`fits` counts collisions with one matrix product; the reference checks each period's pair of states in
    turn. Windows hold every state, also the ones only a union of two windows makes (2 | 4 = 6)."""
    from choicegraph import timetable
    from choicegraph.timetable import _COLLIDE

    monkeypatch.setattr(timetable, "_FITS_ROWS", 64)  # several slices of the rows, the last one short
    alts = tdd_alts()
    rng = np.random.default_rng(4)
    owners = np.arange(500)
    tt = Timetable.from_alternatives(alts, owners)
    tt.windows[:] = rng.choice([0, 0, 0, 2, 4, 6, 7], size=tt.windows.shape).astype(np.int8)
    tt.windows[0] = 0
    tt.windows[1] = 7
    asked = rng.permutation(owners)
    W = tt.windows[tt.rows(asked)]
    want = np.ones((len(asked), len(tt.alt_ids)), dtype=bool)
    for c in range(W.shape[1]):
        want &= ~_COLLIDE[tt.fp[None, :, c], W[:, None, c]]
    got = tt.feature("fits", asked)
    assert got.dtype == bool and np.array_equal(got, want)
    assert 0 < want.mean() < 1 and want[asked == 0].all() and not want[asked == 1].any()
    assert np.array_equal(tt.fork().feature("fits", asked), want)  # a fork shares the footprints
