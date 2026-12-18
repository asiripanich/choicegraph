# Run and read a project

`choicegraph.open(folder)` loads a project folder, `choicegraph.load(folder)`
reopens a saved run, and `choicegraph.resume(folder)` carries on from a checkpoint.

```{eval-rst}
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
