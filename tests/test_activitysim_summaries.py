"""ActivitySim's summarize: the rank-based quantiles, ratios by zone and trip distances
of choicegraph/extensions/activitysim/summaries.py."""

import polars as pl

from choicegraph.extensions.activitysim import summaries


def test_quantiles_rank_ties_in_zone_order_and_skip_missing_values():
    # the three zones of density 0 rank 1 to 3 in zone order, the fourth zone ranks 4
    zones = pl.DataFrame({"zone_id": [1, 2, 3, 4], "TOTPOP": [5.0, 0.0, 0.0, 0.0], "TOTACRE": [1.0] * 4})
    out = summaries.taz_population_density_quintiles(zones)
    assert out["quantile"].to_list() == [4, 1, 2, 3]  # what ActivitySim's quantiles gives
    # persons by home zone: [1, 1, 2, 3], of whom 1 in zone 1 and the one in zone 2 have a low income
    persons = pl.DataFrame({"home_zone_id": [1, 2, 3], "count": [2.0, 1.0, 1.0]})
    low = pl.DataFrame({"home_zone_id": [1, 2], "count": [1.0, 1.0]})
    out = summaries.low_income_share_by_taz_deciles(low, persons)
    assert out["quantile"].to_list() == [1, 2, None]  # shares 0.5 and 1.0, and no low income


def test_vmt_per_capita_by_zone_counts_people_without_trips_and_without_a_workplace():
    # the summaries by zone of persons with home zones [1, 1, 2] and workplaces [2, None, -1], and of one trip of 3.0
    # by a person of home zone 1 with no workplace
    by_home = pl.DataFrame({"home_zone_id": [1, 2], "count": [2.0, 1.0]})
    by_work = pl.DataFrame({"workplace_zone_id": [None, -1, 2], "count": [1.0, 1.0, 1.0]})
    vmt_home = pl.DataFrame({"home_zone_id": [1], "count": [1.0], "sum": [3.0]})
    vmt_work = pl.DataFrame(
        {"workplace_zone_id": [None], "count": [1.0], "sum": [3.0]}, schema_overrides={"workplace_zone_id": pl.Int64}
    )
    home = summaries.vmt_per_capita_by_home_taz(vmt_home, by_home)
    assert home.to_dicts() == [
        {"home_zone_id": 1, "vmt_per_capita": 1.5},
        {"home_zone_id": 2, "vmt_per_capita": 0.0},
    ]
    work = summaries.vmt_per_capita_by_work_taz(vmt_work, by_work)
    assert work.to_dicts() == [
        {"workplace_zone_id": -1, "vmt_per_capita": 1.5},
        {"workplace_zone_id": 2, "vmt_per_capita": 0.0},
    ]
