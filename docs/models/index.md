# Writing a model

**YAML says what the model is, CSV holds tables of numbers, and Python runs only
where a YAML file names it and says what it may touch.**

So a reviewer, a new modeller or an AI tool can read a whole model system from its
files, and `choicegraph lint` can check it before anything runs.

## A project's files

```
small-city/
  project.yaml            name, packages, base year, seed, run order
  inputs.yaml             data files and their schemas
  constants.yaml          named numbers, used as c.name
  targets/mode_share.csv  observed values with their source
  scenarios/
    free_bus.yaml         only what differs from the base
  packages/travel/
    package.yaml          steps in order: models and declared Python steps
    entities.yaml         entities, links, shared derived columns
    models/tour_mode.yaml + tour_mode.csv
    steps.py              the package's Python steps
    summaries.yaml        what every run reports
  data/                   input files
  outputs/<scenario>/     choice log and summaries, one folder per scenario
```

:::{note}
`project.yaml`, packages, entities, model specs, coefficients and a package's
[`summaries.yaml`](summaries.md) work today, as in `examples/travel_loop`. `inputs.yaml`,
`constants.yaml`, `scenarios/` and targets are designed and being built; until then,
base-year data comes from a Python function named by `data:` in `project.yaml`.
:::

## Where Python is allowed

Python runs in four places only, each named in a YAML file:

| place | what it may do |
|---|---|
| [steps](steps.md) with `reads:` and `writes:` | make rows (tours from frequencies), add shared columns, publish measures |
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
loops
summaries
group-and-scheduling
call
```
