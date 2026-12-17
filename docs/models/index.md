# Writing a model

**YAML says what the model is, CSV holds tables of numbers, and Python runs only
where a YAML file names it and says what it may touch.**

So a reviewer, a new modeller or an AI tool can read a whole model system from its
files, and `choicegraph lint` can check it before anything runs.

## A project's files

```
myregion/
  project.yaml            name, packages, seed, inputs:, run order (or extends: a starter)
  inputs/                 input files: households, persons, zones, skims
  packages/travel/
    package.yaml          steps in order: models and declared Python steps
    entities.yaml         entities, links, shared derived columns
    models/tour_mode.yaml + tour_mode.csv
    models/summaries.yaml what every run reports
    steps.py              the package's Python steps
  local.yaml              this machine's settings, not in Git
  runs/base/              a saved run: outputs/<package>/ to open, state/ for choicegraph
```

`choicegraph new myregion --from mtc` starts such a folder: a copy of the MTC starter's
project.yaml and packages, `inputs/` and `runs/`. A package of your own, such as
`packages/travel/` above, holds only the models you add or change.

:::{note}
**Planned:** `constants.yaml` (named numbers, used as `c.name`), targets (observed values
with their source) and `scenarios/` (only what differs from the base) are designed, not
built; scenarios are in the backlog as
[issue 276](https://github.com/asiripanich/choicegraph/issues/276).
:::

## Where Python is allowed

Python runs in four places only, each named in a YAML file:

| place | what it may do |
|---|---|
| [steps](steps.md) with `reads:` and `writes:` ([write your own](write-your-own-step.md)) | make rows (tours from frequencies), add shared columns, publish measures |
| a model's [`prepare:` function](prepare.md) | add columns for that one model |
| [input adapters](inputs.md) | turn an awkward source into a table that is checked against its schema |
| [summary functions](summaries.md) | a summary that YAML can't say |

There are no spec builders, preprocessors or run scripts. YAML is the only way to
write a model.

## In this section

```{toctree}
:maxdepth: 1

spec
coefficients
prepare
inputs
steps
write-your-own-step
loops
summaries
group-and-scheduling
call
```
