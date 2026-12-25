# ActivitySim's estimation example, for two models

What `examples/mtc_estimation` downloads, cut to what the models of car ownership and free parking read, so that CI fits
them with no download and holds the result to the estimates that ActivitySim publishes
(`tests/test_example_mtc_estimation.py`).

| File | What |
| --- | --- |
| `households.parquet`, `persons.parquet` | the survey: 2,000 households of San Francisco and their 4,405 people |
| `land_use.parquet` | its 190 zones |
| `published.csv` | the estimates that ActivitySim's own tests hold its estimation tool (Larch) to, those that it moved |

The skims are not here. The two models take six numbers from them, which `make_data.py` works out and keeps as columns: the
time that a household's workers save by car (`hh_work_auto_savings_ratio`), and how well each zone reaches shops (`auPkRetail` to
`nmRetail`).

ActivitySim made this survey with a run of its models: it checks the tool, not how San Francisco travels.

Source: ActivitySim (BSD 3-Clause), `activitysim/examples/example_estimation` and
`activitysim/estimation/test/test_larch_estimation` of https://github.com/ActivitySim/activitysim. The licence is in
`NOTICE`. Rebuild with `make_data.py`, whose docstring has the commands.
