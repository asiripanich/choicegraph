---
name: choicegraph-projects
description: Set up and run a choicegraph project - make one with `choicegraph new`, point it at data with `inputs:`, set constants and options, arrange the run order, run it, read and explain the results, compare scenarios, study uncertainty, calibrate or estimate coefficients, validate the base run, open it in the app, and deal with a run that is slow, runs out of memory or fails. Use when starting a project, wiring in data, running or rerunning one, asking why a result came out as it did, matching targets or a survey, or finding why a run failed.
---

# Set up and run a choicegraph project

A project is a folder: `project.yaml` at the top, `constants.yaml` for named numbers, `packages/NAME/`
for the models, `inputs/` for the data, and `runs/NAME/` for what a run saved. A run is one year, one
state: there is no year anywhere.

Read a reference page when you need its rules, not all of them first:

- `reference/quickstart.md`: install, make a project, bring data, run, read the results (the MTC example, end to end).
- `reference/packages.md`: every key of `project.yaml`, the run order, `package.yaml` and step files; `reference/changing-a-project.md`:
  `steps:` for one step, `coefficients:` for a few values, `extends:` for another project's files.
- `reference/run-output.md`: what is in a run's folder, what `save:` keeps, a run that failed; `reference/commands.md`: every command with its options.
- `reference/inputs.md`: `inputs:`, adapters, random draws, runs on a sample, constants, input checks.
- `reference/scenarios.md`: write a scenario, compare it, warm starts; `reference/future-years.md`: a year with its own people and roads, and its policies; `reference/one-group.md`: a change for some people alone; `reference/other-terms.md`: a model with other terms;
  `reference/new-base.md`: make a scenario the project; `reference/segments.md`: compare runs for a part of the population; `reference/who-gains.md`: what a scenario is worth to people; `reference/how-sure.md`: the range of a change; `reference/studies.md`: many runs with uncertain numbers drawn.
- `reference/loops.md`: the run order in `project.yaml`, and demand and supply loops.
- `reference/workers-memory-chunks.md`: `--memory`, `--workers`, `--cores`, `--blocks`, `chunk_mb`: which one when.
- `reference/calibration.md`: `choicegraph calibrate` step by step; `reference/calibration-targets.md`: targets from a survey or any number,
  how sure one is, several models, a loop; `reference/calibration-file.md`: every key of `calibration.yaml`, and how it works.
- `reference/estimation.md`: fit coefficients to a survey's choices with `choicegraph estimate` (experimental);
  `reference/estimation-models.md`: destinations, tour schedules, day patterns, joint tours, stops and vehicles; `reference/compare-specifications.md`: a model written in several ways, which one fits best, and making it the project's.
- `reference/validation.md`: `choicegraph validate`, the base run beside data that no calibration or estimation used.
- `reference/explain.md`: ask why choosers chose what they chose, what would change it, and what cannot be explained.
- `reference/ui.md`: the app, `choicegraph ui` (experimental), and what it writes; `reference/ui-project.md`, `reference/ui-model.md`, `reference/ui-run.md`, `reference/ui-results.md`, `reference/ui-map.md`: its tabs, and a change on a map.

## Steps

1. **Make the project.** `choicegraph new NAME --from mtc` (or `sandag`, or the folder of another project) makes one with
   every file of the starter, yours to change: its `README.md` says where to find what, and `project.yaml` lists the
   settings that people change most as comments (take the `# ` off a line to use it). `--extends mtc` in place of
   `--from mtc` makes one that reads the starter each time, with its later fixes, and holds only what it changes: for a
   variant of a model. `choicegraph check` prints the command that gets the starter's example data.
2. **Bring the data.** Put the files in `inputs/`, or name their folder with `inputs_dir: FOLDER` in `local.yaml`
   (`--inputs-dir FOLDER` for one run). `inputs:` in `project.yaml` says which file fills which table
   and how its columns are renamed (`reference/inputs.md`). Never invent a table or column name:
   `choicegraph tables PROJECT` lists what exists. `map:` in `project.yaml` names the file with the
   zones' shapes (GeoJSON, shapefile, GeoPackage, GeoParquet), for the app's map alone (`reference/inputs.md`).
3. **Check without running.** `choicegraph check PROJECT` checks every spec, link and file header without
   loading data, and lists each column a step reads that no input file holds, with the nearest name.
   Fix every problem before a run. Its notes don't stop one. What it lists as "not on this machine yet, and a run needs it"
   (input files, skims, a Python package) does: run the command it gives (the app's **Get it** does). A project of your own has
   them under `fetch:` (`reference/inputs.md`); `choicegraph fetch PROJECT` downloads those with an address. `choicegraph config PROJECT` prints each `project.yaml` value
   with the file it came from, and `choicegraph graph PROJECT` draws the steps in their run order. With the data there, `choicegraph check PROJECT --data` reports every bad row and skim value at once, with no model run.
4. **Run it small first.** `choicegraph run PROJECT --sample 1000`. The first run builds the skim
   store and compiles kernels, so it is slower; `choicegraph compile PROJECT` does that without a run.
   In a file or a pipe each step prints its time and memory as it ends (a run in blocks prints only its phases, its
   blocks and the steps over 10 seconds, unless you give `--verbose`); a terminal shows one screen. `run.log` in the
   run's folder has every row either way. `choicegraph list PROJECT` shows every saved run with its
   time, peak memory, households and disk, so quote those from it.
5. **Run it all.** Leave `--sample` out. A big run needs no option: it picks its blocks by the cores and the free memory.
   `--memory GB` holds it to less. See "A big run" below.
6. **Read the results.** A run is saved to `runs/NAME/` (`--name NAME`, default `base`; a rerun under the same
   name replaces it). `choicegraph list PROJECT` shows the saved runs, and `choicegraph prune PROJECT` lists what of them can be deleted to free disk (it deletes only with a flag, and asks first: let the user choose). The files to open are in
   `runs/NAME/outputs/PACKAGE/` (Parquet and CSV; the starter README names them). `choicegraph explain RUN MODEL
   --shares` says how a model's choices split; without `--shares`, and with `--where option=WALK` or `--where
   key=ID`, it says why, from the saved run (no rerun needed); `--detail` adds a table of every term. `--what-if` says
   what would have changed the choices, but only for a run made with `method: eet` (the default): the ActivitySim starters
   set `monte_carlo`, so set `method: eet` in `project.yaml` and run again first, and say that you did. Choices among
   entities need a run with `--option save.reasons=all` for their reasons; origin-destination choices and leg departures keep
   none (`reference/explain.md`).
7. **After an edit,** `choicegraph status RUN PROJECT` says which steps of a saved run are stale. It loads no
   data. To rerun only the stale steps, the run needs checkpoints from before them: `runs/base` saves
   them after each stage, any other run with `--checkpoint stages` or `all`. Then `choicegraph run --from runs/NAME --name NEW` starts at the latest checkpoint before the first stale step and
   writes the finished run beside the old one (`--resume-after STEP` picks another; the project is left out).
   A run saved without checkpoints fails with "a finished run, with nothing left to run": rerun it whole with
   `--checkpoint all`, or use `--until STEP` to make one checkpoint.

## The files you edit most

`project.yaml` of a project that extends nothing (one that extends a starter needs only `extends:` and what it changes):

```yaml
run: [activitysim]              # the packages to run, in order
skims: skims.omx                # inputs/skims.omx
inputs:                         # which file of inputs/ fills which table
  households: {file: households, rename: {HHID: household_id, TAZ: home_zone_id}}
sample: 10%                     # only when not all households: 5000, 10%, a list of ids or a file of them
```

Leave out what has its default (`seed: 0`, `method: eet`; the ActivitySim starters set `method: monte_carlo`, to draw as ActivitySim does). This machine's settings go in `local.yaml`, which is not in Git, and nowhere else: its folders (`inputs_dir:`, `skims_dir:`, `runs_dir:`), `memory:`, `cores:`, `chunk_mb:` and `heartbeat:`. A key that `check` does not know stops it, with a message: do what it says.

### Change a model

Look first whether `project.yaml` says `extends:`. Suggest Git before the first change, so that `git diff` shows them all.

| to change | in a project with models of its own | in one that says `extends:` |
|---|---|---|
| a named number | `constants.yaml` | the one line in its `constants.yaml` |
| a coefficient | the CSV beside the model in `packages/NAME/models/` | `coefficients:` in `project.yaml`, by step: a line for each value (`coef_ivt[work]: -0.02`), or a CSV of only the changed rows (`STEP: my_rows.csv`, with `name,index,value`), as `calibrate --accept` and the app write in `coefficients/` |
| a step's settings, or which steps run | `packages/NAME/models/STEP.yaml`, or the names in `packages/NAME/package.yaml` | `steps:` in `project.yaml` (below); never copy `package.yaml` |
| a model's terms | `packages/NAME/models/STEP.yaml` (see the `choicegraph-specs` skill) | `choicegraph copy STEP`, then edit the copies; the parent's fixes to those files no longer arrive |

`coefficients:` and `steps:` go over a project's own files too. `check` notes it: read that before you quote a number of a CSV.

```yaml
steps:
  school_location: {shadow_pricing: null}         # null takes a setting out
  trip_scheduling: {with: {max_iterations: 50}}   # the step's other settings stay
  write_trip_matrices: null                       # takes the step out; check names a column that others then miss
  cdap: {after: vehicle_type_choice}              # moves it; also before: STEP, first_in: STAGE
  my_step: {after: auto_ownership}                # adds a step that has a file in the package's models/
```

Write `PACKAGE.STEP` when two packages have a step of that name. `check` says to delete a copy that you did not edit.

### The other keys

- **The run order is `run:` in `project.yaml`** (packages, `package.stage`, `loop:`), never in a `package.yaml`. It is the only list of packages: one it does not name does **not run**, and `choicegraph check` says so when its folder is in `packages/`.
- **Several run orders:** `run:` may be a mapping of names to lists; the first is the default and `--flow NAME` picks another (`reference/loops.md` and `choicegraph run --help`).
- **A demand and supply loop** is an entry of `run:` (`- loop: {name, max_iterations, until, steps}`); `reference/loops.md` has every key.
- **What a run keeps** is `save:`, such as `save: {reasons: 1%, checkpoints: all}` (default: no reasons, and checkpoints after each stage of a run that scenarios start from). `state: false`
  there keeps the results only (`outputs/`, and shadow prices), which saves most of the disk, but that run can't be explained,
  resumed or loaded again, and no scenario's loop can start from its road times: keep the base run whole. `margin: true`
  (default false) fills the choice log's `margin` column: how far ahead of the runner-up each choice came, with `method: eet`. A loop that does not settle: `--option save.passes=all`, then `outputs/loop_changes.csv` and `explain --pass K`.
- **Named numbers** (costs per mile, a walk speed) go in `constants.yaml`, read as `c.name` in a spec; a project that extends another overrides one value
  by listing it alone. A coefficient is an estimated value (see "An estimation" below); a constant is not.
- **Options** of the project's own are `options:` of `project.yaml`, each changed for one run with `--option name=value`
  (repeat the flag). They fill `{name}` in `inputs:` and reach a `data:` function.

## A scenario

A scenario is the project with a few things changed, in `scenarios/NAME.yaml` (`reference/scenarios.md`):

```yaml
description: driving costs 25 cents a mile
constants: {costPerMile: 25}
coefficients:
  tour_mode_choice:
    coef_ivt[work]: -0.03   # name[index/alternative]; for many, a CSV beside this file: tour_mode_choice: dearer.csv
```

It may also hold `inputs:`, `skims:` and `options:`, and start from another scenario with `extends: 2050`: write a future year once, with its own `inputs:` and
`skims:`, and each policy of that year as a scenario that starts from it (`reference/future-years.md`). A policy for some people alone, such as free fares from age 65, goes under `groups:`: the name of a segment of `segments.yaml`, and its own `skims: {times: }` and `constants:` (`reference/one-group.md`). To try other terms in a model, copy its spec and CSV into `scenarios/NAME/PACKAGE/models/`, change the copy, and name the folder with `specs: NAME` (`reference/other-terms.md`); compare a policy only with a run on the same model, so start the policy from that scenario. A scenario cannot change the seed, method, steps or household sample: that is another project, which `extends:` the base. `--scenario` also takes the path of a scenario file kept elsewhere, which ends in `.yaml`. When the user works from 2050 from now on, `choicegraph promote 2050 --keep-as today` makes it the project: every scenario keeps its numbers and the saved runs stay good. To give it away, or to change its model alone, `choicegraph new ../bay_2050 --from . --scenario 2050 --with-inputs` saves it as a project of its own (`reference/new-base.md`).
To compare shadow pricing methods, give a scenario `steps: {school_location: {shadow_pricing: {method: expected}}}`; nothing else of a step can change there. A policy with that method says `extends:` of that scenario, and is compared with its run. For a study, or a run on a sample of the households, prefer `expected`.

1. `choicegraph check . --scenario NAME`.
2. Run the base and the scenario with the same sample and seed: `choicegraph run .`, then `choicegraph run . --scenario NAME`
   (`--scenario a,b` runs several, at the same time when they fit in memory). A scenario with households of its own needs a sample in percent, `--sample 10%`.
3. `choicegraph compare NAME` prints the change of every total and summary with its 95% range, from one run of each side.
   **Report a change with its range. A line marked `?` may be chance: never report it as an effect of the scenario.** One marked `*` (traffic, transit
   riders) has no range: run both with `--seeds 4` for one (saved to `runs/base/seed_K/` and `runs/NAME/seed_K/`). The range holds chance alone, not how
   sure the coefficients and inputs are: say so, and see the next section. The tables are in `runs/NAME/compare/`. It stops when the two runs are of
   another sample or seed. `--models` adds what every model chose, and `choicegraph compare A,B,C` puts several side by side, each beside the scenario that it `extends:`, else the project. In a notebook or a script, `choicegraph.compare(".", ["A", "B"])` gives the same tables as Polars data frames (`found.totals`, `found.summaries[NAME]`, `found.models[NAME]`), with the remarks in `found.notes`.
4. **Who gains from it:** `choicegraph compare NAME --benefits`, in money and minutes a day by income, or `--by persons.age` (`reference/who-gains.md`). It needs `method: eet` and a `benefits:` block in the trip mode choice. Report the minutes and the share of income beside the money, and what is left out: costs of the scenario, tolls and fares received, crashes, emissions.
5. Whom does it help? Name a part of the population in `segments.yaml` (`low_income: {households: income < 50000}`) and add `--segment low_income`: no run is made again (`reference/segments.md`). `--parts` says how much each of its changes did, on average over their orders.
6. What must a toll or a fare be to reach a goal? Don't try scenarios by hand: `choicegraph find costPerMile --between 18 73 --until 'trip_mode_choice[AUTO]' --is -5%` makes 4 to 10 runs, in the background (`reference/find-a-value.md`). Report the value **with its range**; on exit code 1 no value gives the goal: say the nearest.

A scenario runs only the steps from its change on and takes the ones before from `runs/base`; the first line says how many (`taking 33 of 45 steps from runs/base`), or why every step runs. So run the project as it is first, with the same version and data.
Its loop and shadow prices start from those of `runs/base`, or of the run of the scenario that it starts from, when that run matches, and `compare` uses
the same run. `--base RUN` names another base run for all of this, and `--cold` runs every step afresh. `--option keep_shadow_prices=true` keeps the base's prices as they are.

## How sure a result is: a study

When the question is how far a result could be off, or which assumption matters most, don't write many scenarios: write one
`studies/NAME.yaml` (`reference/studies.md`):

```yaml
description: how far could transit demand be from our forecast?
runs: 100
scenarios: [free_transit]   # optional: run with the same draws, for the range of what it changes
vary:
  constants: {costPerMile: {from: -20%, to: +50%}}
  skims: {"*_FAR": {from: -20%, to: +20%, name: fares}}
  coefficients: {tour_mode_choice: {coef_ivt: {sd: 10%}}}
  estimations: [modes]      # every coefficient that this estimation fitted, by the errors of its fit
```

1. `choicegraph study NAME --plan` checks it and says how many runs it takes; `choicegraph study NAME --runs 5` tries it.
2. `choicegraph study NAME` makes the runs. It is a long command: run it in the background, and don't edit the project
   meanwhile. Stopped, it carries on when it is given again without `--again`; a higher `--runs` adds runs. In Python, `choicegraph.study(".", "NAME")` does the same and gives tables (`done.ranges["totals"]`); `choicegraph.load_study("runs/NAME")` opens one that ran.
3. Report the range beside the project's own value, and what moves it most. **Never report `moved most by` for a line with a
   `?`**, and say which numbers were varied: what the study does not vary is not in the range.

Ask the user for the ranges, or say that they are your own guess: they decide the answer. For coefficients that were fitted prefer `estimations:`, which reads the `estimations/NAME/covariance.csv` that `choicegraph estimate NAME --accept` writes.

The Results tab of `choicegraph ui` puts several studies side by side, with each run behind a number.

## A calibration

A calibration is one folder, `calibrations/NAME/`, with `calibration.yaml` and its target CSVs. `targets:` holds each target: a `summary:` written there with
`file:` (a CSV beside it with the summary's group columns and `target`) and `tolerance:`, or the name of a summary that has a target in `models/summaries.yaml`
(every run then prints `targets: NAME: N of M target rows inside`). With a survey project (the one an estimation reads), write `survey: ../../../survey` at the
top and leave `file:` out: each target with a `tolerance:` is then worked out from the survey, `n` included (`survey: {project: ..., weights: {tours: COLUMN}}`
with expansion weights, which a count or a sum needs). When you have only numbers from a survey, give the CSV an `n` column: all the observations of the row's
group (every work tour of the car group, not the ones by bike). The row is then held no tighter than twice its sampling error, and `check` warns where that
error is 25% of the target or more. **Tell the user about those rows and let them choose**: keep them, leave a row out with `no` in a `use` column, or take
small groups together. A target that no probabilities give (a Python summary, a `min` or `max`, trips by the mode of their tour) needs `link: TARGET` on the
entry of `parameters:` that moves it (`link: {target: TARGET, direction: down}` when a higher coefficient lowers it): each pass then reruns the models and
counts it, with drawing noise, so keep its tolerance above that noise. Name columns under the summary's `reads:`, not whole tables, or a pass runs too far.
`parameters:` names the coefficient cells to move (`rows: {model: "name[index/alt]"}` patterns with `*` and `a|b`, or `{re: "..."}`), with `group:`, `move:`,
`bounds:` and `keep_sign:` (and `link:`, the target rows a parameter follows, for such a target and for `method: log_ratio`; else `newton`, the default, needs
none). `run: {through: MODEL}` says where a pass stops; left out, it stops after the last model a target needs. Check it with `choicegraph check . --calibration
NAME` (it writes every parameter to `calibrations/NAME/parameters.csv`), run `choicegraph calibrate NAME`, read `runs/NAME/calibration/report.html`. The result
is the scenario `NAME`; nothing in the project changes until `choicegraph calibrate NAME --accept`, which writes the project's own coefficients CSV, or, for a
parent's or an extension's CSV, `coefficients/<model>.csv` with the moved rows, named under `coefficients:` in project.yaml. Try one on a few households with
`--sample 10%`; write counts for the whole population, as a sample's are held to its share. **Explore with the user before the first run**: `choicegraph
calibrate NAME --look [COLUMN]` (targets and survey beside the base run) and `--moves` (how far each shift may go), **search the web yourself** for what models in use by agencies and studies that pool many have, each with its link, as choicegraph does not say, then agree on targets, tolerances and
ranges. Each other way is a try, `calibrations/NAME/tries/TRY.yaml` with the keys that differ, run as `NAME.TRY` and listed by `--compare`; of an estimation
(`--look`, `--coefficients`) it is a specification. **Tell the user each line of `warnings.csv`**. In Python, `cg.Calibration(PROJECT, NAME)` and
`cg.Estimation(PROJECT, NAME)` do the same. One that was stopped, or used up its passes, goes on with `choicegraph calibrate NAME --resume` (`--passes N` counts
the ones done too), also after a target was changed. At the end it warns of shifts that the targets barely hold (`could_be_off` in `shifts.csv`): **tell the
user of these, even when every target is met**. Add a target that tells them apart, or leave one out. Set `move:` and `bounds:` for a coefficient that is no
constant (the default range, 5 either way, is made for constants; a nest's scale `mu[NEST]` keeps its valid range by itself), and leave time and cost as they
were estimated. What each kind of model can be calibrated to is in `reference/calibration-targets.md`.

**Traffic counts** are a target too, in a project with a road assignment: `counts: FILE.csv` in place of `summary:`, with `link_id`, `count` (vehicles in the
whole period), optional `period`, `error` (`5%`) and your own columns, and `by: [line, period]` to add rows up. It needs `link: {target: TARGET, where:
{period: AM}, direction: down}` on the constants that move it (each pass runs the loop whole). Move a few constants, never the trip matrix. Keep some counts
back in a second target with `objective: false`, and **tell the user if the gap there shrank too** (`reference/calibration-counts.md`).

In a project with a demand and supply loop, any other target's pass holds the road and transit times fixed. Run the loop first and lay its newest skims over
the project's (`skims: [skims.omx, ../runs/NAME/state/skims/iter_NN]`, a path from the folder of the skims), then calibrate with `run: {flow: NAME}`, a flow
without the loop, and run the loop with the scenario.

## An estimation

`choicegraph estimate NAME` (experimental) finds the coefficients that make what a survey's people chose most likely:
plain and nested logit, with nest scales, size weights and destinations, and also tour scheduling, `cdap`, joint tour
participation, trip destination, vehicle type and vehicle allocation. Read "What it cannot do yet" in `reference/estimation.md` first,
and for tours "Tours in rounds" and for vehicles "Vehicles" in `reference/estimation-models.md`.

1. The survey is a small project of its own that `extends:` yours. Its `inputs:` name the survey's tables, with the
   observed choices as columns, and the columns that an earlier model would have chosen (a work zone, a tour's start).
2. `estimations/NAME/estimation.yaml` names `survey:` and `models:`, fitted in that order (modes before the destinations
   that read their logsum), and `parameters:` for the coefficients to fit unless a model has a `<spec>.parameters.yaml`
   beside it, as an imported one does.
3. `choicegraph check . --estimation NAME` loads no data and says what the survey lacks. Do what it says.
4. `choicegraph estimate NAME`, then read `runs/NAME/estimation/report.md`: what was fitted, what was held and why, and the choosers left out. Tell the user all three.
5. Try the new values as the scenario `NAME_estimated` (`choicegraph run . --scenario NAME_estimated`). `choicegraph estimate NAME --accept` makes them the project's own, and leaves their errors for a study: only when the user asks.
6. To try another term, nest or attribute, `choicegraph estimate NAME --new SPEC` copies the model to `estimations/NAME/specifications/SPEC/`. Edit it there, fit it with `--specification SPEC`, and read `--compare SPEC`: log-likelihood, BIC and a test beside the project's model. Look at the signs too.
   Only when the user asks: `--specification SPEC --accept` puts it in place of the project's model and lists what to fit, calibrate and run again, or `--keep-as SCENARIO` makes it a scenario (compare a policy only with a run of the same model).

## Validating the base

`choicegraph validate` compares the saved base run with data that no calibration or estimation used (`validation/validation.yaml`,
with limits that the user sets: never pick them yourself). It runs no model; the app does all of it too (Run tab, Validate it). Check the file with `choicegraph check . --validation`; data that was used is shown apart and not counted (`reference/validation.md`).

## The app

`choicegraph ui PROJECT` opens the project in the app, in your browser (experimental; `reference/ui.md`). In a folder without a project, its first page opens
or makes one. Offer it for seeing or changing things: a model as a table with formulas in plain words, constants and settings, the run order, a run or a
calibration as it goes, and saved runs side by side. Its Explain tab shows one household's day on a map and why each choice was made: offer it when the
user asks if the days make sense. **A whole model** there says which groups chose an alternative more, why, part by part of the utility,
and the shares if only income or another number changed. Its Results tab shows how many could take each option beside how many did: offer it when a share looks wrong. After an edit, its Run tab runs only what
changed, from a run that kept checkpoints. It works on the project's own files. For yourself, `check`, `spec show`, `compare` and `explain` say the same.

The command serves until it is stopped, so run it in the background, with `--no-open` if the user's browser is not on
this machine, and give the user the whole address it prints, token included. It listens on 127.0.0.1 only: to use it from
another machine, pick a port with `--port N` and forward that port over SSH. `choicegraph mcp PROJECT` gives a chat without a shell tools to write, run and read scenarios, to say who gains and which change did what, and to calibrate and estimate what the project has set up.

## A big run

| you want | use |
|---|---|
| the run to stay inside some memory | `--memory 16` (GB or `80%`); the blocks of households are picked for that much |
| another number of blocks at once | `--workers 4`; `--workers 1` is one after another, in the least memory |
| the run to use fewer cores (shared machine, a fair timing) | `--cores 2` |
| a step to use less working memory | `chunk_mb:` in `local.yaml` (default 512) |

With nothing set, a large run goes in blocks, as many at once as the cores (up to 8, or half the logical processors where that is more) and the free memory allow. A small one (under about 33,000 households on 4 cores), or one that blocks
could change (a mean over every row in the project's own Python), is in one piece. Its first lines say why. `choicegraph check PROJECT --blocks` prints the plan: the phase of each step, the memory it should take, and each step that blocks cannot run, with the reason. Read it before you promise a memory bound:

- Steps where households meet before there are tours (shadow prices), and all before them, run once on everyone, in the shared phase. The rest go in
  blocks, and one of those where households meet (lot capacity) runs on everyone together between blocks. `blocks: 1` on a step (in its file, or under `steps:` in
  project.yaml) asks for that, for a mean, a rank or a count over all households; `blocks: 4` gives it a number of its own.
- When `inputs:` names no households file (an adapter makes them), the run cannot count them and is in one piece: give `--workers N`.
- `--until` does not go with blocks. `--checkpoint` and `--from` do, in any number of blocks, but not after a step that leaves work for the end of the run (`od_matrices`) nor in or after a loop.

The choices are the same in one piece, in blocks or on several workers. On a computer with many cores, `choicegraph tune PROJECT` times a few numbers of blocks at once (some minutes, with the computer otherwise quiet) and saves the best as `max_workers:` in local.yaml, a ceiling for later runs; `--dry-run` saves nothing. To measure how long a run takes on this computer and how much memory it needs, `choicegraph benchmark PROJECT` (three timed runs, the middle one counts; it changes nothing).

## When a run fails

- **Run `choicegraph check PROJECT` first**, then read the error. Without `--data`, `check` loads no data, so it cannot see a wrong value (`check --data` does) or threshold, and it
  checks skim names only once the skim store is there (the first run or `choicegraph compile` makes it). The error names the step, and the
  file and line of a spec problem. A run stops before any model runs when an input is wrong (a missing column, a code that is not declared,
  a link to a row that does not exist): fix the data or `inputs:` (`rename:`), not the model.
- **A chooser with no available alternative, or a blank utility,** stops the run and names the model and the chooser (blank terms are also
  written to `blank_utilities/MODEL.parquet` in the run folder). Fix the `availability:` rule or the missing data. Do not add a large
  negative constant to make it go away.
- **`FAILED in block 1, step 28 of 46: ...`** names the step and, when the project's own Python raised it, the file and line. `run.log` in
  the run's folder ends with the whole traceback and holds every step of every block.
- **Out of memory** (`died (exit code -9)`). Run with `--memory` below what the machine has; look at the peak printed per step, and
  `reference/workers-memory-chunks.md`.
- **A model that does not move when a coefficient changes** is usually read from a different file than the one edited: `choicegraph check
  PROJECT --verbose` lists the files the project replaces, and `choicegraph config PROJECT` the coefficient rows, constants and settings it
  changes.
- **Last resort:** `skip_failed_households` in `project.yaml` (or `--option skip_failed_households=0.01%`; a count such as `10` also works)
  lets a run go on without the households whose chooser has no alternative or blank utilities, up to that limit. Use it only when the user
  agrees. The run says how many it left out, and `outputs/skipped_households.parquet` lists each with the clause that left nothing: report
  the count, and say that the skipped households are not a random sample.

## Tell the user

Say what you ran (the command, the sample size, the option values), where the results are, what every `warning:` of it said,
and what is not done: a run on 1,000 households is a check, not a result. Say when `check` was clean but no run was made.
