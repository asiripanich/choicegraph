"""ActivitySim's summarize: the rank-based quantiles, ratios by zone and trip distances
of choicegraph/extensions/activitysim/summaries.py."""

import polars as pl

from choicegraph.extensions.activitysim import summaries


def test_quantiles_rank_ties_in_zone_order_and_skip_missing_values():
    # the three zones of density 0 rank 1 to 3 in zone order, the fourth zone ranks 4
    zones = pl.DataFrame({"zone_id": [1, 2, 3, 4], "TOTPOP": [5.0, 0.0, 0.0, 0.0], "TOTACRE": [1.0] * 4})
    out = summaries.taz_population_density_quintiles(zones)
    assert out["quantile"].to_list() == [4, 1, 2, 3]  # what ActivitySim's quantiles gives
    persons = pl.DataFrame({"home_zone_id": [1, 1, 2, 3], "household_income": [10_000, 90_000, 20_000, 90_000]})
    out = summaries.low_income_share_by_taz_deciles(persons)
    assert out["quantile"].to_list() == [1, 2, None]  # shares 0.5 and 1.0, and no low income


def test_vmt_per_capita_by_zone_counts_people_without_trips_and_without_a_workplace():
    persons = pl.DataFrame({"home_zone_id": [1, 1, 2], "workplace_zone_id": [2, None, -1]})
    trips = pl.DataFrame({"home_zone_id": [1], "workplace_zone_id": [None], "auto_distance": [3.0]})
    home = summaries.vmt_per_capita_by_home_taz(trips, persons)
    assert home.to_dicts() == [
        {"home_zone_id": 1, "vmt_per_capita": 1.5},
        {"home_zone_id": 2, "vmt_per_capita": 0.0},
    ]
    work = summaries.vmt_per_capita_by_work_taz(trips, persons)
    assert work.to_dicts() == [
        {"workplace_zone_id": -1, "vmt_per_capita": 1.5},
        {"workplace_zone_id": 2, "vmt_per_capita": 0.0},
    ]
