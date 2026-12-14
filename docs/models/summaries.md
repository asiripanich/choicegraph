# Summaries and targets

A package's `summaries.yaml` says what every run reports.

```yaml
# summaries.yaml
summaries:
  mode_share:           {from: tours, share_of: tour_mode}
  mode_share_by_income: {from: tours, share_of: tour_mode, within: [income_group]}
  tour_distance:        {from: tours, value: distance, bins: [0, 2, 5, 10, 20, .inf]}
  cars_by_mode:         {from: tours, value: cars, by: [tour_mode], stat: mean}
  cbd_inflow:           {python: summaries.cbd_inflow, reads: [tours]}
```

A run saved with `choicegraph run --out FOLDER` or `project.save(folder)` writes each
one to `FOLDER/summaries/<name>.csv`, and `project.summaries()` returns them as
tables. The first column is `year`: a package that ran in several years has its rows
for each.

## The four kinds

| kind | keys | gives |
|---|---|---|
| share | `share_of`, optional `within` | `count` and `share` of each value; shares add to 1 within each group of `within` |
| distribution | `value`, `bins`, optional `by` | `count` and `share` in each bin |
| statistic by group | `stat`, `value`, optional `by` | `count`, and the `sum`, `mean`, `min` or `max` of `value`; `stat: count` takes no `value` |
| Python | `python`, `reads` | anything else: the function takes the tables under `reads:` as its arguments and returns one table |

The first three take `from:`, the table as of the year, and `where:`, an expression for
the rows to take. `value:` and `where:` are [expressions](spec.md) over the table's
columns: its attributes, derived columns, the choices a step wrote with `as:` and the
columns python steps made. A column of a linked row, such as the household's income,
needs a derived column.

Every row counts its `weight` column, or 1. So a table with weights and one with a row
per person give the same summaries.

Bins hold values above their lower edge up to and including their upper edge; the
first also holds its lower edge. A value outside them is an error, so end with `.inf`
when there is no top. `bins: {start: 0, width: 0.25}` makes equal bins up to the
largest value.

`summaries.yaml` sits beside `package.yaml`. A project's own file replaces the one of
the extension package it overlays. `choicegraph lint` checks that each table is
declared and that some step or declaration makes each column.

## Targets

:::{note}
**Planned:** targets and calibration. Targets are observed values with their source,
in CSV, under `targets:` in `summaries.yaml`. Every run will write
`<summary>_vs_target.csv` with the difference and whether it is inside the tolerance,
and calibration will adjust named coefficients until each summary is inside its
tolerance.
:::
