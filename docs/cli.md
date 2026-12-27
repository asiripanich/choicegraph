# Command line

**Every `choicegraph` command, with its options.** The ones you use most are `lint` (check a project without
data), `run`, and `explain` (why a choice was made). `choicegraph COMMAND --help` prints the same options.

```console
$ choicegraph --help
```

`python -m choicegraph` works the same when the command isn't on your path.

`choicegraph --version` prints the installed version.

| command | reads | does |
|---|---|---|
| [`lint`](#lint) | YAML only | checks declarations, models, links and measures; loads no data |
| [`config`](#config) | YAML only | prints what project.yaml resolves to and which file each value came from |
| [`graph`](#graph) | YAML only | draws the model system |
| [`ui`](ui.md) | YAML only | opens the project in your browser: read and edit models, run them and compare the results |
| [`run`](#run) | everything | lints, then runs the project in its run order |
| [`study`](#study) | everything | runs the project many times with uncertain numbers drawn, and says how far its results can move and why |
| [`new`](#new) | a starter | makes a project folder with every file of a starter, yours to change |
| [`copy`](#copy) | YAML only | in a project that extends another, brings one model's files into it, to edit there |
| [`import`](#import) | another tool's configs | turns an ActivitySim configs folder into a project |
| [`list`](#list) | each run's run.json | lists the project's saved runs |
| [`status`](#status) | a saved run and the YAML | says which steps of a saved run an edit made stale |
| [`compare`](#compare) | saved runs | puts the results of scenarios beside their base run's |
| [`compare activitysim`](#compare-activitysim) | a finished ActivitySim run | lists the choices that differ from ActivitySim's, model by model |
| [`calibrate`](#calibrate) | everything | moves coefficients until the summaries you name meet their targets |
| [`estimate`](#estimate) | a survey project | experimental: fits the models' coefficients to what its people chose |
| [`trace`](#trace) | YAML only | says where a column comes from and which steps use it |
| [`compile`](#compile) | YAML only | builds the kernels the project's models need, so that runs start warm |
| [`explain`](#explain) | a saved run | says why choosers chose what they chose |
| [`coefficients`](#coefficients) | one spec and its CSV | prints coefficients by key and alternative |
| [`spec show`](#spec-show) | one spec | prints the joined terms and attributes |
| [`tables`](#tables) | YAML only | describes every table: its columns, units, ranges, codes and links |
| [`schema`](#schema) | nothing | writes JSON Schemas so editors check and complete the YAML |
| [`skills`](#skills) | nothing | puts the agent skills choicegraph ships into a folder an AI agent reads |

```{raw} html
:file: _generated/showcase/workflow.html
```

A script can tell how a command ended from its exit code. Errors go to stderr, and what a command was asked for to stdout.

| exit code | the command |
|---|---|
| 0 | did what it was asked |
| 1 | started a run that failed, or checked something and found a problem (`lint`), a stale step (`status`), a kernel that does not compile (`compile`) or something to look into in an import (`compare activitysim`) |
| 2 | was refused, and nothing was done: a misspelt name or flag, options that do not go together, a project with lint problems |
| 130 | was stopped with Ctrl-C |

A flag is written in full: `--sample`, not `--samp`. A command that reads a project takes the flags of [`run`](#run) that change what it
reads, such as `--flow`, `--scenario`, `--option`, `--sample`, `--inputs-dir` and `--skims-dir`; `choicegraph COMMAND --help` lists the ones it takes.

The output on this page is from `examples/mtc_small`, the MTC example, run on the whole region
with 50,000 households (`examples/mtc_region`, which extends it). What needs no data
(`lint`, `graph`, `coefficients`) the docs build runs itself; what needs a run is captured
from one (`docs/capture_mtc_loop.py` makes it again).

## Colours

On a terminal, what a command prints is in colour, and a colour means the same in every command:

```{raw} html
:file: _generated/showcase/video-terminal-colours.html
```

```{raw} html
:file: _generated/showcase/colours.html
```

Green is good or more, red is bad or less, yellow asks you to look, light blue is what to type or open next, and dim text can wait.
`lint` on a project with a misspelt constant:

```{literalinclude} _generated/showcase/lint-problems.txt
:language: console
:class: cg-wrap
```

| Where the output goes | What it gets |
|---|---|
| a terminal | colour |
| a file, a pipe, a run's `run.log` | plain text, the same words |
| a terminal, with `NO_COLOR=1` set | plain text |
| a file or a pipe, with `FORCE_COLOR=1` set | colour, for a CI log that shows it |

The words and the signs say everything by themselves, so nothing is lost without the colours.

## lint

```{literalinclude} mtc_loop_output/lint.txt
:language: console
```

Checks each YAML file against its [schema](#schema) (a key that no loader reads,
such as a misspelt `nestz:`, is a problem, and so is a key written twice), then entity and link declarations, model specs, chooser and alternative
attributes, links named by `link:`, measures read and published, and Python steps
(read from their source, not run). It exits with 1 and lists each problem when it
finds any. `--packages activitysim` checks a subset, `--estimation NAME` an [estimation](estimation.md) and its survey project, and `--flow NAME` one flow of `run:`. `--scenario NAME` checks
the project with [a scenario](scenarios.md) applied, and `--option`, `--sample`, `--inputs-dir` and `--skims-dir` say what a [run](#run) with them would read.
`--blocks` also shows the phase each step has in [a run in blocks](workers-memory-chunks.md), and what such a run cannot do. `--calibration NAME`
also checks `calibrations/NAME/calibration.yaml` against the project, prints what it will do and writes
`calibrations/NAME/parameters.csv`, a row for every cell that may move ([calibration](calibration.md#2-check-it)). A note names the coefficients the specs use that are
-999 or lower, which `availability:` says better (see [the spec](models/spec.md)).

`--verbose` adds what is rarely needed: the files the project replaces and adds, how many columns the inputs must
hold, and what each model's [compiled kernel](models/spec.md) is given from NumPy, or why it has no kernel, so you
see before a run that NumPy will compute its utilities.

Some mistakes look fine and quietly do nothing, so lint names them too: a package with steps that no flow of `run:`
runs is a problem, and a coefficient row that no term reads is a note. So is a spec that no step reads in a project that
`extends:` another, such as a copy with a misspelt name, and a scheduling model with no
[`keep:`](models/group-and-scheduling.md) whose choosers have columns for the times it chooses.

A project that `extends:` another starts with the chain, and with `--verbose` the files it replaces and adds
(`packages/activitysim: replaces 1 file of activitysim/mtc: package.yaml; adds 2 files: ...`). An `entities.yaml` replaces nothing: it adds
columns to the tables of the one below it, and lint lists them by table (`adds columns to activitysim extension's tables: zones +25 (...)`).
The steps that `steps:` in project.yaml adds, moves, takes out or changes are listed too (`packages/activitysim: steps: places cdap; takes out free_parking; changes school_location, workplace_location`).

Each problem is one line, told once however many steps read the file it is in. It starts with the file and line it
points at, so an editor or terminal can jump there, and names the nearest name for a misspelt one:

```console
$ choicegraph lint my_project
my_project: 3 problems
  - packages/travel/models/tour_mode.yaml:33: travel.steps[1] tour_mode: reads person.has_transit_pas, which persons does not declare; did you mean 'has_transit_pass'?
  - packages/travel/package.yaml:11: travel.steps[2] accessibility: reads 'zonez', which is not a table, a declared measure, od_matrices.NAME or log
  - packages/travel/models/tour_mode.yaml:50: travel.steps[1]: tour_mode.nests.auto: give the nest's members, as a list or the name of a set
```

The line is the deepest key the message names (`tour_mode.nests.auto` above); a
problem that names no key gives the file alone. Errors raised while loading a
project (`choicegraph run`, `load()`) carry the same prefix, and the error's
`.file` and `.line` hold it for code. A value of the wrong type is told the same way by every command that loads the
file: `project.yaml:3: seed: expected an integer, got a string`. When a package or a spec does not load, lint says in a note what it could not
check because of that, rather than complaining of what that file would have declared.

Lint loads no data. When every [skim store](skims.md) that `project.yaml` names is
already there, it also reads their manifests and reports skims a step reads that no
store holds; `--skims-dir FOLDER` says where the stores are, as for `run`. It also reads the
header of each file that `inputs:` names (never its rows) and reports the columns the steps read
that a file lacks, and the tables with no entry ([what the models need from inputs](models/inputs.md#what-the-models-need-from-inputs)).

(what-a-run-needs)=
**What a run needs that is not on this machine yet** has a list of its own: input files, skims, and Python packages that a step needs,
each with the command that brings it. `examples/mtc_small`, just cloned:

```console
$ choicegraph lint examples/mtc_small
...
mtc_small: not on this machine yet, and a run needs it:
  - missing: inputs/land_use, inputs/households, inputs/persons and inputs/skims.omx. To bring the example's data, run:
      curl -fsSL --create-dirs --output-dir .../examples/mtc_small/inputs --remote-name-all "https://raw.githubusercontent.com/..."
  - missing: inputs/network/links. To bring the roads, run:
      .../.venv/bin/python .../benchmarks/aequilibrae/network.py .../inputs/network/cache .../inputs/network/links.parquet
  - missing: inputs/network/transit_segments and inputs/network/walk_links. To bring the transit lines, run:
      .../.venv/bin/python .../benchmarks/aequilibrae/transit.py .../inputs/network/cache .../inputs/network
  - AequilibraE is not installed, and aequilibrae.free_flow, aequilibrae.assign and aequilibrae.transit_assign need it. To install it, run:
      uv sync --inexact --project ... --extra aequilibrae
mtc_small: no problems in 2 packages and 33 models (names and links checked; data is not loaded)
```

(The paths are written whole, so a command works from any folder; `...` shortens them here.) The exit code stays 0, so a project can be checked before its data arrives. A run makes the same check and stops at once, before its first
step. The commands of the files are the project's own, under [`fetch:`](models/inputs.md#say-where-the-files-come-from).

Notes are printed first and don't fail the check: an [attribute](models/spec.md#attributes)
that is never used, that only one alternative has, or that an alternative's own entry
overrides, and a file of [`map:`](models/inputs.md#the-shapes-of-the-zones) that is not there.

## config

```console
$ choicegraph config examples/mtc_small
mtc_small: examples/mtc_small
extends activitysim/mtc: .../extensions/activitysim/projects/mtc
  method             eet                                                    project.yaml
  skims              skims.omx                                              activitysim/mtc
  inputs.households  {"file": "households", "rename": {"HHID": "househol…   activitysim/mtc
  inputs.links       {"file": "network/links", "python": "adapters.py:r…   project.yaml
  seed               0                                                      (default)
  ...
```

Prints each key of project.yaml as it resolves over the projects it
[extends](concepts/packages.md#extending-another-project), each option and each `inputs:` entry on its own
row, each [constant](models/inputs.md#constants) as `constants.<name>`, and the file the value came from: the project's own project.yaml, a parent (named as
`extends:` names it), `local.yaml`, the command (`--option`, `--sample`, `--inputs-dir` and `--skims-dir`, given as for [`run`](#run)), or `(default)`. It loads no
data and runs nothing. `--scenario NAME` shows the project with [a scenario](scenarios.md) applied, each value
it changes named as `scenarios/NAME.yaml`; `NAME` may also be the path of a scenario file.

## new

```console
$ choicegraph new my_city --from mtc
made my_city: a copy of mtc; its models and their coefficients are in my_city/packages
next: put the input files in my_city/inputs (see its README.md), then cd my_city and run choicegraph lint
```

Makes the folder `my_city`, a project with every file of the starter, yours to change:

```text
my_city/
  README.md                 where to find what
  project.yaml              the input files, and the settings of a run
  constants.yaml            fixed numbers, such as a cost per mile
  packages/activitysim/
    package.yaml            which steps run, in order
    entities.yaml           the columns of the tables
    models/                 each model, NAME.yaml, and its coefficients beside it, NAME.csv
  inputs/                   your data goes here (README.md says which files)
  runs/                     each run is saved here
```

`--from` is a starter (`mtc`, `sandag`, or `extension/starter`; `mtc` when left out) or a project folder. A copy of a project
folder has its segments, scenarios, studies, calibrations and estimations too, and leaves its data, its runs and `local.yaml`
behind. When that project [extends](concepts/packages.md#extending-another-project) another, the copy is one project with the
files of both.

At its end, `project.yaml` lists the settings that people change most and that it doesn't have yet, as comments. Take the
`# ` off a line to use it:

```yaml
# sample: 10%                      # run on some of the households: a percent, or how many

# steps:                           # one step: a setting of it, or null to take it out
#   write_trip_matrices: null
```

A project that others start from can add lines to that list: write them in `new.yaml` beside its `project.yaml`, as a project
that extends it would. The starters list their input files and a step this way.

The folder must not exist, or be empty. Its `.gitignore` keeps `inputs/`, `runs/` and `local.yaml` out of Git. `new` also prints
the line to run `choicegraph skills install` for the agents that write specs.

### Hold only what you change

```console
$ choicegraph new my_city --extends mtc
made my_city: extends mtc, and holds only what you change
```

`--extends` in place of `--from` makes a project that reads the starter (or a project folder) each time and holds only your
changes. Its `project.yaml` says `extends: activitysim/mtc`, with the same settings below it as comments.

| | `--from mtc` | `--extends mtc` |
| --- | --- | --- |
| the folder has | every model and its coefficients | only what you change |
| to change a model | edit its files | [`choicegraph copy MODEL`](#copy), then edit its files |
| later fixes to the starter | don't reach it | reach it |
| made for | your own model | a variant of a model, or a survey to [estimate](estimation.md#estimate-a-model) it on |

The README.md of a copy names the version of choicegraph that it began from. To see what a later version changed in the
starter, make a new copy with it and compare the two: `git diff --no-index my_city newer_copy`.

## copy

```console
$ choicegraph copy tour_mode_choice
copied packages/activitysim/models/tour_mode_choice.yaml (also read by school_location, workplace_location, mandatory_tour_scheduling_work and 5 more)
copied packages/activitysim/models/tour_mode_choice.csv (also read by school_location, workplace_location, mandatory_tour_scheduling_work and 5 more)
```

For a project that [extends](concepts/packages.md#extending-another-project) another: copies the files of a step into the
project's own `packages/`, to edit them there: `models/<step>.yaml` and the CSV with
its coefficients. The project then reads its own copy in place of its parent's, for every step that reads the file. The
other files the spec names, such as the spec that draws its sample, stay the parent's; copy one of those by its own name
(`choicegraph copy trip_destination_sample`). A file that is already there is left as it is. Delete the copies to go back
to the parent's. It takes several steps at once, and `--project FOLDER` for a project elsewhere.

Often less will do: `steps:` in project.yaml [changes a step's settings](concepts/packages.md#changing-one-step), and
`coefficients:` [a few coefficients](concepts/packages.md#changing-a-few-coefficients).

## import

```console
$ choicegraph import activitysim CONFIGS_DIR OUT_DIR [--configs-dir MORE ...] [--name NAME]
```

Makes a project folder from an ActivitySim configs folder, and writes `OUT_DIR/import_report.md` with
what it could not convert and why. `OUT_DIR` is a new folder: one that holds files is refused, so an import never writes
over an edit. [Import your ActivitySim configs](import-activitysim.md)
says what becomes what.

## compare

```console
$ choicegraph compare dearer_driving
$ choicegraph compare dearer_driving --base b2
$ choicegraph compare seed7 --anyway
$ choicegraph compare dearer_driving,fast_transit
$ choicegraph compare dearer_driving,fast_transit --segment low_income
```

| | |
| --- | --- |
| `compare dearer_driving` | with `runs/base`, or the run that `run --base` gave it |
| `--base b2` | with `runs/b2`. `--base STUDY/base_000` is a study's own run of the project as it is |
| `compare a,b,c` | [several runs](scenarios.md#several-scenarios-at-once) in one table, a column each |
| `compare STUDY` | a [study](studies.md): its own runs of the project and of its scenarios, each result with its range |
| `--segment low_income` | for a [segment](segments.md) of the project's `segments.yaml` |
| `--models` | what every model chose too, of one run; several runs, a segment and a study have it anyway |
| `--anyway` | also runs of different households or seeds |

With several runs, the command exits with 1 when one of them can't be shown.

Puts a [scenario](scenarios.md#compare-it-with-the-base)'s saved run beside its base run: every summary, the
trip matrix totals, vehicle distance and hours on the roads, and each run's time, peak memory and loop passes.
It writes them as CSV to `runs/NAME/compare/` and prints the totals and the summaries that changed most.
Households that either run skipped are left out of both. It loads no model; it exits with 2 when a run is
missing or did not finish, and when the runs are of different household samples or seeds (`--anyway` compares
those too). A `note:` line names each other thing the runs were told differently, such as an option, a file edited
between the two runs that the scenario does not change itself, or another version of choicegraph.

## compare activitysim

```console
$ choicegraph compare activitysim ASIM_OUTPUT OUT_DIR
$ choicegraph compare activitysim ASIM_OUTPUT OUT_DIR --model stop_frequency
```

Holds a project against a finished ActivitySim 1.6 run. It runs each model of the project from ActivitySim's own tables,
as they stood just before ActivitySim ran that model, with the random numbers ActivitySim drew, and lists every choice
and every column that differs. `ASIM_OUTPUT` is the run's output folder and `OUT_DIR` the project (left out, the one of
this folder). `--model` compares that model alone and prints the utilities of the first choices that differ;
`--base-seed` is the run's `rng_base_seed`, if it had one, and `--inputs-dir` and `--skims-dir` say where the data is, as for [`run`](#run).

The differences go to `differences.csv` and `columns.csv` in `compare-activitysim/`, or in the folder of `--out`. The
command ends with 0 only when nothing is left for you to look into: all that was compared is the same, but for rounding and
faults of ActivitySim's own, which the report counts and names. It ends with 1 for any other difference, for a choice that
others had to make, for a model that the project lacks or that could not run, for a step of your own that changes what
ActivitySim's models left or what a compared model reads, and for steps in another order. It ends with 2 when the two cannot
be compared. The first lines say how many models were not compared, and the end of the report says why, and what is not
known of a run without its `activitysim.log`: a 0 says nothing of those.
[Check that it chooses the same](import-activitysim.md#6-check-that-it-chooses-the-same) says how to run ActivitySim for
it, how to find a difference's cause, and what it does not compare.

## estimate

```console
$ choicegraph estimate modes my_project
$ choicegraph estimate modes my_project --accept
```

Experimental. Fits the coefficients that `estimations/modes/estimation.yaml` names to what a survey's people chose
([estimation](estimation.md)). It writes what each model computes on the survey's tables and a `report.md` to
`runs/modes/estimation/`, and the new values as the scenario `modes_estimated`. `--accept` makes the values of the last fit the
project's own, without fitting again. `--bundle-only` writes the data and fits nothing.

It exits with 1 when the check finds a problem, a model has no chooser it can use or a fit does not settle.
`choicegraph lint my_project --estimation modes` checks the estimation without data.

## list

```console
$ choicegraph list
name            status    started           seconds  peak GB  sample  scenario        seed  disk
base            finished  2026-12-16 09:12  612.0    6.4      50000   -               0     1.8 GB
dearer_driving  finished  2026-12-16 10:30  598.0    6.4      50000   dearer_driving  0     1.8 GB
```

One line per run folder of the project (`runs/*/run.json`). The runs of several seeds, or of a [study](studies.md), are one
line with their count.
A run whose process is gone without writing its end shows as `stopped`. Deleting a run is `rm -r runs/NAME`.

### Finding the project and the run

A command that takes a project (`run`, `lint`, `config`, `graph`, `compile`, `tables`, `schema`, `trace`, `list`)
uses the project this folder is in, the nearest folder at or above it that holds a project.yaml (as git
finds its root), when none is given. A command that takes a run (`explain`, `status`, `run --from`) takes a
folder or a name: a path that exists wins, else `runs/NAME` of that project. So
`choicegraph explain base tour_mode_choice`, `choicegraph status` (the run `base`) and
`choicegraph run --from base --name base2` work from inside the project. One run of several seeds is `base/seed_3`, and one of
a study `fares_and_fuel/base_007`.

## status

```console
$ choicegraph status runs/base
runs/base: 2 of 3 steps stale against /work/city
  tour_mode      spec changed: tour_mode.yaml
  accessibility  after tour_mode
```

Says which steps of a saved run an edit made stale (`choicegraph status base` does the same). A run records a hash of the files each step
read, of its settings and of what is declared of the columns it read; status works them out again, loads no data, and
lists a step when they changed or a step it depends on is stale (the arrows of [`graph`](#graph)):

| An edit to | makes stale |
|---|---|
| a step's spec, a CSV or another spec that it names (coefficients, probabilities, alternatives, logsums, a sample), its Python, its settings | the step, and what depends on it |
| a constant | the steps that read it: by name, in their Python, or in the formula of a derived column |
| what a table declares, in the `entities.yaml` or `package.yaml` of any package: a derived column's formula, a link, a `draw:` | the steps of any package that read it, and a step with a `prepare: python:` function, which counts as reading every table |
| `run:`, to add a package | each of its steps (`new step`), and the steps that read a whole table to which it adds a column. A run of `--packages` is compared with those packages alone, and the steps that only another flow runs are left out |
| a column's unit, limits or description, a table's `checks:`, a comment in `entities.yaml` | nothing: they change no result |
| project.yaml's `seed:`, `method:`, `sample:`, `options:`, `skip_failed_households:`, `inputs:`, `skims:`, or the Python that reads the data | every step, unless the command gave the seed or the option |
| the input data, the skims, `summaries.yaml` | nothing: status does not look at them |
| choicegraph itself | nothing: status names the version that made the run when it is another |

Nothing says which columns a [`prepare: python:`](models/prepare.md#the-prepare-block) function reads, so an edit to
what any table declares, or to a constant in a formula there, makes its step stale, and so does a stale step before it that
writes anything (a column, a model's choices, a published measure). The same goes for a step whose code runs
[the models of other steps](models/steps.md#steps-that-use-other-models) (`step.sandbox()`, `step.other_step()`,
`activitysim.disaggregate_accessibility`). An edit to the files of those models makes that step stale too: of the models
that the code names there (`sandbox.model("workplace_location")`), itself, by a constant or a loop, or from its `with:`, and
of every model when it does not say which, as with `f"{purpose}_location"`.

A stale step in a loop makes the whole loop stale, and a run order that differs from the saved one makes every step
from the first difference stale. Of a run that failed or was stopped, its latest checkpoint is compared, and the steps that it did not get to are
stale (`did not run`); without a checkpoint there is nothing to compare. A run that choicegraph 0.2.0 saved has a
hash of each `entities.yaml`, and not what each step read of it. After any edit to one, status lists every step of that
package and every step that reads a table the file declares. Of a step that runs the models of other steps it has the
step's own files, and those of each model whose own step ran too. What a run has no record of, such as the constants that
the Python of a step reads or a model whose own step had not run yet in a run of 0.2.0, status names as `not checked`, and it says
`no edit found` in place of `up to date`. A run that `--from` carries on from a checkpoint of 0.2.0 has that for the steps before it too:
status calls what their tables declare `not checked`, unless nothing was edited in between.
It exits with 1 when anything is stale, and `--json` prints the list (a step is `activitysim.tour_mode_choice`). The project defaults to the
one the run was made from; pass another folder after the run to compare against it. The flow and the scenario are the run's own too;
`--flow NAME` and `--scenario NAME` compare it with another.

A finished run also holds `graph.html`, the [interactive graph page](#the-interactive-page) of the project it ran.

## trace

```console
$ choicegraph trace tours.tour_mode examples/mtc_small
```

Says where a column comes from and which steps use it: the steps that write it and the steps that
read it, in run order, from what each step declares it reads and writes. No data is loaded. A step
that adds rows to a table or reads all of it, and does not name the column too, is marked "(the whole
table)", one that reads a derived column worked out from it "(through households.income_group)", and a step in a loop says so. A model writes its choices to the chooser table's column of its name. A column that no table declares and no step
names is refused with the nearest names. `--json` prints the lists.
`--packages a,b` looks at these packages only.
In the [interactive page](#the-interactive-page), `graph.html#trace=tours.tour_mode` opens on the
column's table.

## graph

```console
$ choicegraph graph examples/mtc_small
$ choicegraph graph examples/mtc_small -o mtc_small.html
$ choicegraph graph examples/mtc_small -o mtc_small.svg
$ choicegraph graph examples/mtc_small --packages activitysim -o activitysim.svg
$ choicegraph graph examples/mtc_small --io -o mtc_small-io.svg
```

Without `-o` (`--out`) it prints Mermaid text. With it, the format follows the file's extension, or `--format`: `.html` is an
interactive page to explore, `.svg` a picture, and `.dot`, `.json`, `.mmd` and `.md` work too. No format needs Graphviz or a
network: the SVG layout is built in, and the HTML page carries all it needs.

### The interactive page

`-o page.html` writes one file, about 240 KB, that opens in any browser.
<a href="graphs/mtc-loop.html">Open the one for <code>examples/mtc_small</code></a>. The [Graph tab](ui.md#the-graph) of
`choicegraph ui` has the same drawing, always up to date, and opens a step to edit it.

![the graph of the MTC example with the households table picked: the steps that write it in blue, the steps that only read it in orange](ui-graph-table.png)

Every step stands on the page by name. Each card is a [stage](models/steps.md#stages); read down the columns for the order they
run in. The colour before a step is the table that it writes.

| to | do |
|---|---|
| see what feeds a step (blue) and what it feeds (orange) | click it; the panel names the columns, and each name there is a link |
| see everything it depends on and everything it changes | **All the way** adds the steps linked through others, with a dashed line around them |
| see which steps write a table and which only read it | click the table above the drawing |
| find a step or a table | type its name in the search box |

↻ marks the stages that a [loop](models/loops.md) repeats, and a line above the drawing says what the next pass reads from the one
before. A dashed wire is such a step back in the run order. What a `prepare: python:` function reads besides the columns it is given
has no wire.

### Reading the SVG

The SVG is for projects of a few steps; a project of dozens of steps, such as the MTC example, is
easier to read in the interactive page. Left to right: inputs (skims, published measures), one lane per package with its
steps numbered in run order, then the entities with link arcs between them.

| box | is |
|---|---|
| blue, rounded | a choice model |
| grey | a Python step |
| amber | an entity |
| purple | a measure one package publishes for others |
| light grey | skims |

| arrow | means |
|---|---|
| dark grey | next step in the run order |
| amber | a link between entities |
| purple | publishes or reads a measure |
| blue (`--io`) | the model's chooser |
| orange (`--io`) | where the alternatives come from |
| green (`--io`) | what a step writes: a link, a column or new rows |
| slate (`--io`) | a table a python step reads (`reads:`) |

With `--packages`, the graph shows the packages named, and with `--flow NAME` another flow of `run:` than the first.

## compile

```console
$ choicegraph compile .
my_region: 29 kernels and 5 helpers to build
  school_location: compiled in 1.2 s
  mandatory_tour_scheduling_work: compiled in 1.1 s
  sample_rows: compiled in 0.9 s
  ...
  trip_mode_out, trip_mode_back, trip_mode_choice: compiled in 27.7 s
34 of 34 kernels compiled in 56.3 s, kept in ~/.cache/choicegraph; a run on this machine now loads them (a new CPU model compiles them again)
```

Builds, before a run, every compiled [kernel](models/spec.md) the project's models use. It reads the specs and
loads no data. The first call of a kernel compiles it, about 40 s and 0.7 GB for the mode choice of a large
region, so a run on a cold cache pays that inside its first steps, and so would each of several scenarios
started together.

- **What it builds.** The kernel of every model whose logsum has a plan, and the few small helper kernels every
  run shares (skim lookups, draws of choices and of zone samples). Models whose specs give one source share a kernel.
- **How.** In separate processes at once: `--processes N`, default 4 or the number of cores if fewer.
  `--cores N` caps the processes and their threads at N.
- **The skim store first.** `compile` builds the skim store if it is not built yet, as a run does, because a
  kernel is built for the types of the skims a run reads and a store keeps them as small codes. With no store
  and nothing to build it from, it stops and says so.
- **Where they go.** The [cache folder](performance.md#compiled-kernels), so the runs that follow load them in a fraction of a
  second: the first run of the MTC project takes as long as the second.
- **After a spec edit.** Run it again to see the compile cost of the edit once, up front. A kernel already in
  the cache is reported as such.
- **For which run.** `--flow`, `--option`, `--sample`, `--inputs-dir` and `--skims-dir`, as for [`run`](#run), when the runs that follow have them;
  `--packages a,b` builds the kernels of these packages only.
- **Models with no plan.** Each is listed with the reason, and a run computes its utilities in NumPy. `--list`
  says what there is and compiles nothing.

`run` does this itself before its steps (`--no-compile` skips it). It compiles the kernels the cache lacks, in
separate processes at once, while it loads the data, and starts its steps when they are done. A skim store not
built yet is built first, because a kernel compiles for the types of its skims.

- When the cache holds them all, no process starts, and it adds about two seconds to a run of two minutes.
- Compiling in advance, in parallel, takes about a third of the time of compiling each kernel inside the first
  step that needs it (MTC's 29 kernels: 47 s on 4 cores, against about 150 s).
- With `--no-compile`, a run says when a kernel compiles inside it, in one line with the model and the seconds,
  so a cold cache on a new machine is not taken for a slow model.
- Scenarios started together on a cold cache take a lock on a file beside the kernel's source, so each kernel
  compiles once, in the first of them, and the others wait for it and load it.

## run

On a terminal, a run draws one screen and keeps it up to date:

```{literalinclude} mtc_loop_output/run-screen.txt
:language: console
```

The table of the steps goes to `run.log` in the run's folder. In a file or a pipe (`choicegraph run PROJECT | tee out.txt`),
and with `--verbose`, which keeps the colours, a run in one piece prints that table instead:

```{literalinclude} mtc_loop_output/run-table.txt
:language: console
:class: cg-tall
```

| option | meaning |
|---|---|
| `--memory GB` | the memory the run may use, of its own: `16`, `16GB` or a percent of the machine's, `80%` (the skims, which every process shares, are not counted). choicegraph picks how many blocks of households to run, and how many at once, to stay under it. Default: `memory:` in [local.yaml](#local-yaml), else the memory available at the start less 10% of the machine's. [Which option when](workers-memory-chunks.md) |
| `--packages a,b` | run a subset of packages |
| `--flow NAME` | run another flow of `run:` than the first; the run is then named after the flow unless `--name` is given |
| `--scenario NAME`, `--scenario FILE.yaml` or `--scenario a,b` | run the project with [`scenarios/NAME.yaml`](scenarios.md) applied, saved to `runs/NAME`, or with [a scenario file elsewhere](scenarios.md#a-file-that-is-not-in-scenarios). Several names run each in a process of its own, as many [at once](scenarios.md#memory-and-time) as fit the memory; one that fails is reported and the others still run. A loop starts from the base run's final road times when `runs/base` finished with the same seed, flow, packages, mode and options |
| `--seeds N` | run the project, or each scenario, with N seeds: the project's `seed:` and the ones after it, saved to `runs/NAME/seed_K/`. `compare` then gives [the range of each change](scenarios.md#is-the-change-real-or-chance) |
| `--seed K` | the seed of the random draws, instead of project.yaml's |
| `--at-once N` | with `--seeds` or several scenarios: how many run at the same time (default: as many as fit the memory and the cores) |
| `--base RUN` | the base run whose final road times and shadow prices a scenario starts from, [instead of `runs/base`](scenarios.md#memory-and-time): a run's name or its folder. `compare` then puts the scenario beside that run |
| `--cold` | start a scenario's loop from the project's own skims and its shadow prices afresh, as the base run did |
| `--mode micro` or `--mode fractional` | individuals, or weighted segments (a step with `as:`, `link:` or `sequence:`, and some kinds, need one choice for each row: a fractional run says which steps do, and doesn't start) |
| `--sample 1000` | the households the run uses: a number or a percent of them at random, ids (`"[12, 15]"`), a CSV or Parquet file of ids, or `all`. Default: [`sample:`](models/inputs.md#run-on-a-sample) in project.yaml, else all |
| `--inputs-dir FOLDER` | the folder of the input files, instead of the project's `inputs/` |
| `--skims-dir FOLDER` | the folder of the skim stores, instead of the inputs folder |
| `--option name=value` | an option of the project's own, repeatable: a name under `options:` in project.yaml, one in braces in its `inputs:`, or an argument of its `data:` function. Any other name is an error that names the closest one, and nothing is run. A value that is a number is read as one; `007` and `2020_10` stay as they are typed, for the name of a file. `--option save.reasons=1%` sets whose reasons are kept for this run (`all`, `none`, a percent, or `"{households: [1001]}"`; none by default) |
| `--name NAME` | the run's name: it is saved to `PROJECT/runs/NAME` (default `base`; letters, digits, `-`, `_`, `.`). A rerun under the same name replaces that run once it finishes: until then the old one is `runs/NAME.before`, it goes back in place if the new run stops before its first step (a mistyped option), and it stays there if the new run fails later. Another name keeps both. Only a folder that holds a `run.json` is ever replaced, and a run still being written is refused. A name does not end in `.before` |
| `--out folder` | save the run to exactly this folder instead of `PROJECT/runs/NAME` (the same replace rule applies). It saves the world and the choice log for `explain` and later queries (unless [`save: {state: false}`](concepts/packages.md#what-a-run-keeps)), and the tables the run's [`write_tables`](extensions/activitysim/final-tables.md) step writes; skim versions a run writes go here too |
| `--no-save` | keep nothing: the choice log, skim versions and matrices go to a temporary folder that is removed when the run ends, so nothing is left in `runs/` |
| `--until STEP` | stop before the step and save a checkpoint to the run's folder ([carrying on](models/call.md#carrying-on-from-a-checkpoint)) |
| `--checkpoint all` or `--checkpoint a,b` | save a checkpoint to the run's `state/checkpoints/` folder after every step, or after the steps named (one that the run does not have is refused), as the run goes (`save: {checkpoints: all}` in `project.yaml` sets it for every run; default none) |
| `--checkpoint-keep latest` | keep only the newest checkpoint folder |
| `--resume-after STEP` | with `--from` a run's folder: carry on from the checkpoint made after that step (default: the latest checkpoint before the first step [`status`](#status) calls stale) |
| `--from folder` | carry on from a checkpoint, through the rest of the run; leave the project out, the checkpoint knows it. `--name` (or `--out`) is required and names the new run, which is written beside the old one: the checkpoint's own run is left as it was, and giving its name is refused (`run --from runs/base --name base2`). From a run's folder with no `--resume-after` it runs `status` first, starts at the latest checkpoint before the first stale step, and does nothing when no step is stale; it stops when no checkpoint is early enough (make them with `--checkpoint all`). Refused when a file, a setting or a constant changed that a step of the checkpoint ran with |
| `--heartbeat SECONDS` | in a run in blocks, how often (default `heartbeat:` in local.yaml, else 120; 0: never) the run says how far it is: the blocks done, and the step and the chunk each running block is in. [What a run in blocks prints](workers-memory-chunks.md#what-a-run-in-blocks-prints-verbose-heartbeat) |
| `--verbose` | print what otherwise only goes to `run.log`: a line for every step of every block, what the project replaces of the extensions, and the plan of the phases. On a terminal, lines take the place of the screen |
| `--cores N` | the cores the whole run may use, threads and processes (default: `cores:` in local.yaml, else every core the machine has for the command: on Linux, those that `taskset`, a batch scheduler or a container's set of cores, `docker run --cpuset-cpus`, holds it to). A container's limit on processor time, `docker run --cpus 2` or a CPU limit in Kubernetes, is not seen: give `--cores 2` there. Every thread pool (Numba, BLAS, OpenMP, Polars) and every count of processes (`--workers`, blocks at once, the shared phase, kernel compiling) is held to N, so `--cores 1` is one process on one thread, on macOS too, which cannot pin cores. `--workers` above N is cut to N with a note, and each of W workers gets N//W threads. The command starts itself again once with the pools sized (about a second). [Which option when](workers-memory-chunks.md#cores-cores) |
| `--workers N` | run N blocks of households at the same time, in blocks even when one piece would fit (a number, or `auto`: what the memory budget picks). The choices are the same as in one piece. The steps where households meet (the shared phase) run on N processes too when shadow prices are the only place they meet; with `shadow_pricing:` on a choice among entities or for choosers of no household (firms), or `with: pnr`, they run on one. Not with `--from`, `--until` or `--checkpoint`. [Which option when](workers-memory-chunks.md) |
| `--blocks B` | the number of blocks of households, instead of the one `--workers` or `--memory` picks. Each block loads its share, runs to the end, saves its own files and leaves, after the steps where households meet (shadow pricing, lot capacity) and the steps that touch no household table have run once on everyone. The peak memory is set by the size of a block, not of the region; the choices are the same as in one piece. Without `--workers` one block runs at a time (or as many as `--memory` allows). A [demand and supply loop](models/loops.md) runs the shared and blocks phases again in every pass. [Which option when](workers-memory-chunks.md) |
| `--option kernels=require` | a model that is asked for a compiled kernel and has none stops the run with an error naming the model and why, instead of falling back to NumPy; for tests and benchmarks |
| `--option save.state=false` | keep the results only, to save disk: once the run has finished, `state/` goes but for the shadow prices ([what a run keeps](concepts/packages.md#what-a-run-keeps)) |
| `-q`, `--quiet` | no row per step, only the start and the result |
| `--no-compile` | do not compile the kernels the cache lacks before the steps start; they compile when a step first needs them. For tests and quick runs on small data. Not with `--from`, which never compiles ahead |

The run's folder (`runs/NAME`, or `--out`) holds `run.json`, `run.log` (what the run printed, every step of every block, and the traceback when it failed), `progress.jsonl` (a JSON line as each step starts and ends, written while the run goes, for programs that follow it: `core/reporting/progress.py` lists the fields), the world, the choice log and each package's
[summaries](models/summaries.md), in two folders by who reads them (a few folders are shown collapsed):

```{literalinclude} mtc_loop_output/run-folder.txt
:language: text
:class: cg-tall
```

`outputs/` holds the files you open in other tools and is always kept: a folder for each package that writes some (`outputs/activitysim/` has the final tables, the trip matrices and `summaries/`; `outputs/aequilibrae/` has the road assignment), then the loop's record (`loop.parquet`) and the skipped households at its top. `state/` holds what choicegraph reads back (the world, the choice log, the loop's skim versions, shadow prices and checkpoints): `explain`, `Project.load`, `cg.model` and `--from` need it, and deleting it leaves every result.

`config/` is a copy of what the run was made from: `project.yaml`, `constants.yaml` (the constants resolved over the projects it extends), the input adapter, the project's own `packages/`, and the files outside them that a spec names, such as a `probabilities:` table in `inputs/` (not `local.yaml`, whose options are in `run.json`, and not extensions that ship with choicegraph, whose version `run.json` records). `Project.load(run)`, `explain` and `cg.model` read the specs and coefficients from it, so editing the project later never changes what an old run says, and a run folder that is zipped and moved still opens: outputs and config always, `explain` when `state/` is included, `cg.model` when the skim store is reachable (`choicegraph.load(run, project=PATH)` names the project folder the inputs are read from when run.json's is not there). A checkpoint has no `config/`: it is read against the live project, which is how `--from` notices an edit.

`run.json` is written when the run starts (`status: running`, the process and the time) and again when it ends:
`finished`, `failed` (with the message) or `stopped` (Ctrl-C), with the time it took, its peak memory, the seed,
choicegraph's version and the project's git commit. `finished` is written last, when every file is there, so a run
that was killed never says so. The project and the skim versions the run wrote are recorded
relative to the run's folder, so a run folder can be moved and opened from anywhere.

To keep a run on another disk, make `runs/NAME` a link to a folder there: a rerun keeps the link, and the run it replaces waits
beside that folder. Machines or containers may share `runs/`:

| In `runs/NAME` there is | a run of that name |
| --- | --- |
| a run that ended, or one of this machine that was killed | replaces it |
| a run of this machine that still goes | is refused |
| an unfinished run of another machine | is refused, as nobody can say here whether it still goes: wait for it, or remove the folder |

A run looks before each step whether the folder is still its own. When another run took it, it stops, and leaves the other alone.

A run that fails says where on stderr, and exits with 1: the step, the block or phase it ran in, and the line of the project's own Python
when there is one. `run.json` has the same message, and the whole traceback is at the end of `run.log` (printed instead with `--no-save`):

```console
FAILED in block 1, step 28 of 46: activitysim.cost_per_mile
  packages/activitysim/mine.py, line 2, in cost_per_mile
    return households.select("household_id", cost_per_mile=households["no_such_column"])
  ColumnNotFoundError: "no_such_column" not found
full traceback: runs/base/run.log
```

Each step prints one row when it ends: the time of day, its number in the package, how long
it took, the choice rows it logged, the memory held, and `engine`: what computed the
step's sub-models, `kernel` (compiled), `numpy` or `mixed`, and empty for a step that
computes none. `chunks` is how many chunks of rows the step worked through
([`chunk_mb`](workers-memory-chunks.md#chunks-chunk_mb)), blank when it took all its rows at once. A step that is still
going after 10 seconds prints `running`, and the chunk it is in. In a [loop](models/loops.md), each pass has a heading and ends
with how far demand moved.

- `memory` is the run's own. It leaves out the parts of files that are in memory, which are
  mostly [skims](skims.md) that runs on one machine share, so it is close to what each
  further run adds.
- `peak` is the most that `memory` has been so far, also between two rows.
- On Windows both are the memory the run has asked for ("Commit size" in Task Manager), which is more than it
  uses. On macOS both can be several times too high, because the system keeps memory that the run has freed and
  still counts it. Start the run with `MallocLargeCache=0` in front to see what it really uses.
- `steps.csv` also has `kernel_pairs` and `numpy_pairs`, the rows each engine computed (NumPy
  computes utilities for steps under 4,096 pairs on purpose), and `kernel_note`, why a kernel was refused,
  as `model: reason`. `numpy` with a note means a model fell back; without a note, it was
  too small to need a kernel. A blank `engine` means the step computes no utilities.

The same rows go to the run's `steps.csv`, `-q` or not, so you can compare time and
memory between scenarios:

```{literalinclude} mtc_loop_output/steps.txt
:language: text
```

A project that Python opened and runs (`project.simulate()`) prints nothing by default. To see the same rows, turn
on Python's logging first (`project.progress.frame()` holds them as a table either way):

```python
import logging

logging.basicConfig(level=logging.INFO, format="%(message)s")
```

`run` lints first and runs nothing if lint finds a problem. It writes each step's
choices to disk as it goes, so memory holds one step's choices at a time (see
[the choice log](concepts/choice-log.md#on-disk)).

## calibrate

```console
$ choicegraph lint . --calibration work_modes      # what it will do, with no data loaded
$ choicegraph calibrate work_modes                 # calibrations/work_modes/calibration.yaml of the project here
$ choicegraph calibrate work_modes --accept        # make what it found the project's own
```

Moves the coefficients a calibration file names until its [targets](calibration.md#targets) are met, and keeps the
result as the [scenario](scenarios.md) of the calibration's name. [Calibration](calibration.md) is the guide.

| Option | What it does |
| --- | --- |
| `--sample`, `--inputs-dir`, `--skims-dir`, `--option` | as for [`run`](#run), for the passes and the saved run |
| `--passes N` | reruns at most (the file's `passes:`, or 6) |
| `--resume` | carry on from the last pass of this calibration, when it was stopped, failed or used up its passes ([how](calibration.md#carry-on-a-calibration-that-stopped)). `--passes` counts the ones done too, and the options of the run are the ones it had |
| `--name RUN` | the saved run's name, when it is not the calibration's (`runs/<name>`) |
| `--cores N` | the most cores to use |
| `--accept` | run nothing: write the moved cells into the project's own coefficients CSV, or, when the CSV is a parent's or an extension's, the moved rows into `coefficients/<model>.csv`, which `coefficients:` in `project.yaml` then names. A value that `coefficients:` gives already changes there. The scenario is deleted. Refused when a cell no longer holds the value the calibration started from |

The saved run is a full run with the best pass's shifts. Its `calibration/` folder has the report
([what it holds](calibration.md#4-look-at-what-it-did)).

## study

```console
$ choicegraph study
$ choicegraph study fares_and_fuel --plan
$ choicegraph study fares_and_fuel
```

Runs `studies/NAME.yaml`: the project as it is, then once with every draw of the numbers that the file says are uncertain,
and the same for its scenarios. It prints the range of the main results and the input that moves each most, and writes every
result to `runs/NAME/`. [Studies](studies.md) says how to write the file and read the results. Without a name it lists the
project's studies.

| option | meaning |
|---|---|
| `--plan` | check the study and say what it would run; run nothing |
| `--runs N` | how many draws, instead of the file's `runs:`. A higher number adds runs to those that are there |
| `--again` | make every run again: needed once the project or a range has changed |
| `--at-once N` | how many runs go at the same time (default: as many as fit the memory and the cores) |
| `--memory GB` | the memory all its runs may use together |
| `--flow NAME`, `--sample 1000`, `--inputs-dir`, `--skims-dir`, `--option name=value`, `--cores N` | as for [`run`](#run), for every run |

It exits with 1 when a run failed. The same command then tries that run again, and makes any run that is missing.

## local.yaml

A file at the project root that is not in Git and holds this machine's settings. Every key may be left out:

```yaml
inputs_dir: ~/data/mtc     # the folder of the input files, instead of the project's inputs/
skims_dir: /fast/mtc_skims # the folder of the skim stores, one for every checkout of this region
runs_dir: /bigdisk/mtc_runs # the folder of the runs, instead of the project's runs/

memory: 16                 # GB a run may use, or a percent of the machine's: 80%
cores: 8                   # the most cores a run may use
chunk_mb: 256              # the memory each model step works in, in MB
heartbeat: 120             # seconds between the lines a run in blocks says how far it is

sample: 1000               # the households a run uses here
options: {firms: 200}      # the project's own options
```

The first three say where things are, the next four [how a run uses the machine](workers-memory-chunks.md). None of
these seven changes a choice, so this file is their only place: `memory:` in project.yaml is an error that says so.
Nothing else is allowed, because a seed, a package or a method
changes the results and belongs in project.yaml. An option that project.yaml does not have is an
error that names the closest one. The order is project.yaml, then local.yaml, then the command's own flags.
`lint` and `run` print what local.yaml sets, and run.json records where each option came from
(`option_sources`).

## explain

Says why choosers chose what they chose. [Explain a choice](explain.md) shows each answer with pictures.

```{raw} html
:file: mtc_loop_output/explain-tour.html
```

`--shares` gives the shares alone, one row for every option chosen:

```{raw} html
:file: mtc_loop_output/explain-shares.html
```

| option | meaning |
|---|---|
| `--where name=value` | a filter on the log, the chosen option's attributes, or an entity the choosers link to (`household=165`), repeatable |
| `--top` | how many reasons to name for and against (default 3) |
| `--detail` | a table of every part of the utility, beside the best rivals, in place of sentences |
| `--what-if` | what would have changed the choices: each part of the utility by itself, counting for nothing, half or double |
| `--what-if part=times` | the choices when a part counts so many times as much, e.g. `parking=2`, or `fare=0` for nothing; repeat it to change several at once |
| `--shares` | weighted shares by option instead of reasons, one row for every option chosen |
| `--analytic` | with `--shares`: the shares the model's probabilities give, next to the shares the run drew, and their `z` (see below) |
| `--by column` | with `--analytic`: group by a column of the chooser table, also one that the model does not read, repeatable |

Whether the draws agree with the probabilities is `--shares --analytic`, which computes utilities for the
model again on the tables the run saved ([calling one model](models/call.md#checking-a-run))
and compares, by group (`--by` names a chooser column; the first rows of its table):

```{raw} html
:file: mtc_loop_output/explain-analytic.html
```

`z` is the difference in shares over the spread chance alone gives a run that draws one
choice per chooser. Beyond about 3 in many rows is something to look at. A fractional run
has `z` 0, as it logs the probabilities themselves. `--where` does not go with it: the
comparison covers every chooser the run logged, and `--by` makes the groups.

A model the run does not have, a filter that does not apply, or a key that made no choice is an error: `explain`
says what it can use (the run's models, or the filters) and exits with 2. See
[Explain a choice](explain.md) for how to read the reasons.

## coefficients

```{literalinclude} _generated/showcase/coefficients.txt
:language: console
```

For a parameter that the spec reads as `p.name[..., alt]`, one row per value of its
other keys that the CSV names (`*` is any other value) and one column per
alternative, each cell the value the model uses; a blank is a term that does not
enter. Other parameters print their CSV rows. Give no names to print every
parameter.

## spec show

```console
$ choicegraph spec show mode.yaml
mode terms (the coefficient's value; blank: the term does not enter):
┌─────────────────┬──────┬───────┐
│ term            ┆ car  ┆ bus   │
╞═════════════════╪══════╪═══════╡
│ p.asc[alt]      ┆      ┆ -0.4  │
│ p.b_time * time ┆ -0.1 ┆ -0.1  │
└─────────────────┴──────┴───────┘
mode attributes (a blank reads as 0):
┌─────────────┬──────────────┬──────────────┐
│ alternative ┆ time         ┆ cost         │
╞═════════════╪══════════════╪══════════════╡
│ car         ┆ od.car_time  ┆ od.car_cost  │
│ bus         ┆ od.bus_ivt   ┆ od.bus_fare  │
└─────────────┴──────────────┴──────────────┘
```

The first grid has one row per term of [`utilities:`](models/spec.md#utilities)
and one column per alternative: the values of the coefficients the term reads there,
`by ...` for one that varies with data, `1` for a term with no coefficient, and a
blank where the term does not enter. The second has one column per name in the
spec's [`attributes:`](models/spec.md#attributes), with the loop variable filled
in. `--width N` sets how many characters of each term or expression are printed.

## tables

```console
$ choicegraph tables examples/mtc_small --out tables.md
```

Writes a Markdown section for each table, from what
[`entities.yaml` says each column holds](concepts/entities.md#what-a-column-holds): type,
unit, range or codes, whether it may be missing and what it means, then its links, derived
columns and checks. A last column marks the columns and links an input must fill, with the step
that reads each first. Without `--out` the text goes to the terminal. `--packages a,b` describes the tables of these packages.

## schema

```console
$ choicegraph schema examples/mtc_small --vscode
wrote 14 schemas to examples/mtc_small/.choicegraph/schemas
set yaml.schemas in examples/mtc_small/.vscode/settings.json
```

Writes a JSON Schema for each kind of YAML file into `.choicegraph/schemas/` (or
`--out FOLDER`): `project.yaml`, `local.yaml`, `package.yaml`, `entities.yaml`,
`summaries.yaml`, `constants.yaml`, `segments.yaml`, `scenarios/*.yaml`, `studies/*.yaml`, model specs, an extension's `models.yaml`,
`calibration.yaml` for a [calibration](calibration.md), and for [estimation](estimation.md) `estimation.yaml` and
`<spec>.parameters.yaml`. With `--vscode` it also adds the files to VS Code's
`yaml.schemas` setting (for the YAML extension), keeping the settings already there;
without it, it prints the setting to paste. VS Code then flags unknown keys and wrong
shapes as you type, completes key names, and shows each key's description on hover.
Model specs are matched as any YAML under a `models/` folder, but for the few files there that are no spec, such as
`<spec>.parameters.yaml`.

The schemas come from `choicegraph/schema.py`, which `lint` and the loaders check with too, so run
the command again after upgrading choicegraph. A schema checks the shape of a file:
which keys a block takes and whether a value is a name, a list or a mapping. The
loaders still check the rest, such as expressions and alternative names.

## skills

```console
$ choicegraph skills install my_city
$ choicegraph skills install --user
$ choicegraph skills list my_city
```

Copies the [agent skills](agent-skills.md) this version of choicegraph ships into a folder an agent reads them from: `choicegraph-projects`
(set up and run a project), `choicegraph-specs` (write or change a model), `choicegraph-own-step` (add a step, a summary
or a kind of your own) and `choicegraph-import-activitysim` (bring ActivitySim configs over). The folder is `.claude/skills` of the project given (default: the
current folder), of your user (`--user`), or any folder (`--dir DIR`). Each copy is stamped in its SKILL.md
with the version that wrote it, and replaces an older copy of the same name; other skills in the folder stay.

`lint` and `run` read the stamp of a project's skills and print one warning line when it is another version's:
the skills describe that version's commands and files. The run still goes; run `choicegraph skills install`
again after an upgrade. `skills list` shows which skills the folder holds, and at which version.

A link in the folder to the package's own skills (as this repository has) is not replaced: install refuses it.

## Planned commands

:::{note}
**Planned:**

- `choicegraph check`: everything `lint` checks, plus input files against
  `inputs:`, constants and scenarios; runs no model.
:::
