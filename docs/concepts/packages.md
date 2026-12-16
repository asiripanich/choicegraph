# Packages and extensions

## Projects

A project folder holds `project.yaml` and one folder per package:

```yaml
name: travel_loop
packages: [travel]
base_year: 2025
seed: 42
data: data.py:build
run:
  base: [travel]          # packages run once, in the base year
```

`choicegraph run` runs the packages under `base:` in order, for the base year. That is
the whole run for most projects, with a [loop](../models/loops.md) inside a package
where demand and supply repeat.

A project that also moves through time adds the years after the base year, and the
packages that run in each:

```yaml
packages: [demography, landuse, travel]
run:
  base: [travel]
  years: 2026-2040
  each_year: [demography, landuse, travel]
```

`seed` sets the keyed random streams, so the same project and seed give the same
choices.

`method: eet` draws micro choices with explicit error terms: each chooser takes the
alternative with the highest utility plus a random error, and the error belongs to the
chooser and the alternative. A scenario that improves one alternative then moves choosers
only to that alternative, where the default (`monte_carlo`, one draw against the running
probabilities) also shuffles some choosers between the alternatives that did not change.
The shares are the same either way, and so is the run time. A location model step that
samples its zones then takes a Poisson sample unless its spec names a method (see
`sample:` in the spec reference). The log's `margin` column
says how far ahead of the runner-up each choice came. The setting covers every micro choice a model step
makes from utilities: models with named alternatives or alternatives from a table (mode,
frequency and location models, sampled and shadow priced ones, models that run in rounds
with `sequence:`, trip destinations), choices among entities with or without capacity,
joint models such as CDAP (an error per group and combination of its members'
alternatives), and the ActivitySim kinds for vehicle allocation, joint tour participation,
origin and destination pairs and the hours of a leg's stops. A model that runs more than
once in a year keeps one stream, so only what changed moves a chooser: shadow price
iterations, and a tour that chooses a lot and a mode again when its park and ride lot is
full, which then takes the best lot left. A joint tour's candidates who must choose again
until the party fits do draw new errors each time, since the same ones would give the
same party. These still draw the default way, and log no margin: a match (it has its own
error per pair), a choice drawn from a table of probabilities (trip scheduling, the
extra tours of a tour frequency) and a python step that runs a model
itself.

Each model step works within a memory budget of 256 MB: it runs its choosers in chunks
that fit, measured from one chooser's alternatives and terms. `chunk_mb: 500` sets
another budget, and `chunk_mb: null` runs all the choosers at once. A model step can set
its own `chunk_mb:` in the same way. Every draw is keyed by chooser, so the choices are
the same for any chunk size. The budget covers a step's working arrays, not the tables,
the skims or the results, and choosers that must be drawn together, such as a joint
tour's party, stay in one chunk even when they go over it. Choices among entities
(`run_entity`) and matches run in one go.

`log: reasons:` chooses whose reasons the choice log keeps for `explain`: `all`, a
sample such as `1%` drawn by household, `{households: [1001, 1002]}`, or `none` (see
[the choice log](choice-log.md#whose-reasons-are-kept)).

`outputs:` chooses what `choicegraph run --out` keeps (see [below](#what-a-run-keeps)).

`checkpoint:` saves the run as it goes, so a long run can be carried on from a step
(`all`, `none` or a list of steps; see [checkpoints](../models/call.md#checkpoints-as-the-run-goes)).

`skims:` maps years to skim stores; each year reads the latest store at or before
it (see [the skims catalog](../skims.md)).

### What a run keeps

`outputs:` in `project.yaml` names the tables a run writes, and their columns:

```yaml
outputs:
  tables:
    tours: [person, tour_type, tour_mode, destination]   # its key, and these columns
    trips: all                                           # every column but the derived ones
  format: csv            # default: parquet
  saved_run: false       # default: true
```

Each table goes to `tables/<name>.parquet` in the `--out` folder, with the year first. A
column may be an attribute, a link, a derived column or one a step made. `all` leaves out
derived columns, because they are formulas over the others; name the ones you want. Lint
reports a table or column that doesn't exist before anything runs.

By default a run also keeps the world and the choice log, which `choicegraph explain`
reads and which take most of the disk. `saved_run: false` leaves them out, and that run
can't be explained or loaded again. To decide for one run, use
`--option outputs.saved_run=false`. A study can then keep its base run whole and only the
tables of its scenarios. Summaries, trip matrices and the record of each loop are always
kept.

## Packages

A package is a part of the model system with its own entities, models and steps:

```
packages/travel/
  package.yaml        steps in run order, and the measures it publishes
  entities.yaml       entities and links the package uses
  models/tour_mode.yaml + tour_mode.csv
  steps.py            the package's Python steps
```

`package.yaml` lists the steps in order:

```yaml
package: travel
description: Workers make a work tour and choose its mode.
publishes:
  logsum: {key: zones, by: [purpose]}
steps:
  - python: steps.make_tours
    reads: [persons]
    writes: [tours]
  - model: models/tour_mode.yaml
  - python: steps.accessibility
    reads: [log, tours, zones]
    writes: [travel.logsum]
```

A python step names what it reads and writes; see [python steps](../models/steps.md).

A model step logs its choices and can then:

- `as: relocating` make the choice a column of the chooser for the rest of the year
  (`as: {relocating: move}` makes it true or false instead; alternatives named by whole
  numbers, `alternatives: [0, 1, 2, 3, 4]`, make a number column that later specs can
  count and compare with),
- `link: building` move the chooser to the chosen entity, as a dated link (a
  destination model, `alternatives_from: zones`, chooses an entity too: `link: work_zone`),
- `then: steps.post_rents` call a Python function with the result,
- `chunk_mb: 200` run in chunks that fit 200 MB, in place of the project's `chunk_mb:`.

A `loop:` step repeats the steps inside it until the demand they sum with an
`od_matrices` step stops changing; see [demand and supply loops](../models/loops.md).

Packages share entities through the world. Land use and travel can both declare
`zones`, each listing the attributes it reads.

## Extensions

Extensions are packages of ready-made models that ship with choicegraph as
modules, such as [`choicegraph.extensions.activitysim`](../extensions/activitysim/index.md)
for the ActivitySim example model system. They are written against the same core
and spec format as your own packages, so the code a reviewer reads stays small.

An extension defines its models in `models.yaml`: what each one is, who chooses,
where the choice goes and which of the extension's kinds runs it. A project's step
uses one by name and gives the spec, which the project owns with its coefficients:

```yaml
steps:
  - use: activitysim.auto_ownership
    spec: models/auto_ownership.yaml
```

The step runs as a model step with the extension's `as:`, `link:`, `kind:` and
`with:`. The project may add `with:` options that the extension leaves open, such
as a file of its own, but can't change the extension's. `choicegraph graph` and
`lint` show each step's `use:` beside the spec, and lint checks that the spec's
choosers are the ones the extension's model names.

Most kinds make a choice, which the step logs like any model's. A kind can also
work out columns without choosing anything, such as zone accessibility: the step
then logs nothing, and `graph` and `lint` show the columns it writes, so later
steps can read them.

An extension lists its kinds in its module's `KINDS`, each a `choicegraph.core.extensions.Kind`.
`run(step, model, compiled)` runs the step. A kind that reads or writes more than its spec
says tells `graph` and `lint` so, with functions of the step's parsed spec and `with:` options:

| field of `Kind` | is |
|---|---|
| `run` | `(step, model, compiled)`: the ChoiceResult to log, or `None` for a kind that only writes columns |
| `writes` | `(model, options)` to `{table: [names]}`: columns and links, or `"*"` for new rows |
| `reads` | the same, for what the kind reads that the spec doesn't name |
| `chooses` | `False` for a kind that works out columns and chooses nothing (default `True`) |
| `plain` | `True` for a kind that makes one plain choice per chooser, so `cg.model` can compute utilities for it alone |

```python
from choicegraph.core.extensions import Kind


def run(step, model, compiled): ...


def writes(model, options):
    return {"tours": ["*"]}


KINDS = {"my_kind": Kind(run=run, writes=writes)}
```

A `writes` or `reads` that raises, or returns anything but `{table: [names]}`, is an error:
`lint` reports it against the step, and a run stops with it.

An extension can also add a type of spec that the core does not run. The module lists
the classes in `SPEC_TYPES`, and a spec names one with `type: <extension>.<type>`, as
the activitysim extension's `type: activitysim.joint` (a household's members choosing
together) does. The class, a subclass of `core.choice.ExtensionModel`, loads and
compiles the spec and tells `lint` and `graph` what it reads; the step runs it through
a model kind, so `kind:` is required. The core names no extension's types.
