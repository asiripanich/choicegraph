---
name: choicegraph-projects
description: Set up and run a choicegraph project - make one with `choicegraph new`, point it at data with `inputs:`, check whether input files and skims are all right, set constants and options, arrange the run order or turn a model off, run it, read, chart and explain the results of a run, open it in the app or connect an AI chat, and deal with a run that is slow, runs out of memory or fails. Use when starting a project, wiring in or checking data, running or rerunning one, asking why a result came out as it did, or finding why a run failed.
---

# Set up and run a choicegraph project

A project is a folder: `project.yaml` at the top, `constants.yaml` for named numbers, `packages/NAME/`
for the models, `inputs/` for the data, and `runs/NAME/` for what a run saved. A run is one year, one
state: there is no year anywhere.

Other skills: `choicegraph-scenarios` for what-if questions, comparing runs, who gains and how sure a result is;
`choicegraph-calibrate` to match targets, a survey or traffic counts; `choicegraph-specs` to change a model's terms.

**Survey and household files can hold real people.** All that you print goes to the company that runs your model. Print the header alone first
(`head -1 FILE`), then load only the columns that the job needs, and print totals and shares, never rows. Never print names, phone
numbers, addresses or coordinates. Leave out groups of fewer than 20 people. If a file holds such columns, tell the user that choicegraph
does not need them, and suggest a copy without them, kept out of Git.
`choicegraph explain --where household=ID` prints one household's choices: ask first when the households are not synthetic.

Read a reference page when you need its rules, not all of them first. `choicegraph COMMAND --help` has every option of a command.

- `reference/quickstart.md`: install, make a project, bring data, run, read the results (the MTC example, end to end).
- `reference/packages.md`: every key of `project.yaml`, the run order, `package.yaml` and step files.
- `reference/changing-a-project.md`: `steps:` for one step, `coefficients:` for a few values, `extends:` for another project's files.
- `reference/inputs.md`: `inputs:`, adapters, random draws, runs on a sample, constants, input checks.
- `reference/run-output.md`: what is in a run's folder, what `save:` keeps, a run that failed.
- `reference/explain.md`: ask why choosers chose what they chose, what would change it, and what cannot be explained.
- `reference/loops.md`: the run order in `project.yaml`, and demand and supply loops.
- `reference/workers-memory-chunks.md`: `--memory`, `--workers`, `--cores`, `--blocks`, `chunk_mb`: which one when.
- `reference/ui.md`: the app, `choicegraph ui`, and what it writes. Its pages: `reference/ui-start.md`, `reference/ui-project.md`,
  `reference/ui-model.md`, `reference/ui-run.md`, `reference/ui-results.md`, `reference/ui-whole-model.md`, `reference/ui-location.md`, `reference/ui-map.md`, `reference/ui-pictures.md`, `reference/ui-roads.md`.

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
   with the file it came from, and `choicegraph graph PROJECT` draws the steps in their run order. With the data there, `choicegraph check PROJECT --data` reports every bad row and skim value at once, with no model run: this is the answer to "are my files all right?". It makes the skim store too, so run `choicegraph check` once more after it, which then checks the skim names.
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

## Tell the user

Say what you ran (the command, the sample size, the option values), where the results are, what every `warning:` of it said,
and what is not done: a run on 1,000 households is a check, not a result. Say when `check` was clean but no run was made.

## When a run fails

- **Run `choicegraph check PROJECT` first**, then read the error. Without `--data`, `check` loads no data, so it cannot see a wrong value (`check --data` does) or threshold, and it
  checks skim names only once the skim store is there (the first run, `choicegraph compile` or `check --data` makes it). The error names the step, and the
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

## The files you edit most

`project.yaml` of a project that extends nothing (one that extends a starter needs only `extends:` and what it changes):

```yaml
run: [activitysim]              # the packages to run, in order
skims: skims.omx                # inputs/skims.omx
inputs:                         # which file of inputs/ fills which table
  households: {file: households, rename: {HHID: household_id, TAZ: home_zone_id}}
sample: 10%                     # only when not all households: 5000, 10%, a list of ids or a file of them
```

Leave out what has its default (`seed: 0`, `method: eet`; the ActivitySim starters set `method: monte_carlo`, to draw as ActivitySim does). This machine's settings go in `local.yaml`, which is not in Git, and nowhere else: its folders (`inputs_dir:`, `skims_dir:`, `runs_dir:`), `memory:`, `cores:`, `chunk_mb:` and `heartbeat:`. A key that `check` does not know stops it, with a message: do what it says. `history/` is the log of every change of the settings, with who, when and the value before: choicegraph writes it, so never edit it, and keep it in Git.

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
  by listing it alone. A coefficient is an estimated value (see the `choicegraph-calibrate` skill); a constant is not.
- **Options** of the project's own are `options:` of `project.yaml`, each changed for one run with `--option name=value`
  (repeat the flag). They fill `{name}` in `inputs:` and reach a `data:` function.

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

## The app

`choicegraph ui PROJECT` opens the project in the app, in your browser (`reference/ui.md`). In a folder without a project, its first page opens
or makes one. Offer it for seeing or changing things: a model as a table with formulas in plain words, constants and settings, the run order, a run or a
calibration as it goes, and saved runs side by side. Its Explain tab shows one household's day on a map and why each choice was made: offer it when the
user asks if the days make sense. **A whole model** there says which groups chose an alternative more, why, part by part of the utility,
and the shares if only income or another number changed. Its Results tab shows how many could take each option beside how many did: offer it when a share looks wrong. After an edit, its Run tab runs only what
changed, from a run that kept checkpoints. It works on the project's own files. For yourself, `check`, `spec show`, `compare` and `explain` say the same.

The command serves until it is stopped, so run it in the background, with `--no-open` if the user's browser is not on
this machine, and give the user the whole address it prints, token included. It listens on 127.0.0.1 only: to use it from
another machine, pick a port with `--port N` and forward that port over SSH.

## Skills or the AI chat

These skills are for an assistant that edits files and runs commands. `choicegraph mcp PROJECT` is for one that only asks: it gives an AI chat, such as the
Claude desktop app, tools to write, run and read scenarios and to calibrate and estimate, and it prints how to connect. `choicegraph ui --mcp PROJECT` opens the app on the page Connect to AI,
which connects the Claude desktop app by a button and any other assistant by an address, for as long as the app runs. Beside the app it guides the person: it
knows the page that is open, opens another and points at a button. It never shows a household, a person or a small group, which a skill can only ask
of you, but for the simulated household on the person's screen where `project.yaml` says `ai_chat: {share_simulated: true}`, which is the user's to decide and never yours, and never for survey records. Suggest it when the user wants to ask questions without files, or when an AI may not read
their data. If you have both, ask about results with its tools (`about_project`, `results`) and change files with the skills.
