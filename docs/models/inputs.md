# Inputs, constants and scenarios

Each of these has its own YAML file at the top of the project.

:::{note}
**Planned:** `inputs.yaml`, `constants.yaml` and `scenarios/` are designed and
being built. Today, base-year data comes from a Python function named by `data:`
in `project.yaml` (`data: data.py:build`), and options are passed with
`choicegraph run --option name=value`.
:::

## Input checks

A run checks its base-year tables once they are loaded, before any model runs, against
[what `entities.yaml` says each column holds](../concepts/entities.md#what-a-column-holds).
One report lists every problem:

```text
input checks found 3 problems:
  persons.age: 2 rows above 120, e.g. person_id 4, 88
  persons.ptype: 1 row with a value that is not one of its codes (9), e.g. person_id 17
  persons.household: 1 row points to households that don't exist (70001), e.g. person_id 5
```

It covers types, ranges, codes, missing values and the `checks:` formulas. Links need no
declaration: each one must join rows that exist. An error stops the run. Problems
found only by `level: warn` checks are printed, and the run goes on.

The checks don't change the data. They cover the tables that the project's `data:`
function fills, not the rows and columns that models make later.

## Inputs

`inputs.yaml` says which file fills which table:

```yaml
tables:
  households:
    file: data/households.parquet
    links: {home_zone: zone_id}     # this column fills the home_zone link
```

Skims are not inputs here: `skims:` in `project.yaml` names the store each year
reads (see [the skims catalog](../skims.md)).

An input that needs real work to read, such as a population synthesiser's output
in an unusual shape, names an **adapter**:

```yaml
tables:
  persons:
    file: {python: adapters.read_synthpop, args: {path: data/synthpop.csv}}
```

The adapter returns a table, and that table is checked like any other, so
the rest of the project can't tell it apart from a file.

Some inputs are random draws, such as ActivitySim's value of time, drawn per
household around its income group's median. An adapter (or today's `data:`
function) draws them with `world.draw(name, keys)`: uniform numbers between 0 and
1, one per key, that depend only on the project's `seed`, the name and the key.
Changing the seed changes them, and dropping or adding rows changes no one else's
draw.

### Run on a sample

An adapter that reads a big table can run on part of it with
`world.sample(name, rows, which)`, as the ActivitySim projects' `households` option does:

| `--option households=` | the households a run uses |
| --- | --- |
| left out, or `all` | every one |
| `5000` | 5,000 at random |
| `10%` | a random tenth |
| `"[12, 15]"` | these two |

The draw depends on the project's `seed` and each household's id, so runs with the same
seed use the same households, whatever the file's order, and a bigger sample holds every
household of a smaller one. `od_matrices` divides trips by the sampled share, so an
assignment gets everyone's demand
([`expand: false`](loops.md#od_matrices) turns that off). Households picked by id are
not scaled up.

## Constants

`constants.yaml` holds named numbers that aren't estimated:

```yaml
cbd_parking: 20
cost_per_km: 0.18
fare_factor: {train: 1.0, bus: 1.0, ferry: 1.0}   # used as c.fare_factor[alt]
```

Any expression can use `c.name`: specs, derived columns and availability rules.
Constants are what scenarios change most often. The check reports a `c.name` that
doesn't exist, with the nearest name, and constants nothing uses.

## Scenarios

A scenario lists only what differs from the base:

```yaml
# scenarios/free_bus.yaml
scenario: free_bus
description: Bus fares removed
constants:
  fare_factor: {bus: 0.0}
# also allowed: inputs (swap a file), coefficients (override rows), options
```

```console
$ choicegraph run . --scenario free_bus
```

writes `outputs/free_bus/`. Because random draws are keyed to each chooser, a
chooser whose options didn't change makes the same choice in every scenario. A
scenario key that names no constant, file or coefficient is an error, because it
would change nothing.
