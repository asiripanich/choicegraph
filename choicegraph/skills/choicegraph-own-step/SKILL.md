---
name: choicegraph-own-step
description: Add your own code to a choicegraph project - a Python step, a summary (a table that every run writes), or a new kind of model in an extension. Use when a model or calculation is not one of the shipped steps, when a step must read or write columns, when a run in blocks refuses a step, or when porting Python from an ActivitySim extensions/ folder.
---

# Write your own step in a choicegraph project

Code goes in a package folder and is named in YAML. Every step says which tables and columns it reads
and writes, so `choicegraph check` checks a run before it starts and a run in blocks knows where the step
may go. The worked example is `examples/own_code` in the choicegraph repository (an installed copy has no
`examples/`; `reference/write-your-own-step.md` quotes its files, which are tested).

Read a reference page when you need its rules, not all of them first:

- `reference/write-your-own-step.md`: the walk-through: a step, a summary, an extension kind, blocks, coming from ActivitySim.
- `reference/steps.md`: the rules of a Python step: `reads:` and `writes:`, table steps, step-object steps, keys of new rows.
- `reference/summaries.md`: a summary, the table it writes, and targets.
- `reference/extensions.md`: a pip package that adds steps, kinds or spec types.
- `reference/kinds.md`: how a kind binds a model to its choosers in chunks (read it before writing a kind).

## Steps

1. **Pick the smallest way that works** (a table in `reference/write-your-own-step.md`, "Which way to write it"):
   a Python step (plain Polars) first; a summary for something that only counts or totals; an
   extension kind or step (a pip package) only for code that several projects share or a choice that a
   spec alone cannot run. Most of what an ActivitySim `extensions/` folder holds is the first or second.
2. **Find the names to read and write.** `choicegraph tables PROJECT` lists every table and column;
   `choicegraph trace tours.cars PROJECT` says where a column comes from and who uses it. Never
   invent a column.
3. **Write the function** in `packages/NAME/steps.py` (a new package folder, or a file in an existing
   one), say what it `reads:` and `writes:` in `packages/NAME/models/STEP.yaml`, and list STEP in
   `packages/NAME/package.yaml` (see below).
4. **Name the package in `run:`** of `project.yaml`, after the steps that make what it reads. A package that `run:`
   does not name does not run, and `choicegraph check` says so.
5. **`check` until clean.** `choicegraph check PROJECT`. It reads the function's code and flags a `step.table(...)`
   that the step did not list under `reads:`. It does not see a column that a table step uses and did not list: that
   stops the run, with the column named. `choicegraph graph PROJECT` draws what the step reads and writes.
   A table step that reads one table and writes columns of another (`reads: [tours.home_zone, zones.zone_id]`,
   `writes: [zones.tours_out]`) takes both tables as arguments and returns the written table's key and
   columns, here `zone_id` and `tours_out`; give it every zone key it should fill (join, then fill nulls).
6. **Run it small** (`choicegraph run PROJECT --sample 500`) and look at the column or table it made.
7. **Try it in blocks** when the project will run large: `choicegraph check PROJECT --blocks` shows the phase of each step, and
   a short run with `--blocks 2` should give the same counts as one piece (see "Blocks" below). `check --blocks`
   prints each refused step after its "no problems" line, and a run with `--blocks` stops on the same lines.

## A Python step

`package.yaml` lists the steps by name, under stages:

```yaml
steps:
  cars: [cars_per_worker]              # cars is a stage, a name so that run: can place it
```

`models/cars_per_worker.yaml` is the step. The file, the function and the name in `package.yaml` are the same word:

```yaml
python: steps.cars_per_worker          # file steps.py, function cars_per_worker
description: cars each household owns per worker, for the final households table
reads: [households.auto_ownership, households.num_workers]
writes: [households.cars_per_worker]
```

`steps.py`, a table step: the tables named under `reads:` are the function's arguments (Polars frames),
and it returns the key and the columns it writes. This one is the tested `examples/own_code` step:

```python
import polars as pl


def cars_per_worker(households: pl.DataFrame) -> pl.DataFrame:
    """Cars per worker, after auto ownership has run. A household with no workers divides by one."""
    return households.select(
        "household_id",
        cars_per_worker=pl.col("auto_ownership") / pl.max_horizontal(pl.col("num_workers"), 1),
    )
```

`project.yaml`, its `run:`:

```yaml
run: [activitysim, mysteps, activitysim.outputs]   # after the models, before the step that writes the final tables
```

`activitysim.outputs` is a stage of its own in the ActivitySim starters: placed last, the final tables
(`final_households`...) hold the new column too.

A step that makes or removes rows, adds links, draws random numbers or publishes a measure takes `step`
as its argument instead (a "step-object step"); `reference/steps.md` lists what `step` offers.

Rules that bite:

- **`reads:` and `writes:` are complete.** A table (`households`) gives every column; name the columns
  (`households.auto_ownership`) and the step is given only those, which is faster and uses less memory.
  A column the step uses but did not name fails the run, and `check` refuses a name nothing declares.
- **The choice of a model of your own is not a column** unless its file says `as:` at the top (`as: tour_mode` in
  `models/tour_mode.yaml` makes `tours.tour_mode` for the rest of the run; `as: {moving: move}` makes a true
  or false column). A step that reads the choice needs that, or reads `log` (below). `choicegraph trace` may
  name the model as the writer while `check` still refuses the column: add `as:`. The ActivitySim models set theirs already.
- **A step that reads `log`** (the choice log) lists `log` under `reads:`.
- **New rows** (tours, trips) get keys from the step; read "Keys of new rows" in `reference/steps.md`.
- **Draws:** use `step.draw(name, keys)`, one number for each key (`world.draw(name, keys)` in an adapter), never `numpy.random`: draws that
  depend on the seed and the key give the same choice in every run and every block.
- **Order matters:** `run:` places a package's stages (`mysteps.cars`), the names above the lists in `package.yaml`. Put
  a step's stage after the steps that make what it reads.

## A summary

A step that only counts or totals what the run made is a summary, in the package's `models/summaries.yaml`.
It runs once on every household, at the end, and writes a table to `outputs/PACKAGE/summaries/NAME.csv`.
This one is the tested `examples/own_code` summary, with its function:

```yaml
summaries:
  car_sufficiency: {python: steps.car_sufficiency, reads: [households.auto_ownership, households.cars_per_worker]}
```

```python
def car_sufficiency(households: pl.DataFrame) -> pl.DataFrame:
    """How many households have no car, fewer cars than workers, or enough cars."""
    group = (
        pl.when(pl.col("auto_ownership") == 0)
        .then(pl.lit("no car"))
        .when(pl.col("cars_per_worker") < 1)
        .then(pl.lit("fewer cars than workers"))
        .otherwise(pl.lit("enough cars"))
    )
    return households.group_by(group.alias("group")).agg(households=pl.len()).sort("group")
```

**Name the columns a summary reads.** `reads: [households]` works, but loads every column of the table and those of
other tables that its derived columns read. A count of rows, a share or a mean needs no code
at all: `reference/summaries.md` has the four kinds (share, distribution, statistic by group, Python).
A run in blocks adds those up block by block, but a Python summary that reads a household table loads its
columns for the whole region. For a ratio or a rank, count and sum by group with a statistic and let the
Python summary take those (`summaries: [trips_by_zone, persons_by_zone]`) instead of the tables.

## Blocks and chunks

A large run goes in blocks by itself (`--blocks`, `--memory` and `--workers` overrule it), which cuts the households into parts.
A step that needs everybody says `blocks: 1` (beside its `reads:` and `writes:`), and then runs on every household together. Without it:

| the step | in a run in blocks |
|---|---|
| reads or writes columns of households, persons, tours or trips | runs in every block, on that block's rows |
| works out one number from all the rows (the mean income, a total, a rank) | runs in every block and **gets its block's number**. `check` and the run name the line in a note, where the code shows it. Give the step `blocks: 1`, or work it out in the `python:` function of the input |
| reads a table the blocks divide (tours, persons...) and writes a column of a table every block holds whole (zones) | **refused**, with the step named: each block would write its own households' answer. Give the step `blocks: 1`, or write the total as a summary when no later step reads it (a per-zone total is a Python summary, which runs once at the end) |
| writes a whole table | **refused**, with the step named: the same way out |
| reads the choices of earlier models from `log` | runs in every block, and sees every earlier choice of that block's households |
| reads only `log` and writes nothing | runs once, in the combine phase, on the whole log |

A step that must hold many rows at once splits its own work with `step.row_chunks(frame, bytes_per_row)`; a
model kind binds only through `step.run`, `step.model_chunks`, `step.chunks`, `step.row_chunks` or
`with step.all_at_once("why"):`, so it obeys the run's `chunk_mb`. Anything else stops the run
with an error that names the step. `reference/kinds.md` has the calls.

## A kind or a step of your own (an extension)

Only when a Python step cannot do it, such as a choice that must come out at a target share. It is a small
pip package:

- `pyproject.toml` registers it under the entry point group `choicegraph.packages` (`av = "cg_av"`).
- It imports from `choicegraph.extend` alone (`Kind`, `never`, `ExtensionStep`, `ChoiceResult`, `SpecError`, ...).
- Its module lists `KINDS = {...}`, `STEPS = {...}` or `SPEC_TYPES = {...}`.
- A project uses it as `kind: av.target_share` at the top of a model's file, or `use: ext.step` in a step's own
  `models/STEP.yaml`, with settings under `with:`.
  It does not name the extension in `run:`.
- Every kind gives `meets`: `never`, or a function that returns why households meet inside it (a share of all
  of them). A run in blocks then runs that step on every household together.
- Test the pieces without a run, and call `choicegraph.testing.assert_chunking(project)` on a small project.

`reference/extensions.md` has every field and quotes the working example `examples/own_code/cg_av`.

## Coming from ActivitySim

`reference/write-your-own-step.md` ends with a table of ActivitySim's calls and what replaces each
(`@workflow.step` becomes a listed function, `state.get_dataframe` becomes the table argument, a step that
totals a column for a report becomes a summary, a loop that reruns a model until a share is right becomes a kind
that solves for it). A model whose ActivitySim code is only a logit is not code at all: it is a spec and
a CSV (the `choicegraph-specs` skill).

## Tell the user

Tell counts and ranges, not rows: households and persons can be records of real people, and what you print goes to the company that runs your model.

Say which files you added or changed, what `check` said, what the small run made (rows and the new
column's range), and whether you tried `--blocks 2`. A step that passes `check` has not been run.
