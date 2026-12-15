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
