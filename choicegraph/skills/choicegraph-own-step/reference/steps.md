<!-- Copied from docs/models/steps.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Python steps

A step is Python that a package runs for work a model can't do:
making tour rows from frequencies, numbering tours, publishing a measure. Steps
use Polars. [Write your own step](write-your-own-step.md) walks through a tested example,
from the `.py` file to the run, and shows what a run in blocks allows.

**Coming from ActivitySim:** a step is like a function with `@workflow.step`, except that it says which tables and
columns it reads and writes. So `check` can check the run before it starts, and a run in blocks knows where
the step may go. [This table](write-your-own-step.md#6-coming-from-activitysim) maps each ActivitySim call.

`package.yaml` lists the step by its name, and `models/<step>.yaml` holds its settings: the
function, and what it touches.

```yaml
# package.yaml
steps:
  tours: [make_tours, number_tours, tour_mode]
```

```yaml
# models/number_tours.yaml
python: steps.number_tours       # the function number_tours of steps.py
reads: [tours]
writes: [tours.tour_num, tours.tour_count]
```

`reads:` and `writes:` say what a step may touch, and every python step has both
(`[]` for none):

| name | under `reads:` | under `writes:` |
|---|---|---|
| a table, `tours` | its rows and every column | its rows, every column and every link it holds |
| a column, `tours.tour_num` | that column (the step is then given only the columns it names) | that column |
| a link, `tours.person` | | that link; a table step returns it as a column, with null for no link |
| a measure, `travel.logsum` | the measure | publishing it (the step's own package only) |
| `log` | the choice log | recording choices in the log |
| the matrices of an `od_matrices` step, `od_matrices.demand` | the summed trips, with `step.matrices("demand")` | |
| a skim, `skims.CAR_TIME` | | writing it into a skim version with `step.write_skims()` (see [skim versions](https://cg.amarin.dev/stable/skims.html#skim-versions)) |

A column needs no declaration: a column the entity declares is stored, any other
lasts the run, like `step.attach`. A column holds one sort of values: text for some rows of a column of numbers is an error.

Name the columns a step reads, `reads: [persons.age, persons.sex]`, and `step.table("persons")`
(or the `persons` argument of a table step) is cut to those columns, the key, the links and the
weight, and the columns a derived one is worked out from. A step on a large table then neither
works out nor widens to 64 bits the columns it never reads, which is most of the table's memory
and time. A column the step then uses but did not name fails with the step, the table and the
column named, and `check` refuses a column nothing declares or makes. Naming the table, `reads: [persons]`,
gives every column; so does naming both.

`choicegraph check` checks the names against the declarations, and reads the step's
code (with `ast`, not running it) for calls that touch something it does not name,
such as `step.table("vehicles")` with no `vehicles` under `reads:`. While the step runs,
`step.table`, `step.world`, `step.snapshot`, `step.log`, `step.attach` and
`step.publish` refuse anything else. `choicegraph graph` draws the names: lines
from the tables it reads, and to what it writes.

A model step with a `then:` hook names the hook's reads and writes the same way;
the model's own reads come from its spec:

```yaml
# models/residential_location.yaml
then: steps.post_vacancies
reads: [zones]
writes: [zones.vacant_dwellings]

# and the model's spec: model:, unit:, alternatives:, ...
```

A step that an extension ships whole, with no spec of the project's, has a file of settings too:
`with:`, and `use: aequilibrae.assign` when the package or the step has another name. Its reads and writes come from its
settings (the extension's page says how), so the step names none; it takes `with:` and
nothing else.

## Stages

A package's steps are listed in named parts, its stages:

```yaml
steps:
  long_term: [school_location, workplace_location]
  vehicles: [auto_ownership]
```

A stage name is an id: lowercase letters, digits and underscores, starting with a letter,
once in a package. A short package can give a plain list, `steps: [make_tours, tour_mode]`, which is
one stage named after the package.
Project.yaml's `run:` names stages to arrange them: `run: [activitysim.long_term,
activitysim.vehicles]`, or a [loop](https://cg.amarin.dev/stable/models/loops.html) over some of them. A package that lists no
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
    step.world.add_rows("tours", tours, {"person": persons["person_id"]})
```

| on `step` | what it does |
|---|---|
| `step.table(name)` | the entity as it stands, with derived columns |
| `step.table(name, columns)` | the same with only these columns, the key, the links and the weight; no other derived column is worked out, which saves time and memory on a large table |
| `step.world.add_rows(name, rows, links)` | add rows, and link each one: `links` has a key for each row (null for none), by the link's name. A declared column that `rows` lacks starts empty, for a later step to fill |
| `step.world.update / remove` | set columns of rows (rows keep their places), or remove rows and the links to them |
| `step.world.link / unlink` | set or clear links, named by entity and link: `tours.person` |
| `step.new_keys(name, parents)` | keys for new rows made from parent rows, one per parent key |
| `step.world.new_keys(name, n)` | the next unused keys, for new rows of a table that no household has a part in, such as firms |
| `step.draw(name, keys)` | keyed random numbers, one per key |
| `step.attach(name, table)` | add columns to the entity for the rest of the run, matched by its key; the world does not store them. A column that `entities.yaml` declares is stored, so the derived columns over it follow. Rows the table does not have keep what the column held, so the values must be of the same sort: text in some rows and numbers in others is an error |
| `step.publish(measure, table)` | publish a measure for other packages |
| `step.timetable(owner, alternatives)` | the time windows that scheduling models fill, such as those of `persons` over `tdd_alts`: a step that adds or moves scheduled tours marks them there |
| `step.log` | the choice log |
| `step.key(name)` | the name of a table's key column |
| `step.declarations` | the tables, links and constants the project declares: `step.declarations.entities["tours"].attrs` |
| `step.outputs` | the folder for files the step writes: `outputs/<package>/` in the run's folder |
| `step.options` | the step's settings (see [Options](#options)) |
| `step.file(name)` | the path of a file that a setting names, from the folder of the step's own file; `None` when the package has none |
| `step.skims` | the skims named under `skims:`: `step.skims.lookup("DIST", origins, destinations, "MD")` reads one between pairs of zones |
| `step.write_skims()` | a new [skim version](https://cg.amarin.dev/stable/skims.html#skim-versions), which the steps after this one read |
| `step.matrices(name)` | the trip matrices an `od_matrices` step summed (see [loops](https://cg.amarin.dev/stable/models/loops.html)) |
| `step.loop`, `step.report(...)` | the name of the [loop](https://cg.amarin.dev/stable/models/loops.html) the step runs in (`None` outside one), and numbers for the iteration's row of `log.loops` |
| `step.keep(value)`, `step.kept()`, `step.goes_on` | something the step keeps for its next pass of the loop, what it kept in the last one, and whether this is the first pass of a loop that may run more ([a Python step in a loop](https://cg.amarin.dev/stable/models/loops.html#a-python-step-in-a-loop)) |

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
came before, so use them only for a table that is not linked to households, such as a new firm.
A run in blocks refuses them for households, persons, tours and trips: each block would count on
from its own last key, and the first new row of two blocks would be one. The run then goes in
one piece, unless you ask for blocks.

A new household takes its key from the person who starts it, above every key of the file:
`10**9 + persons["person_id"]`. `step.new_keys("households", ...)` could give it the key of a
household that is there, and stops the run when it does.

choicegraph tells the two forms apart by the first argument's name: a table under
`reads:` makes a table step, anything else (`step`) a step-object step.

`step.project` reaches past `reads:` and `writes:`, so do not read or write this run's tables through it.

## Options

A step's settings go under `with:` in its file, and the function reads them from
`step.options`. Names of skims, columns and other steps belong there,
not in the Python:

```yaml
# models/station_distance.yaml
python: steps.station_distance
reads: [zones]
writes: [zones.station_distance]
skims: [DIST]
with:
  nearest: {skim: DIST, period: MD}
```

A step that many projects share belongs in an extension, as one of its `STEPS` (`ExtensionStep`,
`core/packages/extensions.py`): its settings are checked when the project is checked, it says what it reads and
writes from them, and a package lists it by name, with only its `with:`. The
activitysim extension's steps between its models (`initialize_vehicles`, the school
escorting steps, `write_trip_matrices` and the others) are such steps.

## Steps that use other models

A step can run a model again for the rows it failed on, or work out the logsums of a made-up population:

| on `step` | what it does |
|---|---|
| `step.other_step(name, stream="")` | another model step of the project, as `(other, model, compiled)`: `other` is its own `step` |
| `other.run(model, compiled, rows)` | choose for these rows of the model's choosers; nothing is logged or written |
| `step.record(result, name)` | log what was chosen under this name (with `log` under `writes:`) |
| `step.sandbox()` | a project with the same packages, seed and skims and an empty world: add made-up rows to `sandbox.world` and call its models, leaving this run's tables and log alone |
| `step.team` | the processes that share the households of a [large run](https://cg.amarin.dev/stable/workers-memory-chunks.html): `step.team.sum("demand", array)` adds an array up over all of them, and gives it back when there is one. `step.team.divide("access", zones.height, fn)` is `fn(rows)`, an array for a slice of the zones, for every zone: each process works out a share |
| `step.streams` | the run's random numbers by name: `step.streams.step("my_model").uniform(keys)`, for a model kind that draws itself |

A model draws the same number for a chooser each time it runs, so a second try for the same rows needs draws of its
own. `stream` names them:

```python
def try_again(step):
    other, model, compiled = step.other_step("trip_destination", stream="retry1")
    failed = step.table("trips").filter(pl.col("failed"))
    result = other.run(model, compiled, failed)
    step.record(result, "trip_destination.retry1")
```

In a sandbox, `model` makes a [call on a model](https://cg.amarin.dev/stable/models/call.html): `.logsums()` gives each chooser's logsum over the
alternatives (`key`, `logsum`), and `sample` sets a destination model's sample size ("all" for every zone).

```python
sandbox = step.sandbox()
sandbox.world.add("persons", made_up)
logsums = sandbox.model("workplace_location", sample="all").logsums()
```
