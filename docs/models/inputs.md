# Inputs, constants and scenarios

Inputs are the `inputs:` block of `project.yaml`. Constants and scenarios have their own
YAML file at the top of the project.

:::{note}
**Planned:** `constants.yaml` and `scenarios/` are designed and being built. Options are
passed with `choicegraph run --option name=value`.
:::

## Input checks

A run checks its tables once they are loaded, before any model runs, against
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

The checks don't change the data. They cover the tables that `inputs:` fills, not the rows and columns that models make later.

## Inputs

`inputs:` in `project.yaml` says which file fills which table. Each entry names a table
that `entities.yaml` declares. The table's key and its links come from `entities.yaml`, so
an entry says only where the rows are and how the file differs from the table:

```yaml
inputs:
  zones: {file: "{data_dir}/land_use", rename: {TAZ: zone_id}}
  households:
    file: "{data_dir}/households"
    rename: {HHID: household_id, TAZ: home_zone}   # home_zone is a link: this column fills it
    draw: {vot_draw: {normal: vot}}                 # a standard normal draw per household
    sample: "{households}"                          # the option: all, 5000, 10%, or a list of ids
  persons:
    file: "{data_dir}/persons"
    rename: {PERID: person_id}
    links: {household: household_id}               # the column that holds the link's target
```

| Key | What it does |
| --- | --- |
| `file` | The table's file, from the project folder. `{option}` is filled from the options. Without `.parquet` or `.csv`, the Parquet file when there is one, else the CSV |
| `rename` | `{name in the file: name in the table}` |
| `links` | `{link: column}`: the column holding the target's key. The default is the column named like the link. A null leaves that row's link unset |
| `draw` | Columns of keyed random draws, `{column: {normal: name}}` or `{column: {uniform: name}}` ([below](#random-inputs)) |
| `sample` | The rows a run uses ([below](#run-on-a-sample)) |
| `comment`, `number_rows` | For a CSV: lines that start with this are comments; a file with no key column gets its row numbers from 0 |
| `python`, `args` | One function for one table ([below](#adapters)) |

Tables load in the order written, so list the tables that others link to first. A table
that links to one with `sample:` or `python:` keeps only the rows that point to a kept
row, so a sample of households takes its persons along. A column the file has and the
table doesn't declare is left out. A declared column the file lacks starts empty (the
columns models choose).

Skims are not inputs here: `skims:` in `project.yaml` names the run's store
(see [the skims catalog](../skims.md)).

### What the models need from inputs

You don't list the columns a project needs. The graph already knows what every step reads and
writes, so a column (or link) that some step reads before any step writes it must come from an
input. Three places say which:

- `choicegraph tables PROJECT` marks each of them in its table, with the step that reads it first,
  next to its type, unit and codes from `entities.yaml`.
- `choicegraph lint PROJECT` reads the header of each `inputs:` file that is there (no rows are
  loaded) and names every needed column the file lacks once renamed, or a table with no entry,
  with a close name when there is one:

  ```text
  project.yaml: inputs.households: households.parquet has no 'HHT', which mandatory_tour_frequency reads; did you mean 'HHTX'? Rename it under rename:
  ```

- A run checks the loaded tables before any model runs and stops with one report when a needed
  column is missing or no row holds a value in it:

  ```text
  input checks found 1 problem:
    persons.work_zone: no row has a value; work_from_home reads it
  ```

A table whose rows a step makes (tours, trips) needs nothing from inputs. A model kind that writes
a column the spec does not name must say so with its `writes()`, or the column would be reported as
missing. These checks run for projects that use `inputs:`; a project whose `data:` function loads
the data is not asked.

(adapters)=
### Adapters

An input that needs real work to read, such as a population synthesiser's output in an
unusual shape, names a Python function, `file.py:function` from the project folder:

```yaml
inputs:
  persons:
    file: "{data_dir}/synthpop.csv"
    python: adapters.py:read_synthpop
    args: {above: "{limit}"}          # keyword arguments; {option} is filled in
```

```python
def read_synthpop(world, table, above, project):  # `project` is the project folder; leave it out if unused
    return table.filter(table["age"] > above)
```

The function gets the table as read (renamed, with its draws) and returns the table to
use, which is checked like any other. With no `file:`, `table` is `None` and the function
makes the table. The project's [`data:`](../concepts/packages.md#projects) function, if it
has one, runs after `inputs:`.

(random-inputs)=
Some inputs are random draws, such as ActivitySim's value of time, drawn per
household around its income group's median. `draw:` in an entry makes them, and an adapter draws them with `world.draw(name, keys)`: uniform numbers between 0 and
1, one per key, that depend only on the project's `seed`, the name and the key.
Changing the seed changes them, and dropping or adding rows changes no one else's
draw.

### Run on a sample

An entry's `sample:` (or an adapter calling `world.sample(name, rows, which)`) runs on part of
a big table, as the ActivitySim projects' `households` option does:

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

:::{note}
**Planned, not built.** The shape below is the design. Today a number is written in the
spec, and `c.name` does not exist yet.
:::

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

:::{note}
**Planned, not built.** Scenario files are designed and tracked in
[issue 276](https://github.com/asiripanich/choicegraph/issues/276).
:::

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

writes `runs/free_bus/`. Because random draws are keyed to each chooser, a
chooser whose options didn't change makes the same choice in every scenario. A
scenario key that names no constant, file or coefficient is an error, because it
would change nothing.
