"""Legs through a via zone (ov. vd. dv. vo.): park and ride lot choice and mode choice."""

import numpy as np
import polars as pl
import pytest

from choicegraph import SpecError
from choicegraph.data import DataContext, Skims
from choicegraph.engine import compile_model
from choicegraph.spec import parse_spec

# ActivitySim's park and ride test (test_park_and_ride_models.py): zones 1-5, lots 1
# and 2, homes 3 and 4, destinations 4 and 5, one AM period, 50 everywhere else
ZONES = [1, 2, 3, 4, 5]


def _skims():
    drive = np.full((5, 5), 50.0)
    transit = np.full((5, 5), 50.0)
    for (o, d), v in {(3, 1): 2, (3, 2): 6, (4, 1): 7, (4, 2): 1}.items():
        drive[o - 1, d - 1] = drive[d - 1, o - 1] = v
    for (lot, d), v in {(1, 5): 2, (2, 5): 6, (1, 4): 4, (2, 4): 1}.items():
        transit[lot - 1, d - 1] = transit[d - 1, lot - 1] = v
    return Skims(ZONES, {("DRIVE_TIME", "AM"): drive, ("TRANSIT_TIME", "AM"): transit}), drive, transit


def _ctx(tours):
    zones = pl.DataFrame({"zone_id": ZONES, "pnr_spaces": [10, 10, 0, 0, 0], "pnr_lot_full": [0, 1, 0, 0, 0]})
    skims, drive, transit = _skims()
    ctx = DataContext(
        tables={"tours": tours, "zones": zones},
        ids={"tours": "tour_id", "zones": "zone_id"},
        relations={},
        skims=skims,
        zones="zones",
    )
    return ctx, drive, transit


def _coefs(rows):
    return pl.DataFrame(rows, schema=["name", "index", "value"], orient="row")


COEFS = _coefs([("drive", "", -1.0), ("transit", "", -1.0), ("capacity", "", -3.0)])
TOURS = pl.DataFrame({"tour_id": [100, 101, 102], "home": [3, 4, 3], "destination": [5, 5, 4], "per": ["AM"] * 3})


def test_each_alternative_zone_can_be_the_via_zone():
    ctx, drive, transit = _ctx(TOURS)
    spec = parse_spec(
        {
            "model": "park_and_ride_lot_choice",
            "unit": "tours",
            "alternatives_from": "zones",
            "alternatives": ["zone"],
            "od": {
                "orig": "chooser.home",
                "dest": "chooser.destination",
                "via": "alt",
                "period": "chooser.per",
                "back_period": "chooser.per",
            },
            "utilities": [
                "p.drive * (ov.DRIVE_TIME + vo.DRIVE_TIME)",
                "p.transit * (vd.TRANSIT_TIME + dv.TRANSIT_TIME)",
                "p.capacity * alt.pnr_lot_full",
            ],
            "availability": {"zone": "alt.pnr_spaces > 0"},
        }
    )
    assert ctx.check(TOURS, spec.requires()) == []
    P = compile_model(spec, coefficients=COEFS).bind(ctx, TOURS).probabilities()
    home, dest = np.array([3, 4, 3]) - 1, np.array([5, 5, 4]) - 1
    lots = np.array([0, 1])
    U = -(drive[home[:, None], lots] + drive[lots, home[:, None]])
    U = U - (transit[lots, dest[:, None]] + transit[dest[:, None], lots]) - 3.0 * np.array([0, 1])
    E = np.exp(U)
    assert np.allclose(P[:, :2], E / E.sum(axis=1, keepdims=True))
    assert np.allclose(P[:, 2:], 0)
    # the most likely lots are ActivitySim's choices in its test: 1, 2, 1
    assert (P.argmax(axis=1) + 1).tolist() == [1, 2, 1]


def test_a_chooser_column_can_be_the_via_zone():
    tours = TOURS.with_columns(lot=pl.Series([1, 2, 2]))
    ctx, drive, transit = _ctx(tours)
    spec = parse_spec(
        {
            "model": "tour_mode_choice",
            "unit": "tours",
            "alternatives": ["pnr", "drive"],
            "od": {
                "orig": "chooser.home",
                "dest": "chooser.destination",
                "via": "chooser.lot",
                "period": "chooser.per",
                "back_period": "chooser.per",
            },
            "utilities": [
                "is_pnr * p.drive * (ov.DRIVE_TIME + vo.DRIVE_TIME)",
                "is_pnr * p.transit * (vd.TRANSIT_TIME + dv.TRANSIT_TIME)",
                "is_drive * p.drive * (od.DRIVE_TIME + do.DRIVE_TIME)",
            ],
            "attributes": {"pnr": {"is_pnr": 1}, "drive": {"is_drive": 1}},
        }
    )
    U = compile_model(spec, coefficients=COEFS).bind(ctx, tours).utilities()
    home, dest, lot = np.array([3, 4, 3]) - 1, np.array([5, 5, 4]) - 1, np.array([1, 2, 2]) - 1
    pnr = -(drive[home, lot] + drive[lot, home] + transit[lot, dest] + transit[dest, lot])
    assert np.allclose(U[:, 0], pnr)
    assert np.allclose(U[:, 1], -(drive[home, dest] + drive[dest, home]))


def test_a_tour_without_a_lot_has_no_leg_through_it():
    tours = TOURS.with_columns(lot=pl.Series([1, None, 2]))
    ctx, drive, transit = _ctx(tours)
    spec = parse_spec(
        {
            "model": "tour_mode_choice",
            "unit": "tours",
            "alternatives": ["pnr", "drive"],
            "od": {
                "orig": "chooser.home",
                "dest": "chooser.destination",
                "via": "chooser.lot",
                "period": "chooser.per",
            },
            "utilities": ["is_pnr * p.drive * ov.DRIVE_TIME", "is_drive * p.drive * od.DRIVE_TIME"],
            "attributes": {"pnr": {"is_pnr": 1}, "drive": {"is_drive": 1}},
            "availability": {"pnr": "chooser.lot > 0"},
        }
    )
    P = compile_model(spec, coefficients=COEFS).bind(ctx, tours).probabilities()
    assert P[1].tolist() == [0.0, 1.0]
    pnr, car = -drive[2, [0, 1]], -drive[2, [4, 3]]  # home 3 to lots 1, 2 and to destinations 5, 4
    assert np.allclose(P[[0, 2], 0], np.exp(pnr) / (np.exp(pnr) + np.exp(car)))


def _spec(od, utility, **extra):
    return {
        "model": "m",
        "unit": "tours",
        "alternatives": ["zone"],
        "od": od,
        "utilities": [utility],
        **extra,
    }


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (_spec({"orig": "chooser.home"}, "p.b * ov.DRIVE_TIME"), "give od.via"),
        (_spec({"via": "alt"}, "p.b * vd.DRIVE_TIME"), "alt needs alternatives_from"),
        (_spec({"orig": "chooser.home"}, "p.b * via.pnr_spaces"), "via. reads the zone of a chooser's od.via"),
        (_spec({"via": "alt"}, "p.b * via.pnr_spaces", alternatives_from="zones"), "read the zone's columns as alt."),
        (_spec({}, "p.b", logsum_via="lots.yaml"), "give od.via"),
        (_spec({"via": "chooser.lot"}, "p.b", logsum_via="lots"), "name the spec file"),
        (_spec({"via": "lot"}, "p.b * vd.DRIVE_TIME"), "chooser column"),
        (
            _spec(
                {"orig": "chooser.home", "via": "alt"},
                "p.b * (ov.DRIVE_TIME + od.DRIVE_TIME)",
                alternatives_from="zones",
            ),
            "od. has no destination",
        ),
    ],
)
def test_check_stops_a_via_leg_without_a_via_zone(raw, message):
    with pytest.raises(SpecError, match=message):
        parse_spec(raw)
