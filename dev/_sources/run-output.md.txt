# What a run writes

**A run is one folder, `runs/NAME`, and `outputs/` in it holds the results: tables, trip matrices and summaries that you open in other
tools.** This page says what the rest of the folder is for, what the columns of the step table mean, what to do with a run that failed, and
how to keep less.

**Coming from ActivitySim:** `runs/NAME/outputs/` takes the place of the `output/` folder, and `runs/NAME/state/` that of the pipeline
file. Each run has a folder of its own, so a new scenario does not write over the last one.

| you want | look at |
|---|---|
| the results | [`outputs/`](#the-folder) |
| to know which step was slow, or took the memory | [`steps.csv`](#the-time-and-memory-of-each-step) |
| to know why it failed | [the end of `run.log`](#a-run-that-fails) |
| to keep less, or more | [`save:` in project.yaml](#what-a-run-keeps) |

## The folder

`choicegraph run` saves to `runs/base`, `--name NAME` to `runs/NAME`, `--scenario NAME` to a folder of the scenario's name, and `--out FOLDER`
anywhere else. A few folders are shown collapsed:

```{literalinclude} mtc_loop_output/run-folder.txt
:language: text
:class: cg-tall
```

| part | holds | who reads it |
|---|---|---|
| `outputs/<package>/` | the tables, trip matrices and road volumes that the package's steps write, and its [summaries](models/summaries.md) in `summaries/` | you |
| `outputs/loop.parquet` | one row for each pass of a [loop](models/loops.md) | you |
| `outputs/loop_changes.csv`, `loop_trips_moved.csv` | what changed from one pass of a loop to the next, when [its passes are kept](models/loops.md#look-inside-each-pass) | you |
| `outputs/skipped_households.parquet` | the households the run [left out](models/spec.md#utilities), if any | you |
| `state/` | the tables as the run ended, the [choice log](concepts/choice-log.md), a loop's last skims, shadow prices, checkpoints and kept passes of a loop | `explain`, `Project.load`, `cg.model`, `--from` |
| `config/` | a copy of what the run was made from: `project.yaml`, `constants.yaml`, the models and their coefficients | `explain`, `cg.model` |
| `run.json` | how the run went: status, time, peak memory, seed, how many households it had, options, the version of choicegraph and the project's git commit, and of one that took steps [from another run](scenario-reuse.md), which one (`carried_on`). `change_log` is the last entry of [the change log](concepts/change-log.md) as the run began | `list`, `compare` |
| `steps.csv` | [the time and memory of each step](#the-time-and-memory-of-each-step) | you |
| `run.log` | what the run printed, every step of every block, and the traceback if it failed | you |
| `progress.jsonl` | a line as each step starts and ends, [while the run goes](#follow-a-run-from-a-program) | programs |

`compare` adds a folder `compare/`, and `calibrate` a folder `calibration/`.

The final tables are written by a step, [`write_tables`](extensions/activitysim/final-tables.md), which an ActivitySim starter lists in its
`outputs` stage. A project that drops the step writes none.

**You can edit the project and still trust an old run.** `explain` and `cg.model` read the specs and coefficients from `config/`, so an old run keeps
saying what it said. `config/` has the constants and settings resolved over the projects it extends, the project's own packages, the input
adapter, and the files elsewhere that a spec names. It does not have `local.yaml`, whose options are in `run.json`, nor the
extensions that come with choicegraph, whose version `run.json` records.

**You can zip a run and move it.** Its results open anywhere. `explain` needs its `state/` too. `cg.model` also needs the skim
store: when the project is not where `run.json` says, name its folder, `choicegraph.load(run, project=PATH)`.

## The time and memory of each step

`run.log` has a row for each step. A run small enough to go [in one piece](workers-memory-chunks.md) prints the same rows to a file or a pipe. A run in blocks
prints them, one for each step of every block, with `--verbose`:

```{literalinclude} mtc_loop_output/run-table.txt
:language: console
:class: cg-tall
```

| column | meaning |
|---|---|
| `time`, `step` | when the step ended, its number in the package and its name |
| `seconds` | how long it took |
| `rows` | the choices it logged |
| `memory` | what the run holds in memory when the step ends. It leaves out files that runs on one machine share, mostly the [skims](skims.md), so it is close to what one more run would add |
| `peak` | the most that `memory` has been so far, also between two rows |
| `engine` | what computed the utilities: `kernel` ([compiled](performance.md#compiled-kernels)), `numpy` or `mixed`; blank for a step that computes none |
| `chunks` | how many [chunks](workers-memory-chunks.md#chunks-chunk_mb) of rows it worked through; blank when it took all at once |

A step still going after 10 seconds prints `running` and the chunk it is in. In a [loop](models/loops.md), each pass has a heading and ends
with how far demand moved.

<details>
<summary>Memory on Windows and macOS</summary>

- **Windows:** both are "Memory (private working set)" in Task Manager. "Commit size" there is larger, because it also counts memory
  that a program has asked for and never used.
- **macOS:** both can be several times too high, because the system keeps memory that the run has freed and still counts it. Start the run
  with `MallocLargeCache=0` in front to see what it really uses.

</details>

`steps.csv`, written when the run ends, has the same rows for a spreadsheet, so you can compare time and memory between scenarios:

```{literalinclude} mtc_loop_output/steps.txt
:language: text
```

It has these columns besides:

| column | meaning |
|---|---|
| `loop`, `iteration` | the loop and the pass the step ran in |
| `kernel_pairs`, `numpy_pairs` | how many rows each engine computed |
| `kernel_note` | why a model fell back to NumPy (`model: reason`), or what its kernel was given from NumPy (`model: given ...`) |
| `all_at_once` | why the step had to take all its rows at once, if it did |
| `memory_with_files_gb` | the memory with the shared files counted too |

`engine` `numpy` without a note is no fault: no kernel was expected there, such as for a step under 4,096 pairs, too few to pay for one.
In [a run in blocks](workers-memory-chunks.md), a step is one row: the seconds are the slowest block's, and rows and memory are added up.

## A run that fails

A run that fails says where on stderr, and exits with 1: the step, the block or phase it ran in, and the line of the project's own Python
if there is one. `run.json` has the same message, and the whole traceback is at the end of `run.log` (with `--no-save` it is printed):

```console
FAILED in block 1, step 28 of 46: activitysim.cost_per_mile
  packages/activitysim/mine.py, line 2, in cost_per_mile
    return households.select("household_id", cost_per_mile=households["no_such_column"])
  ColumnNotFoundError: "no_such_column" not found
full traceback: runs/base/run.log
```

`status` in `run.json` says how a run ended. It is written when the run starts and again when it ends:

| status | the run |
|---|---|
| `running` | goes on. If its process is gone, it was killed, and `choicegraph list` shows it as `stopped` |
| `finished` | is whole: this is written last, when every file is there |
| `failed` | stopped with an error, given in `run.json` |
| `stopped` | was stopped with Ctrl-C |
| `checkpoint` | stopped before the step that `--until` names, and can be carried on |

To start again from the middle, a run must have saved [checkpoints](models/call.md#checkpoints-as-the-run-goes); the project's own run saves them after each stage.

(a-run-that-looks-wrong)=
## A run that looks wrong

```{raw} html
:file: _generated/showcase/video-run-warnings.html
```

A run can finish and still give numbers that you should not use. choicegraph looks at three things that its saved files show, and says
what it finds and what to do. It says nothing when all three are fine, which is no proof that the run is right.

| It finds | When | What to do |
|---|---|---|
| **Crowded zones** | 1% or more of a model's people are in zones that hold 20 or more, and over 3 times their fair share: see [why](models/shadow-pricing.md#crowded-zones-on-a-small-sample) | run more households, use the `expected` method, or switch shadow pricing off |
| **A loop that stopped before it settled** | the loop has an `until:`, ran two passes or more, and its last did not meet it | raise `max_iterations:`, or loosen `until:` |
| **Households left out** | a [choice had no available alternative](models/spec.md#when-a-chooser-cant-choose) | read `outputs/skipped_households.parquet` |

You see them in the same words in four places:

| Where | When |
|---|---|
| `choicegraph run` | as the run ends, each on a `warning:` line, also in `run.log`. A run with `--no-save` only says which households it left out |
| [`choicegraph compare`](cli.md#compare) | above its tables, for the base and each run |
| [Results](ui-results.md#results) in the app | a line under the title, for each run that you tick |
| [An AI chat](ai-chat.md) | before the numbers of a run, under "choicegraph found" |

```text
warning: School location: 16% of those who chose are crowded into zones with over 3 times their fair share, so trips, and
totals such as vehicle miles, can be far too long. Run more households than its 10,000, switch the method to Expected
  demand (method: expected), or switch shadow pricing off.
```

## Run again under the same name

A run under a name that is taken replaces that run once it finishes. Give another `--name` to keep both.

| the new run | the old run |
|---|---|
| goes | waits in `runs/NAME.before` |
| finishes | is deleted |
| stops before its first step, as with a mistyped option | goes back in place |
| fails later | stays in `runs/NAME.before` until a run of that name finishes, or is deleted if it had failed too |

Only a folder that holds a `run.json`, or the `seeds.json` of several seeds, is ever replaced, and a run that still goes is refused. The name of a run can't end in `.before`.

## What a run keeps

A run writes the results that its `run:` lists. `save:` in `project.yaml` says what it keeps beside them, or pick it
[in the app](ui-project.md#saved-outputs):

```yaml
save:
  reasons: 1%            # whose reasons to keep, for `choicegraph explain`; default: none
  checkpoints: all       # save the run after each step, to carry on from; default: auto
  state: true            # false keeps the results only, not what `state/` holds to read back; default: true
  margin: true           # keep how far ahead of the runner-up each choice came; default: false
  passes: all            # keep each pass of a loop, to find out why it does not settle; default: none
```

| key | takes | more |
| --- | --- | --- |
| `reasons` | `none`, `all`, a share of the households such as `1%`, or `{households: [1001, 1002]}` | [the choice log](concepts/choice-log.md#whose-reasons-are-kept) |
| `checkpoints` | `auto`: after each stage, in a run that [scenarios start from](scenario-reuse.md). `stages`, `all`, `none`, a list of steps, or `{steps:, keep: latest}` | [checkpoints](models/call.md#checkpoints-as-the-run-goes) |
| `state` | `true`, or `false`, which does not go with `checkpoints` or `passes` | below |
| `margin` | `true` or `false` | [the choice log](concepts/choice-log.md#how-big-it-is) |
| `passes` | `none`, `all`, a list such as `[1, 2]`, or `{last: 3}` | [look inside each pass](models/loops.md#look-inside-each-pass) |

Leave `save:` out and a run keeps its state, no reasons, no passes and no margins, and checkpoints only where scenarios start from it. For one run, use
`--option save.reasons=1%`, `--option save.state=false`, `--option save.passes=all` or `--checkpoint all`.

### Keep the results only

`state/` takes most of the disk. With a road assignment loop, each skim version in it can be hundreds of MB. With `state: false`, everything
in `state/` but the shadow prices goes once the run has finished. To do the same to runs that you have, [free the disk](#free-disk-space) with `--detail`.

`choicegraph list`, `status` and `compare` read such a run as before. What it can't do:

- It can't be loaded, explained or carried on from. The message says so.
- The [Results screen](ui-results.md#compare) of `choicegraph ui` shows it for everyone and for the segments that `segments.yaml` had when it ran (kept
  in `outputs/panels.parquet`), but under no other filter.
- A scenario's loop can't [start from its road times](scenario-reuse.md). Keep the base run whole, and only
  the results of its scenarios.
- `compare` can't leave out the households that either run skipped.

While it goes, the run still needs its skim versions and, in blocks, each block's own files, so they are on disk until it
ends. `keep_versions: 1` on the [loop](models/loops.md) keeps one skim version instead of two. A checkpoint that
`--until` saves always has its state.

## Free disk space

```{raw} html
:file: _generated/showcase/video-free-disk-space.html
```

Runs add up. `choicegraph prune` says what can go and what you lose with it, and deletes only what you ask for. In the app it is the [Disk space](ui-project.md#disk-space) page.

```text
runs/base/
├── outputs/              results              goes only with the whole run
├── state/                tables and choices   --detail
│   ├── checkpoints/      the run half way     --checkpoints
│   └── shadow_prices/    a later run's start  goes only with the whole run
└── run.json, steps.csv   the record           goes only with the whole run
```

| Delete | You lose | What still works |
| --- | --- | --- |
| failed or stopped runs | their logs | every finished run |
| checkpoints | carrying on from the middle: a scenario or an edit runs every step | everything of the finished run |
| tables and choices | Explain, Who gains, new filters, Goal seek, the road times a scenario's loop starts from | summaries, files in `outputs/`, `compare`, Results for everyone and each segment |
| a whole run | the run | the scenarios that took from it: they hold their own links |

Before the tables go, the run writes `outputs/panels.parquet`, so that Results still shows it for everyone and for the segments of `segments.yaml`.

A file that two runs share, as a scenario shares files with the run it started from, frees space only when both go. So the figure that `prune` and the app show is the space that you get back.

## Another disk, or several machines

**To keep every run on another disk**, set `runs_dir:` in [local.yaml](cli.md#local-yaml). For one run, make `runs/NAME` a link to
a folder there. A rerun keeps the link, and the run it replaces waits beside that folder.

**Machines or containers may share `runs/`.** When one starts a run whose name is taken:

| in `runs/NAME` there is | the new run |
| --- | --- |
| a run that ended, or one of this machine that was killed | replaces it |
| a run of this machine that still goes | is refused |
| an unfinished run of another machine | is refused, as nobody can say here whether it still goes: wait for it, or remove the folder |

A run looks before each step whether the folder is still its own. When another run took it, it stops and leaves the other alone.

## Follow a run from a program

`progress.jsonl` is written while the run goes, one JSON object a line. The app reads it too. `event` says what happened, and
`package`, `name`, `loop` and `iteration` say to which step:

| `event` | when | also has |
|---|---|---|
| `start` | a step began | |
| `beat` | every 5 seconds while it runs | `memory_gb`, and `chunk` of `chunks` |
| `end` | it ended | `seconds`, `rows`, `chunks`, `engine`, `memory_gb`, `peak_gb` |
| `stopped` | it failed | `seconds` |
| `pass` | a pass of a loop ended | `seconds`, `demand_change`, `converged`; no step |

`where` is the block or phase in a run in blocks, and `blocks` how many blocks there are. `run.json` says when the whole run has ended.

A project that Python opened and runs (`project.simulate()`) prints nothing by default. Turn on Python's logging to see the rows of the
steps. `project.progress.frame()` holds them as a table either way:

```python
import logging

logging.basicConfig(level=logging.INFO, format="%(message)s")
```
