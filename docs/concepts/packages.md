# Packages and extensions

## Projects

A project folder holds `project.yaml` and one folder per package:

```yaml
name: mtc_small
packages: [aequilibrae, activitysim]
seed: 0
inputs:
  households: {file: inputs/households, rename: {HHID: household_id}}   # which file fills which table
run:                                   # how the packages' steps fit together
  - aequilibrae.free_flow
  - loop: {name: demand_supply, max_iterations: 10, until: {demand_change: 0.01}, steps: [activitysim, aequilibrae.assign]}
  - activitysim.outputs
```

`run:` arranges the packages' stages, in order. An entry is a package (all its steps), a
`package.stage` (the steps from that [stage](../models/steps.md#stages) to the next), or a
`loop:` that repeats the entries under `steps:` ([loops](../models/loops.md)). So `run: [activitysim]`
runs one package, `run: [aequilibrae.free_flow, activitysim]` several, and a loop can hold stages of several
packages. A package named beside some of its stages stands for the stages no other entry
names, in the package's order. Each stage runs at one place in the run, and a package that
has no steps (it only declares entities or models) is listed under `packages:` alone.
Leave `run:` out to run every package that has steps, in the order of `packages:`.
`choicegraph lint` and the first lines of a run print the order this makes. A run has no years;
`base:`, `years:` and `each_year:` are refused.

`run:` may name several flows instead of one list, as in
`run: {full: [...], demand: [activitysim]}`. The first flow is the default;
`--flow demand` runs another, and lint, graph, status and compile take `--flow` too. Lint checks every flow
unless `--flow` names one. A saved run
keeps the name of its flow when that is not the default, so `runs/demand`, and it records the flow
so that `--from` and `status` carry on with the same one.

`seed` sets the keyed random streams, so the same project and seed give the same
choices.

`method:` says how micro choices are drawn ([a picture of the two ways](micro-fractional.md#how-a-micro-choice-is-drawn)). The default, `eet`, draws them with explicit
error terms: each chooser takes the alternative with the highest utility plus a random
error, and the error belongs to the chooser and the alternative. A scenario that improves
one alternative then moves choosers only to that alternative, and a demand and supply loop
settles in fewer passes ([loops](../models/loops.md#when-it-stops)). `method: monte_carlo`
draws as ActivitySim does, one draw against the running probabilities, which also shuffles
some choosers between the alternatives that did not change; the ActivitySim starter
projects set it, so their runs compare with ActivitySim's own. The shares are the same
either way, and so is the run time. A location model step that
samples its zones then takes a Poisson sample unless its spec names a method (see
`sample:` in the spec reference). The log's `margin` column
says how far ahead of the runner-up each choice came. The setting covers every micro choice a model step
makes from utilities: models with named alternatives or alternatives from a table (mode,
frequency and location models, sampled and shadow priced ones, models that run in rounds
with `sequence:`, trip destinations), choices among entities with or without capacity,
joint models such as CDAP (an error per group and combination of its members'
alternatives), and the ActivitySim kinds for vehicle allocation, joint tour participation,
origin and destination pairs and the hours of a leg's stops. A model that runs more than
once in a run keeps one stream, so only what changed moves a chooser: shadow price
iterations, and a tour that chooses a lot and a mode again when its park and ride lot is
full, which then takes the best lot left. A joint tour's candidates who must choose again
until the party fits do draw new errors each time, since the same ones would give the
same party. These still draw one draw against the probabilities, and log no margin: a choice drawn from a table of probabilities (trip scheduling, the
extra tours of a tour frequency) and a python step that runs a model
itself.

Each model step works within a memory budget of 256 MB: it runs its choosers in chunks
that fit, measured from one chooser's alternatives and terms. `chunk_mb: 500` sets
another budget, and `chunk_mb: null` runs all the choosers at once. A model step can set
its own `chunk_mb:` in the same way. Every draw is keyed by chooser, so the choices are
the same for any chunk size. The budget covers a step's working arrays, not the tables,
the skims or the results, and choosers that must be drawn together, such as a joint
tour's party, stay in one chunk even when they go over it. The memory of the whole run is `memory:` in
project.yaml (see [performance](../performance.md)). Choices among entities run in
chunks too, except with `shadow_pricing:` on a choice among entities, which balances every chooser at once. A step that binds every row at once says why in the `all_at_once`
column of steps.csv.

`log: reasons:` chooses whose reasons the choice log keeps for `explain`: `all`, a
sample such as `1%` drawn by household, `{households: [1001, 1002]}`, or `none` (see
[the choice log](choice-log.md#whose-reasons-are-kept)).

`outputs:` chooses what a saved run (`choicegraph run`) keeps (see [below](#what-a-run-keeps)).

`checkpoint:` saves the run as it goes, so a long run can be carried on from a step
(`all`, `none` or a list of steps; see [checkpoints](../models/call.md#checkpoints-as-the-run-goes)).

`skims:` names the run's skim store (see [the skims catalog](../skims.md)).

### Extending another project

A project that differs from another in a few files names it as its parent and holds only
those files:

```yaml
name: mtc_small
extends: activitysim/mtc        # <extension>/<starter>, or a path to a project folder, such as ../base
packages: [aequilibrae, activitysim]
options: {links: inputs/network/links.parquet}   # the starter's options stay; this one is added
```

A parent may extend another, a cycle is an error, and there is one parent, not a stack of
folders named on the command line. Three things come from the parents:

```{raw} html
:file: ../_generated/showcase/file-lookup.html
```


- **project.yaml.** A key the child writes replaces the parent's whole, except `options:`
  and `inputs:`, which merge by key (the child's entry wins, and a new entry loads after the
  parent's), and `steps:` (below), where the child's change of a step applies after the parent's.
  There is no other deep merge, and a key no loader reads is still an error.
- **Package files.** A file is looked up in the project's `packages/<name>/`, then in each
  parent's, then in the installed extension, and the first match is used. A child that writes
  `packages/activitysim/package.yaml` replaces that one file and keeps the parent's models.
  The one exception is `entities.yaml`: every folder's file is used, and each **adds** to the ones
  below it. The keys must agree, the columns, derived columns, links and checks are combined, and a
  column two files declare must say the same in both. So a project adds its region's columns to the
  tables of the extension's `entities.yaml` (as the starters do in `packages/activitysim/entities.yaml`)
  without copying the extension's file. `lint` lists the columns a file adds.
- **constants.yaml.** Every project's file in the chain is used, and a name the child writes
  replaces the parent's value for that name (the nearest project wins, name by name). A child
  changes `c.costPerMile` by writing that one line, and a scenario is a child that does so.

#### Changing one step

To change a step, take it out, move it or add one, a project doesn't copy the package's `package.yaml`. It
names the step under `steps:` in `project.yaml`, as `<package>.<step>` (the step's label, as `choicegraph graph`
and a saved run name it: a model's spec file without `.yaml`, an extension step's name), with what changes:

```yaml
extends: activitysim/mtc
steps:
  activitysim.school_location:
    with: {shadow_pricing: null}      # null takes a setting out
  activitysim.trip_scheduling:
    with: {max_iterations: 50}        # the step's other settings stay
  activitysim.free_parking: null      # take the step out of the run
  activitysim.cdap: {after: activitysim.vehicle_type_choice}   # move it
  activitysim.my_tour_purpose:        # no such step: this adds one
    model: models/my_tour_purpose.yaml
    after: activitysim.mandatory_tour_frequency
```

The change is merged into the step as `package.yaml` writes it: a mapping merges key by key, a list or a
value replaces, and `null` deletes the key (JSON merge patch). The step is then checked as if
`package.yaml` had said so. `examples/mtc_small` takes shadow pricing out of the starter's two location
models this way.

- **Take a step out:** `null` instead of a mapping. A step that others read is then a `lint` problem
  ("nothing writes ..."), not a refusal, so you can take it out and add your own.
- **Move a step:** `after:` or `before:` another step of the same package, or `first_in: <package>.<stage>`.
  It runs in the stage of where it lands. A step moves only within its package; `run:` orders the packages
  and stages, and `stage:` stays `package.yaml`'s.
- **Add a step:** a name that is no step of the package, with what it is (`use:`, `python:` or `model:`, as
  in `package.yaml`) and a place. Its name must be the label it goes by.
- Takes out, moves and adds apply in the order `steps:` writes them. A name that is no step and adds none
  is an error that `lint` reports with the closest names. Along `extends:`, a child's place replaces its
  parent's, and a child that changes a step its parent took out brings it back.

Nothing is replaced silently. `lint` and the first lines of a run list the chain, each file
the project replaces and the files it adds and the steps it changes, and say when a file is the same as the one it
replaces ("delete it"). `choicegraph config PROJECT` prints every resolved value with the
project.yaml (or local.yaml, or `--option`) it came from, without running anything. A saved
run's `config/` holds the resolved project.yaml (no `extends:`), the resolved constants.yaml and each package file as it
was used, and run.json lists the chain, so a run opens without its parents. Data and inputs are
the child's own: `inputs/` and the options' paths are relative to the child.

### What a run keeps

A run's results, such as the tables other tools open, are written by steps of the run, so a
run writes only what its `run:` lists. `outputs:` in `project.yaml` decides one thing, whether a
saved run keeps the world and the choice log:

```yaml
outputs:
  saved_run: false       # default: true
```

The tables are the step `activitysim.write_tables`, which an ActivitySim starter lists in
its `outputs` stage. It reads the package's `models/write_tables.yaml`, in ActivitySim's names, with the id columns first
(see [Final tables](../extensions/activitysim/final-tables.md)); a project that drops the step
writes none, and one that replaces the file writes its own.

A run's folder has two parts. `outputs/` is what you open in other tools and is always kept, a folder for each package that writes some (`outputs/activitysim/`: the tables above, trip matrices and summaries; `outputs/aequilibrae/`: the road assignment), with the record of each loop and the skipped households at its top. `state/` is what choicegraph reads back: the world and the choice log (`state/world`, `state/log`), the loop's last skim versions, shadow prices and checkpoints. Delete `state/` and every output stays.

By default a run also keeps the world and the choice log, which `choicegraph explain`
reads and which take most of the disk. `saved_run: false` leaves them out, and that run
can't be explained or loaded again. To decide for one run, use
`--option outputs.saved_run=false`. A study can then keep its base run whole and only the
tables of its scenarios. Everything in `outputs/` is always kept.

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

- `as: moving` make the choice a column of the chooser for the rest of the run
  (`as: {moving: move}` makes it true or false instead; alternatives named by whole
  numbers, `alternatives: [0, 1, 2, 3, 4]`, make a number column that later specs can
  count and compare with),
- `link: home_zone` move the chooser to the chosen entity, as a link that overwrites the one the chooser has (a
  destination model, `alternatives_from: zones`, chooses an entity too: `link: work_zone`),
- `then: steps.post_vacancies` call a Python function with the result,
- `chunk_mb: 200` run in chunks that fit 200 MB, in place of the project's `chunk_mb:`.

A `loop:` of `run:` repeats the stages it names until the demand they sum with an
`od_matrices` step stops changing; see [demand and supply loops](../models/loops.md).

Packages share entities through the world. A region package and the activitysim
extension can both declare `zones`, each listing the attributes it reads.

## Extensions

Extensions are packages of ready-made models that ship with choicegraph as
modules, such as [`choicegraph.extensions.activitysim`](../extensions/activitysim/index.md)
for the ActivitySim example model system. They are written against the same core
and spec format as your own packages, so the code a reviewer reads stays small.

An extension defines its models in `models.yaml`: what each one is, who chooses,
where the choice goes and which of the extension's kinds runs it. A project's package
names the extension once with `uses:`, and then lists its steps by name, in stages:

```yaml
# packages/activitysim/package.yaml
package: activitysim
uses: activitysim
steps:                       # stage: [steps, in order]
  long_term: [school_location, workplace_location, auto_ownership, free_parking]
  tour_mode: [vehicle_allocation, tour_mode_choice, school_escort_tour_modes]
```

A step listed by name is the extension's model or step of that name. Its spec is
`models/<name>.yaml` of the package, which the project owns with its coefficients, and its
settings are the `step:` block at the top of that same file:

```yaml
# models/workplace_location.yaml
step: {with: {shadow_pricing: {method: simulation, max_iterations: 10}}}

# ... the spec follows, as before
```

So `package.yaml` holds the order and nothing else, and what a model needs is in the
model's own file. The `step:` block is written as a step in `package.yaml` would be:

| in `step:` | what it says |
| --- | --- |
| nothing (no block at all) | the step is the extension's model or step of the file's name, with this file as its spec |
| `with: {...}` | its settings |
| `spec: models/other.yaml` | the spec is another file of the package (at-work subtour mode choice reads tour mode choice's) |
| `use: activitysim.accessibility` | the file is not named after the extension's model (`accessibility_peak.yaml`) |
| `as:`, `link:`, `kind:` | a model of the project's own that the extension does not define |
| `description:`, `chunk_mb:` | as on any step |

A project that [extends](#extending-another-project) another and replaces only a model's spec keeps the settings: when its own
`models/<name>.yaml` has no `step:` block, the block of the nearest project it extends holds. A block of its own
takes the parent's place whole, and `step: {}` says there are no settings.

A step with no spec of its own gets a file that holds only its `step:` block. Paths in the
block are from the package's folder, as in `package.yaml`.

A step can still be written out in full in `package.yaml`, which suits a small package
(`steps:` is then a list, and `stage:` on a step starts a stage):

```yaml
steps:
  - use: activitysim.auto_ownership       # models/auto_ownership.yaml
  - use: activitysim.accessibility
    spec: models/accessibility_peak.yaml  # the file is not named after the model
```

The `step:` block of a file is read only for a step listed by its name. A step written out in full whose file
has such a block is an error, so no setting is left out in silence.

Either way the step runs as a model step with the extension's `as:`, `link:`, `kind:` and
`with:`. The project may add `with:` options that the extension leaves open, such
as a file of its own, but can't change the extension's. `choicegraph graph` and
`lint` show each step's `use:` beside the spec, and lint checks that the spec's
choosers are the ones the extension's model names.

Most kinds make a choice, which the step logs like any model's. A kind can also
work out columns without choosing anything, such as zone accessibility: the step
then logs nothing, and `graph` and `lint` show the columns it writes, so later
steps can read them.

[Writing an extension](../develop/extensions.md) covers the entry point and every field of a kind and a step;
[Write your own step](../models/write-your-own-step.md) has a worked kind.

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
| `meets` | `(model, options)` to the reason households meet inside the step ("shadow pricing"), or `None`: a run in [blocks](../workers-memory-chunks.md) runs such a step on every household together, before the blocks start. A step that calls `team.sum` or `team.gather` must say so here |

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
