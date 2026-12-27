<!-- Copied from docs/concepts/packages.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Projects and packages

**A project is a folder; `project.yaml` says what runs and which files to read, and packages hold the
models.** [`choicegraph new`](https://cg.amarin.dev/stable/cli.html#new) makes one with every model of a starter in it, for you to change.

**Coming from ActivitySim:** `project.yaml` does the job of `settings.yaml`, a package does the job of a configs
folder, and `extends:` does the job of laying several `-c` folders over each other. This machine's folders,
memory and cores go in [local.yaml](https://cg.amarin.dev/stable/cli.html#local-yaml), not in `project.yaml`, so a project runs the same
on any machine.

**Each thing is said once:**

| you have | so you write |
| --- | --- |
| a new project | nothing: every model is in it, with its coefficients beside it |
| a model in `tour_mode.yaml`, its numbers in `tour_mode.csv` | no `model:` and no `coefficients:`, as the file's name says both |
| a scenario, or a project that [extends](#extending-another-project) another | only what differs: an input's new file, a constant, a few coefficients |

## Projects

A project folder holds `project.yaml`, its data in `inputs/` and one folder per package. `project.yaml` says which
packages run and which files the data is in:

```yaml
run: [activitysim]
skims: skims.omx
inputs:
  zones:      {file: land_use, rename: {TAZ: zone_id}}
  households: {file: households, rename: {HHID: household_id}}
  persons:    {file: persons, rename: {PERID: person_id}}
```

The other keys are there when you need them, and [`choicegraph new`](https://cg.amarin.dev/stable/cli.html#new) writes the most common ones into a new
`project.yaml` as comments:

| you want | write |
| --- | --- |
| to run on some of the households | [`sample: 10%`](inputs.md#run-on-a-sample) |
| other random draws | `seed: 7` (0 when left out) |
| draws as ActivitySim makes them | [`method: monte_carlo`](#how-choices-are-drawn) |
| demand and supply to repeat until they settle | [`loop:` in `run:`](#the-order-of-the-run) |
| to change one step, and leave its file as it is | [`steps:`](#changing-one-step) |
| to change a few coefficients, and leave their CSV as it is | [`coefficients:`](#changing-a-few-coefficients) |
| to read what you don't change from another project | [`extends:`](#extending-another-project) |
| to keep the reasons as the run goes ([`explain`](explain.md) needs them only for a few models) | [`save: {reasons: 1%}`](https://cg.amarin.dev/stable/concepts/choice-log.html#whose-reasons-are-kept) |
| to carry a long run on from a step | [`save: {checkpoints: all}`](https://cg.amarin.dev/stable/models/call.html#checkpoints-as-the-run-goes) |
| to go on without a household that has no possible choice | [`skip_failed_households: 0.01%`](https://cg.amarin.dev/stable/models/spec.html#when-a-chooser-can-t-choose) |
| to load more data with your own Python, after `inputs:` | `data: load.py:more`, a function `more(world, packages)` in a file of the project |
| a value that your own Python reads | `options: {limit: 3}`, and `--option limit=5` for one run |
| the zones with their shapes, on the maps of the browser app | [`map: {zones: inputs/zones.geojson, id: TAZ}`](inputs.md#the-shapes-of-the-zones) |
| this machine's folders, memory and cores | [local.yaml](https://cg.amarin.dev/stable/cli.html#local-yaml), not project.yaml |

### The order of the run

`run:` names the packages, in order, and it is the only list of them: a package it does not name is not part of the
project. A demand and supply loop names stages of several packages:

```yaml
run:
  - aequilibrae.free_flow
  - loop: {name: demand_supply, max_iterations: 10, until: {demand_change: 0.01}, steps: [activitysim, aequilibrae.assign]}
  - activitysim.outputs
```

`run:` arranges the packages' stages. An entry is a package (all its steps), a
`package.stage` (the steps from that [stage](https://cg.amarin.dev/stable/models/steps.html#stages) to the next), or a
`loop:` that repeats the entries under `steps:` ([loops](loops.md)). So `run: [activitysim]`
runs one package, `run: [aequilibrae.free_flow, activitysim]` several, and a loop can hold stages of several
packages. A package named beside some of its stages stands for the stages no other entry
names, in the package's order. Each stage runs at one place in the run. A package that
has no steps (it only declares entities or models) is named too, anywhere in the list.
`choicegraph lint` and the first lines of a run print the order this makes. A run has no years;
`base:`, `years:` and `each_year:` are refused.

`run:` may name several flows instead of one list, as in
`run: {full: [...], demand: [activitysim]}`. The first flow is the default;
`--flow demand` runs another, and lint, graph, status and compile take `--flow` too. Lint checks every flow
unless `--flow` names one. A saved run
keeps the name of its flow when that is not the default, so `runs/demand`, and it records the flow
so that `--from` and `status` carry on with the same one.

### How choices are drawn

`seed` sets the keyed random streams, so the same project and seed give the same
choices. `run --seed K` runs with another, and `run --seeds N` with N of them
([is the change real, or chance?](scenarios.md#is-the-change-real-or-chance)).

`method:` says how micro choices are drawn ([a picture of the two ways](https://cg.amarin.dev/stable/concepts/micro-fractional.html#how-a-micro-choice-is-drawn)):

- **`eet` (the default)** draws with explicit error terms. Each chooser takes the alternative with the highest
  utility plus a random error, and the error belongs to the chooser and the alternative. A scenario that
  improves one alternative then moves choosers only to that alternative, and a demand and supply loop settles
  in fewer passes ([loops](loops.md#when-it-stops)).
- **`monte_carlo`** draws as ActivitySim does: one draw against the running probabilities. This also shuffles
  some choosers between the alternatives that did not change. The ActivitySim starter projects set it, so
  their runs compare with ActivitySim's own.

The shares are the same either way, and so is the run time.

<details>
<summary>Which choices the method covers, and the exceptions</summary>

The setting covers every micro choice a model step makes from utilities: models with named alternatives or
alternatives from a table (mode, frequency and location models, sampled and shadow priced ones, models that
run in rounds with `sequence:`, trip destinations), choices among entities with or without capacity, joint
models such as CDAP (an error per group and combination of its members' alternatives), and the ActivitySim
kinds for vehicle allocation, joint tour participation, origin and destination pairs and the hours of a leg's
stops.

A location model step that samples its zones takes a Poisson sample unless its spec names a method (see
`sample:` in the spec reference).

A model that runs more than once in a run keeps one stream, so only what changed moves a chooser: shadow
price iterations, and a tour that chooses a lot and a mode again when its park and ride lot is full, which
then takes the best lot left. A joint tour's candidates who must choose again until the party fits do draw
new errors each time, since the same ones would give the same party.

These still draw one draw against the probabilities, and log no margin: a choice drawn from a table of
probabilities (trip scheduling, the extra tours of a tour frequency) and a python step that runs a model
itself.

</details>

### Memory

Each model step works within a memory budget of 256 MB: it runs its choosers in chunks that fit, measured from
one chooser's alternatives and terms. Every draw is keyed by chooser, so the choices are the same for any
chunk size.

- `chunk_mb: 500` in [local.yaml](https://cg.amarin.dev/stable/cli.html#local-yaml) sets another budget, and `chunk_mb: null` runs all the
  choosers at once. A model step can set its own `chunk_mb:` in the same way.
- The budget covers a step's working arrays, not the tables, the skims or the results.
- Choosers that must be drawn together, such as a joint tour's party, stay in one chunk even when they go over
  it.
- Choices among entities run in chunks too, except with `shadow_pricing:` on a choice among entities, which
  balances every chooser at once. A step that binds every row at once says why in the `all_at_once` column of
  steps.csv.
- The memory of the whole run is `memory:` in local.yaml (see
  [workers, memory and chunks](workers-memory-chunks.md)).

`skims:` names the run's skim store (see [the skims catalog](https://cg.amarin.dev/stable/skims.html)).

### Changing the models

A project that `choicegraph new` made has its own models, so change them where they stand:

| to change | edit |
| --- | --- |
| a coefficient | the CSV beside the model, such as `packages/activitysim/models/tour_mode_choice.csv` |
| a term, or who has an alternative | the model, [`tour_mode_choice.yaml`](https://cg.amarin.dev/stable/models/spec.html) |
| a setting of a step | the keys at the top of the same file ([which there are](#packages)) |
| which steps run | the names in `packages/activitysim/package.yaml` |
| a fixed number, such as a cost per mile | [`constants.yaml`](inputs.md#constants) |
| a column of a table | `packages/activitysim/entities.yaml` |

Put the project in Git before you start, and `git diff` shows what you changed. To try a change without touching these files,
write it in `project.yaml`: `steps:` changes one step, and `coefficients:` a few values. A
[scenario](scenarios.md) takes `coefficients:` too.

#### A model that your region does not have

Take its name out of `package.yaml`. School escorting, for one, is the stage `school_escorting:` and the three other names
that start with `school_escort_`. The files in `models/` can stay: a model that no list names does not run.

When a step that stays reads a column that the model made, `lint` names the column and the first step that reads it, once
your input files are there. Free parking at work is such a model: mode choice reads its column `free_parking_at_work`. Give
the column in one of these ways:

- one value for everybody: in `entities.yaml`, move the column from `attrs:` to `derived:`, as `free_parking_at_work: 'False'`,
- a column of your persons file,
- [a step of your own](https://cg.amarin.dev/stable/models/write-your-own-step.html) that writes it.

#### Changing one step

Change its file, or the list in `package.yaml`. To leave those as they are, or in a project that
[extends](#extending-another-project) another and has neither, name the step under `steps:` in `project.yaml`, with what
changes:

```yaml
steps:
  school_location: {shadow_pricing: null}          # null takes a setting out: no shadow prices
  trip_scheduling: {with: {max_iterations: 50}}    # the step's other settings stay
  write_trip_matrices: null                        # take the step out of the run
  cdap: {after: vehicle_type_choice}               # move it
  my_tour_purpose: {after: mandatory_tour_frequency}   # not in package.yaml: this adds it
```

When two packages have a step of the same name, write the package too: `activitysim.school_location`. The long name is
always right, and it is the one `choicegraph config` and error messages give.

The change is merged into the step's settings, which its [file](#packages) holds: a mapping merges key by
key, a list or a value replaces, and `null` deletes the key (JSON merge patch). A `null` for a setting the step does
not have is refused, since it is misspelt or does nothing; `chunk_mb: null` is a value, and the step then takes all its
rows at once. The step is then checked as if its file had said so. `shadow_pricing:` changes how the spec's prices are found (`method:`,
`max_iterations:` and the [other settings](https://cg.amarin.dev/stable/models/shadow-pricing.html)); what they fit, and the rest of
the spec, change in the file only. `examples/mtc_small` takes shadow pricing out of the starter's two location
models this way.

- **Take a step out:** `null` instead of a mapping. When other steps read a column that it made, `lint` names the
  column and the first step that reads it ([what to do then](#a-model-that-your-region-does-not-have)).
- **Move a step:** `after:` or `before:` another step of the same package, or `first_in: <stage>`.
  It runs in the stage of where it lands. A step moves only within its package; `run:` orders the packages
  and stages, and `stage:` stays `package.yaml`'s.
- **Add a step:** a name `package.yaml` doesn't list, and a place. What the step is comes from its file
  `models/<step>.yaml` (or from the extension's step of that name), as for a step `package.yaml` lists.
- Takes out, moves and adds apply in the order `steps:` writes them. A name that is no step and adds none
  is an error that `lint` reports with the closest names. Along `extends:`, a child's place replaces its
  parent's, and a child that changes a step its parent took out brings it back.

#### Changing a few coefficients

The values of a model stand in the CSV beside it, so change the number there. To leave the CSV as it is, or in a project that
[extends](#extending-another-project) another and doesn't have it, write the few new values in `project.yaml`:

```yaml
coefficients:
  tour_mode_choice:
    coef_ivt[work]: -0.02                       # name[index]
    walk_light_rail_ASC[*/WALK_LRF]: 1.2        # the alternative is the last key; * is any key, a|b either
  workplace_location: coefficients/work.csv     # many: a CSV of only the changed rows, in this project's folder
```

`lint` says what goes over the CSV beside a model, so that nobody takes that CSV for the last word:

```text
project.yaml:31: coefficients.tour_mode_choice: 2 values over tour_mode_choice.csv: coef_ivt[work] -0.0134 -> -0.02,
walk_light_rail_ASC[*/WALK_LRF] 10 numbers -> 1.2
project.yaml:33: coefficients: changed rows go over the CSV beside the model: workplace_location (1 row of coefficients/work.csv)
```

- **A value is for numbers that the model's CSV has**, named as in a [study](studies.md#what-can-vary). A name alone is
  its one number; when it has several, name one or write `coef_ivt[*]` for all of them. `*` leaves a -999, which switches
  an alternative off, as it is. Between `{` and `}` a name with brackets needs quotes: `{"coef_ivt[work]": -0.02}`.
- **A CSV of changed rows** has the columns `name`, `index` and `value`, and may add a row. It is the place for more than
  about ten values: `lint` says so when a model has more in YAML. `index` is the row's whole index, with the alternative
  last when the coefficient differs by alternative:

  ```csv
  name,index,value
  walk_ferry_ASC,eatout/WALK_LRF,1.2
  coef_age010_trn_multiplier,eatout,0.1
  ```

  `file:` names one beside values: `workplace_location: {file: coefficients/work.csv, mode_logsum: 0.4}`.
- **Every step that reads the CSV gets the changes**, so tour mode choice and the logsum that work location takes from it
  stay the same model. The model that draws a location model's sample is reached as `sample.<name>`, when it has a CSV
  of its own.
- **Along `extends:`** the parent's changes apply first, the child's over them and a scenario's last, cell by cell,
  also when they name different models that read the same CSV. `tour_mode_choice: null` drops the parent's changes for that
  name. A parent's count too when the child does not list their model. Changes for a package that the child does not run
  are an error; drop them with `null`.
- **A row for several keys** (`work|school`) is one row, and takes those keys out of the rows that had them.
- A name the CSV does not have is an error, at the line of `project.yaml`, with the nearest name. So is a value for a key
  that no row has (`lwo` for `low`). A CSV of changed rows adds such a key as a new row, and `lint` and the run's first
  lines note it with the nearest key.
- A saved run's `config/` holds the whole CSV with the changes in.

### Extending another project

A project can also hold only what differs from another, such as one variant of your model, or
[a survey](estimation.md#estimate-a-model) to fit it to. It names the other as its parent:

```yaml
extends: activitysim/mtc        # <extension>/<starter>, or a path to a project folder, such as ../base
run: [aequilibrae, activitysim]
inputs:                         # the starter's entries stay; this one is added
  links: {file: network/links}
```

[`choicegraph new NAME --extends PARENT`](https://cg.amarin.dev/stable/cli.html#new) makes one, and [`choicegraph copy STEP`](https://cg.amarin.dev/stable/cli.html#copy) brings one
model's files into it, to edit there. The project reads the rest from its parent each time, so later changes to the parent
reach it. They don't reach a full copy.

A parent may extend another, a cycle is an error, and there is one parent, not a stack of
folders named on the command line. Without a `name:`, a project is named like its folder. Three things come from the parents:



- **project.yaml.** Six keys hold only what the child changes, and the rest of the parent's stays: `options:`,
  [`inputs:`](inputs.md#over-another-project), [`fetch:`](inputs.md#say-where-the-files-come-from),
  [`map:`](inputs.md#the-shapes-of-the-zones), [`steps:`](#changing-one-step) and
  [`coefficients:`](#changing-a-few-coefficients). In `inputs:` and `steps:` that goes for
  the keys inside an entry too, and `null` takes a key or a whole entry out. Any other key the child writes replaces the
  parent's whole, and a key no loader reads is still an error.
- **Package files.** A file is looked up in the project's `packages/<name>/`, then in each
  parent's, then in the installed extension, and the first match is used. A child that writes
  `packages/activitysim/package.yaml` replaces that one file and keeps the parent's models.
  The files a spec names (`coefficients:`, `sample:`, `logsums:`, `files:`, a probabilities table) are looked up the
  same way, so a child that changes one term copies that one spec.
  The one exception is `entities.yaml`: every folder's file is used, and each **adds** to the ones
  below it. The keys must agree, the columns, derived columns, links and checks are combined, and a
  column two files declare must say the same in both. So a project adds its region's columns to the
  tables of the extension's `entities.yaml` (as the starters do in `packages/activitysim/entities.yaml`)
  without copying the extension's file. `lint` lists the columns a file adds.
- **constants.yaml.** Every project's file in the chain is used, and a name the child writes
  replaces the parent's value for that name. Of a table it writes only the keys that change:
  `fare_factor: {bus: 0.0}`. A child changes `c.costPerMile` by writing that one line, and a scenario does the same.

For a policy to compare with a base run, use a [scenario](scenarios.md) instead: it changes coefficients the same way and
keeps the base's households and seed.

Nothing is replaced silently. `lint` and the first lines of a run list the chain, each file
the project replaces and the files it adds and the steps it changes, and say when a file is the same as the one it
replaces ("delete it"). `choicegraph config PROJECT` prints every resolved value with the
project.yaml (or local.yaml, or `--option`) it came from, without running anything. A saved
run's `config/` holds the resolved project.yaml (no `extends:`), the resolved constants.yaml and each package file as it
was used, and run.json lists the chain, so a run opens without its parents. Data and inputs are
the child's own: `inputs/` and `runs/` are the child's folders.

### What a run keeps

A run's results, such as the tables other tools open, are written by steps of the run, so a
run writes only what its `run:` lists. `save:` in `project.yaml` says what a run keeps beside them:

```yaml
save:
  reasons: 1%            # whose reasons to keep, for `choicegraph explain`; default: none
  checkpoints: all       # save the run after each step, to carry on from; default: none
  state: false           # keep the results only, not what `state/` holds to read back; default: true
  margin: true           # keep how far ahead of the runner-up each choice came; default: false
```

| key | takes | more |
| --- | --- | --- |
| `reasons` | `none`, `all`, a share of the households such as `1%`, or `{households: [1001, 1002]}` | [the choice log](https://cg.amarin.dev/stable/concepts/choice-log.html#whose-reasons-are-kept) |
| `checkpoints` | `none`, `all`, a list of steps, or `{steps:, keep: latest}` | [checkpoints](https://cg.amarin.dev/stable/models/call.html#checkpoints-as-the-run-goes) |
| `state` | `true` or `false` | below |
| `margin` | `true` or `false` | [the choice log](https://cg.amarin.dev/stable/concepts/choice-log.html#how-big-it-is) |

Leave `save:` out and a run keeps its state, no reasons, no checkpoints and no margins.

The tables are the step `write_tables`, which an ActivitySim starter lists in
its `outputs` stage. It reads the package's `models/write_tables.yaml`, in ActivitySim's names, with the id columns first
(see [Final tables](https://cg.amarin.dev/stable/extensions/activitysim/final-tables.html)); a project that drops the step
writes none, and one that replaces the file writes its own.

A run's folder has two parts. `outputs/` is what you open in other tools and is always kept, a folder for each package that writes some (`outputs/activitysim/`: the tables above, trip matrices and summaries; `outputs/aequilibrae/`: the road assignment), with the record of each loop and the skipped households at its top. `state/` is what choicegraph reads back: the world and the choice log (`state/world`, `state/log`), the loop's last skim versions, shadow prices and checkpoints, and `state/dashboard/`, made when the [Compare screen](ui.md#compare) or `compare --segment` first reads the run and made again when it is gone. Delete `state/` and every output stays.

`state/` takes most of the disk: with a road assignment loop, each skim version a run keeps can be hundreds of MB. With
`state: false`, or `--option save.state=false` for one run, a run keeps its results only: once it has finished, everything
in `state/` goes but the shadow prices, which a later run can start from. `outputs/`, `config/`, `run.json`, `steps.csv`
and `run.log` are those of any run, so `choicegraph list`, `status` and `compare` read it as before. What it can't do:

- It can't be loaded, explained or carried on from. The message says so.
- The Compare screen of `choicegraph ui` shows it for everyone and for the segments that `segments.yaml` had when it ran, as
  it leaves those tables in `outputs/panels.parquet`. No other filter reaches it.
- A scenario's loop can't [start from its road times](scenarios.md#memory-and-time). Keep the base run whole, and only
  the results of its scenarios.
- `compare` can't leave out the households that either run skipped, as it works the summaries out again for that.

While it goes, the run still needs its skim versions and, in blocks, each block's own files, so they are on disk until it
ends. `keep_versions: 1` on the [loop](loops.md) keeps one skim version instead of two. A checkpoint that
`--until` saves is there to go on from, so it always has its state.

## Packages

A package is a part of the model system with its own entities, models and steps:

```text
packages/travel/
  package.yaml          which steps run, in order
  entities.yaml         entities and links the package uses
  models/
    make_tours.yaml     one file for each step: its settings, and a model's spec
    tour_mode.yaml      + tour_mode.csv, its coefficients
    accessibility.yaml
  steps.py              the package's Python steps
```

`package.yaml` is the run order and nothing else, the steps by name under each
[stage](https://cg.amarin.dev/stable/models/steps.html#stages):

```yaml
steps:
  tours: [make_tours, tour_mode]
  measures: [accessibility]
```

Everything about a step is in the one file of its name, `models/<step>.yaml`. For a model that is its spec, with
the step's few settings as keys at the top; most models need none:

```yaml
# models/tour_mode.yaml
as: mode                # a setting of the step: the choice becomes the column tours.mode

# from here on, the model's spec: model:, unit:, alternatives:, utilities: ...
```

For any other step the file is only its settings:

```yaml
# models/make_tours.yaml
python: steps.make_tours
reads: [persons]
writes: [tours]
```

So `package.yaml` says what runs, a step's file says how, and nothing is said twice. A file name in a step's
settings starts from the file itself (`classes: classes.yaml#classes` is `models/classes.yaml`). `lint` stops at
a key it doesn't know.

What a step is comes from the first of these that fits: `python:`, `od_matrices:` or `use:` in its file;
the model or step of that name in the extension the package is named after; the spec in its file. So a package
called `activitysim` lists `school_location` and gets [the extension's model](#extensions).

| Setting | For | Is |
|---|---|---|
| `use:` | any | the extension's model or step, when the step's name is not its name |
| `python:`, `reads:`, `writes:`, `skims:` | a Python step | the function, and what it touches ([python steps](https://cg.amarin.dev/stable/models/steps.html)) |
| `od_matrices:` | trip matrices | how trips are summed ([matrices](loops.md)) |
| `kind:`, `with:` | a model step, an extension's step | a kind and its options |
| `like:` | the same | start from the `with:` of another step of the package |
| `spec:` | an extension's model | another model's file, when this one shares its spec |
| `as:`, `link:`, `then:`, `chunk_mb:` | a model step | what happens to the choice (below) |
| `description:` | any | what the step is for, which `choicegraph graph` shows |

A model step logs its choices and can then:

- `as: moving` make the choice a column of the chooser for the rest of the run
  (`as: {moving: move}` makes it true or false instead, and false for whom the model did not choose; alternatives named by whole
  numbers, `alternatives: [0, 1, 2, 3, 4]`, make a number column that later specs can
  count and compare with),
- `link: home_zone` move the chooser to the chosen entity, as a link that overwrites the one the chooser has (a
  destination model, `alternatives_from: zones`, chooses an entity too: `link: work_zone`),
- `then: steps.post_vacancies` call a Python function with the result,
- `chunk_mb: 200` run in chunks that fit 200 MB, in place of the project's `chunk_mb:`.

A `loop:` of `run:` repeats the stages it names until the demand they sum with an
`od_matrices` step stops changing; see [demand and supply loops](loops.md).

`package.yaml` can also say `description:`, the entities it has (instead of `entities.yaml`) and the measures it
publishes, `publishes: {logsum: {key: zones, by: [purpose]}}`. A step can be written out in full there too, as
`- {python: steps.make_tours, reads: [persons], writes: [tours]}` in a list of steps; its file names then start from
the package folder. That suits a package of two or three small steps.

Packages share entities through the world. A region package and the activitysim
extension can both declare `zones`, each listing the attributes it reads.

## Extensions

Extensions are packages of ready-made models that ship with choicegraph as
modules, such as [`choicegraph.extensions.activitysim`](https://cg.amarin.dev/stable/extensions/activitysim/)
for the ActivitySim example model system. They are written against the same core
and spec format as your own packages, so the code a reviewer reads stays small.

An extension defines its models in `models.yaml`: what each one is, who chooses,
where the choice goes and which of the extension's kinds runs it. A project's step
uses one by name. Its spec is `models/<model>.yaml` of the package, which the project owns
with its coefficients. A step with another name says which model it is:

```yaml
# packages/activitysim/package.yaml
steps:
  accessibility: [accessibility_peak, accessibility_offpeak]
  long_term: [auto_ownership]             # the extension's model of that name
```

```yaml
# packages/activitysim/models/accessibility_peak.yaml
use: accessibility                        # the extension's model, under a name of its own
# and the spec: unit: zones, ...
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

[Writing an extension](https://cg.amarin.dev/stable/develop/extensions.html) covers the entry point and every field of a kind and a step;
[Write your own step](https://cg.amarin.dev/stable/models/write-your-own-step.html) has a worked kind.

An extension lists its kinds in its module's `KINDS`, each a `choicegraph.extend.Kind`.
`run(step, model, compiled)` runs the step. A kind that reads or writes more than its spec
says tells `graph` and `lint` so, with functions of the step's parsed spec and its settings:

| field of `Kind` | is |
|---|---|
| `run` | `(step, model, compiled)`: the ChoiceResult to log, or `None` for a kind that only writes columns |
| `options` | `(model, given, decl)` to the step's settings, checked and with the defaults filled in, from what it has under `with:` (`given`); a `SpecError` it raises is a problem in `lint` and stops the run. `run` gets the settings as `step.options`, the functions below as `options`. A kind without it takes no `with:` |
| `writes` | `(model, options)` to the names a python step lists under `writes:`: `tours.stops` for a column or a link, `tours` for new rows |
| `reads` | the same, for what the kind reads that the spec doesn't name |
| `chooses` | `False` for a kind that works out columns and chooses nothing (default `True`) |
| `plain` | `True` for a kind that makes one plain choice per chooser, so `cg.model` can compute utilities for it alone |
| `meets` | `(model, options)` to the reason households meet inside the step ("shadow pricing"), or `None`: a run in [blocks](workers-memory-chunks.md) runs such a step on every household together, before the blocks start. A step that calls `team.sum` or `team.gather` must say so here. Every kind gives it: `meets=never` when they never do |
| `summed` | `True` when `run` adds up what they meet over with `step.team`, so that several processes can run the step together (default `False`: one process runs it, as it does when the choosers have no households, such as firms) |
| `micro` | why the kind needs one choice for each chooser, or `(model, options)` to it (`""` when it doesn't): `run --mode fractional` refuses the step before anything runs |

```python
from choicegraph.extend import Kind, never


def run(step, model, compiled): ...


def writes(model, options):
    return ["tours"]


KINDS = {"my_kind": Kind(run=run, writes=writes, meets=never)}
```

A `writes` or `reads` that raises, or returns anything but a list of names, is an error, and so is a kind without `meets`:
`lint` reports it against the step, and a run stops with it.

An extension can also add a type of spec that the core does not run. The module lists
the classes in `SPEC_TYPES`, and a spec names one with `type: <extension>.<type>`, as
the activitysim extension's `type: activitysim.joint` (a household's members choosing
together) does. The class, a subclass of `choicegraph.extend.ExtensionModel`, loads and
compiles the spec and tells `lint` and `graph` what it reads; the step runs it through
a model kind, so `kind:` is required. The core names no extension's types.
