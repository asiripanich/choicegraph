# Run and read a project

`choicegraph.run(folder)` runs a project as `choicegraph run` does: in one piece or in [as many blocks as the cores and the
memory allow](../workers-memory-chunks.md#what-a-run-picks), saved to its run folder with `run.json` and `run.log`. `choicegraph.open(folder)` loads a project folder, `choicegraph.load(folder)`
reopens a saved run, and `choicegraph.resume(folder)` carries on from a checkpoint.

```python
import choicegraph as cg

cg.run("demo", name="base", seed=1)  # saved to demo/runs/base, in place of the run that was there
trial = cg.open("demo", sample=100)
trial.simulate()  # nothing is saved: runs/base stays as it is
trial.save("demo/runs/trial")  # now it is, with every file the steps wrote
```

`run` and `open` take the flags of `choicegraph run` as arguments, and the project's own options, which the command
takes as `--option name=value`, in one dictionary: `options={"workplaces": "jobs.csv"}`.

Every error that choicegraph raises on purpose is a `choicegraph.ChoicegraphError`: a `SpecError` for the project or the
call, a `DataError` for tables, skims and saved runs, and a `NotRun` for a run that was refused before it started.

An edit to a spec, a CSV or a package's Python counts from the next `run` or `open`, also in the same notebook. A project
that is open goes on with the code it began with.

```{eval-rst}
.. autofunction:: choicegraph.run
.. autoclass:: choicegraph.RunResult
   :members: load
.. autofunction:: choicegraph.open
.. autofunction:: choicegraph.load
.. autofunction:: choicegraph.resume
.. autoclass:: choicegraph.core.project.Project()
.. autoclass:: choicegraph.ChoicegraphError
.. autoclass:: choicegraph.SpecError
.. autoclass:: choicegraph.DataError
.. autoclass:: choicegraph.NotRun()
```

## The choice log

Every choice a run makes is recorded. `ChoiceLog` reads them back, `LogQuery` filters them, and
`Explanation` says why one chooser chose what it did. See
[The choice log](../concepts/choice-log.md).

```{eval-rst}
.. autoclass:: choicegraph.core.world.choice_log.ChoiceLog
.. autoclass:: choicegraph.core.world.choice_log.LogQuery
.. autoclass:: choicegraph.core.world.choice_log.Explanation
```
