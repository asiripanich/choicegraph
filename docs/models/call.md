# Calling one model

`cg.model(name)` scores one model on the tables as they stand, with nothing drawn,
logged or written. It gives the utilities, probabilities, logsums and shares a run
would have used, without running the rest of the chain.

```python
cg = choicegraph.open("examples/travel_loop")
cg.run_until("tour_mode")  # the steps before it, nothing after
m = cg.model("tour_mode")  # a ModelCall

m.probabilities()  # key, alternative, prob
m.shares(by="period")  # period, alternative, weight, share
m.logsums()  # key, logsum
m.utilities(nests=True)  # key, alternative, utility, available (+ a row per nest)
m.terms(3001)  # one chooser, term by term
```

Every result is a long Polars table, one row per chooser and alternative, keyed by the
chooser table's own key, so it joins to `cg.view("tours", 2025)`. Calling twice gives the
same answer, and a call does not change a later run.

## Seeing what the model saw

The world keeps rows by year, so after a whole run the tables are as the year ended.
`cg.run_until(name)` runs in run order up to the step and stops before it, so the call
sees the tables the step saw. Called again with a later step it carries on from there.

![A run stopped before one step; the call reads the tables at that point](call-run-until.svg)

Inside a demand and supply loop the loop runs to its end, and the tables, the skims and
the averaged matrices of its last iteration are put back as that iteration found them
before the step: the call scores what the final choices saw. A project stopped inside a
loop cannot go on to another step; open it again.

## Which models

A model with named alternatives, nested or not, works. So does a destination model, a
choice among entities (households choosing a zone, firms a site), and a model of one
of those that reads another model's logsum. A model of another shape, such as CDAP, a model
kind that does not say it is one choice per chooser, or a match, raises an error naming
the kind instead of a wrong answer.

`m.coefficients()` is the coefficient table the call reads (`name, index, value, alt`),
with the extension's overlay. `m.coefficients(of="logsum.tour_mode")` and
`m.coefficients(of="sample")` give those of the models it reads.

### Destination models

`cg.model(name, sample=)` says which zones a destination model scores: `"all"` (the
default) every zone, `"run"` the sample the run draws for it (the same draws, since they
are keyed by chooser), or a number to draw that many with the spec's sample model. A
destination model is the case where choosers times zones is large, so a call on every
zone works in chunks that fit the step's `chunk_mb` (256 MB when neither the step nor the
project sets one), whatever the number of choosers:

- `logsums()` and `shares()` stream over the chunks and hold one at a time.
- `utilities(keys=[...])`, `probabilities(keys=[...])` and `terms(key)` bind only the
  choosers asked for. Asking for every chooser is an error past 20 million rows, and the
  error says to pass `keys=` or use `logsums()` or `shares()`.

![Chunks of choosers over every zone](call-destination.svg)

A choice among entities (`chooser:`, `alternatives:`) is scored on the same tables the run
reads, with the capacity constants the balance finds on them, so the utilities include the
shadow price or the price premium the run would settle on. Shadow prices of the
`location` kind (ActivitySim school and work location) come with model kinds.

## Changing coefficients

`m.with_coefficients(changes)` gives a new call with other coefficients, scored again
without reading the tables or skims again. A calibration loop calls it hundreds of times.

```python
m2 = m.with_coefficients({"asc[low/shared_ride]": 0.5, "b_cost": -0.3})
m2.shares(by="period")
m2.save_coefficients("calibrated/tour_mode.csv")  # the CSV layout specs read
```

A key is the coefficient's name, then its keys in the CSV's slash form. For a
parameter read as `p.asc[income_group, alt]` the last key is the alternative, so
`asc[low/shared_ride]` is the CSV row `asc,low` under the `shared_ride` column. A table
with columns `name`, `index` and `value` works the same way, and is what a loop builds.
A name or alternative the spec does not have is an error that names the closest one.

The call keeps every value worked out from data alone (skims, chooser columns, related
tables) and redoes only what reads a changed coefficient: the effective coefficients,
the nest scales, a term that has a parameter inside it (a Box-Cox lambda), the sums and
the probabilities. The result is bit for bit what a fresh run on the edited CSV gives.

![A coefficient change redoes only the cheap part](call-rescore.svg)

`m.kept_mb` says how much is kept. When keeping it would pass the step's `chunk_mb`, the
new call binds afresh instead; it is slower but gives the same numbers. A change that fills
a blank cell (a term the CSV left out) also binds afresh, as it changes the terms.
Only models with named alternatives and no other models to read are rescored this way. A
destination model, a choice among entities or a model that reads a logsum binds afresh on
each change (chunk by chunk, so it holds one chunk), and keeps nothing.

Anything the call keeps that it does not know to be free of a changed value is worked out
again: a kept value is trusted only when it is known to come from data alone.

### Coefficients of the models it reads

A model that reads another model's logsum (`logsums:`) or draws its zones with a sample
model has their coefficients too. A change reaches one by a prefix:

```python
m = cg.model("tour_destination")
m2 = m.with_coefficients({"b_cbd": 0.5, "logsum.tour_mode.asc[low/train]": 0.9})
m3 = m.with_coefficients({"sample.b_cbd": 2.0})  # the sample model's own coefficient
```

`logsum.<name>.<coefficient>` is the logsum model of that name, `sample.<coefficient>`
the sample model; the rest is a key as above. Both the logsum and the destination utilities
move, and the result is what a project on the edited CSVs gives.

## Saved runs and checkpoints

A call works on a saved run as well as on a live project.

```python
cg.run_until("tour_mode", save="runs/before_tour_mode")  # a checkpoint
choicegraph.load("runs/before_tour_mode").model("tour_mode").shares()

choicegraph.load("runs/base").model("tour_mode", year=2026)  # a finished run
```

![Three ways to reach the tables a model saw](call-sources.svg)

A **checkpoint** is a saved project stopped before a step. It holds the tables, the
columns python steps attached, the time windows and chains that scheduling fills in, and
the skim versions a loop wrote (as paths with digests, reopened on load), so a call on it
is exact. Loading a project rebuilds its skims from `skims:` in project.yaml, or from its
data adapter when that builds them in memory.

A **finished run** holds the tables as the year ended, so the call does three things to
get the model's own view back:

- it scores only the rows the choice log holds for that model and year, not rows made
  since;
- it reads the skim version the log says the model read (a loop's last iteration sees the
  version before it), and says so if that version is no longer on disk;
- it warns, naming the columns and steps, when a step after the model wrote a column the
  model reads. A model whose `prepare:` runs Python gets a softer warning, as what that
  function reads is not known. `m.warnings` keeps the same texts.

Not saved: the averaged matrices of a loop, and random streams (a draw depends only on
the seed, the step and the chooser).

## Carrying on from a checkpoint

A checkpoint can also be run on: the run that results equals one that never stopped, bit
for bit (the tests compare every table, the choice log and the summaries).

```python
cg.run_until("accessibility", year=2026, save="runs/ck")
rest = choicegraph.resume("runs/ck", into="runs/rest").finish()  # the rest of 2026, then later years
rest.save("runs/rest")
```

```console
$ choicegraph run examples/urban --until accessibility --year 2026 --out runs/ck
$ choicegraph run --from runs/ck --out runs/rest
```

![A checkpoint, and what a resume checks before it runs on](call-resume.svg)

- **The checkpoint is not touched.** The resume copies the choice log to `into/log`,
  writes its own skim versions under `into`, and only reads the skim versions the
  checkpoint holds, so one checkpoint can be resumed again and again, for example with
  another coefficient file for the steps still to run. Without `into` the rest goes to a
  temporary folder.
- **What the saved steps read must be as it was.** A checkpoint records a hash of each
  file a step it holds the result of read: the spec, the coefficient CSV of the model and
  of every model it reads (`logsums:`, `sample:`), and the Python modules it names
  (`prepare: python`, `then:`, a python step). A resume refuses when one changed or is
  gone, and names the file and the step. Files only steps still to run read may change:
  that is what a checkpoint is for. A run order or step list that changed before the
  checkpoint is refused too.
- **Not covered:** `entities.yaml` and `constants`, and the input data. Changed skims
  are a warning (the skim versions that are gone or differ), not a refusal.
- **A checkpoint inside a loop cannot be resumed**, because the loop's earlier iterations
  are not in the tables. Save the checkpoint before the loop instead: the loop then runs
  from its start.
- `finish(mode=None)` runs in the mode the checkpoint ran in. A checkpoint holds no
  summaries or `outputs: tables:`; they are written when the resumed run is saved.

Not built yet: writing checkpoints while a run goes (`--checkpoint all`, `--checkpoint
steps`, `--checkpoint-keep latest`) and choosing among them (`--resume-after`).
