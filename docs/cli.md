# Command line

**Every `choicegraph` command, with its options.** You use `check`, `run` and `explain` most. `choicegraph COMMAND --help`
prints the same options.

**Coming from ActivitySim:** `choicegraph run` takes the place of `activitysim run`, and `choicegraph new` that of
`activitysim create`. [The other names](activitysim-users.md#running) are side by side on a page of their own.

| on other pages | what it holds |
|---|---|
| [What a run writes](run-output.md) | the run's folder, the time and memory of each step, a run that fails, and how to keep less |
| [The app](ui.md) | everything about `choicegraph ui` |
| [Work with AI](ai.md) | how to connect `choicegraph mcp`, what to ask, and what the AI sees |

| command | reads | does |
|---|---|---|
| [`check`](#check) | YAML only | checks declarations, models, links and measures; loads no data |
| [`config`](#config) | YAML only | prints what project.yaml resolves to and which file each value came from |
| [`graph`](#graph) | YAML only | draws the model system |
| [`ui`](ui.md) | YAML only | opens the project in your browser: read and edit models, run them and compare the results |
| [`run`](#run) | everything | checks, then runs the project in its run order |
| [`study`](#study) | everything | runs the project many times with uncertain numbers drawn, and says how far its results can move and why |
| [`find`](#find) | everything | runs the project until a result is what you want, and gives the value of one number at which it is |
| [`new`](#new) | a starter | makes a project folder with every file of a starter, yours to change |
| [`fetch`](#fetch) | YAML only | downloads the data files that the project lacks, and compares their checksums |
| [`copy`](#copy) | YAML only | in a project that extends another, brings one model's files into it, to edit there |
| [`promote`](#promote) | the YAML and the skim names | makes a scenario the project, and what the project was a scenario |
| [`import`](#import) | another tool's configs | turns an ActivitySim configs folder into a project |
| [`list`](#list) | each run's run.json | lists the project's saved runs |
| [`prune`](#prune) | the runs | frees disk, only what you ask for |
| [`status`](#status) | a saved run and the YAML | says which steps of a saved run an edit made stale |
| [`validate`](#validate) | the saved base run | compares it with data that no calibration or estimation used |
| [`compare`](#compare) | saved runs | puts the results of scenarios beside their base run's |
| [`compare activitysim`](#compare-activitysim) | a finished ActivitySim run | lists the choices that differ from ActivitySim's, model by model |
| [`calibrate`](#calibrate) | everything | moves coefficients until the summaries you name meet their targets |
| [`estimate`](#estimate) | a survey project | fits the models' coefficients to what its people chose |
| [`trace`](#trace) | YAML only | says where a column comes from and which steps use it |
| [`compile`](#compile) | YAML and the skims | builds the kernels the project's models need, so that runs start warm |
| [`tune`](#tune) | the project's data | finds how many blocks of households to run at once on this computer, and saves it in local.yaml |
| [`benchmark`](#benchmark) | the project's data | times whole runs on this computer: the time and the memory a run takes |
| [`explain`](#explain) | a saved run | says why choosers chose what they chose |
| [`coefficients`](#coefficients) | one spec and its CSV | prints coefficients by key and alternative |
| [`spec show`](#spec-show) | one spec | prints the joined terms and attributes |
| [`tables`](#tables) | YAML only | describes every table: its columns, units, ranges, codes and links |
| [`schema`](#schema) | nothing | writes JSON Schemas so editors check and complete the YAML |
| [`skills`](#skills) | nothing | puts the agent skills choicegraph ships into a folder an AI agent reads |
| [`mcp`](#mcp) | everything | lets an AI assistant on this computer read totals, write scenarios and run them |

```{raw} html
:file: _generated/showcase/workflow.html
```


## Every command

`choicegraph --version` prints the installed version. `python -m choicegraph` works the same when the command isn't on
your path. A flag is written in full: `--sample`, not `--samp`.

A script can tell how a command ended from its exit code. Errors go to stderr, and what a command was asked for to stdout.

| exit code | the command |
|---|---|
| 0 | did what it was asked |
| 1 | started a run that failed, or found something: a problem (`check`), a stale step (`status`), a kernel that does not compile (`compile`), a difference to look into (`compare activitysim`) |
| 2 | was refused, and nothing was done: a misspelt name or flag, options that do not go together, a project with problems |
| 130 | was stopped with Ctrl-C |
| 141 | stopped as nothing read its output any more, such as `choicegraph list \| head -3` |

These flags mean the same in every command that takes them:

| flag | meaning |
|---|---|
| `--packages a,b` | only these packages |
| `--flow NAME` | another [flow of `run:`](concepts/packages.md#the-order-of-the-run) than the first |
| `--scenario NAME` | with [`scenarios/NAME.yaml`](scenarios.md) applied, or [a scenario file elsewhere](scenarios.md#a-file-that-is-not-in-scenarios) |
| `--sample 1000` | the households to use: a number or a percent of them at random, ids (`"[12, 15]"`), a CSV or Parquet file of ids, or `all`. Default: [`sample:`](models/inputs.md#run-on-a-sample), else all |
| `--inputs-dir FOLDER` | the folder of the input files, instead of the project's `inputs/` |
| `--skims-dir FOLDER` | the folder of the skim stores, instead of the inputs folder |
| `--option name=value` | an [option of the project's own](#the-project-s-own-options), repeatable |
| `--cores N` | the most cores to use, threads and processes together. Default: `cores:` in [local.yaml](#local-yaml), else every core. [How it works](workers-memory-chunks.md#cores-cores) |

The output on this page is from the MTC example, most of it run on the whole region with 50,000 households
(`examples/mtc/loop-region`).

## Finding the project and the run

- **A project** left out is the nearest folder, at or above this one, that holds a project.yaml. Where there is none, `choicegraph ui` opens on
  [a page that opens or makes one](ui-start.md).
- **A run** is a folder or a name. A path that exists wins, else it is `runs/NAME` of that project. So `choicegraph explain
  base tour_mode_choice` and `choicegraph run --from base --name base2` work from inside the project.
- One run of several seeds is `base/seed_3`, and one of a study `fares_and_fuel/base_007`.

## Colours

On a terminal, what a command prints is in colour, and a colour means the same in every command:

```{raw} html
:file: _generated/showcase/video-terminal-colours.html
```

```{raw} html
:file: _generated/showcase/colours.html
```

`check` on a project with a misspelt constant:

```{literalinclude} _generated/showcase/check-problems.txt
:language: console
:class: cg-wrap
```

A file, a pipe and a run's `run.log` get the same words as plain text. Set `NO_COLOR=1` for plain text on a terminal too, or
`FORCE_COLOR=1` for colour in a file or a pipe, such as a CI log that shows it.

## check

Checks a project without its data, and with [`--data`](#check-the-data) its data too. It exits with 1 when it finds a problem.

```{literalinclude} mtc_loop_output/check.txt
:language: console
```

| option | meaning |
|---|---|
| `--verbose` | also list the files the project replaces and adds, the columns the inputs must hold, and why a model has no [compiled kernel](models/spec.md) |
| `--data` | also load the data and [check it](#check-the-data): the input tables and the skims, with no model run |
| `--blocks` | also show the phase of each step in [a run in blocks](workers-memory-chunks.md#blocks-blocks), and what such a run cannot do |
| `--calibration NAME` | also check [a calibration](calibration.md#2-check-it), print what it will do, and write its `parameters.csv`, a row for every cell that may move |
| `--estimation NAME` | check [an estimation](estimation.md) and its survey project instead |
| `--validation` | check [the validation file](validation.md) and its CSVs instead, with no run |
| `--packages`, `--flow`, `--scenario`, `--option`, `--sample`, `--inputs-dir`, `--skims-dir` | check what a run with them would read ([shared flags](#every-command)). Without `--scenario`, each scenario's file is only read, and a line names them |

What it checks:

- **The YAML files**, against their [schema](#schema): a key that nothing reads, such as a misspelt `nestz:`, is a problem, and so
  is a key written twice.
- **The names**: entities, links, attributes, measures, and the columns that specs and Python steps read. It reads the source of
  a Python step and does not run it.
- **Mistakes that look fine and quietly do nothing.** Steps that no flow runs are a problem. These are notes: a coefficient row
  or a name under [`labels:`](models/spec.md#labels) that no term reads, and, in a project that extends another, a spec or a
  CSV of coefficients that nothing reads and a folder of `packages/` with nearly the name of a package that runs. So is a scheduling model with no
  [`keep:`](models/group-and-scheduling.md) whose choosers have columns for the times it chooses.
- **The files that are there.** `check` reads the header of each file under `inputs:` and the list of matrices of each
  [skim store](skims.md), and names the [columns](models/inputs.md#what-the-models-need-from-inputs), tables and skims that a step
  needs and they lack.

A problem is one line. It starts with the file and line, so an editor or a terminal can jump there, and names the nearest
name for a misspelt one:

```console
$ choicegraph check my_project
my_project: 3 problems
  - packages/travel/models/tour_mode.yaml:33: travel.steps[1] tour_mode: reads person.has_transit_pas, which persons does not declare; did you mean 'has_transit_pass'?
  - packages/travel/package.yaml:11: travel.steps[2] accessibility: reads 'zonez', which is not a table, a table.column, a declared measure, od_matrices.NAME or log
  - packages/travel/models/tour_mode.yaml:50: travel.steps[1]: tour_mode.nests.auto: give the nest's members, as a list or the name of a set
```

Every command that loads a project says a mistake this way. In Python the error has the place in `.file` and `.line`. When a
file does not load, a note says what could not be checked because of that.

**Notes** come first and do not fail the check. They also name an [attribute](models/spec.md#attributes) that is never used, that
only one alternative has or that an alternative overrides, coefficients of -999 or lower (use
[`availability:`](models/spec.md#when-a-chooser-can-t-choose)), and a [`map:`](models/inputs.md#the-shapes-of-the-zones) file that is not there.

A project that [extends](concepts/changing-a-project.md#extending-another-project) another starts with the chain, the columns that its
`entities.yaml` adds to each table, and the steps it adds, moves, takes out or changes.

(what-a-run-needs)=
**What a run needs that is not on this machine yet** has a list of its own: input files, skims, and Python packages that a step needs,
each with the command that brings it. `examples/mtc/loop`, just cloned:

```console
$ choicegraph check examples/mtc/loop
...
loop: not on this machine yet, and a run needs it:
  - missing: inputs/land_use, inputs/households, inputs/persons and inputs/skims.omx. To bring the example's data, run:
      curl -fsSL --create-dirs --output-dir .../examples/mtc/loop/inputs --remote-name-all "https://raw.githubusercontent.com/..."
  - missing: inputs/network/links. To bring the roads, run:
      .../.venv/bin/python .../benchmarks/aequilibrae/network.py .../inputs/network/cache .../inputs/network/links.parquet
  - missing: inputs/network/transit_segments and inputs/network/walk_links. To bring the transit lines, run:
      .../.venv/bin/python .../benchmarks/aequilibrae/transit.py .../inputs/network/cache .../inputs/network
  - AequilibraE is not installed, and aequilibrae.free_flow, aequilibrae.assign, aequilibrae.transit_assign and aequilibrae.road_users need it. To install it, run:
      uv sync --inexact --project ... --extra aequilibrae
loop: no problems in 2 packages and 33 models (names and links checked; data is not loaded)
```

The exit code stays 0, so you can check a project before its data arrives. A run makes the same check and stops before its first
step. The commands of the files are the project's own, under [`fetch:`](models/inputs.md#say-where-the-files-come-from).

### Check the data

```{raw} html
:file: _generated/showcase/video-check-data.html
```

Before a long run, `choicegraph check --data` loads the input tables and the skims as a run does, and says everything that is wrong with them in one report. It runs no model
and saves no run. The whole Bay Area, 2.9 million households, takes seconds.

| it looks at | `check` | `check --data` | a run, as it starts |
|---|---|---|---|
| names, links and files in your project | ✅ | ✅ | ✅ |
| the rows of each table against [`entities.yaml`](concepts/entities.md#what-a-column-holds) | ○ | ✅ every household | ✅ the households it takes |
| links to rows that don't exist, empty or missing columns | ○ | ✅ | ✅ |
| zones that the skims lack | ○ | ✅ | only when a model reads one |
| NaN, infinite and negative values in the skims that steps read | ○ | ✅ a warning | ○ |
| columns that models read and nothing checks | ○ | ✅ a note | ○ |

A project with a mistake in each of three places:

```console
$ choicegraph check my_project --data
my_project: no problems in 1 package and 33 models (names and links checked)
my_project: loaded 25 zones, 5,000 households, 8,212 persons
my_project: 2 problems in the data
  - persons.age: 1 row above 120, e.g. person_id 25691
  - households.home_zone_id: 1 row points to zones that don't exist (99), e.g. household_id 27956
my_project: 1 warning
  - skim SOV_TIME: 125 negative values in AM, EA, EV, MD, PM, e.g. -5 from zone 4 to zone 1 in AM
```

- **Problems** are what would stop a run, or give a model a value that it cannot use. The exit code is 1.
- **Warnings** are values in the skims that a model cannot use either, but that a run does not look for, and the `level: warn` checks. A warning alone exits with 0.
- **Notes** name the columns that models read and that have no `type:` or `codes:` in `entities.yaml`, so nothing checks their values. Declare them to have them checked.

Every household is looked at, also when `sample:` in project.yaml takes fewer. `--sample` takes those you name. Loading runs the project's own `python:` and `data:`
functions, as a run does. When the plain check finds a problem, the data is not loaded: fix that first.

The app does the same from [Project › Input tables](ui-project.md#check-the-data).

## config

Prints each setting of project.yaml as it resolves over the projects it [extends](concepts/changing-a-project.md#extending-another-project), and
the file it came from. It loads no data.

```console
$ choicegraph config examples/mtc/loop
loop: examples/mtc/loop
extends activitysim/mtc: .../extensions/activitysim/projects/mtc
  method             eet                                                           project.yaml
  skims              skims.omx                                                     activitysim/mtc
  inputs.households  {"file": "households", "rename": {"HHID": "household_id", "…  activitysim/mtc
  inputs.links       {"file": "network/links", "python": "adapters.py:region_lin…  project.yaml
  seed               0                                                             (default)
  ...
```

Each option, each `inputs:` entry and each [constant](models/inputs.md#constants) (`constants.<name>`) has a row. The last column is the
project's own project.yaml, a parent, `local.yaml`, a scenario, the command, or `(default)`. It takes `--scenario`, `--option`, `--sample`,
`--inputs-dir` and `--skims-dir`, to show the project as a run with them would see it ([shared flags](#every-command)).

## fetch

Downloads the data files that the project lacks, from the addresses under [`fetch:`](models/inputs.md#say-where-the-files-come-from) in its
`project.yaml`, and compares each download with the checksum there.

```console
$ choicegraph fetch my_city
downloading https://example.org/survey-1.tar.gz
  24.1 of 240.6 MB
  ...
got the survey: 4 files in my_city/inputs
```

| option | meaning |
|---|---|
| `--only NAME` | one entry of `fetch:`, also when no run needs its files |
| `--all` | every entry of `fetch:` whose files are not there, also those that no run needs |
| `--run` | run the commands of the entries too, not only show them. A command is code of the project's own, so do this only with a project you trust |
| `--again` | bring files that are there too, and write over them |
| `--file ARCHIVE` | with `--only`: take the archive from this file, on a computer without the internet. Its checksum is compared all the same |
| `--option`, `--inputs-dir`, `--skims-dir` | [as in every command](#every-command): what decides where the files are looked for |

- **A download that broke off goes on** where it stopped when you give the command again.
- **A file that is there is left as it is**, also when you changed it, unless you say `--again`.
- **Only files come.** Links and files whose name begins with a dot are left out, and outside the project's folder it writes data files alone, such as `.csv`, `.parquet`, `.omx` and `.geojson`. What is left out is named.
- **An entry with a command** is shown and not run, as it is code of the project's own. The exit code is 1 then. `--run` runs it.

## new

Makes a project folder with every file of a starter or an example, yours to change ([what is in it](quickstart.md#in-a-terminal)).

```console
$ choicegraph new my_city --from mtc
made my_city: a copy of mtc; its models and their coefficients are in my_city/packages
next: put the input files in my_city/inputs (see its README.md), then cd my_city and run choicegraph check
agent skills (for writing specs and projects): choicegraph skills install my_city copies them to match this version
```

| option | meaning |
|---|---|
| `--from STARTER` | copy a starter (`mtc`, `sandag` or `extension/starter`; default `mtc`), [an example](#new-from-an-example) or a project folder |
| `--extends STARTER` | [hold only what you change](#hold-only-what-you-change), and read the rest from the starter or project folder |
| `--scenario NAME` | with `--from PROJECT`: [the project as that scenario is](new-base.md#save-it-as-a-project-of-its-own), with the scenarios that start from it |
| `--alone` | with `--scenario`: without those scenarios |
| `--with-inputs` | with `--scenario`: copy the input files too. Without it, both projects read the same ones |

(new-from-an-example)=
**From an example.** The examples of [the app's first page](ui-start.md#a-new-project) work with `--from` too. The data is not copied; one more command downloads it:

```console
$ choicegraph new my_city --from brisbane
$ cd my_city
$ choicegraph fetch --all --run      # about 540 MB
$ choicegraph run
```

| example | what it is | download |
|---|---|---|
| `brisbane` | South East Queensland with road traffic, estimations and calibrations | 540 MB |
| `brisbane-tasha` | Brisbane [the TASHA way](brisbane-tasha.md), to learn from: a home plans its day together | 540 MB |
| `bay-area-roads` | MTC's small example with road traffic and transit lines | 22 MB |
| `mtc-extended`, `arc`, `mwcog`, `semcog` | ActivitySim's examples: San Francisco with vehicles, Atlanta, Washington, Southeast Michigan | 60 MB |
| `psrc` | ActivitySim's example of Seattle | 90 MB |

`brisbane` and `bay-area-roads` need AequilibraE (`pip install "choicegraph[aequilibrae]"`). An example is copied whole: `--extends` takes a starter.

- **The folder** must not exist, or be empty. Its `.gitignore` keeps `inputs/`, `runs/`, `benchmarks/` and `local.yaml` out of Git.
- **A copy of a project folder** has its segments, scenarios, studies, calibrations and estimations too, but not its data, runs or
  `local.yaml`. If that project extends another, the copy is one project with the files of both.
- **`project.yaml` ends with the settings that people change most**, as comments. Take the `# ` off a line to use it:

```yaml
# sample: 10%                      # run on some of the households: a percent, or how many

# steps:                           # one step: a setting of it, or null to take it out
#   write_trip_matrices: null
```

A project that others start from can add lines to that list: write them in a `new.yaml` beside its `project.yaml`.

### Hold only what you change

```console
$ choicegraph new my_city --extends mtc
made my_city: extends mtc, and holds only what you change
next: put the input files in my_city/inputs (see its README.md), then cd my_city and run choicegraph check
agent skills (for writing specs and projects): choicegraph skills install my_city copies them to match this version
```

Its `project.yaml` says `extends: activitysim/mtc`, so the starter is read each time.

| | `--from mtc` | `--extends mtc` |
| --- | --- | --- |
| the folder has | every model and its coefficients | only what you change |
| to change a model | edit its files | [`choicegraph copy MODEL`](#copy), then edit its files |
| later fixes to the starter | don't reach it | reach it |
| made for | your own model | a variant of a model, or a survey to [estimate](estimation.md#estimate-a-model) it on |

The README.md of a copy names the version of choicegraph that it began from. To see what a later version changed in the
starter, make a new copy with it and compare the two: `git diff --no-index my_city newer_copy`.

## copy

In a project that [extends](concepts/changing-a-project.md#extending-another-project) another, copies a step's spec and coefficients CSV into the
project's own `packages/`, to edit them there.

```console
$ choicegraph copy tour_mode_choice
copied packages/activitysim/models/tour_mode_choice.yaml (also read by school_location, workplace_location, mandatory_tour_scheduling_work and 5 more)
copied packages/activitysim/models/tour_mode_choice.csv (also read by school_location, workplace_location, mandatory_tour_scheduling_work and 5 more)
```

It takes several steps at once, and `--project FOLDER` for a project elsewhere.

- Every step that reads the file then reads your copy. Delete the copies to go back to the parent's.
- A file that is already there is left as it is.
- Other files the spec names stay the parent's. Copy one of those by its own name (`choicegraph copy trip_destination_sample`).

Often less will do: `steps:` in project.yaml [changes a step's settings](concepts/changing-a-project.md#changing-one-step), and
`coefficients:` [a few coefficients](concepts/changing-a-project.md#changing-a-few-coefficients).

## promote

Makes a scenario the project, and keeps what the project was as a scenario. Every scenario keeps its numbers, and the saved runs stay good
([Make a scenario the project](new-base.md)).

```console
$ choicegraph promote 2050 --keep-as today
```

| option | meaning |
|---|---|
| `--keep-as NAME` | what the project was is called this, as a scenario. Default: `description:` in `project.yaml`, if that can be a name |
| `--others keep` | the other scenarios that started from the project start from that one, so they keep their numbers (the default) |
| `--others follow` | they go on from the project, with its new numbers, and need a new run |
| `--project FOLDER` | a project elsewhere |

It compares what every scenario reads before and after, and writes nothing if a number would be another one. While a run goes, it is refused. The last line that it prints
is the command that takes it back.

## import

Makes a project from an ActivitySim configs folder, and writes `OUT_DIR/import_report.md` with what it could not convert and why.
[Import your ActivitySim configs](import-activitysim.md) is the guide.

```console
$ choicegraph import activitysim CONFIGS_DIR OUT_DIR
```

| option | meaning |
|---|---|
| `--configs-dir DIR` | more configs folders, as the later `-c` flags of `activitysim run`: a file is taken from the first folder that has it |
| `--name NAME` | the project's name |

`OUT_DIR` is a new folder. One that holds files is refused, so an import never writes over an edit.

## compare

Puts a [scenario](scenarios.md#compare-it-with-the-base)'s saved run beside its base run: summaries, trips, roads, and the time and
memory of each run, each change with [the range that chance leaves it](how-sure.md#chance-shown-by-itself). It prints what changed most and writes every table to
`runs/NAME/compare/`. It loads no model, but for `--parts`.

```console
$ choicegraph compare dearer_driving
$ choicegraph compare dearer_driving --base b2
$ choicegraph compare dearer_driving,fast_transit --segment low_income
$ choicegraph compare dearer_driving --benefits
```

| give | to compare |
| --- | --- |
| `dearer_driving` | with `runs/base`, or the run of the scenario that it [starts from](future-years.md#run-and-compare), or the one that `run --base` gave it |
| `a,b,c` | [several runs](scenarios.md#several-scenarios-at-once) in one table, a column each, with the change from its own base |
| `STUDY` | a [study](studies.md): its own runs of the project and of its scenarios, each result with its range |
| `--base b2` | with `runs/b2`, all of them when you give several. `--base STUDY/base_000` is a study's own run of the project as it is |
| `--segment low_income` | a [segment](segments.md) of the project's `segments.yaml` |
| `--models` | what every model chose too, of one run; several runs, a segment and a study have it anyway |
| `--benefits` | [who gains](who-gains.md), in dollars and minutes a day, by income. `--by persons.age` takes other groups. It takes about a minute for 50,000 households |
| `--parts` | [what each change of the scenario did](what-did-what.md), from a few more runs that it makes. `--memory`, `--cores` and `--at-once` are those of [`run`](#run), and `--again` makes them all again |
| `--anyway` | also runs of another sample or seed, which are refused otherwise |

Households that either run skipped are left out of both. A `note:` line names whatever else differs between the runs: an option,
a file edited in between, or the version of choicegraph. The command exits with 2 when a run is missing or did not finish. With
several runs it leaves that one out and exits with 1.

## compare activitysim

Holds a project against a finished ActivitySim 1.6 run. Each model runs from ActivitySim's own tables with the random numbers
ActivitySim drew, and every choice and column that differs is listed.

```console
$ choicegraph compare activitysim ASIM_OUTPUT OUT_DIR
$ choicegraph compare activitysim ASIM_OUTPUT OUT_DIR --model stop_frequency
```

`ASIM_OUTPUT` is the run's output folder, and `OUT_DIR` the project.

| option | meaning |
|---|---|
| `--model NAME` | this model alone, with the utilities of the first choices that differ; repeatable |
| `--base-seed N` | the ActivitySim run's `rng_base_seed`, if it had one |
| `--out FOLDER` | where `differences.csv`, `columns.csv` and `report.json` go (default `compare-activitysim/`) |
| `--inputs-dir`, `--skims-dir` | where the data is ([shared flags](#every-command)) |

It exits with 0 when nothing is left for you to look into, with 1 when something is, and with 2 when the two cannot be compared.
[Check that it chooses the same](import-check.md#check-that-it-chooses-the-same) says how to run ActivitySim for it, what each
exit code covers, how to find the cause of a difference, and what it does not compare.

## estimate

Fits the coefficients that `estimations/NAME/estimation.yaml` names to what a survey's people chose.
[Estimation](estimation.md) is the guide, and [the app](ui-estimate.md) does the same with buttons.

```console
$ choicegraph check my_project --estimation modes      # check it, with no data loaded
$ choicegraph estimate modes my_project
$ choicegraph estimate modes my_project --accept
$ choicegraph estimate modes my_project --new car_nest               # another way to write the model
$ choicegraph estimate modes my_project --specification car_nest     # fit that one
$ choicegraph estimate modes my_project --compare car_nest           # beside the project's own
```

| option | meaning |
|---|---|
| `--look [COLUMN]`, `--coefficients` | fit nothing: [where the saved base run is furthest from the survey](estimation.md#7-try-another-way-to-write-the-model), or what each group of a column chose; the coefficients, what each is of and worth in minutes of riding |
| `--accept` | make the values of the last fit the project's own, without fitting again, and leave their errors in `estimations/NAME/covariance.csv` for a [study](studies.md#coefficients-that-you-estimated) |
| `--bundle-only` | write what each model computes on the survey, and fit nothing |
| `--new NAME` | make a [specification](compare-specifications.md), a copy of the project's model to change, or of the `--specification` that is named. `--model MODEL` says which model of the estimation, and can be given again |
| `--specification NAME` | fit that one. With `--accept` it takes the place of the project's model |
| `--compare [NAME [NAME]]` | list the specifications with how well each fits, and set one beside the project's model, or two beside each other |
| `--keep-as SCENARIO` | make the fitted `--specification` a [scenario](other-terms.md), and leave the project as it is |

It writes a `report.md` and the data of each model to `runs/NAME/estimation/`, and the new values as the scenario `NAME_estimated`. It
exits with 1 when the check finds a problem, a model has no chooser it can use or a fit does not settle.

## list

Lists the project's saved runs, one line each. The runs of several seeds, or of a [study](studies.md), are one line with their count.

```console
$ choicegraph list
name            status    started           seconds  peak GB  sample  scenario        seed  disk
base            finished  2026-12-16 09:12  612.4    6.4      50000   -               0     1.8 GB
dearer_driving  finished  2026-12-16 10:30  598.1    6.4      50000   dearer_driving  0     1.8 GB
```

A run whose process is gone without writing its end shows as `stopped`. To delete runs, or parts of them, use [`prune`](#prune).

## prune

Frees the disk that the runs take. With no flag it lists what can go and what you lose, and deletes nothing. With flags it shows what goes and asks before it does.

```console
$ choicegraph prune myproject
myproject/runs takes 4.1 GB
  what                           frees  what is lost
  1 failed or stopped run      40.4 MB  each goes whole, logs too; nothing that finished
  tables and choices of 5 runs  2.1 GB  no more Explain, Who gains or new filters for them, nor Goal seek or road times that start from them
  checkpoints of base           750 MB  an edit, or running dearer_fuel, then computes every step again
nothing was deleted; delete with --failed, --checkpoints, --detail or --run NAME
  the checkpoints of base go with: --checkpoints --run base
```

| Flag | What goes |
| --- | --- |
| `--failed` | runs that failed or were stopped. A finished run that such a run was to replace comes back |
| `--checkpoints` | [checkpoints](models/call.md#checkpoints-as-the-run-goes), but those of runs that others start from |
| `--detail` | the tables and choices of finished runs: all of `state/` but the shadow prices and checkpoints. Results stay |
| `--run NAME` | that run, all of it. With one of the flags above, only that part of it, also of a run that others start from. Can be given again |
| `--yes` | delete without asking, for scripts |

It never touches inputs, skims or models. It leaves alone a run that is going, the run that a going one starts from, and a folder whose `run.json` it cannot read.
The space it says is the space it frees: a file that a run that stays also links to counts for nothing. [More](run-output.md#free-disk-space).

## status

Says which steps of a saved run an edit made stale, and why. It loads no data, and exits with 1 when a step is stale.

```console
$ choicegraph status base
runs/base: 2 of 3 steps stale against /work/city
  tour_mode      spec changed: tour_mode.yaml
  accessibility  after tour_mode
```

| option | meaning |
|---|---|
| `--flow NAME`, `--scenario NAME` | compare the run with this flow or scenario, instead of its own |
| `--json` | print the list as JSON (a step is `activitysim.tour_mode_choice`) |

Without a run it takes `base`. A project folder after the run compares against that project, instead of the one the run was made from.

| an edit to | makes stale |
|---|---|
| a step's spec, a CSV or another spec that it names, its Python, its settings | the step, and what depends on it |
| a constant | the steps that read it: by name, in their Python, or in the formula of a derived column |
| what a table declares: a derived column's formula, a link, a `draw:` | the steps of any package that read it |
| `run:`, to add a package | its steps, and the steps that read a whole table to which it adds a column |
| the run order | every step from the first difference |
| a step in a loop | the whole loop |
| project.yaml's `seed:`, `method:`, `sample:`, `options:`, `skip_failed_households:`, `inputs:` or `skims:`, or the Python that reads the data | every step, unless the command gave the seed or the option |
| a column's unit, limits or description, a table's `checks:`, a comment, the order of the rows in a coefficients CSV | nothing: they change no result |
| the input data, the skims, `summaries.yaml` | nothing: status does not look at them |
| choicegraph itself | nothing, but status names the version that made the run |

A run of `--packages` is compared with those packages alone. Of a run that failed or was stopped, the latest checkpoint is compared,
and the steps it did not get to are stale (`did not run`). Without a checkpoint there is nothing to compare.

<details>
<summary>Steps that may read anything</summary>

- **A step with a [`prepare: python:`](models/prepare.md#the-prepare-block) function.** Nothing says which columns it reads. So it is
  stale after an edit to what any table declares or to a constant in a formula there, and after any stale step before it that
  writes something.
- **A step whose code runs [the models of other steps](models/steps.md#steps-that-use-other-models)** (`step.sandbox()`,
  `step.other_step()`, `activitysim.disaggregate_accessibility`). The same holds, and an edit to the files of those models makes it
  stale too. When the code does not name the model outright, as with `f"{purpose}_location"`, an edit to any model does.

</details>

## validate

Compares the saved base run with the data of `validation/validation.yaml`, and writes a report into the run's
`validation/` folder. It runs no model. [Validation](validation.md) is the guide.

```console
$ choicegraph validate
```

It takes a project folder (default: the one here) and no option. It exits with 1 when a measure could not be compared, and
with 0 when every one was, whether inside its limit or not.

## trace

Says where a column comes from: the steps that write it and the steps that read it, in run order. It loads no data.

```console
$ choicegraph trace tours.tour_mode examples/mtc/loop
```

| option | meaning |
|---|---|
| `--packages a,b` | look at these packages only |
| `--json` | print the lists as JSON |

A model writes its choices to the chooser table's column of its name. A step that reads all of a table, or adds rows to it, is marked
`(the whole table)`. One that reads a column worked out from it is marked with that column, such as `(through households.income_group)`. To see
the same in the [interactive page](#the-interactive-page), make it with `choicegraph graph PROJECT -o graph.html`
and open `graph.html#trace=tours.tour_mode`.

## graph

Draws the model system: its steps, tables and links. It needs no data and no Graphviz.

```console
$ choicegraph graph examples/mtc/loop -o loop.html
$ choicegraph graph examples/mtc/loop --packages activitysim -o activitysim.svg
```

| option | meaning |
|---|---|
| `--out FILE`, `-o` | the file to write; its extension sets the format: `.html`, `.svg`, `.dot`, `.json`, `.mmd` or `.md`. Without it, Mermaid text is printed |
| `--format NAME` | the format, whatever the extension: `mermaid`, `dot`, `json`, `svg` or `html` |
| `--io` | in an SVG, also draw what each step chooses, chooses from and writes |
| `--packages`, `--flow` | draw these packages, or another flow ([shared flags](#every-command)) |

### The interactive page

`-o page.html` writes one file that opens in any browser, with no network.
<a href="graphs/mtc-loop.html">Open the one for <code>examples/mtc/loop</code></a>. The [Run tab](ui-run.md#the-graph) of
`choicegraph ui` has the same drawing, always up to date.

![the graph of the MTC example with the households table picked: the steps that write it in blue, the steps that only read it in orange](ui-graph-table.png)

Each card is a [stage](models/steps.md#stages); read down the columns for the order they run in. The colour before a step is the table
that it writes. Click a step for what feeds it (blue) and what it feeds (orange), or a table for the steps that write it and those that only
read it. **All the way** adds the steps linked through others, and the search box finds a step or a table.

↻ marks the stages that a [loop](models/loops.md) repeats, and a dashed wire is a step back in the run order. What a `prepare: python:`
function reads besides the columns it is given has no wire.

### Reading the SVG

The SVG is for projects of a few steps; one of dozens is easier to read in the interactive page. Left to right it has the inputs, a
lane for each package with its steps numbered in run order, then the entities.

<details>
<summary>What the colours mean</summary>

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

</details>

## tune

```
choicegraph tune PROJECT
```

Finds how many blocks of households are best run at once on this computer, and saves it as `max_workers:` in [local.yaml](#local-yaml).
It takes a few minutes and is worth doing once on a computer with many cores. [How it works](workers-memory-chunks.md#find-the-best-number-for-your-computer-tune).

| Option | |
|---|---|
| `--dry-run` | time and print, and save nothing |
| `--cores N`, `--memory 16` | as for [run](#run): the cores and the memory the runs will have |
| `--sample`, `--inputs-dir`, `--skims-dir`, `--option`, `--packages`, `--flow` | as for [run](#run) |

## benchmark

```{raw} html
:file: _generated/showcase/video-benchmark.html
```

```
choicegraph benchmark PROJECT
```

Says how long a run of your project takes on this computer, and how much memory it needs. It changes nothing in the project.

```text
compile the kernels ─► for each of 3 runs: drop the skims from memory ─► choicegraph run, seen from outside
(not timed)            └────────────────────────────────────────────►   the middle of the runs is the answer
```

With a sample of 5,000 households of the MTC starter, on a cloud machine of 4 cores:

```text
                         run 1   run 2   run 3   middle

time, seconds             23.8    25.0    24.6     24.6
memory of its own, GB      1.5     1.5     1.5      1.5
skims in memory, GB        2.9     2.9     2.9      2.9
both at one moment, GB     4.3     4.3     4.3      4.3
```

- **Time** is the wall clock of the whole run, from reading the data to the last step.
- **Memory of its own** is what all the run's processes hold together at the most, without the skims that they share.
- **Skims in memory** is how much of the skim files the computer holds, each part once. Windows does not say, so these two rows are missing there.

It refuses a computer on battery or in Low Power Mode, waits for other work to end, and stops a run that swaps. A figure from
such a computer says nothing. `--anyway` times it all the same, and the result says so. The figures go to
`benchmarks/DATE-TIME/benchmark.json` in the project, with the machine, the version and the flags. After a stop, the same
command with `--out` and that folder goes on from the runs that are done. Compare figures only between runs with the same flags
on the same computer.

| Option | |
|---|---|
| `--runs N` | the number of timed runs (default 3); the middle one counts |
| `--out FOLDER` | where the result goes (default `PROJECT/benchmarks/DATE-TIME`) |
| `--anyway` | time the runs although the computer is on battery or busy |
| `--sample`, `--inputs-dir`, `--skims-dir`, `--option`, `--packages`, `--flow`, `--scenario`, `--seed` | as for [run](#run) |
| `--memory 16`, `--cores N`, `--workers N`, `--blocks B`, `--no-compile` | as for [run](#run) |

`benchmark` only measures. To find how many blocks to run at once, and save it, use [`tune`](#tune).
The figures of choicegraph's own releases are measured with it ([how](https://github.com/asiripanich/choicegraph/blob/main/benchmarks/README.md)).

## compile

Builds the [compiled kernels](performance.md#compiled-kernels) of the project's models before a run. `run` does the same before its
first step, so you need `compile` only to do it ahead, or to see what an edit to a spec costs. It reads no data but the skims,
and builds the skim store if it is not there yet.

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

| option | meaning |
|---|---|
| `--list` | say which kernels there are, and why a model has none, and compile nothing |
| `--processes N` | kernels to compile at once (default 4, or the number of cores if fewer). Each takes about 0.7 GB |
| `--cores N` | the most cores for all of them together |
| `--packages`, `--flow`, `--option`, `--sample`, `--inputs-dir`, `--skims-dir` | those of the runs that follow ([shared flags](#every-command)) |

A model that has no kernel is computed in NumPy, with the same choices.

## run

Checks the project, then runs its steps in order and saves the result to `runs/NAME`. It runs nothing if `check` finds a problem.

```console
$ choicegraph run                                  # the project of this folder, saved to runs/base
$ choicegraph run --sample 10% --name tenth
$ choicegraph run --scenario dearer_driving --memory 16
```

On a terminal it draws one screen and keeps it up to date:

```{literalinclude} mtc_loop_output/run-screen.txt
:language: console
```

In a file or a pipe it prints [a row for each step](run-output.md#the-time-and-memory-of-each-step) instead. Either way those rows are in
`run.log`, in [the run's folder](run-output.md).

**Compiled kernels.** Before its first step, a run makes sure that the [compiled kernels](performance.md#compiled-kernels) of its models are
ready. It only compiles the ones that the cache lacks:

| the run | what happens to the kernels |
| --- | --- |
| the first run, or after a model's rules change | the missing kernels compile in the background while the data loads; the run waits for them before its first step |
| any later run | they are loaded from the cache, and nothing compiles |
| `--from` (carrying on from a checkpoint) | the same as any run |
| `--no-compile` | nothing compiles ahead; a kernel compiles when a step first needs it |

[`choicegraph compile`](#compile) does the compiling ahead of time, without a run.

**What to run**

| option | meaning |
|---|---|
| `--packages`, `--flow`, `--sample`, `--option`, `--inputs-dir`, `--skims-dir` | as in [every command](#every-command). A run of another flow is named after the flow |
| `--scenario NAME` | run [a scenario](scenarios.md#run-it), saved to `runs/NAME`. It also takes a file, `FILE.yaml`, or several names, `a,b` |
| `--base RUN` | the run that a scenario takes the steps before its change from, with its road times and shadow prices, instead of [the one that it would take](scenario-reuse.md) |
| `--cold` | run every step of a scenario, its loop from the project's own skims and its shadow prices afresh |
| `--seed K` | the seed of the random draws, instead of project.yaml's |
| `--seeds N` | run with N seeds, saved to `runs/NAME/seed_K`, for [the range of what one run can't tell](how-sure.md#when-to-run-several-seeds), such as traffic |
| `--mode fractional` | [weighted segments](concepts/packages.md#how-choices-are-drawn) instead of individuals (`micro`, the default). The run stops at the start if a step needs one choice for each row |

**How it uses the machine** ([Workers, memory and chunks](workers-memory-chunks.md))

| option | meaning |
|---|---|
| `--memory 16` | the memory the run may use, in GB or as a percent of the machine's (`80%`). Default: `memory:` in [local.yaml](#local-yaml), else [what is free](workers-memory-chunks.md#which-option-when) |
| `--cores N` | [the most cores](workers-memory-chunks.md#cores-cores), threads and processes together. Give it in a container with a limit on processor time |
| `--workers N` | [run N blocks of households at once](workers-memory-chunks.md#workers-workers), instead of [as many as the cores and the memory allow](workers-memory-chunks.md#what-a-run-picks). `auto`: as many as a run picks by itself, however small the run. Not with `--until` |
| `--blocks B` | [the number of blocks](workers-memory-chunks.md#blocks-blocks), instead of the one that the run picks |
| `--at-once N` | how many runs go at once, with `--seeds` or several scenarios. Default: as many as fit [the memory](scenarios.md#memory-and-time) and the cores |
| `--no-compile` | compile a kernel only when a step first needs it: for tests and quick runs on small data |

**Where it is saved**

| option | meaning |
|---|---|
| `--name NAME` | save to `runs/NAME` (default `base`; letters, digits, `-`, `_`, `.`). It [replaces a run of that name](run-output.md#run-again-under-the-same-name) once it finishes |
| `--out FOLDER` | save to exactly this folder instead, by the same rule |
| `--no-save` | keep nothing: what the run writes goes to a temporary folder that is removed when it ends |

**What it prints**

| option | meaning |
|---|---|
| `-q`, `--quiet` | no row per step, only the start and the result |
| `--verbose` | lines in place of the screen: every step of every block, the plan of the phases, and what the project replaces |
| `--heartbeat SECONDS` | how often a run in blocks [says how far it is](workers-memory-chunks.md#what-a-run-in-blocks-prints-verbose-heartbeat) (default 120, 0 for never) |

**Checkpoints** ([how they work](models/call.md#carrying-on-from-a-checkpoint))

| option | meaning |
|---|---|
| `--until STEP` | stop before the step and save a checkpoint |
| `--checkpoint all` | save a checkpoint after every step, after each stage (`stages`), after none (`none`), or after the steps named (`a,b`). Default: `stages` for a run that [scenarios start from](scenario-reuse.md) |
| `--checkpoint-keep latest` | keep only the newest checkpoint |
| `--from RUN` | carry on from a checkpoint, through the rest of the run |
| `--resume-after STEP` | with `--from`: carry on from the checkpoint made after this step |

`run --from runs/base --name base2` carries on from a run that saved checkpoints. Leave the project out, and give the new run a name
of its own: the old run is left as it was. Without `--resume-after`, it looks at [`status`](#status) and starts at the latest checkpoint before the
first stale step. It does nothing when no step is stale, and stops when no checkpoint is early enough. It is refused when
something changed that a step of the checkpoint ran with, and when only a new run can take in what `entities.yaml` declares
now ([a new column of the inputs, another `draw:`](models/call.md#carrying-on-from-a-checkpoint)).

`--workers`, `--blocks` and `--memory` go with `--from`: [in blocks or in one piece](models/call.md#checkpoints-of-a-run-in-blocks), however the old run went.

The app does the same with [**Only what changed**](ui-run.md#run-only-what-changed) on its Run tab.

### The project's own options

`--option name=value` sets a name under `options:` in project.yaml, one in braces in its `inputs:`, or an argument of its `data:`
function. Any other name is an error that gives the closest one, and nothing runs. A value that is a number is read as one, but `007` and
`2020_10` stay as they are typed, for the name of a file.

These names work in every project:

| option | meaning |
|---|---|
| `--option save.reasons=1%` | whose reasons to keep: `all`, `none`, a percent, or `"{households: [1001]}"` ([the choice log](concepts/choice-log.md#whose-reasons-are-kept)) |
| `--option save.margin=true` | keep how far ahead of the runner-up each choice came ([when it helps](concepts/choice-log.md#how-big-it-is)) |
| `--option save.state=false` | keep the results only, to save disk ([what a run keeps](run-output.md#what-a-run-keeps)) |
| `--option kernels=require` | stop when a model that should have a compiled kernel has none, instead of using NumPy: for tests and benchmarks |

## calibrate

Moves the coefficients that a calibration file names until its [targets](calibration-file.md#targets) are met, and keeps the result as the
[scenario](scenarios.md) of the calibration's name. [Calibration](calibration.md) is the guide.

```console
$ choicegraph check . --calibration work_modes      # what it will do, with no data loaded
$ choicegraph calibrate work_modes                 # calibrations/work_modes/calibration.yaml of the project here
$ choicegraph calibrate work_modes --accept        # make what it found the project's own
```

| option | meaning |
| --- | --- |
| `--passes N` | reruns at most (default: the file's `passes:`, or 6) |
| `--resume` | [carry on](calibration.md#carry-on-a-calibration-that-stopped) from the last pass, with the options the run had. `--passes` counts the ones done too |
| `--accept` | run nothing: write the moved cells into [the project's own coefficients](calibration.md#5-keep-it) and delete the scenario. Refused when one of those cells was edited since |
| `--look [COLUMN]`, `--moves` | run nothing: [the targets and the survey beside the saved base run](calibration.md#look-before-you-calibrate), or what each group of a column chose; how far each shift may go, and what that is worth in minutes of travel |
| `--compare [TRY [TRY]]` | run nothing: list the [tries](calibration.md#try-it-in-several-ways), and two of them row by row |
| `--name RUN` | the saved run's name, instead of the calibration's |
| `--sample`, `--inputs-dir`, `--skims-dir`, `--option`, `--cores` | for the passes and the saved run ([shared flags](#every-command)) |

The saved run is a full run with the best pass's shifts. Its `calibration/` folder has the report
([what it holds](calibration.md#4-look-at-what-it-did)).

## study

Runs `studies/NAME.yaml`: the project as it is, then once with every draw of its uncertain numbers, and the same for its scenarios. It
prints the range of each main result and the input that moves it most. [Studies](studies.md) is the guide.

```console
$ choicegraph study                                # list the project's studies
$ choicegraph study fares_and_fuel --plan
$ choicegraph study fares_and_fuel
```

| option | meaning |
|---|---|
| `--plan` | check the study and say what it would run; run nothing |
| `--runs N` | how many draws, instead of the file's `runs:`. A higher number adds runs to those that are there |
| `--again` | make every run again: needed once the project or a range has changed |
| `--at-once N` | how many runs go at the same time (default: as many as fit the memory and the cores) |
| `--memory GB` | the memory all its runs may use together, in GB or as a percent of the machine's |
| `--flow`, `--sample`, `--inputs-dir`, `--skims-dir`, `--option`, `--cores` | for every run ([shared flags](#every-command)) |

It writes every result to `runs/NAME/`, and exits with 1 when a run failed. The same command then tries that run again, and makes any run
that is missing.

## find

Finds the value of one number at which a result is what you want. Three values run at the same time, then one after another, each nearer.
[Goal seek](find-a-value.md) is the guide.

```console
$ choicegraph find costPerMile --between 18 73 --until 'trip_mode_choice[AUTO]' --is -5%
$ choicegraph find '*_FAR' --between 0 1 --until 'trip_mode_choice[TRANSIT]' --is +10% --keep cheaper_transit
```

The first word is what changes: a constant, one number of a table of constants (`fare_factor[bus]`), or skims by name, which are read times the number.

| option | meaning |
|---|---|
| `--between LOW HIGH` | the lowest and the highest value to try, or changes from the project's own, `+10%` |
| `--until TABLE[ROWS]` | the result to watch: a table of the [Results tab](ui-results.md), and in brackets its rows, added up. `*` is any text, `a\|b` is either, `a/b` is one for each column that names the rows, and a nest is all its alternatives |
| `--is GOAL` | a change from the base, `-5%` or `+2000`, or the value itself: `330000`, or `12%` of a share |
| `--value COLUMN` | what to watch of the table: `count` (the default), `share`, `mean` ... |
| `--within NEAR` | how near is near enough, `0.1%` or `500` (default: a hundredth of the way to the goal) |
| `--runs N` | the most runs to make (default 10) |
| `--keep SCENARIO` | write the answer as `scenarios/SCENARIO.yaml` |
| `--base RUN` | the saved run to start from (default: the project's own) |
| `--name NAME` | the folder in `runs/` for its runs (default: `find-` and the number's name) |
| `--again` | make every run again, also those that are there |
| `--at-once N`, `--memory GB`, `--cores N`, `--flow` | as for [`study`](#study) |

It exits with 1 when no value gives the goal, and says the nearest. The same command goes on from the runs that are there.

## local.yaml

A file at the project root, not in Git, with this machine's settings. The app shows each beside the settings that it belongs with, marked [This computer only](ui-project.md#this-computer-only).
Every key may be left out:

```yaml
inputs_dir: ~/data/mtc     # the folder of the input files, instead of the project's inputs/
skims_dir: /fast/mtc_skims # the folder of the skim stores, one for every checkout of this region
runs_dir: /bigdisk/mtc_runs # the folder of the runs, instead of the project's runs/

memory: 16                 # GB a run may use, or a percent of the machine's: 80%
cores: 8                   # the most cores a run may use
chunk_mb: 512              # the memory each model step works in, in MB
max_workers: 16            # the most blocks at once, as `choicegraph tune` found it
max_workers_cores: 32      # on how many cores: with another number it is not used
heartbeat: 120             # seconds between the lines a run in blocks says how far it is

sample: 1000               # the households a run uses here
options: {firms: 200}      # the project's own options
```

- **The first seven go only here.** They say where things are and [how a run uses the machine](workers-memory-chunks.md), and change no
  choice. `memory:` in project.yaml is an error that says so.
- **Nothing else is allowed.** A seed, a package or a method changes the results, so it belongs in project.yaml.
- **The later one wins:** project.yaml, then local.yaml, then the command's own flags.

`check` and `run` print what local.yaml sets, and run.json records where each option came from (`option_sources`).

## explain

Says why choosers chose what they chose, from a saved run. [Explain a choice](explain.md) shows each answer with pictures.

```console
$ choicegraph explain base tour_mode_choice --where household=332073
$ choicegraph explain base tour_mode_choice --what-if parking=2
$ choicegraph explain base tour_mode_choice --shares
```

| option | meaning |
|---|---|
| `--pass K` | pass K of the loop in place of the last one, of a run that [kept its passes](models/loops.md#look-inside-each-pass) |
| `--where name=value` | [whose choices](explain.md#what-to-ask-about): a column of the log, an attribute of the chosen option, or an entity the choosers link to (`household=165`); repeatable |
| `--top N` | how many reasons to name for and against (default 3) |
| `--detail` | [a table of every part of the utility](explain.md#what-are-the-numbers), beside the best rivals, in place of sentences |
| `--what-if` | [what would have changed the choices](explain.md#what-would-have-changed-it): each part of the utility by itself, counting for nothing, half or double |
| `--what-if part=times` | the choices when a part counts so many times as much, such as `parking=2`, or `fare=0` for nothing; repeatable |
| `--shares` | weighted shares instead of reasons, one row for every option chosen |
| `--analytic` | with `--shares`: also the shares the model's probabilities give, and `z` |
| `--by column` | with `--analytic`: group by any column of the chooser table; repeatable |

`--shares --analytic` [checks a run](models/call.md#checking-a-run): whether its draws agree with the probabilities. The first rows of
one:

```{raw} html
:file: mtc_loop_output/explain-analytic.html
```

`z` is the gap between the two shares over the spread that chance alone gives. Beyond about 3 in many rows is something to look at. A
fractional run has `z` 0, as it logs the probabilities themselves. `--where` does not go with `--analytic`: use `--by`.

A model the run does not have, a filter that does not apply or a key that made no choice is an error that says what you can use.

## coefficients

Prints a spec's coefficients. Name some of them, or none for all.

```{literalinclude} _generated/showcase/coefficients.txt
:language: console
```

A parameter that the spec reads as `p.name[..., alt]` has a column for each alternative and a row for each value of its other keys that
the CSV names (`*` is any other value). Each cell is the value the model uses; a blank is a term that does not enter. Other
parameters print their CSV rows.

## spec show

Prints a spec as two grids: its terms and its attributes, by alternative.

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

- **Terms:** a row for each term of [`utilities:`](models/spec.md#utilities). `by ...` is a coefficient that varies with data, and `1` a
  term with no coefficient.
- **Attributes:** a column for each name in [`attributes:`](models/spec.md#attributes), with the loop variable filled in.

`--width N` sets how many characters of each term or expression are printed (default 40).

## tables

Describes every table of the project, as a page or as Markdown, from what [`entities.yaml` says each column holds](concepts/entities.md#what-a-column-holds).

```console
$ choicegraph tables examples/mtc/loop -o tables.html
$ choicegraph tables examples/mtc/loop -o tables.md
```

| option | meaning |
|---|---|
| `--out FILE`, `-o` | the file to write: `.html` for [a page to send to someone](ui-model.md#save-as-a-page), any other name for Markdown. Without it, the Markdown is printed |
| `--packages a,b` | only the tables of these packages |

Each table has its columns (type, unit, range or codes, whether one may be missing, what it means), links, derived columns and checks.
A last column marks what an input must fill, with the step that reads it first.

## schema

Writes a JSON Schema for each kind of YAML file, so that an editor flags unknown keys as you type, completes key names and shows what
each key means.

```console
$ choicegraph schema examples/mtc/loop --vscode
wrote 14 schemas to examples/mtc/loop/.choicegraph/schemas
set yaml.schemas in examples/mtc/loop/.vscode/settings.json
```

| option | meaning |
|---|---|
| `--vscode` | also set `yaml.schemas` in VS Code's settings (for the YAML extension), and keep the settings there. Without it, the setting is printed to paste |
| `--out FOLDER` | where the schemas go (default `.choicegraph/schemas/` of the project) |

Run it again after you upgrade choicegraph. A schema checks the shape of a file; [`check`](#check) checks the rest, such as expressions
and names. Any YAML under a `models/` folder is taken for a model spec, but for the few kinds there that are not, such as
`<spec>.parameters.yaml`.

## skills

Copies the [agent skills](agent-skills.md) that come with choicegraph into a folder that an AI agent reads.

```console
$ choicegraph skills install my_city
$ choicegraph skills install --user
$ choicegraph skills list my_city
```

| option | meaning |
|---|---|
| (none) | into `.claude/skills` of the project given, or of this folder's project |
| `--user` | into `~/.claude/skills`, for all your projects |
| `--dir DIR` | into any folder |

`skills list` shows which skills the folder holds, and of which version. Installing again replaces the older copies and leaves
other skills alone; a link of the same name is refused. `check` and `run` print a warning when a project's skills are another version's:
[install them again after an upgrade](agent-skills.md#install-them-again-after-an-upgrade).

## mcp

Lets an AI assistant on the same computer use every project that is open in [the app](ui.md), over the [Model Context Protocol](https://modelcontextprotocol.io). It needs
`pip install "choicegraph[mcp]"`.

```console
$ choicegraph mcp            # every open project: connect once
$ choicegraph mcp my_city    # this project alone, also while the app is closed
```

Typed in a terminal, it prints how to connect the Claude desktop app, Claude Code or another program, and ends. The program then starts the
same command by itself and talks to it over standard input and output. It listens on no port.

For every open project, each tool takes one argument more, `project`. Left out, it is the project that you looked at last. A tool that writes
or runs something needs it where several are open.

To connect an assistant from the app in its place, by a button or an address, start [`choicegraph ui --mcp`](ui.md).

| tool | what it answers |
|---|---|
| `about_project` | the constants, skims and models that a scenario can change, the scenarios and the runs |
| `coefficients` | the coefficients of one model, with their values and what each is of |
| `change_log` | [what was changed](ai-chat-guide.md#what-changed-and-when) in the settings, when, and the value before |
| `write_scenario` | writes a new file of `scenarios/`, checked first, and says each number before and after. A change can be for [one group of people](one-group.md) |
| `name_group` | adds a group of people to `segments.yaml`, by what is known of them before a run |
| `run_scenario` | runs it, and the project as it is first where that has no run yet; [with several seeds](ai-chat-gains.md#how-sure-is-it) when you ask how sure it is |
| `run_status`, `stop_run` | how far a run is; stops one that the chat started |
| `open_app` | opens [the app](ui.md) on this computer on [any of its pages](ai-chat-moves.md#pages-it-can-open) or on [a map](ai-chat-map.md#straight-to-a-map), or takes the open page there; the results for one segment too |
| `current_page` | which page of the app you have open, [what you clicked or point at](ai-chat-guide.md#say-this-and-it-knows), and [what you can do there](ai-chat-guide.md) |
| `point_at` | puts a ring around a button, a cell or a row of that page, or up to four of them, with a note |
| `zoom_map` | takes the map of that page [to a place by its name](ai-chat-moves.md#what-it-can-move-for-you) |
| `switch_view` | presses a tab or a view of that page, opens its map large, or goes back to what was there before the chat moved it: what changes only what is shown |
| `household_in_app` | opens a household at random in Explain, or one choice of the one that is open |
| `note_in_app` | adds a table, a chart or a few words of the AI [in a corner of that page](ai-chat-gumbel.md#more-from-the-ai-inside-the-app) |
| `propose_edit` | puts an edit of a utility on the page of that model, where [you save it or not](ai-chat-edit.md) |
| `network_map` | what the roads or the transit lines carry, or how that changes, on [a map in the chat](ai-chat-map.md) where the program can show one |
| `results` | totals and shares beside the run without the scenario, with ranges, and a chart where the program can show one |
| `survey_records` | at most 50 records of a [survey that you share](ai-chat-sees.md#records-of-a-survey) |

| option | meaning |
|---|---|
| `--name NAME` | with a folder: what you call the project in the chat, such as `brisbane`, when you connect several by their folders: up to 24 letters, digits, `-` and `_` |
| `--flow NAME` | with a folder: another [flow of `run:`](concepts/packages.md#the-order-of-the-run) than the first |

[Ask what a change would do](ai-chat.md) shows what to ask, and [What the AI sees](ai-chat-sees.md) what it gets.
