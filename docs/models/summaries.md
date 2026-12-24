# Summaries and targets

A package's `models/summaries.yaml` says what every run reports.

**Coming from ActivitySim:** this file does the job of `summarize.csv`, which the importer does not convert. Each
summary is one line of YAML, and `choicegraph compare` reads them to put a scenario beside its base.

```yaml
# models/summaries.yaml
summaries:
  mode_share:           {from: tours, share_of: tour_mode}
  mode_share_by_income: {from: tours, share_of: tour_mode, within: [income_group]}
  tour_distance:        {from: tours, value: distance, bins: [0, 2, 5, 10, 20, .inf]}
  cars_by_mode:         {from: tours, value: cars, by: [tour_mode], stat: mean}
  cbd_inflow:           {python: summaries.cbd_inflow, reads: [tours]}
  tours_by_zone:        {from: tours, stat: count, by: [dest_zone]}
  tour_share_by_zone:   {python: summaries.share_by_zone, summaries: [tours_by_zone]}
```

A run saved by `choicegraph run` or `project.save(folder)` writes each
one to `FOLDER/outputs/<package>/summaries/<name>.csv`, in the folder of the package whose `summaries.yaml` declares it, and `project.summaries()` returns them as
tables.

## The four kinds

| kind | keys | gives |
|---|---|---|
| share | `share_of`, optional `within` | `count` and `share` of each value; shares add to 1 within each group of `within` |
| distribution | `value`, `bins`, optional `by` | `count` and `share` in each bin |
| statistic by group | `stat`, `value`, optional `by` | `count`, and the `sum`, `mean`, `min` or `max` of `value`; `stat: count` takes no `value` |
| Python | `python`, and `reads` or `summaries` | anything else: the function takes the tables under `reads:` and the package's summaries under `summaries:` as its arguments, by name, and returns one table |

The first three take `from:`, the table as the run ends, and `where:`, an expression for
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

A Python summary that takes other summaries (`summaries: [tours_by_zone]`) gets each as the table it
writes, such as `dest_zone`, `count`. Ratios, ranks and quantiles by zone are best written this way: a
statistic by zone does the adding up, and the function works on one row a zone.

## In a run in blocks

A run in blocks works out a share, a distribution or a statistic of a household table (households,
persons, tours, trips) in each block, as counts and sums of the block's own rows, and the combine phase
adds them up. The numbers are those of one table of every household: counts are equal, and sums,
means and shares are equal up to the order floats are added in. A Python summary that takes only
other summaries is worked out from them, so the combine phase loads no household table for any of these.

Three kinds of summary are worked out in the combine phase from every household's rows instead, which
loads the columns they read for the whole region: a Python summary with `reads:` of a household table,
a summary that reads skims (`skim(...)`, in it or in a derived column it reads), and one that reads a
derived column of a zone that adds up households. `choicegraph lint --blocks` lists them. A summary of a
table every block holds whole, such as zones, is worked out once, in the combine phase.

`summaries.yaml` sits in the package's `models/`, with the specs. A project's own file replaces the one of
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
