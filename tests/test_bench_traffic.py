"""benchmarks/aequilibrae: the traffic a household model leaves out (other_traffic.py), and a run beside the counts
(compare_counts.py). On a made-up region of 18 zones with the 21 gateways, two zones a county."""

import importlib.util
import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

FOLDER = Path(__file__).resolve().parents[1] / "benchmarks" / "aequilibrae"
INSIDE, GATEWAYS = 18, 21
ZONES = INSIDE + GATEWAYS


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"bench_{name}", FOLDER / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(FOLDER))  # they read network.py beside them
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(FOLDER))
    return module


@pytest.fixture
def traffic(monkeypatch):
    module = _load("other_traffic")
    monkeypatch.setattr(module, "INSIDE", INSIDE)
    monkeypatch.setattr(module, "ZONES", ZONES)
    monkeypatch.setattr(module, "CROSSING", (INSIDE + 7, INSIDE + 8))
    return module


def test_other_traffic_keeps_every_gateway_and_zone_total(traffic):
    rng = np.random.default_rng(3)
    jobs = {name: rng.uniform(10, 900, INSIDE) for name in traffic.JOBS}
    land_use = pl.DataFrame({**jobs, "TOTHH": rng.uniform(100, 900, INSIDE), "COUNTY": np.arange(INSIDE) // 2 + 1})
    land_use = land_use.with_columns(TOTEMP=pl.sum_horizontal(traffic.JOBS))
    totals = np.full(GATEWAYS, 30_000.0)
    totals[[6, 7]] = 80_000, 90_000  # the two that cars cross between: 170,000, of which 124,926 come into the region
    minutes = rng.uniform(5, 90, (ZONES, ZONES))
    made = dict(traffic.tables(land_use, minutes, totals))
    assert len(made) == 7 * 5 and all((m >= 0).all() and np.isfinite(m).all() for m in made.values())
    day = {name: sum(made[f"{name}__{p}"] for p in traffic.PERIODS).astype(float) for name in traffic.TRUCK_PERIODS}
    cars = {name: sum(made[f"{name}__{p}"] for p in traffic.PERIODS).astype(float) for name in traffic.OUTSIDE}
    # each gateway sees its vehicles once, half of them in and half out, trucks and cars in MTC's shares
    whole = sum(day.values()) + sum(cars.values())
    assert np.allclose(whole[INSIDE:].sum(1), totals / 2) and np.allclose(whole[:, INSIDE:].sum(0), totals / 2)
    crossing = (170_000 - traffic.I80_WEST_OF_113) / 2
    assert whole[INSIDE + 6, INSIDE + 7] + whole[INSIDE + 7, INSIDE + 6] == pytest.approx(crossing)
    assert sum(cars.values()).sum() == pytest.approx(0.8 * (totals.sum() - crossing))
    # inside the region each zone's trucks are what MTC's rates say, and go out as often as they come back
    for name, (starts, ends) in traffic.truck_ends(land_use).items():
        inside = day[name][:INSIDE, :INSIDE]
        assert np.allclose(inside, inside.T) and np.allclose(inside.sum(1), (starts + ends) / 2, rtol=1e-4)
    # more people come in than go out in the morning, since more live outside and work inside
    morning = made["OUTSIDE_DA__AM"]
    assert morning[INSIDE:, :INSIDE].sum() > morning[:INSIDE, INSIDE:].sum()


def test_a_run_beside_the_counts_adds_the_lanes_side_by_side(tmp_path, capsys):
    compare = _load("compare_counts")
    points = [
        ([1, 9], 100.0, 2.0, "101", None),
        ([2], 300.0, 1.0, "80", "Bay Bridge"),
        ([3], 100.0, 1.0, "80", "A - B"),
    ]
    rows = [
        {"link_ids": ids, "period": p, "count": n, "miles": miles, "route": route, "road": "freeway", "county": "Alameda", "screenline": line}
        for ids, n, miles, route, line in points
        for p in compare.PERIODS
    ]  # fmt: skip
    pl.DataFrame(rows).write_parquet(tmp_path / "counts.parquet")
    out = tmp_path / "run" / "outputs" / "aequilibrae"
    out.mkdir(parents=True)
    volumes = {1: 60.0, 9: 20.0, 2: 330.0, 3: 0.0, 4: 7.0}
    links = [{"link_id": i, "period": p, "volume": v} for i, v in volumes.items() for p in compare.PERIODS]
    pl.DataFrame(links).write_parquet(out / "links.parquet")
    compare.main(tmp_path / "counts.parquet", [tmp_path / "run"])
    said = capsys.readouterr().out
    # vehicle miles over 5 periods: 80 x 2 + 330 + 0 over 100 x 2 + 300 + 100
    assert "| **All** | 3 | 4 | 0.0 | 0.82 | 37% |" in said
    assert "| Bay Bridge | 1 | 2 | 1.10 | 1.10 | 1.10 |" in said and "| A - B | 1 | 0 | 0.00 |" in said
    with pytest.raises(SystemExit, match="5 counted links and periods are not there"):
        pl.DataFrame(links).filter(pl.col("link_id") != 9).write_parquet(out / "links.parquet")
        compare.main(tmp_path / "counts.parquet", [tmp_path / "run"])
