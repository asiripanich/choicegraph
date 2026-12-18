# Projects

`choicegraph.open(folder)` loads a project folder; `choicegraph.load(folder)`
reopens a saved run.

```{eval-rst}
.. autofunction:: choicegraph.open
.. autofunction:: choicegraph.load
.. autoclass:: choicegraph.core.project.Project
```

## In your own step

A Python step or a `then:` hook receives a `StepContext`. See
[Write your own step](../models/write-your-own-step.md).

```{eval-rst}
.. autoclass:: choicegraph.core.project.StepContext
```

## A model call

`cg.model("tour_mode")` returns a `ModelCall`. See [Calling one model](../models/call.md).

```{eval-rst}
.. autoclass:: choicegraph.core.call.ModelCall
```
