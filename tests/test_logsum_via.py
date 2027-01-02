"""logsum_via: a mode choice logsum goes through a lot drawn for each destination (via_zone_logsums.py)."""

from dataclasses import replace

import numpy as np
import polars as pl
import pytest

from choicegraph.data import DataContext, Skims
from choicegraph.engine import BoundModel, compile_model
from choicegraph.random_draws import RandomStreams
from choicegraph.spec import parse_spec
from choicegraph.via_zone_logsums import VIA_KEY, with_via

LOTS = [3, 5, 8]  # of ten zones
COEFS = pl.DataFrame(
    [("b", "", -0.1), ("cost", "", -0.4), ("full", "", -3.0), ("asc", "", 0.5)],
    schema=["name", "index", "value"],
    orient="row",
)


@pytest.fixture(scope="module")
def ctx():
    g = np.random.default_rng(4)
    zones = pl.DataFrame({"zone_id": np.arange(1, 11), "fee": g.uniform(0, 3, 10)}).with_columns(
        spaces=pl.when(pl.col("zone_id").is_in(LOTS)).then(20).otherwise(0), full=pl.lit(0)
    )
    n = 60
    tours = pl.DataFrame(
        {
            "tour_id": np.arange(n) + 500,
            "home": g.integers(1, 11, n),
            "dest": g.integers(1, 11, n),
            "out": g.choice(["AM", "MD"], n),
            "back": g.choice(["MD", "PM"], n),
            "cars": g.integers(0, 3, n),
        }
    )
    skims = {(name, p): g.uniform(2, 40, (10, 10)) for name in ("DRIVE", "RAIL") for p in ("AM", "MD", "PM")}
    return DataContext(
        {"tours": tours, "zones": zones},
        {"tours": "tour_id", "zones": "zone_id"},
        skims=Skims(list(range(1, 11)), skims),
        streams=RandomStreams(7),
    )


OD = {"orig": "chooser.home", "dest": "chooser.dest", "period": "chooser.out", "back_period": "chooser.back"}


def _lots(**changes):
    raw = {
        "model": "lot_choice",
        "unit": "tours",
        "alternatives_from": "zones",
        "alternatives": ["zone"],
        "od": {**OD, "via": "alt"},
        "filter": "chooser.cars > 0",
        "utilities": ["p.b * (ov.DRIVE + vd.RAIL + dv.RAIL + vo.DRIVE)", "p.cost * alt.fee"],
        "availability": {"zone": "alt.spaces > 0 and vd.RAIL < 38"},
        "allow_zero_probs": True,
    }
    return compile_model(parse_spec({**raw, **changes}), COEFS)


def _mode(lots, **changes):
    raw = {
        "model": "mode_choice",
        "unit": "tours",
        "alternatives": ["drive", "ride"],
        "od": {**OD, "via": "chooser.lot"},
        "logsum_via": "lot_choice.yaml",
        "utilities": ["p.asc * is_ride", "p.b * time", "p.cost * fee"],
        "attributes": {
            "drive": {"time": "od.DRIVE + do.DRIVE"},
            "ride": {
                "is_ride": 1,
                "time": "ov.DRIVE + vd.RAIL + dv.RAIL + vo.DRIVE",
                "fee": "where(isnull(chooser.lot), 0, via.fee)",
            },
        },
        "availability": {"ride": "not isnull(chooser.lot)"},
    }
    return compile_model(parse_spec({**raw, **changes}), COEFS, {VIA_KEY: lots})


def _pairs(ctx, copies=1):
    """Every tour at every zone."""
    zone_ids = ctx.table("zones")["zone_id"].to_numpy()
    tours = pl.concat([ctx.table("tours")] * copies).with_columns(tour_id=pl.int_range(pl.len()))
    pair = np.arange(tours.height * 10)
    return tours, pair // 10, zone_ids, pair % 10


def _drawn(ctx, lots, copies=1):
    tours, row, zone_ids, zone = _pairs(ctx, copies)
    pairs = tours[row].with_columns(dest=pl.Series(zone_ids[zone]))
    return with_via(_mode(lots), ctx, pairs, None, pytest.fail), row, zone


def test_a_lot_is_drawn_for_each_destination_with_the_lot_models_probabilities(ctx):
    lots, copies = _lots(), 400
    drawn, row, zone = _drawn(ctx, lots, copies)
    tour = 3 if ctx.table("tours")["cars"][3] else int(np.flatnonzero(ctx.table("tours")["cars"].to_numpy())[0])
    one = ctx.table("tours")[[tour] * 10].with_columns(dest=pl.Series(np.arange(1, 11)))
    P = lots.bind(ctx, one, skip_stranded=True).probabilities()
    of_tour = (row % ctx.table("tours").height) == tour
    for d in range(10):
        got = drawn.filter(pl.Series(of_tour & (zone == d)))["lot"]
        share = np.array([(got == z).sum() for z in range(1, 11)]) / copies
        assert np.abs(share - P[d]).max() < 0.1
    assert set(drawn["lot"].drop_nulls().unique()) == set(LOTS)
    carless = pl.Series(ctx.table("tours")["cars"].to_numpy()[row % ctx.table("tours").height] == 0)
    assert drawn.filter(carless)["lot"].null_count() == carless.sum()


def test_the_lot_of_a_destination_does_not_depend_on_the_other_rows(ctx):
    lots = _lots()
    drawn, *_ = _drawn(ctx, lots)
    some = drawn.drop("lot").sample(fraction=0.3, shuffle=True, seed=1)
    again = with_via(_mode(lots), ctx, some, None, pytest.fail)
    same = again.join(drawn, on=["tour_id", "dest"], suffix="_all", nulls_equal=True)
    assert same["lot"].equals(same["lot_all"]) and same.height == some.height
    other = with_via(_mode(lots), replace(ctx, streams=RandomStreams(8)), some, None, pytest.fail)
    assert not other["lot"].equals(again["lot"])


@pytest.mark.parametrize("varies", ["dest", "orig"])
def test_the_kernel_reads_the_drawn_lots_as_numpy_does(ctx, plain_logsums, varies):
    mode = _mode(_lots())
    tours, row, zone_ids, zone = _pairs(ctx, 10)
    assert len(row) >= 4096
    got = mode.pair_logsums(ctx, tours, row, zone_ids, zone, varies=varies)
    end = {"dest": "dest", "orig": "home"}[varies]
    pairs = tours[row].with_columns(pl.Series(end, zone_ids[zone]))
    assert np.allclose(got, mode.numpy_logsums(ctx, pairs), rtol=1e-12)
    assert np.allclose(got, mode.row_logsums(ctx, len(row), lambda s: pairs[s]), rtol=1e-12)
    # by hand: the logsum with the lot that was drawn, and with driving alone where there is none
    U = compile_model(mode.spec, COEFS).bind(ctx, with_via(mode, ctx, pairs, None, pytest.fail)).utilities()
    assert np.allclose(got, np.logaddexp(U[:, 0], U[:, 1]))
    assert np.isneginf(U[:, 1]).any() and np.isfinite(U[:, 1]).any()


def test_a_model_chosen_from_goes_through_the_choosers_own_lot(ctx):
    """The utilities kernel reads the lot each tour has, and the engine never draws one."""
    mode = compile_model(_mode(_lots()).spec, COEFS)
    g = np.random.default_rng(1)
    tours = pl.concat([ctx.table("tours")] * 80).with_columns(
        tour_id=pl.int_range(pl.len()), lot=pl.Series(g.choice([3, 5, 8, None], 4800).tolist(), dtype=pl.Int64)
    )
    row, zone_ids = np.arange(tours.height), np.arange(1, 11)
    got = mode.kernel_logsums(ctx, tours, row, zone_ids, tours["dest"].to_numpy() - 1)
    assert np.allclose(got, mode.bind(ctx, tours).logsums(), rtol=1e-12)


def test_no_lot_is_open_to_anyone(ctx):
    closed = _lots(availability={"zone": "alt.spaces > 1000"})
    drawn, *_ = _drawn(ctx, closed)
    assert drawn["lot"].null_count() == drawn.height


def test_a_lot_model_reads_the_choosers_own_destination(ctx):
    """With via: alt and od.dest, dest. and od. are the chooser's, for NumPy and the kernel."""
    lots = _lots(utilities=["p.b * vd.RAIL", "p.cost * dest.fee * alt.fee", "p.b * od.DRIVE * alt.fee"])
    tours = pl.concat([ctx.table("tours")] * 3)
    plain = lots.bind(ctx, tours, skip_stranded=True)
    kernel = BoundModel(lots, ctx, tours.filter(pl.col("cars") > 0), terms=False, skip_stranded=True)
    fee, at = ctx.table("zones")["fee"].to_numpy(), plain.choosers["dest"].to_numpy() - 1
    drive = np.asarray(plain.eval(parse_spec({**_raw_drive()}).alternatives[0].terms[0].expr.tree, False))
    rail = plain.resolve(next(r for r in lots.spec.requires() if str(r) == "vd.RAIL"), True)
    want = -0.1 * rail - 0.4 * fee[at][:, None] * fee - 0.1 * drive[:, None] * fee
    U = plain.utilities()
    assert np.allclose(U[np.isfinite(U)], want[np.isfinite(U)])
    assert np.allclose(kernel.utilities(), U)


def _raw_drive():
    return {"model": "m", "unit": "tours", "alternatives": ["a"], "od": OD, "utilities": ["od.DRIVE"]}


@pytest.mark.parametrize("drawn", [False, True], ids=["own lot", "drawn lot"])
def test_the_logsums_of_every_pair_of_periods_go_through_the_lot(ctx, plain_logsums, drawn):
    """What tour scheduling reads: a lot of the tour's own stays through all its periods, a drawn one is drawn again for
    each pair of them, as the skims differ."""
    given = pl.DataFrame({"out": ["AM", "AM", "MD"], "back": ["MD", "PM", "PM"]})
    tours = _pairs(ctx, 30)[0].drop("out", "back")
    row, at = np.divmod(np.arange(tours.height * 3), 3)
    if drawn:
        mode = _mode(_lots())
    else:
        mode = compile_model(replace(_mode(_lots()).spec, logsum_via=None), COEFS)
        tours = tours.with_columns(lot=pl.Series([3, 5, None, 8] * (tours.height // 4), dtype=pl.Int64))
    got = mode.repeated_logsums(ctx, tours, given)
    assert np.allclose(got.ravel(), mode.numpy_logsums(ctx, tours[row].with_columns(given[at])), rtol=1e-12)
    assert (mode._kernel_repeated(ctx, tours, given, None) is None) == drawn
    lots = pl.DataFrame({"lot": [3, 5, 8]})  # a lot that changes with the row takes a row for each
    if not drawn:
        assert mode._kernel_repeated(ctx, tours.drop("lot"), given.with_columns(lots), None) is None
