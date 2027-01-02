# Writing a model

**YAML says what the model is, CSV holds tables of numbers, and Python runs only
where a YAML file names it and says what it may touch.**

So a reviewer, a new modeller or an AI tool can read a whole model system from its
files, and `choicegraph check` can check it before anything runs.

## A project's files

```text
myregion/
  project.yaml            what runs, and which files fill the tables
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

`choicegraph new myregion --from mtc` starts such a folder, with the models of the MTC starter in `packages/activitysim/` for
you to change. Models that you add go there too, or in a package of your own, such as `packages/travel/` above. (A project
can also [extend](../concepts/changing-a-project.md#extending-another-project) another and hold only what it changes.)

:::{note}
A project may hold more, each for one command:

| | |
| --- | --- |
| `scenarios/` | [scenarios](../scenarios.md): only what differs from the base |
| `studies/` | [studies](../studies.md): which numbers are uncertain, and by how much |
| `calibrations/` | [calibrations](../calibration.md): the targets, and the coefficients that may move to meet them |
| `estimations/` | [estimations](../estimation.md): the survey, and the coefficients to fit to it |
| `segments.yaml` | [segments](../segments.md): named parts of the population |
:::

## Where Python is allowed

Python runs only where a YAML file names it:

| place | what it may do |
|---|---|
| [steps](steps.md) with `reads:` and `writes:` ([write your own](write-your-own-step.md)) | make rows (tours from frequencies), add shared columns, publish measures |
| a model's [`prepare:` function](prepare.md) | add columns for that one model |
| [input adapters](inputs.md) | turn an awkward source into a table that is checked against its schema |
| [summary functions](summaries.md) | a summary that YAML can't say |
| a model step's [`then:`](../concepts/packages.md#packages), with `reads:` and `writes:` | work with the choices that the model just made |
| the project's [`data:` function](../concepts/packages.md#projects) | load more data after `inputs:` |

There are no spec builders, preprocessors or run scripts. YAML is the only way to
write a model.

## In this section

Read them in this order: the spec first, then what feeds it, then what runs around it.

| Page | What it is for | In ActivitySim |
| --- | --- | --- |
| [Choice model specs](spec.md) | write a model: its alternatives, utilities, nests and sampling | a model's settings YAML and spec CSV |
| [Coefficients](coefficients.md) | the CSV of values beside each spec | the coefficients CSV and its templates |
| [Preparing data for a model](prepare.md) | where a column a model needs is made | annotate files and preprocessors |
| [Group choices and scheduling](group-and-scheduling.md) | CDAP, joint tours, and tour and trip timing | `cdap_simulate`, the scheduling models |
| [Shadow pricing](shadow-pricing.md) | hold each zone's workers and pupils to its jobs and places | `shadow_pricing.yaml` |
| [Summaries and targets](summaries.md) | what every run reports | `summarize.csv` |
| [Write your own step](write-your-own-step.md) | add Python, a summary or a new kind of model, worked through | `extensions/` and `@workflow.step` |
| [Python steps](steps.md) | the rules every Python step follows | (none: ActivitySim steps can touch anything) |
| [Calling one model](call.md) | compute one model's utilities from Python, on a saved run | (none) |

The project around the models is on [Projects and packages](../concepts/packages.md) and [Inputs and constants](inputs.md).

```{toctree}
:hidden:
:maxdepth: 1

spec
coefficients
prepare
group-and-scheduling
shadow-pricing
summaries
write-your-own-step
steps
call
```
