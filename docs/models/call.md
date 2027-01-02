# Calling one model

`cg.model(name)` computes utilities for one model on the tables as they stand, with nothing drawn,
logged or written. It gives the utilities, probabilities, logsums and shares a run
would have used, without running the rest of the chain.

```python
cg = choicegraph.open("myregion")  # the project that the quickstart makes
cg.run_until("tour_mode_choice")  # the steps before it, nothing after
m = cg.model("tour_mode_choice")  # a ModelCall

m.probabilities()  # key, alternative, prob
m.shares(by="tour_type")  # tour_type, alternative, weight, share
m.logsums()  # key, logsum
m.utilities(nests=True)  # key, alternative, utility, available (+ a row per nest)
m.terms(27622050)  # one chooser, term by term
```

Every result is a long Polars table, one row per chooser and alternative, keyed by the
chooser table's own key, so it joins to `cg.view("tours")`. Calling twice gives the
same answer, and a call does not change a later run.

## Seeing what the model saw

The world keeps one state of every table, so after a whole run the tables are as the run ended.
`cg.run_until(name)` runs in run order up to the step and stops before it, so the call
sees the tables the step saw. Called again with a later step it carries on from there.

![A run stopped before one step; the call reads the tables at that point](call-run-until.svg)

Inside a demand and supply loop the loop runs to its end, and the tables, the skims and
the averaged matrices of its last iteration are put back as that iteration found them
before the step: the call computes utilities for what the final choices saw. A project stopped inside a
loop cannot go on to another step; open it again.

## Which models

A model with named alternatives, nested or not, works. So does a destination model, a
choice among entities (households choosing a zone to live in), and a model of one
of those that reads another model's logsum. So does a step whose model kind is one plain
choice underneath, or that says how to give one chooser's part of a larger choice, such as CDAP
(see [model kinds](#model-kinds)). Any other kind raises an error that names it, instead of a wrong answer.

`m.coefficients()` is the coefficient table the call reads (`name, index, value, alt`),
with the extension's overlay. `m.coefficients(of="logsum.tour_mode_choice")` and
`m.coefficients(of="sample")` give those of the models it reads.

### Destination models

`cg.model(name, sample=)` says which zones a destination model computes utilities for: `"all"` (the
default) every zone, `"run"` the sample the run draws for it (the same draws, since they
are keyed by chooser), or a number to draw that many with the spec's sample model. A
destination model is the case where choosers times zones is large, so a call on every
zone works in chunks that fit the step's `chunk_mb` (512 MB when neither the step nor
`local.yaml` sets one), whatever the number of choosers:

- `logsums()` and `shares()` stream over the chunks and hold one at a time.
- `utilities(keys=[...])`, `probabilities(keys=[...])` and `terms(key)` bind only the
  choosers asked for. Asking for every chooser is an error past 20 million rows, and the
  error says to pass `keys=` or use `logsums()` or `shares()`.

![Chunks of choosers over every zone](call-destination.svg)

A choice among entities (`chooser:`, `alternatives:`) has its utilities computed on the same tables the run
reads, with the capacity constants the balance finds on them, so the utilities include the
shadow price or the price premium the run would settle on. For the shadow prices of the
`location` kind (ActivitySim's school and work location), see [model kinds](#model-kinds).

## Model kinds

A step whose spec the project owns but whose code an extension runs (`kind:`) is called
when the kind says it is one plain choice per chooser underneath (`Kind(plain=True)`). Four of
ActivitySim's are:

| kind | what the call computes |
|---|---|
| `activitysim.start_end` | the `<start>_<end>` choice; writing the tours' hours is left out |
| `activitysim.mode` | the tour mode choice on the tours as they stand; with `pnr:` a note says the lots are those the tables hold, not the rounds that moved tours off full lots. With `cars:` a tour that found no car can't drive, as in its last choice; before the run, each tour of a home with a car has one |
| `activitysim.location` | the destination choice, with the shadow prices the run settled on |
| `activitysim.generation` | the frequency choice (mandatory, non-mandatory, joint tour frequency): its probabilities and shares; the tour rows the step makes are left out and the world is not touched |

`shadow=` says which prices a call on a `location` step computes utilities with: `"run"` (the default)
the prices the run saved, in `result.shadow` or `state/shadow_prices/<model>.parquet` of a
loaded run; `None` none; or a `choicegraph.shadow_prices.ShadowPrices` of your own. With the ctramp
and daysim methods every chooser's last choice used the final prices, so the call's
probabilities equal the logged ones. With the simulation method the choosers who moved
chose again on streams of their own, so the call computes utilities for each on the first sample and says
so. A project stopped before the step has no prices yet and says that too. Any other step
given `shadow=` is an error.

![Which steps a call computes](call-kinds.svg)

A kind with a hook, `Kind(call_inputs=hook)`, supplies what the call binds beyond the spec: the
hook gets the call and the `shadow=` argument, and returns `{"shadow": prices}` or `{}`.

A choice that is part of a larger one has hooks of its own, which work on a copy of the tables. The call gives each chooser the
probability that the run logged:

| kind | what the call computes |
|---|---|
| `activitysim.stops` | the stops, with each trip put back to the end of its leg first. The step must have run: a stop starts where the one before it ended, so a project stopped before the step is refused |
| `activitysim.allocation` | one model for each number of people: `cg.model("vehicle_allocation_2")` |
| `activitysim.participation` | every candidate, also those who stayed at home, whose rows the step removes |
| `activitysim.cdap` | each person's own model, plus a part for what the rest of the household can get beside each of its patterns |
| `activitysim.departures` | each trip's hour, among those that the trips around it left open; the alternatives are hours, as in the log |

`with_coefficients` works on these too, but for `cdap`, whose coefficients are also in the interactions of the household. Origin-destination
pairs and leg departures still raise the "cannot be called on its own yet" error.

### Models that choose in rounds

A scheduling model (`sequence:` with a `timetable:`: tour start and end, joint tours,
at-work subtours) chooses round by round, and each round sees the windows and the last
choice the rounds before filled. So its rounds cannot have its utilities computed one at a time from the
tables. A call runs the step's own round loop on a copy of the windows and chains, takes
each round's bound model, reads what was asked of it (utilities, probabilities, shares,
logsums, terms) and lets it go. Asked about some choosers (`keys=`), it goes through the rounds of only those whose choices
theirs read: the other tours of the same person, of a joint tour's participants, or the other vehicles of the household. The project's windows, chains, tables and choice log are
not touched, and calling twice gives the same answer.

![A call runs the round loop on a copy](call-rounds.svg)

- **The step must have run**, so the log holds its choices (a finished run, a loaded one, or a live project that has run past the step). The windows hold every step's choices, so they
  are first set back to what the steps before this one left, by putting their
  logged choices into empty windows (and chains), and each round then takes the logged
  choice. `with_coefficients` computes utilities for the run's own history under other coefficients, which
  is what calibrating one model needs: a second tour has no chance on hours its logged first
  tour fills. A project stopped before the step (`run_until`) is refused with a message that says so; drawing
  the earlier rounds on scratch state is not built.
- **What later steps changed is put back.** The run [keeps](../concepts/choice-log.md#on-disk) the columns of its choosers that the model read
  and that a later step writes again, such as `tour_num` once more tours are made, and the windows that a Python step wrote with
  `step.timetable`, such as those of parents who take a child to school.
- **A `sequence:` without a timetable** (vehicle type: each vehicle's `prepare:` counts the household's
  vehicles chosen so far) keeps each round's choice on the chooser rows. The call empties the `keep:`
  columns of the logged choosers on scratch tables, runs the step's rounds, each taking its logged choice and
  keeping it for the next, and puts the tables back. A kept column that the input data held before the
  step is emptied too, not restored to what it held. `choosers` are the rows as the run ended, without the
  `prepare:` columns, which each round makes afresh.
- Each call replays the rounds again: nothing is kept for recomputing (`kept_mb` is 0), so a
  `with_coefficients` costs a replay. A round's cells are in memory one round (or chunk) at a time.
- A forced choice of a sampled destination model would need to be in the sample the run drew;
  rounds with `alternatives_from` a table of start and end hours are not sampled.

## Changing coefficients

`m.with_coefficients(changes)` gives a new call with other coefficients, computed again
without reading the tables or skims again. A calibration loop calls it hundreds of times.

```python
m2 = m.with_coefficients({"coef_ivt[work]": -0.02, "drive_ferry_ASC[work/DRIVE_LRF]": 0.5})
m2.shares(by="tour_type")
m2.save_coefficients("calibrated/tour_mode_choice.csv")  # the CSV layout specs read
```

A key is the coefficient's name, then its keys in the CSV's slash form. For a
parameter read as `p.drive_ferry_ASC[tour_type, alt]` the last key is the alternative, so
`drive_ferry_ASC[work/DRIVE_LRF]` is the CSV row `drive_ferry_ASC,work` under the `DRIVE_LRF` column. A table
with columns `name`, `index` and `value` works the same way, and is what a loop builds.
A name or alternative the spec does not have is an error that names the closest one.

The call keeps every value worked out from data alone (skims, chooser columns, related
tables) and redoes only what reads a changed coefficient: the effective coefficients,
the nest scales, a term that has a parameter inside it (a Box-Cox lambda), the sums and
the probabilities. The result is bit for bit what a fresh run on the edited CSV gives.

![A coefficient change redoes only the cheap part](call-recompute.svg)

`m.kept_mb` says how much is kept. When keeping it would pass the step's `chunk_mb`, the
new call binds afresh instead; it is slower but gives the same numbers. A change that fills
a blank cell (a term the CSV left out) also binds afresh, as it changes the terms.
Only models with named alternatives and no other models to read are recomputed this way. A
destination model, a choice among entities or a model that reads a logsum binds afresh on
each change (chunk by chunk, so it holds one chunk), and keeps nothing.

Anything the call keeps that it does not know to be free of a changed value is worked out
again: a kept value is trusted only when it is known to come from data alone.

### Coefficients of the models it reads

A model that reads another model's logsum (`logsums:`) or draws its zones with a sample
model has their coefficients too. A change reaches one by a prefix:

```python
m = cg.model("workplace_location", sample="run")
m2 = m.with_coefficients({"mode_logsum": 0.5, "logsum.tour_mode_choice.coef_ivt[work]": -0.02})
m3 = m.with_coefficients({"sample.dist_0_1": -0.5})  # the sample model's own coefficient
```

`logsum.<name>.<coefficient>` is the logsum model of that name, `sample.<coefficient>`
the sample model; the rest is a key as above. Both the logsum and the destination utilities
move, and the result is what a project on the edited CSVs gives.

## The same people under another run

`under=` asks a saved run's people the question of another run: who they are and what they did is of the first run, and the skims, constants and
coefficients are of the second.

```python
base, tolls = choicegraph.load("runs/base"), choicegraph.load("runs/tolls")
before = base.model("trip_mode_choice").logsums()
after = base.model("trip_mode_choice", under=tolls).logsums()  # the same trips, with the tolls
```

`choicegraph compare tolls --benefits` works out from such calls [who gains](../who-gains.md#how-it-is-worked-out).

## Which specs a loaded run uses

`choicegraph.load("runs/base")` reads the models' specs and coefficients from the run's own `config/`, not from
the project folder, so a model called on an old run is the model that made it, even after the project's CSVs have
been edited. The inputs (the skim store a call reads) come from the project folder `run.json` names, or from
`choicegraph.load("runs/base", project="path/to/project")`.

## Checking a run

`m.check(by=...)` puts the shares the probabilities give next to the shares the run
drew, from the run's own choice log:

```python
m = choicegraph.load("runs/base").model("tour_mode_choice")
m.check(by="tour_type")  # tour_type, alternative, analytic, simulated, z
```

`by` takes any column of the chooser table, also one that the model does not read, such as the income that a mode
choice leaves out. The choosers with an empty cell are a group of their own. Only a column with the name of one of the
result's own is refused: `alternative`, `analytic`, `simulated` or `z` here, `alternative`, `weight` or `share` in
`shares()`. Group by a [derived column](../concepts/entities.md) with the same values instead.

A micro run draws one alternative per chooser, so the count an alternative gets in a
group is a sum of independent draws, with variance the sum of weight² × p × (1 − p). `z`
is the simulated share minus the analytic one, over that spread: about 1 in size for a
healthy run, rarely past 3 in a table of a few hundred rows. A large `z` means the draws and
the probabilities disagree, or the tables the call computes utilities for are not those the model saw (a
finished run warns when a later step rewrote a column the model reads). A fractional run
logs the probabilities, so its `z` is 0.

![z is the gap in shares over what chance gives](call-check.svg)

It needs the run's choices, so it works on a finished run and not on a project stopped
before the step. On a call with other coefficients it says how far the logged choices are
from what those coefficients give. A destination model streams in chunks, as `shares()`
does. `choicegraph explain runs/base tour_mode_choice --shares --analytic --by tour_type` prints the
same table; see [the command line](../cli.md#explain).

## Saved runs and checkpoints

A call works on a saved run as well as on a live project.

```python
cg.run_until("tour_mode_choice", save="runs/before_tour_mode")  # a checkpoint
choicegraph.load("runs/before_tour_mode").model("tour_mode_choice").shares()

choicegraph.load("runs/base").model("tour_mode_choice")  # a finished run
```

![Three ways to reach the tables a model saw](call-sources.svg)

A **checkpoint** is a saved project stopped before a step. It holds the tables, the
columns python steps attached, the time windows and chains that scheduling fills in, and
the skim versions the run wrote and still has (links to its files, checked by digest on
load), so a call on it is exact. Loading a project rebuilds its skims from `skims:` in project.yaml, or from its
data adapter when that builds them in memory.

A **finished run** holds the tables as the run ended, so the call does three things to
get the model's own view back:

- it computes utilities for only the rows the choice log holds for that model, not rows made
  since;
- it reads the skim version the log says the model read (a loop's last iteration sees the
  version before it), and says so if that version is no longer on disk;
- it warns, naming the columns and steps, when a step after the model wrote a column the
  model reads, or the model's own step did once it had chosen (its `link:`, or a `then:` that sets new prices). A model whose `prepare:` runs Python gets a softer warning, as what that
  function reads is not known. `m.warnings` keeps the same texts.

Not saved: random streams (a draw depends only on the seed, the step and the chooser), and,
of a finished run, the matrices its `od_matrices` steps summed, for a step to read (a loop's
last are in the choice log, `cg.log.demand`).

## Carrying on from a checkpoint

A checkpoint can also be run on: the run that results equals one that never stopped, bit
for bit (the tests compare every file). It has the outputs the steps before the checkpoint
wrote, their rows in `steps.csv` and the households they skipped. A scenario's loop
starts where its first run's would have, from the [base run's road times](../scenarios.md); a warning says
when those are gone or of another run.

```python
cg.run_until("tour_mode_choice", save="runs/ck")
rest = choicegraph.resume("runs/ck", into="runs/rest").finish()  # the rest of the run
rest.save("runs/rest")
```

```console
$ choicegraph run . --until tour_mode_choice --out runs/ck
$ choicegraph run --from runs/ck --out runs/rest
```

![A checkpoint, and what a resume checks before it runs on](call-resume.svg)

- **The checkpoint is not touched.** The resume copies the choice log to `into/state/log`,
  writes its own skim versions under `into`, and only reads those the checkpoint holds,
  so one checkpoint can be resumed again and again, for example with
  another coefficient file for the steps still to run. Without `into` the rest goes to a
  temporary folder.
- **Only `resume` runs on.** `choicegraph.load` reads a checkpoint without the checks below, with the packages that
  the run had, so what it gives can be looked at and called, not run.
- **What the saved steps read must be as it was.** A checkpoint records a hash of each
  file a step it holds the result of read: the spec, the coefficient CSV of the model and
  of every model it reads (`logsums:`, `sample:`) or runs (`step.sandbox()`, `step.other_step()`), and the Python modules
  it names (`prepare: python`, `then:`, a python step). It records the step's settings and the constants it
  reads as well, in its models and in the formulas of the derived columns they read (for a step with a `prepare: python`
  function, which may read any column, those in the formulas of every table). A resume refuses when one changed or is
  gone, and names the file and the step. Files only steps still to run read may change:
  that is what a checkpoint is for. A run order or step list that changed before the
  checkpoint is refused too, and so is a package added to `run:` that declares a table or a column the checkpoint does
  not have, as a run reads its tables when it starts (one that declares none runs with the rest), and a setting of the whole run in `project.yaml`, such as `seed:`,
  `method:`, `options:`, `inputs:` or `skims:`, unless the command gave it.
- **What only a new run can take in is refused too**, as a run reads its tables when it starts: a column or a link that
  `entities.yaml` declares since and that a step reads from the inputs, and another [`draw:`](inputs.md) of a column.
- **Not covered:** the rest of what `entities.yaml` declares, and what is in the input data. After an edit to a derived column the
  resume runs, and [`choicegraph status`](../cli.md#status) lists the saved steps that read the column as it was, or may have. A skim store that was changed or made again, and a
  skim version that the run wrote and that is gone or differs, are a warning, not a refusal.
- **What the run keeps** is up to `project.yaml` as it is now ([`save:`](../run-output.md#what-a-run-keeps)),
  where the command did not say. A checkpoint itself always has its tables and choices, also with
  `save: {state: false}`.
- **A checkpoint inside a loop cannot be resumed**, because the loop's earlier iterations
  are not in the tables. Save the checkpoint before the loop instead: the loop then runs
  from its start.
- `finish(mode=None)` runs in the mode the checkpoint ran in. A checkpoint holds no
  summaries; they are written when the resumed run is saved. A step that writes tables writes them when it runs.

### Checkpoints as the run goes

A run can save a checkpoint after each step it wants, so any of them can be carried on
from later. The project's own run (`runs/base`) saves one after each stage of its package, or after every fifth step where it has no stages, for
[its scenarios to start from](../scenario-reuse.md). So does a scenario that another one starts from. Any other run saves none unless you ask:

```console
$ choicegraph run . --checkpoint all
$ choicegraph run . --checkpoint cdap,tour_mode_choice --checkpoint-keep latest
$ choicegraph run --from runs/base --resume-after tour_mode_choice --out runs/what_if
```

```yaml
# project.yaml
save: {checkpoints: all}                     # or stages, none, or [cdap, tour_mode_choice]
```

`save: {checkpoints: {steps: all, keep: latest}}` keeps only the newest.

![Checkpoints share the files a step did not change](call-checkpoints.svg)

- Each is a folder `<run folder>/state/checkpoints/<n>_<package>_<step>/`, the same folder
  `run_until(save=)` makes, so `choicegraph.load` and `choicegraph.resume` read it.
  `checkpoint.json` lists what the step wrote and what it linked.
- **Only what the step changed is written.** A table or choice-log partition the step did
  not replace is a hard link to the checkpoint before's file (a copy where the disk cannot
  link), so it costs no disk, and deleting an older checkpoint never harms a newer one.
  A table is one file, so a step that adds a column to `persons` writes `persons` again;
  small tables, the time windows and chains of scheduling models, the matrices of
  `od_matrices` steps and the columns python steps attached are written each time. The run holds the tables of the last checkpoint
  in memory until the next one, which costs only the columns the step replaced.
- `--checkpoint-keep latest` deletes each checkpoint when the next is written, for tight
  disks. What the newest links stays, as those files are its own.
- From Python, `cg.checkpoint_to(folder, steps, keep)` does the same before the project runs, or for the steps still to
  run. The checkpoints that an earlier run left in `folder` go when the first new one is written, so a folder never mixes
  two runs. To keep them in the run's own folder, where `run --from` finds them, give that folder when the project is opened:
  `cg = choicegraph.open(".", run_dir="runs/study")`, then `cg.checkpoint_to("runs/study/state/checkpoints")` and, after
  the run, `cg.save()`. A run that was in `runs/study` is set aside until the new one is saved. Give each project you use
  side by side a `run_dir` of its own: one opened in the folder of another takes it over, and the other stops with an error.
- `--resume-after STEP` picks the checkpoint made after that step; without it, `run --from RUN` starts at the latest checkpoint before the first step `choicegraph status` calls stale (and does nothing if none is). A resume is checked as any other (see above).
- No checkpoint is made inside a loop, or after the run's last step, which is the finished run.
- Checkpoints as the run goes do not go with `save: {state: false}`, and need
  the run's folder to put them in (not `--no-save`). `--until` saves one checkpoint and cannot go with `--checkpoint`.

### Checkpoints of a run in blocks

```{raw} html
:file: ../_generated/showcase/video-carry-on-in-blocks.html
```

A run [in blocks](../workers-memory-chunks.md#what-a-run-picks) makes them too, and `--from` carries on from any checkpoint in any number of
blocks, or in one piece:

```{raw} html
:file: ../_generated/showcase/checkpoint-blocks.html
```

```console
$ choicegraph run . --checkpoint all --blocks 4
$ choicegraph run --from runs/base --resume-after tour_mode_choice --name what_if --blocks 3
```

- **Each block saves its own share**, in `saves/` of the checkpoint's folder. `choicegraph.load` and `choicegraph.resume` read them all in one process.
- **There is none once a step has left something for the end of the run**, such as an `od_matrices` step, whose trips the last phase adds up.
  There is none in or after a [loop](loops.md) either. The run says after which step.
- **Name a later step** (`--checkpoint write_trip_matrices`), and a run that you did not divide goes in one piece, which can make it. With `--workers` or
  `--blocks` it goes in blocks without that checkpoint.
- **A checkpoint after such a step** is carried on in one piece, and the run says so.
