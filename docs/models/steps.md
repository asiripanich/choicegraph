# Python steps

A step is Python that a package's `package.yaml` names, for work a model can't do:
making tour rows from frequencies, numbering tours, publishing a measure. Steps
use Polars.

```yaml
steps:
  - python: steps.make_tours
    reads: [persons]
    writes: [tours, person]
  - python: steps.number_tours
    reads: [tours]
    writes: [tours.tour_num, tours.tour_count]
  - model: models/tour_mode.yaml
  - python: steps.accessibility
    reads: [tours, zones, choices.tour_mode]
    writes: [travel.logsum]
```

`reads:` and `writes:` say what a step may touch. They are checked against the
code before a run and enforced while it runs, and `choicegraph graph` draws them.

## Table steps

For work on existing tables, write a plain function that takes the tables it reads
and returns the columns it writes:

```python
import polars as pl


def number_tours(tours: pl.DataFrame) -> pl.DataFrame:
    return tours.with_columns(
        tour_num=pl.col("start").rank("ordinal").over("person"),
        tour_count=pl.len().over("person"),
    )
```

The tables named in `reads:` are passed in by name, and only the `writes:` columns
(plus the key) are kept from what comes back. A table step needs no choicegraph
objects, so you can test it like any function.

## Step-object steps

For work that makes or removes rows, adds links, draws random numbers or publishes
measures, the function takes a `step`:

```python
def make_tours(step):
    persons = step.table("persons").filter(pl.col("worker"))
    keys = step.world.new_keys("tours", persons.height)
    tours = pl.DataFrame({"tour_id": keys, "purpose": "work", "weight": persons["weight"]})
    step.world.add("tours", tours, step.year)
    step.world.link("tours.person", keys, persons["person_id"].to_numpy(), step.year)
    step.world.remove("tours", keys, step.year + 1)  # tours last one year
```

| on `step` | what it does |
|---|---|
| `step.table(name)` | the entity as of this year, with derived columns |
| `step.world.add / update / remove` | add, change or end entity rows from a year |
| `step.world.link / unlink` | open or close links, named by entity and link: `tours.person` |
| `step.world.new_keys(name, n)` | fresh keys for new rows |
| `step.draw(name, keys)` | keyed random numbers, one per key |
| `step.publish(measure, table)` | publish a measure for other packages |
| `step.log` | the choice log |

choicegraph tells the two forms apart by the first argument's name: `step`, or a
table name.

## Options

A step's settings go under `with:` in package.yaml, and the function reads them from
`step.step.options["with"]`. Names of skims, columns and other steps belong there,
not in the Python:

```yaml
  - python: disaggregate.accessibility
    skims: [DIST]
    with:
      nearest: {skim: DIST, period: MD}
```

Two more calls on the project serve steps that score made-up rows:

| on `step.project` | what it does |
|---|---|
| `sandbox()` | a project with the same packages, seed and skims and an empty world, to add made-up rows to and run steps on, leaving this world and its log alone |
| `logsums(model_step, year, sample=None)` | each chooser's logsum over a model step's alternatives (`key`, `logsum`), with nothing chosen or logged; `sample` sets a destination model's sample size for the call (0 for every zone) |

:::{note}
**Planned:** `reads:` and `writes:`, their checks, and table steps. Today every
Python step is a step-object step, and `lint` reads its source to see what it uses.
:::
