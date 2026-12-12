# Summaries and targets

Run reports and calibration share one definition of what a run should produce and
what it should match.

```yaml
# summaries.yaml
summaries:
  mode_share:           {from: tours, share_of: tour_mode}
  mode_share_by_income: {from: tours, share_of: tour_mode, within: [income_group]}
  tour_distance:        {from: tours, value: od.dist, bins: [0, 2, 5, 10, 20, 100]}
  cars_by_mode:         {from: tours, value: cars, by: [tour_mode], stat: mean}
  cbd_inflow:           {python: summaries.cbd_inflow}
targets:
  mode_share: {file: targets/mode_share.csv, tolerance: 0.03}
```

Four kinds cover the usual reports:

| kind | keys | gives |
|---|---|---|
| share | `share_of`, optional `within` | weighted shares by option |
| distribution | `value`, `bins` | weighted counts in bins |
| statistic by group | `value`, `by`, `stat` | mean, sum and so on by group |
| Python | `python` | anything else; gets read-only tables, returns one table |

All are weighted, so micro and fractional runs give the same tables.

Targets are observed values with their source, in CSV. Every run writes
`<summary>_vs_target.csv` with the difference and whether it is inside the
tolerance. Calibration reads the same targets and adjusts named coefficients until
each summary is inside its tolerance.

:::{note}
**Planned:** `summaries.yaml`, targets and calibration. Today, use
`log.where(...).shares()` and `log.view(...)` from Python, or
`choicegraph explain <run> <model> --shares`.
:::
