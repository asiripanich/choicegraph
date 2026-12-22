---
name: choicegraph-projects
description: Set up and run a choicegraph project - make one with `choicegraph new`, point it at data with `inputs:`, set constants and options, arrange the run order, run it, read the results, and deal with a run that is slow, runs out of memory or fails. Use when starting a project, wiring in data, running or rerunning one, or finding why a run failed.
---

# Set up and run a choicegraph project

A project is a folder: `project.yaml` at the top, `constants.yaml` for named numbers, `packages/NAME/`
for the models, `inputs/` for the data, and `runs/NAME/` for what a run saved. A run is one year, one
state: there is no year anywhere.

Read a reference page when you need its rules, not all of them first:

- `reference/quickstart.md`: install, make a project, bring data, run, read the results (the MTC example, end to end).
- `reference/inputs.md`: `inputs:`, adapters, random draws, runs on a sample, constants, input checks.
- `reference/loops.md`: the run order in `project.yaml`, and demand and supply loops.
- `reference/workers-memory-chunks.md`: `--memory`, `--workers`, `--cores`, `--blocks`, `chunk_mb`: which one when.
- `reference/calibration.md`: targets, `calibrations/NAME/calibration.yaml`, `choicegraph calibrate`, examples and limits.
- `reference/commands.md`: every `choicegraph` command with its options.

## Steps

1. **Make the project.** `choicegraph new NAME --from mtc` (or `mwcog`, `sandag`, or the folder of another
   project). It extends the starter, holds only what you change and takes later fixes to the starter; `--copy`
   gives it every file instead. The starter's `README.md` says where to get its data; the
   command's last line says the next step. To change a few coefficients, write `coefficients: {STEP: my_rows.csv}` in
   `project.yaml`. To change a model, `choicegraph copy STEP` puts its files into the project's own
   `packages/NAME/models/`, where they replace the parent's (the `choicegraph-specs` skill, if installed, says how to
   edit a spec). To change one step's settings
   (its `with:`, say), take a step out, move it or add one, never copy `package.yaml`: write `steps:` in
   `project.yaml`, by the step's name, for example
   `steps: {school_location: {shadow_pricing: null}}` (null takes a setting out),
   `free_parking: null` (takes the step out), `cdap: {after: auto_ownership}`
   (moves it; also `before:`, `first_in: <stage>`; write `<package>.<step>` when two packages have a step of that
   name), or the name of a step that has a
   file in the package's `models/` and is not listed, with a place (adds it).
2. **Bring the data.** Put the files in `inputs/`, or name their folder with `inputs: FOLDER` in `local.yaml`
   (`--inputs FOLDER` for one run). `inputs:` in `project.yaml` says which file fills which table
   and how its columns are renamed (`reference/inputs.md`). Never invent a table or column name:
   `choicegraph tables PROJECT` lists what exists.
3. **Check without running.** `choicegraph lint PROJECT` checks every spec, link and file header without
   loading data, and lists each column a step reads that no input file holds, with the nearest name.
   Fix every line it prints before a run. `choicegraph config PROJECT` prints each `project.yaml` value
   with the file it came from, and `choicegraph graph PROJECT` draws the steps in their run order.
4. **Run it small first.** `choicegraph run PROJECT --sample 1000`. The first run builds the skim
   store and compiles kernels, so it is slower; `choicegraph compile PROJECT` does that without a run.
   In a file or a pipe each step prints its time and memory as it ends; a terminal shows one screen, and
   `run.log` in the run's folder has the rows. `choicegraph runs PROJECT` lists every saved run with its
   time, peak memory, households and disk, so quote those from it.
5. **Run it all.** Leave `--sample` out. A big run needs one option:
   `--memory GB`. See "A big run" below.
6. **Read the results.** A run is saved to `runs/NAME/` (`--name NAME`, default `base`; a rerun under the same
   name replaces it). `choicegraph runs PROJECT` lists the saved runs. The files to open are in
   `runs/NAME/outputs/PACKAGE/` (Parquet and CSV; the starter README names them). `choicegraph explain RUN MODEL
   --shares` says how a model's choices split; without `--shares`, and with `--where option=WALK` or `--where
   key=ID`, it says why, from the saved run (no rerun needed).
7. **After an edit,** `choicegraph status RUN PROJECT` says which steps of a saved run are stale. It loads no
   data. To rerun only the stale steps, the run needs checkpoints from before them: save them in the first run
   (`--checkpoint all`, or `save: {checkpoints: all}` in `project.yaml`; the default is none). Then
   `choicegraph run --from runs/NAME --name NEW` starts at the latest checkpoint before the first stale step and
   writes the finished run beside the old one (`--resume-after STEP` picks another; the project is left out).
   A run saved without checkpoints fails with "a finished run, with nothing left to run": rerun it whole with
   `--checkpoint all`, or use `--until STEP` to make one checkpoint.

## The files you edit most

`project.yaml` (a small one; the starters hold more):

```yaml
run: [activitysim]              # the packages to run, in order
skims: skims.omx                # inputs/skims.omx
inputs:                         # which file of inputs/ fills which table
  households: {file: households, rename: {HHID: household_id, TAZ: home_zone_id}}
sample: 10%                     # only when not all households: 5000, 10%, a list of ids or a file of them
```

Leave out what has its default (`seed: 0`, `method: eet`). This machine's settings go in `local.yaml`, which is
not in Git: its folders (`inputs:`, `skims:`, `runs:`), `memory:` and `cores:`.

- **The run order is `run:` in `project.yaml`** (packages, `package.stage`, `loop:`), never in a
  `package.yaml`. It is the only list of packages: one it does not name does **not run**, and `choicegraph lint` says
  so when its folder is in `packages/`.
- **Several run orders:** `run:` may be a mapping of names to lists; the first is the default and
  `--flow NAME` picks another (`reference/loops.md` and `choicegraph run --help`).
- **A demand and supply loop** is an entry of `run:` (`- loop: {name, max_iterations, until, steps}`);
  `reference/loops.md` has every key.
- **Named numbers** (costs per mile, a walk speed) go in `constants.yaml`, read as `c.name` in a spec; a
  project that extends another overrides one value by listing it alone. Coefficients are what calibration
  changes; constants never change.
- **Options** of the project's own are `options:` of `project.yaml`, each changed for one run with `--option name=value`
  (repeat the flag). They fill `{name}` in `inputs:` and reach a `data:` function.
- **A scenario** is `scenarios/<name>.yaml` holding only what changes: `constants:`, `coefficients:`
  (`model: rows.csv`, a CSV beside the file with only the changed rows: name, index, value), `inputs:`,
  `skims:`, `options:`. `choicegraph run . --scenario NAME` saves to `runs/NAME/` with the base's seed;
  `lint`, `config` and `status` take `--scenario` too. A scenario cannot change the seed, method, steps,
  specs or household sample: that is a project that `extends:` the base. `--scenario a,b` runs them a
  process each, as many at once as fit `--memory` (`--at-once 1`: in turn). **Before you report a change, check that it is not chance:** run the base and the
  scenario with the same `--seeds 5` (`choicegraph run . --seeds 5`, then `choicegraph run . --scenario NAME --seeds 5`;
  saved to `runs/NAME/seed_K/`), and `compare NAME` prints the mean change with its 95% range; a `?` marks a change
  that may be zero. `--seed K` runs one other seed. `compare` stops when two runs are of different household samples
  or seeds (`--anyway` goes on). A scenario's loop starts from `runs/base`'s final road times when that run
  finished with the same seed, flow, packages, mode and options, and its shadow prices from the base's, zone
  by zone where the target is unchanged (`--cold`: from the project's skims and fresh prices).
  `choicegraph compare NAME` (`--base RUN`) writes `runs/NAME/compare/`: every summary as
  `<value>_base`, `<value>_scenario`, `<value>_change`, trip matrix totals, VMT/VHT from links.parquet
  (VMT needs `distance:` in the assignment's `links:`), time, peak memory and loop passes; households
  either run skipped are left out of both.
- **A calibration** is one folder, `calibrations/NAME/`, with `calibration.yaml` and its target CSVs.
  `targets:` holds each target: a `summary:` written there with `file:` (a CSV beside it with the
  summary's group columns and `target`) and `tolerance:`, or the name of a summary that has a target in
  `models/summaries.yaml` (every run then prints `targets: NAME: N of M target rows inside`).
  `parameters:` names the coefficient cells to move (`rows: {model: "name[index/alt]"}` patterns with
  `*` and `a|b`, or `{re: "..."}`), with `group:`, `move:`, `bounds:` and `keep_sign:` (and `link:`, the target
  rows a parameter follows, for `method: log_ratio`; `newton` is the default and needs none). `run: {through: MODEL}`
  says where a pass stops; left out, it stops after the last model a target needs. Check it with
  `choicegraph lint . --calibration NAME` (it writes `calibrations/NAME/parameters.csv`, every parameter
  with its file, value, limits and linked targets), run `choicegraph calibrate NAME`, read
  `runs/NAME/calibration/report.html`. The result is the scenario `NAME`; nothing in the project changes
  until `choicegraph calibrate NAME --accept`, which writes the project's own coefficients CSV, or, for a
  parent's or an extension's CSV, `coefficients/<model>.csv` with the moved rows, named under `coefficients:` in
  project.yaml. Try one on a few households with `--sample 10%`. A fitted summary must be of the model's own chooser table,
  and a model inside a loop needs `run: {flow: NAME}` naming a flow without the loop
  (`reference/calibration.md`).

## A big run

| you want | use |
|---|---|
| the run to stay inside some memory | `--memory 16` (GB or `80%`); choicegraph picks the blocks of households |
| the run to use more cores | `--workers 4` (or `auto`): four blocks at once |
| the run to use fewer cores (shared machine, a fair timing) | `--cores 2` |
| a step to use less working memory | `chunk_mb:` (default 256) |

With nothing set, the run uses the memory available at start less 10% of the machine's, and runs in one
piece if that fits. `choicegraph lint PROJECT --blocks` prints the plan without running; read it before you
promise a memory bound, because a project with a step where households meet (capacity, shadow prices) or no
household count in `inputs:` runs in one piece whatever `--memory` or `--blocks` says, and the run prints why. The choices are
the same in one piece, in blocks or on several workers, so you can change these without redoing a
calibration. `--from`, `--until` and `--checkpoint` do not go with blocks.

## When a run fails

- **Run `choicegraph lint PROJECT` first**, then read the error. `lint` loads no data, so it cannot see a
  misspelt skim name (`od.car_cst`), or a wrong threshold; those stop only the run.
  The error names the step, and the file and line of a spec problem. A run stops before
  any model runs when an input is wrong (a missing column, a code that is not declared, a link to a row that
  does not exist): fix the data or `inputs:` (`rename:`), not the model.
- **A chooser with no available alternative, or a blank utility,** stops the run and names the model and the
  chooser (blank terms are also written to `blank_utilities/MODEL.parquet` in the run folder). Fix the
  `availability:` rule or the missing data. Do not add a large negative constant to make it go away.
- **`FAILED in block 1, step 28 of 46: ...`** names the step and, when the project's own Python raised it, the file and
  line. `run.log` in the run's folder ends with the whole traceback and holds every step of every block.
- **Out of memory** (`died (exit code -9)`). Run with `--memory` below what the machine has; look at the peak printed per step, and
  `reference/workers-memory-chunks.md`.
- **A model that does not move when a coefficient changes** is usually read from a different file than
  the one edited: `choicegraph config PROJECT` says which file each value came from.
- **Last resort:** `skip_failed_households` in `project.yaml` (or `--option skip_failed_households=0.01%`; a
  count such as `10` also works) lets a run go on without the households whose chooser has no alternative or
  blank utilities, up to that limit. Use it only when the user agrees. The run says how many it left out, and
  `outputs/skipped_households.parquet` lists each with the clause that left nothing: report the count, and
  say that the skipped households are not a random sample.

## Tell the user

Say what you ran (the command, the sample size, the option values), where the results are, and what is
not done: a run on 1,000 households is a check, not a result. Say when `lint` was clean but no run was made.
