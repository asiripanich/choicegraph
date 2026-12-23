# Write your own step

A Python step or a `then:` hook receives a `StepContext`. See
[Write your own step](../models/write-your-own-step.md).

```{eval-rst}
.. autoclass:: choicegraph.core.step_context.StepContext()
```

## The tables a step reads and writes

A run holds one state of every table. `World` is that state, and `Snapshot` is the view of it a step reads.

```{eval-rst}
.. autoclass:: choicegraph.core.store.World()
.. autoclass:: choicegraph.core.store.Snapshot
```
