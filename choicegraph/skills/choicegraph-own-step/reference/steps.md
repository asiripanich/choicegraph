<!-- Copied from docs/models/steps.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Python steps

A step is Python that a package's `package.yaml` names, for work a model can't do:
making tour rows from frequencies, numbering tours, publishing a measure. Steps
use Polars. [Write your own step](write-your-own-step.md) walks through a tested example,
from the `.py` file to the run, and shows what a run in blocks allows.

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
| a table, `tours` | its rows and every column | its rows, every column and every link it holds |
| a column, `tours.tour_num` | that column (the step is then given only the columns it names) | that column |
| a link, `tours.person` | | that link |
| a measure, `travel.logsum` | the measure | publishing it (the step's own package only) |
| `log` | the choice log | recording choices in the log |
| a skim, `skims.CAR_TIME` | | writing it into a skim version with `step.write_skims()` (see [skim versions](https://cg.amarin.dev/skims.html#skim-versions)) |

A column needs no declaration: a column the entity declares is stored, any other
lasts the run, like `step.attach`.

Name the columns a step reads, `reads: [persons.age, persons.sex]`, and `step.table("persons")`
(or the `persons` argument of a table step) is cut to those columns, the key, the links and the
weight, and the columns a derived one is worked out from. A step on a large table then neither
works out nor widens to 64 bits the columns it never reads, which is most of the table's memory
and time. A column the step then uses but did not name fails with the step, the table and the
column named, and `lint` refuses a column nothing declares or makes. Naming the table, `reads: [persons]`,
gives every column; so does naming both.

`choicegraph lint` checks the names against the declarations, and reads the step's
code (with `ast`, not running it) for calls that touch something it does not name,
such as `step.table("vehicles")` with no `vehicles` under `reads:`. While the step runs,
`step.table`, `step.world`, `step.snapshot`, `step.log`, `step.attach` and
`step.publish` refuse anything else. `choicegraph graph` draws the names: lines
from the tables it reads, and to what it writes.

A model step with a `then:` hook names the hook's reads and writes the same way;
the model's own reads come from its spec:

```yaml
  - model: models/residential_location.yaml
    then: steps.post_vacancies
    reads: [zones]
    writes: [zones.vacant_dwellings]
```

A step that an extension ships whole, with no spec of the project's, is written the same way:
`use: aequilibrae.assign` with its settings under `with:`. Its reads and writes come from its
settings (the extension's page says how), so the step names none; it takes `with:` and
`description:` and nothing else.

## Stages

A long run order reads better in named parts. Write `steps:` as a mapping of each stage
to its steps, in order:

```yaml
uses: activitysim
steps:
  long_term: [school_location, workplace_location]   # each: models/<name>.yaml, with its settings under step:
  vehicles: [auto_ownership]
```

A name in the list is a step whose settings are in its own file
([packages](https://cg.amarin.dev/concepts/packages.html#extensions)); a step written out in full can sit in the
same list. In a `steps:` that is a list, `stage:` on a step of any kind starts a stage, and
it runs until the next `stage:`:

```yaml
steps:
  - stage: long_term
    use: activitysim.school_location      # models/school_location.yaml
  - activitysim.workplace_location        # the bare form of the same step
  - stage: vehicles
    use: activitysim.auto_ownership
```

A stage name is an id: lowercase letters, digits and underscores, starting with a letter,
once in a package. Steps before the first `stage:` form a stage named after the package.
Project.yaml's `run:` names stages to arrange them: `run: [activitysim.long_term,
activitysim.vehicles]`, or a [loop](https://cg.amarin.dev/models/loops.html) over some of them. A package that lists no
stage in `run:` runs whole, in its own order.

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
    keys = step.new_keys("tours", persons["person_id"])
    tours = pl.DataFrame({"tour_id": keys, "purpose": "work", "weight": persons["weight"]})
    step.world.add("tours", tours)
    step.world.link("tours.person", keys, persons["person_id"].to_numpy())
```

| on `step` | what it does |
|---|---|
| `step.table(name)` | the entity as it stands, with derived columns |
| `step.world.add / update / remove` | add rows, set columns of rows (rows keep their places), or remove rows and the links to them |
| `step.world.link / unlink` | set or clear links, named by entity and link: `tours.person` |
| `step.new_keys(name, parents)` | keys for new rows made from parent rows, one per parent key |
| `step.world.new_keys(name, n)` | the next unused keys, for new rows with no parent |
| `step.draw(name, keys)` | keyed random numbers, one per key |
| `step.publish(measure, table)` | publish a measure for other packages |
| `step.log` | the choice log |

### Keys of new rows

Rows made from other rows (a person's tours, a tour's trips) take their keys from
`step.new_keys(name, parents)`. A key is the parent's key, a digit for the step and the
row's number under its parent: person 123's second tour from the step with digit 3 is
`123302`. It depends on nothing else, so a tour keeps its key from run to run whatever
other tours are made. Random draws are keyed by chooser, so that is what lets a scenario's
tours draw the numbers the base run's tours drew, and lets two runs' logs be compared key
by key.

- Pass `ordinals` (1 to 99) when a row's number means something, such as the second work
  tour; left out, a parent's rows are numbered in the order given.
- The step's digit is its place among the steps that may add rows of the table, in the
  order package.yaml lists them. Ten steps may make rows of one table this way.
- A key is 1000 times its parent's, so int64 keys hold three levels below parent keys of
  up to ten million (tours, their subtours, their trips).

`step.world.new_keys(name, n)` gives the next unused keys. They depend on how many rows
came before, so use them only for rows with no parent, such as a new household.

choicegraph tells the two forms apart by the first argument's name: a table under
`reads:` makes a table step, anything else (`step`) a step-object step.

`step.project` (below) reaches past `reads:` and `writes:`; it is there for steps
that compute utilities for made-up rows, not for reading or writing this world.

## Options

A step's settings go under `with:` (in package.yaml, or in the `step:` block of the step's own file), and the function reads them from
`step.step.options["with"]`. Names of skims, columns and other steps belong there,
not in the Python:

```yaml
  - python: steps.station_distance
    reads: [zones]
    writes: [zones.station_distance]
    skims: [DIST]
    with:
      nearest: {skim: DIST, period: MD}
```

A step that many projects share belongs in an extension, as one of its `STEPS` (`ExtensionStep`,
`core/extensions.py`): its settings are checked when the project is linted, it says what it reads and
writes from them, and a package lists it as `use: <extension>.<step>` with only its `with:`. The
activitysim extension's steps between its models (`use: activitysim.initialize_vehicles`, the school
escorting steps, `activitysim.write_trip_matrices` and the others) are such steps.

Two more calls on the project serve steps that compute utilities for made-up rows:

| on `step.project` | what it does |
|---|---|
| `sandbox()` | a project with the same packages, seed and skims and an empty world, to add made-up rows to and run steps on, leaving this world and its log alone |
| `model(model_step, sample=None)` | a call on a model step (see [calling a model](https://cg.amarin.dev/models/call.html)): `.logsums()` gives each chooser's logsum over the step's alternatives (`key`, `logsum`), with nothing chosen or logged; `sample` sets a destination model's sample size for the call ("all" for every zone) |
