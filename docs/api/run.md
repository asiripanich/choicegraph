# Run and read a project

`choicegraph.run(folder)` runs a project as `choicegraph run` does: in one piece or in blocks by the memory
budget, saved to its run folder with `run.json` and `run.log`. `choicegraph.open(folder)` loads a project folder, `choicegraph.load(folder)`
reopens a saved run, and `choicegraph.resume(folder)` carries on from a checkpoint.

```{eval-rst}
.. autofunction:: choicegraph.run
.. autoclass:: choicegraph.RunResult
   :members: load
.. autofunction:: choicegraph.open
.. autofunction:: choicegraph.load
.. autofunction:: choicegraph.resume
.. autoclass:: choicegraph.core.project.Project
```

## The choice log

Every choice a run makes is recorded. `ChoiceLog` reads them back, `LogQuery` filters them, and
`Explanation` says why one chooser chose what it did. See
[The choice log](../concepts/choice-log.md).

```{eval-rst}
.. autoclass:: choicegraph.core.log.ChoiceLog
.. autoclass:: choicegraph.core.log.LogQuery
.. autoclass:: choicegraph.core.log.Explanation
```
