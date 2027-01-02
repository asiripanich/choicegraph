<!-- Copied from docs/concepts/packages.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Projects and packages

**A project is a folder: `project.yaml` says what runs and on which files, and its packages hold the models.**
[`choicegraph new`](https://cg.amarin.dev/stable/cli.html#new) makes one with every model of a starter in it, for you to change. This page says what is
in that folder and what each part does.

**Coming from ActivitySim:** `project.yaml` does the job of `settings.yaml`, a package does the job of a configs
folder, and `extends:` does the job of laying several `-c` folders over each other. This machine's folders,
memory and cores go in [local.yaml](https://cg.amarin.dev/stable/cli.html#local-yaml), not in `project.yaml`, so a project runs the same
on any machine.

| On other pages | What it holds |
| --- | --- |
| [Change a project without editing its models](changing-a-project.md) | `steps:`, `coefficients:` and `extends:`: change one step or a few numbers, or build on another project |
| [What a run keeps](run-output.md#what-a-run-keeps) | `save:`, and the files in a run's folder |
| [Inputs and constants](inputs.md) | `inputs:` and `constants.yaml` |
| [Workers, memory and chunks](workers-memory-chunks.md) | a run that is slow or too big for the machine |

## Projects

A project folder holds `project.yaml`, its data in `inputs/` and its packages in `packages/`. A `project.yaml` can be this
short:

```yaml
run: [activitysim]
skims: skims.omx
inputs:
  zones:      {file: land_use, rename: {TAZ: zone_id}}
  households: {file: households, rename: {HHID: household_id}}
  persons:    {file: persons, rename: {PERID: person_id}}
```

The other keys are there when you need them. `choicegraph new` writes the most common ones into `project.yaml` as comments, and the
[Project tab](ui-project.md) of the app changes the seed, the method, the sample, `save:` and `options:` for you.

| you want | write |
| --- | --- |
| to run on some of the households | [`sample: 10%`](inputs.md#run-on-a-sample) |
| other random draws | `seed: 7` (0 when left out) |
| an AI chat to read the simulated household that is open in Explain | [`ai_chat: {share_simulated: true}`](https://cg.amarin.dev/stable/ai-chat-guide.html#the-household-on-your-screen) |
| an AI chat to see records of a survey | [`ai_chat: {share_surveys: [survey]}`](https://cg.amarin.dev/stable/ai-chat-fit.html#records-of-a-survey) |
| of a survey, to keep a share of its homes for checking the model | [`keep_aside: 1/3`](https://cg.amarin.dev/stable/validation.html#keep-some-survey-homes-aside) |
| draws as ActivitySim makes them | [`method: monte_carlo`](#how-choices-are-drawn) |
| demand and supply to repeat until they settle | [`loop:` in `run:`](#the-order-of-the-run) |
| to change one step, and leave its file as it is | [`steps:`](changing-a-project.md#changing-one-step) |
| to change a few coefficients, and leave their CSV as it is | [`coefficients:`](changing-a-project.md#changing-a-few-coefficients) |
| to read what you don't change from another project | [`extends:`](changing-a-project.md#extending-another-project) |
| to keep the reasons as the run goes ([`explain`](explain.md) needs them only for a few models) | [`save: {reasons: 1%}`](https://cg.amarin.dev/stable/concepts/choice-log.html#whose-reasons-are-kept) |
| to carry a long run on from a step | [`save: {checkpoints: all}`](https://cg.amarin.dev/stable/models/call.html#checkpoints-as-the-run-goes) |
| to go on without a household that has no possible choice | [`skip_failed_households: 0.01%`](https://cg.amarin.dev/stable/models/spec.html#when-a-chooser-can-t-choose) |
| to load more data with your own Python, after `inputs:` | `data: load.py:more`, a function `more(world, packages)` in a file of the project |
| a value that your own Python reads | `options: {limit: 3}`, and `--option limit=5` for one run |
| the zones with their shapes, on the maps of the app | [`map: {zones: inputs/zones.shp, id: TAZ}`](inputs.md#the-shapes-of-the-zones) |
| another skim file | `skims:` ([the skims catalog](https://cg.amarin.dev/stable/skims.html)) |
| to say where a missing input file comes from | [`fetch:`](inputs.md#say-where-the-files-come-from) |
| another name for the project than its folder's | `name:` |
| to say what the project is, over its column of [the Scenarios tab](https://cg.amarin.dev/stable/ui-scenarios.html) | `description: 2023, as counted` |
| this machine's folders, memory and cores | [local.yaml](https://cg.amarin.dev/stable/cli.html#local-yaml), not project.yaml |

<span id="what-a-run-keeps"></span>`save:` says what a run keeps beside its results: see [What a run keeps](run-output.md#what-a-run-keeps).

### The order of the run

`run:` lists the packages in the order they run. A package that it does not name is not part of the project. An entry is one of
three things:

| entry | runs |
| --- | --- |
| `activitysim` | the package: all its steps, or those of the [stages](https://cg.amarin.dev/stable/models/steps.html#stages) that no other entry names |
| `aequilibrae.free_flow` | one stage of a package |
| `loop:` | the entries under its `steps:`, again and again until they settle ([loops](loops.md)) |

A demand and supply loop uses all three:

```yaml
run:
  - aequilibrae.free_flow
  - loop: {name: demand_supply, max_iterations: 10, until: {demand_change: 0.01}, steps: [activitysim, aequilibrae.assign]}
  - activitysim.outputs
```

- Each stage runs at one place in the run.
- Name a package without steps too (it only declares entities or models), anywhere in the list.
- `choicegraph check` and the first lines of a run print the order that this makes.
- A run has no years: `base:`, `years:` and `each_year:` are refused.

`run:` can also name several flows, as in `run: {full: [...], demand: [activitysim]}`. The first is the default, and
`--flow demand` runs the other. `check`, `graph`, `status` and `compile` take `--flow` too; without it, `check` checks every flow.
A run of another flow than the first is saved under the flow's name (`runs/demand`), and `--from` and `status` carry on with
the flow that the run had.

### How choices are drawn

The same project and `seed:` give the same choices. `run --seed K` runs with another seed, and `run --seeds N` with N of them
([when to run several seeds](https://cg.amarin.dev/stable/how-sure.html#when-to-run-several-seeds)).

`method:` says how a choice is drawn from the utilities ([a picture of the two ways](https://cg.amarin.dev/stable/concepts/micro-fractional.html#how-a-micro-choice-is-drawn)):

- **`eet` (the default)** uses explicit error terms: each chooser takes the alternative with the highest utility plus a random
  error, and keeps its errors in every run with the same seed. A scenario that improves one alternative then moves choosers only to that
  alternative, and a demand and supply loop settles in fewer passes ([loops](loops.md#when-it-stops)).
- **`monte_carlo`** draws as ActivitySim does: one random number against the running probabilities. A change also shuffles some
  choosers between the alternatives that did not change. The ActivitySim starters set it, so that their runs compare with
  ActivitySim's own.

The shares are the same either way, and so is the run time.

<details>
<summary>Which choices the method covers, and the exceptions</summary>

It covers every micro choice that a model step makes from utilities:

- models with named alternatives or alternatives from a table: mode, frequency and location models, also sampled or shadow priced,
  models that run in rounds with `sequence:`, and trip destinations,
- choices among entities, with or without capacity,
- joint models such as CDAP, with an error for each group and combination of its members' alternatives,
- the ActivitySim kinds for vehicle allocation, joint tour participation, origin and destination pairs and the hours of a leg's stops.

These still take one draw against the probabilities, and log no margin: a choice from a table of probabilities (trip scheduling,
the extra tours of a tour frequency), and a Python step that runs a model itself.

A location model that samples its zones takes a Poisson sample, unless its spec names a method
([`sample:`](https://cg.amarin.dev/stable/models/spec.html)).

A model that runs more than once in a run keeps its errors, so only what changed moves a chooser. This holds for the iterations of
shadow pricing, and for a tour that chooses a lot and a mode again because its park and ride lot is full: it takes the best lot left.
The candidates of a joint tour who choose again until the party fits do get new errors each time, as the same ones would give the
same party.

</details>

### Memory

A model step runs its choosers in chunks, so that its working arrays stay within 512 MB. The choices are the same for any chunk size.
`chunk_mb: 500` in [local.yaml](https://cg.amarin.dev/stable/cli.html#local-yaml), or on one model step, sets another limit, and `chunk_mb: null` runs all choosers at once.
For the memory of the whole run, use `memory:` ([workers, memory and chunks](workers-memory-chunks.md)).

<details>
<summary>What the limit does not cover</summary>

- It covers a step's working arrays, not the tables, the skims or the results.
- Choosers that are drawn together, such as a joint tour's party, stay in one chunk, even when they go over the limit.
- A choice among entities with `shadow_pricing:` balances every chooser at once, so it has no chunks. A step that takes every row at
  once says why in the `all_at_once` column of steps.csv.

</details>

## Changing the models

A project that `choicegraph new` made has its own models, so change them where they stand:

| to change | edit |
| --- | --- |
| a coefficient | the CSV beside the model, such as `packages/activitysim/models/tour_mode_choice.csv` |
| a term, or who has an alternative | the model, [`tour_mode_choice.yaml`](https://cg.amarin.dev/stable/models/spec.html) |
| a setting of a step | the keys at the top of the same file ([which there are](#packages)) |
| which steps run | the names in `packages/activitysim/package.yaml` |
| a fixed number, such as a cost per mile | [`constants.yaml`](inputs.md#constants) |
| a column of a table | `packages/activitysim/entities.yaml` |

Put the project in Git before you start, and `git diff` shows what you changed.


To leave these files as they are, write the change in `project.yaml`. [Change a project without editing its models](changing-a-project.md) has the three ways:

- [`steps:`](changing-a-project.md#changing-one-step) changes, moves, adds or takes out one step,
- [`coefficients:`](changing-a-project.md#changing-a-few-coefficients) changes a few coefficients,
- [`extends:`](changing-a-project.md#extending-another-project) reads everything else from another project.

### A model that your region does not have

Take its name out of `package.yaml`. School escorting, for one, is the stage `school_escorting:` and the three other names
that start with `school_escort_`. The files in `models/` can stay: a model that no list names does not run.

A step that stays may read a column that the model made. Once your input files are there, `check` names the column and the first
step that reads it. Free parking at work is such a model: mode choice reads its column `free_parking_at_work`. Give the column in one
of these ways:

- one value for everybody: in `entities.yaml`, move the column from `attrs:` to `derived:`, as `free_parking_at_work: 'False'`,
- a column of your persons file,
- [a step of your own](https://cg.amarin.dev/stable/models/write-your-own-step.html) that writes it.

## Packages

A package is a part of the model system with its own entities, models and steps:

```text
packages/travel/
  package.yaml          which steps run, in order
  entities.yaml         entities and links the package uses
  words.yaml            plain names for the app, optional
  models/
    make_tours.yaml     one file for each step: its settings, and a model's spec
    tour_mode.yaml      + tour_mode.csv, its coefficients
    accessibility.yaml
  steps.py              the package's Python steps
```

`package.yaml` lists the steps by name in the order they run, under each [stage](https://cg.amarin.dev/stable/models/steps.html#stages):

```yaml
steps:
  tours: [make_tours, tour_mode]
  measures: [accessibility]
```

Everything about a step is in the one file of its name, `models/<step>.yaml`. For a model that is its spec, with the step's few
settings as keys at the top. Most models need none:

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

A file name in a step's settings starts from the step's own file: `classes: classes.yaml#classes` is `models/classes.yaml`. `check`
stops at a key that it doesn't know.

| Setting | For | Is |
|---|---|---|
| `use:` | any | the extension's model or step, when the step's name is not its name |
| `python:`, `reads:`, `writes:`, `skims:` | a Python step | the function, and what it touches ([python steps](https://cg.amarin.dev/stable/models/steps.html)) |
| `od_matrices:` | trip matrices | how trips are summed ([matrices](loops.md)) |
| `kind:`, `with:` | a model step, an extension's step | a kind and its options |
| `like:` | the same | start from the `with:` of another step of the package |
| `spec:` | an extension's model | another model's file, when this one shares its spec |
| `as:`, `link:`, `then:`, `chunk_mb:` | a model step | what happens to the choice (below) |
| `blocks:` | any | the blocks of households it runs in, in a run in blocks; `1` is every household together ([blocks for one step](workers-memory-chunks.md#blocks-for-one-step-blocks)) |
| `description:` | any | what the step is for, which `choicegraph graph` shows |

After a model step has made and logged its choices, it can:

- `as: moving`: make the choice a column of the chooser for the rest of the run. Alternatives named by whole numbers
  (`alternatives: [0, 1, 2, 3, 4]`) make a number column, which later specs can count and compare with. `as: {moving: move}` makes
  the column true for who chose `move`, and false for everyone else, also those for whom the model did not choose.
- `link: work_zone`: link the chooser to the entity it chose, such as the zone of a destination model (`alternatives_from: zones`). It overwrites
  the link of that name that the chooser has: `link: home_zone` moves a household.
- `then: steps.post_vacancies`: call a Python function with the result.
- `chunk_mb: 200`: run in chunks of 200 MB, in place of the `chunk_mb:` of [local.yaml](https://cg.amarin.dev/stable/cli.html#local-yaml).

<details>
<summary>What a step's name stands for, and what else package.yaml can hold</summary>

What a step is comes from the first of these that fits:

1. `python:`, `od_matrices:` or `use:` in its file,
2. the model or step of that name in the extension that the package is named after, so a package called `activitysim` lists
   `school_location` and gets [the extension's model](#extensions),
3. the spec in its file.

`package.yaml` can also hold:

- `description:`,
- the entities of the package, instead of `entities.yaml`,
- the measures it publishes: `publishes: {logsum: {key: zones, by: [purpose]}}`,
- a step written out in full, in a list of steps: `- {python: steps.make_tours, reads: [persons], writes: [tours]}`. Its file names then
  start from the package folder. This suits a package of two or three small steps.

</details>

Packages share their entities: a region's package and the activitysim extension can both declare `zones`, each with the
attributes that it reads.

## Extensions

An extension is a package of ready-made models that ships with choicegraph, such as
[`choicegraph.extensions.activitysim`](https://cg.amarin.dev/stable/extensions/activitysim/) for the ActivitySim example models. It says what each
model is, who chooses, where the choice goes and which code runs it. Your project owns the model's spec and coefficients, in
`models/<model>.yaml` of its package, and lists the model by name. A step with another name says which model it is:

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

- The step has the extension's `as:`, `link:`, `kind:` and `with:`. Your project can add `with:` options that the extension leaves
  open, such as a file of its own, but can't change those that it sets.
- `choicegraph graph` and `check` show each step's `use:` beside its spec, and `check` checks that the spec has the choosers that the extension's
  model names.
- Some models work out columns and choose nothing, such as zone accessibility. They log nothing, and `graph` and `check` show the columns
  they write.

To make your own, see [Writing an extension](https://cg.amarin.dev/stable/develop/extensions.html), which has every field, and
[Write your own step](https://cg.amarin.dev/stable/models/write-your-own-step.html), which has a worked example.

