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

A model with named alternatives, nested or not, works. So does a destination model,
which reads `sample=`: `"run"` (default) is its own sample, `"all"` scores every zone,
a number draws that many with the spec's sample model. A model of another shape, such as
CDAP or a model kind that does not say it is one choice per chooser, raises an error
naming the kind instead of a wrong answer.

`m.coefficients()` is the coefficient table the call reads (`name, index, value, alt`),
with the extension's overlay.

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
Only models with named alternatives are rescored this way; destination models come with
their own PR.
