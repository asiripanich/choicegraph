# Writing a model

**YAML says what the model is, CSV holds tables of numbers, and Python runs only
where a YAML file names it and says what it may touch.**

So a reviewer, a new modeller or an AI tool can read a whole model system from its
files, and `choicegraph lint` can check it before anything runs.

## A project's files

```
myregion/
  project.yaml            what runs, and which files fill the tables (or extends: a starter)
  inputs/                 input files: households, persons, zones, skims
  packages/travel/
    package.yaml          the names of the steps, in order
    entities.yaml         entities, links, shared derived columns
    models/tour_mode.yaml + tour_mode.csv: one file for each step, with its settings and spec
    models/summaries.yaml what every run reports
    steps.py              the package's Python steps
  local.yaml              this machine's settings, not in Git
  runs/base/              a saved run: outputs/<package>/ to open, state/ for choicegraph
```

`choicegraph new myregion --from mtc` starts such a folder: a project.yaml that extends the MTC
starter, `inputs/` and `runs/`. `choicegraph copy tour_mode_choice` brings one model's files into its `packages/`, to edit
there. A package of your own, such as
`packages/travel/` above, holds only the models you add or change.

:::{note}
Two more folders of a project: `scenarios/` holds [scenarios](../scenarios.md), only what differs from the base, and
`calibrations/` holds [calibrations](../calibration.md), the targets and the coefficients that may move to meet them.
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
shadow-pricing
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
