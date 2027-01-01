<!-- Copied from docs/models/write-your-own-step.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Write your own step

**Put a Python file in a package folder, give the step a file in `models/`, list its name in
`package.yaml`, and name the package in `project.yaml`.** That is a step of your own. Every step says which tables and columns it reads and
writes, so `choicegraph check` can check the run before it starts and a run in blocks knows where it may go.


```text
myregion/
  project.yaml                 names the package in run:
  packages/mysteps/
    package.yaml               lists the step by name
    models/cars_per_worker.yaml   what the step is
    steps.py                   your Python
```

Sections 1 and 2 add a step and a summary to `myregion`, the project that [Quickstart](https://cg.amarin.dev/stable/quickstart.html) makes. Any
project with the MTC starter's models works the same way. The code is quoted from
[`examples/own_code`](https://cg.amarin.dev/stable/examples.html#own_code), which has the finished files and the model of
[section 4](#4-a-kind-of-your-own-av-ownership) too.

## 1. A Python step

In `myregion`, make the folder `packages/mysteps/models/` and write the three files below into `packages/mysteps/`.
Then change one line of `project.yaml`.

`steps.py` is plain Polars. This function reads the households and gives each one a new column:

`packages/mysteps/steps.py`:

```python
import polars as pl


def cars_per_worker(households: pl.DataFrame) -> pl.DataFrame:
    """Cars per worker, after auto ownership has run. A household with no workers divides by one."""
    return households.select(
        "household_id",
        cars_per_worker=pl.col("auto_ownership") / pl.max_horizontal(pl.col("num_workers"), 1),
    )
```

The step's file names the function (`steps.cars_per_worker` is the file `steps.py`, the function
`cars_per_worker`) and says what it reads and writes:

`packages/mysteps/models/cars_per_worker.yaml`:

```yaml
python: steps.cars_per_worker
description: cars each household owns per worker, for the final households table
reads: [households.auto_ownership, households.num_workers]
writes: [households.cars_per_worker]
```

`package.yaml` lists the step by the name of its file, under a stage of your choosing:

```yaml
# packages/mysteps/package.yaml
steps:
  cars: [cars_per_worker]
```

`project.yaml` then names the package in `run:`. Here it runs after ActivitySim's models, whose car ownership it reads,
and before `activitysim.outputs`, which writes the final tables:

```yaml
# project.yaml
run: [activitysim, mysteps, activitysim.outputs]    # it was run: [activitysim]
```

> A package that `run:` does not name does not run. `choicegraph check` says so when its folder is in `packages/`.

Check it, then run it:

```console
$ choicegraph check .
$ choicegraph run . --sample 1000
```

`runs/base/outputs/activitysim/final_households.parquet` now has the column `cars_per_worker`, and any later step or
summary can read `households.cars_per_worker`. The rules for the function (a table step, a step that takes `step`,
`reads:` and `writes:`) are on [Python steps](steps.md).

## 2. A summary

A step that only counts something, or totals a column, is a [summary](summaries.md). It runs once on every
household, at the end of the run, and writes a table to `outputs/<package>/summaries/`. Add this function to the end
of the same `steps.py`:

`packages/mysteps/steps.py`:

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

and name it in a new file, `summaries.yaml`:

`packages/mysteps/models/summaries.yaml`:

```yaml
summaries:
  car_sufficiency: {python: steps.car_sufficiency, reads: [households.auto_ownership, households.cars_per_worker]}
```

`package.yaml` does not list it. Run the project again, and `runs/base/outputs/mysteps/summaries/car_sufficiency.csv`
has the counts.

> **Name the columns a summary reads**, `reads: [households.auto_ownership, households.cars_per_worker]`, and only
> those columns are loaded. `reads: [households]` works too, in one piece and in blocks, but loads every column of
> households and the columns of other tables that its derived columns read.

## 3. Which way to write it

| you want to | write | where |
|---|---|---|
| add or change columns, make rows, draw random numbers | a [Python step](steps.md) | `models/<step>.yaml`, with `python:` |
| count or total what a run made | a summary | `models/summaries.yaml`, with `python:` |
| a ready-made step with settings of its own, such as road assignment | an extension step (`STEPS`) | an installed pip package, named `use: ext.step` in `models/<step>.yaml` |
| a choice that a spec alone cannot run (a target share, sampled destinations) | an extension kind (`KINDS`) | an installed pip package, named `kind: ext.kind` in the model's file |

Start with the first two. They need no install and no new package, and most of what ActivitySim's
extension folder does is one of them. An extension is a small Python package that you `pip install`; it
is worth it for code that several projects share, or a choice that needs the model bound to its choosers
in chunks.

## 4. A kind of your own: AV ownership

This section explains a finished example rather than building it step by step. Its extension, `cg_av`, is in the
choicegraph repository and not on PyPI, so running it takes [a clone](https://cg.amarin.dev/stable/install.html#from-a-clone).

SANDAG's ABM3 has a model that ActivitySim 1.6.0 does not: whether a household owns an autonomous vehicle (AV).
It is a yes or no logit, and ABM3's extension then runs it again and again, moving one constant each time,
until 10% of the households own one. choicegraph needs no code for the logit itself: it is
`models/av_ownership.yaml` and a CSV of coefficients. Only the part that reaches the 10% is code, and it is
the kind `av.target_share`: it computes the utilities once, solves for the constant that makes the *expected*
share 10%, and then chooses once, with the run's own draws.

| | ActivitySim ABM3 | choicegraph |
|---|---|---|
| the choice | a 207-line Python step | `models/av_ownership.yaml` and its CSV, no code |
| reaching the share | a loop that redraws every household's choice on each try | the kind `target_share`: finds the constant from the probabilities, then chooses once |
| settings | `AV_OWNERSHIP_TARGET_PERCENT` and three more | `with: {target: 0.10, constant: coef_av_target_share, tolerance: 0.001}` |
| how it is found | imported in `extensions/__init__.py`, run with `--ext` | a pip entry point, then `kind: av.target_share` on the step |

The model's file names the kind at its top, and the spec follows. File and coefficients stay in the project:

`packages/mysteps/models/av_ownership.yaml`:

```yaml
kind: av.target_share              # the kind of the cg_av extension (examples/own_code/cg_av)
as: {av_ownership: owns_av}
with: {target: 0.1, constant: coef_av_target_share, tolerance: 0.001}

# Whether a household owns an autonomous vehicle: SANDAG ABM3's av_ownership (its extensions/av_ownership.py and
# configs/resident/av_ownership.yaml; ActivitySim 1.6.0 has neither). Low and high income raise or lower the chance of
# owning one, and coef_av_target_share is the constant that the kind av.target_share moves until the share of
# households that own one is the step's target.
unit: households
alternatives: [owns_av, does_not_own_av]
utilities:
- p.coef_low_income[alt] * (chooser.income < 50000)
- p.coef_high_income[alt] * (chooser.income > 100000)
- p.coef_static[alt]
- p.coef_av_target_share[alt]
```

`package.yaml` lists the model in a stage of its own, `av`, so that `run:` can place it apart from `cars_per_worker`:

`packages/mysteps/package.yaml`:

```yaml
# The project's own steps: av_ownership runs before the long-term models, cars_per_worker after all of them.
steps:
  av: [av_ownership]
  cars: [cars_per_worker]
```

The extension is a pip package of its own, in `examples/own_code/cg_av`. Its `pyproject.toml` registers
it under the entry point group `choicegraph.packages`, and its module lists the kind:

`cg_av/pyproject.toml`:

```toml
[project.entry-points."choicegraph.packages"]
av = "cg_av"
```

`cg_av/cg_av/__init__.py`:

```python
KINDS = {"target_share": Kind(run=target_share, options=options, plain=True, meets=meets)}
```

`pip install -e examples/own_code/cg_av` (or `uv sync` in this repository) makes `av.target_share` known.
[Extensions](extensions.md) lists every field of `Kind` and `ExtensionStep`.

On the MTC starter with 500 households, the run prints the kind's line: the constant moved from 0 to 1.6820,
so the probabilities add up to an expected share of 10.00%, and then 55 of the 500 households (11.0%) chose
to own one. The share drawn is the share expected, give or take the noise of drawing: about 1.3 points at
500 households. [The example](https://cg.amarin.dev/stable/examples.html#own_code) shows the whole output.

<details>
<summary>Why the step sits before the long-term models</summary>

The target is a share of all households, so households meet inside the step. The kind says so with
`meets`, and a run in blocks (`--blocks`, `--workers`) runs such a step in the shared phase, on every household
together, with everything before it in the run order. The location choices with shadow prices are in the shared
phase already. Placed *after* auto ownership, the step would pull auto ownership into the shared phase too, which runs
on fewer cores. So the example's `run:` puts it first:

`project.yaml`:

```yaml
run: [activitysim.accessibility, mysteps.av, activitysim.long_term, activitysim, mysteps, activitysim.outputs]
```

`activitysim.long_term` and `mysteps.av` are stages: a package named in `run:` by itself (`activitysim`) stands
for every stage that `run:` does not name, in the package's own order.

</details>

## 5. Blocks and chunks

A large run goes [in blocks](https://cg.amarin.dev/stable/workers-memory-chunks.html#what-a-run-picks): it cuts the households into parts and runs one on each core, or one after
the other. **A step that needs everybody says `blocks: 1`**, and then runs on every household together, whatever the run does with
the other steps ([Blocks for one step](https://cg.amarin.dev/stable/workers-memory-chunks.html#blocks-for-one-step-blocks)):

```yaml
steps:
  - python: steps.relative_income
    reads: [households]
    writes: [households.relative_income]
    blocks: 1
```

Without it, this is what a step of your own meets:

| the step | in a run in blocks |
|---|---|
| a Python step that reads or writes columns of households, persons, tours or trips | runs in every block, on that block's rows. The columns it names under `reads:` and `writes:` are what it touches |
| a Python step that works out one number from all the rows, such as the mean income of the households or a rank | runs in every block, and **gets the number of that block's rows**. `choicegraph check` and a run in blocks [say so in a note](#a-number-from-all-the-rows), where the code shows it. Give the step `blocks: 1` |
| a step that reads a table the blocks divide, or `log`, and writes a whole table (`zones`) or a measure | **refused**, with the step named: each block would count its own households only. Give the step `blocks: 1`, or write the count as a [summary](summaries.md) when no later step reads it |
| a step that adds rows of trips (or of another table the blocks divide) and reads whole tables only, such as truck trips made from `zones`, or a model that makes the tours of firms | runs in every block, and each row stays in one of them: with the person, tour or household it links to, or in the first when it links to none. (A row of a person that the run does not hold, such as one left out by `sample:`, is in no block.) Make such rows in a step of their own: one that also reads persons gives every block's copy of a row of no household, and the run stops when it puts the blocks together |
| a `then:` hook that writes a whole table or a measure | **refused** in the same way, as a block hands it only its own households' choices |
| a step that reads a table the blocks divide and writes nothing | **refused**, for the same reason |
| a step that reads the choices of earlier models from `log` | runs in every block. The log has every earlier choice of that block's households |
| a step that reads only `log` and whole tables, and writes nothing | runs once, in the combine phase, on the whole log, or in its place on every household together when a later step changes what it reads. In a [loop](https://cg.amarin.dev/stable/models/loops.html) it is refused |
| a step or a `then:` hook that runs in every block and writes a file to `step.outputs`, or gives a loop's pass a number with `step.report` | **refused**: the run would keep one block's file or number, or none. Do that in a step of its own with `writes: []`, which runs once after the blocks |
| a step or a `then:` hook that asks `step.world.new_keys` for the keys of new households, persons, tours or trips | **refused**: each block counts on from its own last key, so two would give the same one. Make a key [from the row it is for](steps.md#keys-of-new-rows) |

A file that a step writes anywhere else, with a path of its own, is written once by every block, over the one before.

### A number from all the rows

`choicegraph check`, and a run in more than one block before it starts, read the code of your Python steps, `then:` hooks, `prepare:` functions and
`data:` function, and name each line that works out one number from all the rows of a table that blocks divide:

```text
note: in a run in blocks, this code gets the number of its block's rows, not of all rows: packages/travel/steps.py:8
(travel.relative_income) mean() over households. Give the step `blocks: 1`, so that it runs on every household together, or
work it out in the `python:` function of the input, which gets the whole table (docs/models/write-your-own-step.md, Blocks and chunks)
```

- It is a note: `check` finds no problem. A run that you did not ask to divide stays in one piece for it, on fewer cores. A number that is only a limit
  or a check may be fine as it is: then ask for the blocks with `--workers auto`.
- The [`python:` function of an input](https://cg.amarin.dev/stable/models/inputs.html#adapters) gets the whole table too, which costs no step of its own. It has no column that a model of the run chose.
- It looks for `mean`, `sum`, `median`, `quantile`, `rank`, `std`, `var`, `max`, `min`, `n_unique`, `qcut`, `cum_sum` and `pl.len()`, and leaves out what goes group
  by group (`.over("household")`, `group_by(...).agg(...)`), tables that every block holds whole (`zones`) and steps that run once for everybody.
- It says only what the code shows. It does not see `households.height`, the first rows of a sorted table, SQL, or what another file or
  an extension works out, so no note does not mean that there is no such number. When you are not sure, run once with `--blocks 1` and compare.

A step that has to hold many rows at once splits its work itself with `step.row_chunks(frame, bytes_per_row)`, and a kind that binds a model
uses `step.model_chunks(...)`, so it obeys the run's `chunk_mb`. [Extensions](extensions.md)
describes both.

## 6. Coming from ActivitySim

| in ActivitySim | in choicegraph |
|---|---|
| `@workflow.step` function | a Python step: a function that `models/<step>.yaml` names with `python:` |
| `state.get_dataframe("households")` | the table named under `reads:` is the function's argument, or `step.table("households")` |
| `state.add_table(...)`, or assigning a column to the frame | return the columns the step `writes:`, or `step.world.add_rows` for new rows |
| a step that totals a column for a report | a summary in `models/summaries.yaml` |
| `extensions/` folder and `--ext` | a package folder with a `.py` file (a step), or a pip package with an entry point (a kind or step shared across projects) |
| `settings.yaml` `models:` list | `steps:` of `package.yaml`, arranged by `run:` in `project.yaml` |
| `chunk.adaptive_chunked_choosers(...)` | `step.row_chunks(frame, bytes_per_row)`; a model kind gets chunks from `step.model_chunks` |
| a loop that reruns a model until a share is right | a kind that solves for it from the probabilities (`av.target_share`) |

## Try it

[Examples](https://cg.amarin.dev/stable/examples.html#own_code) says how to run `examples/own_code` and what you should see.
