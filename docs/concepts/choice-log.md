# The choice log

Every model writes every choice to one log. There is no separate output table per
model: outputs are views of the log.

## What it holds

One row per choice in a micro run, or one row per chooser and option in a
fractional run:

| column | meaning |
|---|---|
| `run` | the run's id |
| `year` | simulation year |
| `model` | the model that made the choice |
| `chooser` | the entity that chose (tours, firms, households) |
| `key` | the chooser's key |
| `option` | the option chosen (micro) or the option this row is for (fractional) |
| `prob` | probability of that option |
| `logsum` | the chooser's logsum over all options |
| `weight` | the chooser's weight |

A second table, the **reasons**, holds for each chosen option and utility term the
term's value at the chosen option minus its probability-weighted mean over all
options. That is what `explain` reads.

## Views

`log.view("tour_mode", year=2031)` gives one row per tour with its chosen mode and
probability, as if the model had written a column. A model step with `as:` makes
its choice a column of the chooser for the rest of the year; that column is a view
of the log, not a stored copy. The column holds the alternative's name, or a whole
number when the spec names its alternatives by whole numbers (`alternatives: [0, 1, 2]`).

## Explain

`explain` answers "why did these choosers choose this":

```python
project.log.where(model="firm_location", year=2031, chosen_zone=412).explain()
# 18 firms chose zone 412; top reasons: access +1.5, rent -1.1
```

A filter on an attribute of the chosen option, such as `chosen_zone`, is read from
the world as of that year. The same works from the command line:

```console
$ choicegraph explain runs/urban firm_location --year 2031 --where chosen_zone=412
```

`shares()` gives weighted shares by option, so micro and fractional runs give the
same table.

`log.skims` says which skims each model read in each run and year: the catalog
year, the store folder and its digest, and any skim version a step wrote that
year with its digest and iteration (see [the skims catalog](../skims.md)). It
is saved next to the choices as `skims.parquet`.

A [demand and supply loop](../models/loops.md) adds two tables: `log.loops`, one
row per iteration with its demand change, total trips, largest skim change and
the numbers its steps reported, and `log.demand`, the final averaged
origin-destination matrices the last assignment loaded. They are saved as
`loops.parquet` and `demand.parquet`. The choices kept are the last iteration's.

## Planned

:::{note}
Designed, not built yet:

- Models that run in rounds (scheduling, trip destination) record each round under
  its own name in the same year.
:::
