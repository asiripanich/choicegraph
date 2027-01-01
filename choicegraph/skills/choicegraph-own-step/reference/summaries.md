<!-- Copied from docs/models/summaries.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Summaries and targets

A package's `models/summaries.yaml` says what every run reports. [The app](https://cg.amarin.dev/stable/ui-summaries.html) writes a summary for you, and shows its table while you do.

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

Each also takes a `description:`, a few words that the Results screen shows beside it.

On the Results screen and in `choicegraph compare`, a run that was saved before you wrote a summary has it too, counted from the run's own tables: the first three kinds need no new run.

The first three take `from:`, the table as the run ends, and `where:`, an expression for
the rows to take. `value:` and `where:` are [expressions](https://cg.amarin.dev/stable/models/spec.html) over the table's
columns: its attributes, derived columns, the choices a step wrote with `as:` and the
columns python steps made. A column of a linked row, such as the household's income, and a count or a sum of other rows
need a derived column.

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
derived column of a zone that adds up households. `choicegraph check --blocks` lists them. A summary of a
table every block holds whole, such as zones, is worked out once, in the combine phase.

`summaries.yaml` sits in the package's `models/`, with the specs. A project's own file adds to the one of
the extension package or parent project it overlays, by name: a summary of a name the parent has replaces
that one, a new name is added, and `name: null` takes the parent's away. `targets:` merges the same way, so a
project can give a target to a summary its parent declares.

```text
the parent's summaries.yaml      your summaries.yaml              what your runs work out
  mode_shares                      total_vmt: null           ──>    mode_shares
  total_vmt                        my_modes: {from: tours, ...}     my_modes
```

```yaml
# a project's models/summaries.yaml
summaries:
  my_modes: {from: tours, share_of: tour_mode}   # added to the parent's
  total_vmt: null                                 # the parent's, taken away
```

Write `summaries: {}` to take none of the parent's summaries (and none of their targets), and
`targets: {}` to take none of its targets.

`choicegraph check` checks that each table is declared and that some step or declaration makes each column.
A summary of your own that the run cannot work out stops `check`. One of the parent's does not: a project that
runs fewer steps than its parent (no trips, say) leaves out each parent summary that reads a column no step
of its run makes, and `check` and the run say which, and why. `check` also warns when your file writes again a
summary that one of the parent's Python summaries takes, since that summary then gets your table.

## Targets

A target says what a summary should be. Every run sets the summary beside it, row by row:

```text
models/summaries.yaml                   every run                        outputs/<package>/targets/work_tour_modes.csv
  summaries: work_tour_modes  ──┐                                          tour_mode       model  target  gap     inside
  targets:   work_tour_modes  ──┼──>    works out the summary      ──>     DRIVEALONEFREE  0.472  0.378   +0.094  false
models/targets/work_tour_modes.csv ─┘   and sets it beside the target      WALK_LOC        0.061  0.060   +0.001  true
```

A target belongs to the summary of the same name:

```yaml
# models/summaries.yaml
summaries:
  work_tour_modes: {from: tours, where: tour_type == 'work', share_of: tour_mode}
  work_distance:   {from: persons, value: distance_to_work, bins: [0, 2, 5, 10, 15, 25, .inf]}
targets:
  work_tour_modes: {file: targets/work_tour_modes.csv, tolerance: 0.01, source: 2023 household travel survey}
  work_distance:   {file: targets/work_distance.csv, tolerance: 5%}
```

```csv
# models/targets/work_tour_modes.csv
tour_mode,target,tolerance,n,use,note
DRIVEALONEFREE,0.378,,5610,,
WALK_LOC,0.060,0.005,,,from the operators' counts
TNC_SHARED,0.0004,,5610,no,two tours
```

| key | what it says |
|---|---|
| `file:` | the CSV, looked up under `models/` like the specs (a project's file wins over its parent's) |
| `tolerance:` | how far the run may be from the target and still be inside: a number in the value's unit (0.01 of a share is one percentage point) or a share of the target (`5%`) |
| `value:` | the summary's column the target is for, when it is not the usual one: `share` of a share or a distribution, the statistic otherwise |
| `widen:`, `warn:` | what a small `n` does: [How sure is a target?](https://cg.amarin.dev/stable/calibration-targets.html#how-sure-is-a-target) |
| `source:`, `description:` | where the numbers come from; kept for the reader |

The CSV has the summary's group columns (a share's `within:` columns and its `share_of:` column; `by:`; `lo` and
`hi` of a distribution's bins), then `target`. It may have `tolerance` (that row's own, blank for the
target's), `n` (the observations behind the value: a row is then held [no tighter than they can
say](https://cg.amarin.dev/stable/calibration-targets.html#how-sure-is-a-target)), `use` (`no`: shown, and not counted) and `note`. A group with no row has no target, so a target
can be for a few rows of a summary. `choicegraph check` checks the file against the summary.

Every run of a project with targets prints a line for each and writes
`outputs/<package>/targets/<name>.csv`:

```text
targets: work_tour_modes: 13 of 20 target rows inside (1 more not used); furthest: DRIVEALONEFREE is 0.472 against 0.378 (tolerance 0.0129)
```

The tolerance is 0.0129 and not 0.01, because 5,610 observations can't say it closer.

| column | what it holds |
|---|---|
| the group columns | as the target CSV has them |
| `model`, `target`, `gap` | the run's value, the target, and the run's value less the target |
| `tolerance`, `inside` | the row's tolerance as a number, and whether the gap is within it |
| `noise` | for a share or a count: the standard deviation a drawn value has at this run's number of rows, so a gap of a few times the noise is not worth chasing |
| `n`, `use`, `note` | from the target CSV |
| `count` | with `n`, for a share: the observations of the row itself, the target × `n` unless the CSV says |
| `asked`, `error` | with `n`: the tolerance before the sampling error widened it, and that error as a share of the target |

[`choicegraph calibrate`](https://cg.amarin.dev/stable/calibration.html) moves coefficients until the rows are inside.
