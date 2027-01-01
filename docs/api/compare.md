# Compare runs and run a study

A notebook or a script gets the numbers of [`choicegraph compare`](../scenarios.md) and [`choicegraph study`](../studies.md) as tables,
[Polars](https://docs.pola.rs/) data frames, ready to filter and draw.

```{raw} html
:file: ../_generated/showcase/video-tables-in-python.html
```

| To | Call | It gives |
| --- | --- | --- |
| put scenarios beside their base | `cg.compare(project, runs)` | a `RunComparison` |
| run a study, or the runs that it still lacks | `cg.study(project, name)` | a `StudyResult` |
| open a study that ran | `cg.load_study(folder)` | a `StudyResult` |

## Compare runs

This runs the [quickstart](../quickstart.md)'s project and [two scenarios](../scenarios.md) of it, and prints how many trips each mode gains or loses:

```{literalinclude} ../python_output/compare.py
```

```{literalinclude} ../python_output/compare.txt
:language: text
```

`sum_low` and `sum_high` are [the range that chance gives](../how-sure.md). Drawn, free transit fills the buses with people who walked. Dearer
driving moves these four modes no more than chance could:

```{raw} html
:file: ../_generated/showcase/python-compare.html
```

- **Name a run** by its name in `runs/`, by its folder, or by what `cg.run` gave back; one, or a list.
- **Each run stands beside its own base**, as in the command: the project's run `base` or, for a scenario that starts from another, the run of that one.
  `found.bases` says which, and `base="other_run"` chooses.
- **Every table has a column `run`**, so all runs are in one table. Its values are `<value>_base`, `<value>_scenario` and `<value>_change`.
- **One group of people:** `segment="low_income"` takes a [segment](../segments.md) of the project.
- **Read `found.notes`** before you use the numbers: what looks wrong in a run, and what the two were told differently.
- Nothing is printed or written. Runs of other households or seeds are refused, unless you say `anyway=True`.

`found.totals` has the one-number results, `found.models` what every model chose, and `found.roads`, `found.transit` and `found.trips` the traffic. `found.costs` has
the time and memory of each run, and `found.seeds` the totals of each seed.
Without the models (`models=False`) a comparison of large runs is quicker.

## Run a study

`studies/fuel_and_time.yaml` says [which numbers are uncertain](../studies.md#write-one). This makes its runs, several at once, and prints what free transit changes in all of them:

```{literalinclude} ../python_output/study.py
```

```{literalinclude} ../python_output/study.txt
:language: text
```

- **Call it again** and it makes only the runs that are missing, so a notebook can be run from the top. `runs=200` adds draws, and `again=True` makes them all again.
- **`done.ranges`** has a table for the totals and for each summary: [its columns](../studies.md#the-columns-of-the-files). `scenario` is `base`, a scenario, or a scenario's change,
  such as `free_transit beside base`.
- **`done.values`** has every number of every run and `done.inputs` what each draw gave, for a chart of your own.
- **Some runs failed?** They are left out, and `done.runs` says which and why. A study that stops before it tried every run raises an error and keeps the runs that finished.

## Reference

```{eval-rst}
.. autofunction:: choicegraph.compare
.. autoclass:: choicegraph.RunComparison()
.. autofunction:: choicegraph.study
.. autofunction:: choicegraph.load_study
.. autoclass:: choicegraph.StudyResult()
   :members:
```
