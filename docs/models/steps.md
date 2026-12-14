# Python steps

A step is Python that a package's `package.yaml` names, for work a model can't do:
making tour rows from frequencies, numbering tours, publishing a measure. Steps
use Polars.

```yaml
steps:
  - python: steps.make_tours
    reads: [persons]
    writes: [tours]
  - python: steps.number_tours
    reads: [tours]
    writes: [tours.tour_num, tours.tour_count]
  - model: models/tour_mode.yaml
  - python: steps.accessibility
    reads: [log, tours, zones]
    writes: [travel.logsum]
```

`reads:` and `writes:` say what a step may touch, and every python step has both
(`[]` for none):

| name | under `reads:` | under `writes:` |
|---|---|---|
| a table, `tours` | its rows and columns | its rows, every column and every link it holds |
| a column, `tours.tour_num` | | that column |
| a link, `tours.person` | | that link |
| a measure, `travel.logsum` | the measure | publishing it (the step's own package only) |
| `log` | the choice log | recording choices in the log |
| a skim, `skims.CAR_TIME` | | writing it into a skim version with `step.write_skims()` (see [skim versions](../skims.md#skim-versions)) |

A column needs no declaration: a column the entity declares is stored, any other
lasts the year, like `step.attach`.

`choicegraph lint` checks the names against the declarations, and reads the step's
code (with `ast`, not running it) for calls that touch something it does not name,
such as `step.table("firms")` with no `firms` under `reads:`. While the step runs,
`step.table`, `step.world`, `step.snapshot`, `step.log`, `step.attach` and
`step.publish` refuse anything else. `choicegraph graph` draws the names: lines
from the tables it reads, and to what it writes.

A model step with a `then:` hook names the hook's reads and writes the same way;
the model's own reads come from its spec:

```yaml
  - model: models/birth.yaml
    then: steps.births
    reads: [persons]
    writes: [persons]
```

## Stages

A long run order reads better in named parts. `stage:` on a step of any kind starts
one, and it runs until the next `stage:`:

```yaml
steps:
  - stage: Long-term choices
    use: activitysim.school_location
    spec: models/school_location.yaml
  - use: activitysim.workplace_location
    spec: models/workplace_location.yaml
  - stage: Vehicles
    use: activitysim.auto_ownership
    spec: models/auto_ownership.yaml
```

Stages only label steps: they change nothing in a run. Steps before the first
`stage:` go by the package's name, a [loop](loops.md) is a stage of its own, and a
package names each stage once.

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
(plus the key) are kept from what comes back. A table step that writes columns of
two tables returns `{table: frame}`. A table step needs no choicegraph objects, so
you can test it like any function.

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

choicegraph tells the two forms apart by the first argument's name: a table under
`reads:` makes a table step, anything else (`step`) a step-object step.

`step.project` (below) reaches past `reads:` and `writes:`; it is there for steps
that score made-up rows, not for reading or writing this world.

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
