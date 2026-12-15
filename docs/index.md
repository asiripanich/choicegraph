# choicegraph

choicegraph is a discrete choice simulation framework for transport models. You
describe the model system in YAML, keep the estimated numbers in CSV, and run, check,
draw and explain it with one command. The usual run is one year, repeated between
demand and supply until they agree.

It aims to be easier to write and read than ActivitySim-style tooling, faster,
lighter on memory, and simple for AI tools to work with, because every model is a
small declarative file with nothing hidden in code.

:::{note}
choicegraph is an **alpha**. Names and file formats still change between releases,
with no backward compatibility and no aliases. Pages mark features that are
designed but not built yet.
:::

## What it does

- **Models in YAML:** multinomial and nested logit, destination and entity choice,
  group choices such as daily activity patterns, and scheduling, all in one spec
  format. Coefficients sit beside each spec in a CSV.
- **Demand and supply in a [loop](models/loops.md):** the models run on the skims, an
  assignment step turns their trips into new skims, and the two repeat until demand
  stops moving.
- **A choice log:** every model writes every choice to one log. Outputs are views of
  it, and `explain` tells you why choosers chose what they chose.
- **Micro or fractional runs:** the same specs run on individual households or on
  weighted population segments that receive choice shares.
- **A fast skim store:** float32 matrices, memory-mapped and shared by every process
  on a machine, with only the matrices a model uses read from disk.
- **A command line:** `lint`, `graph`, `run` and `explain`.
- **Land use and demography too:** they share one data model with travel, so a project
  that needs them can [run over many years](quickstart.md#many-years).

## How you work with it

```{raw} html
:file: _generated/showcase/workflow.html
```

A one-year run repeats its demand models and its assignment:

```{raw} html
:file: _generated/showcase/loop.html
```

Each iteration moves fewer trips than the one before, until the run stops. This is the
example project, run when these docs were built:

```{raw} html
:file: _generated/showcase/convergence.html
```

[Run the example](quickstart.md) shows every step with its real output.

## Where to start

- [Install](install.md) and [run an example](quickstart.md), then the larger [MTC example with a road assignment loop](mtc-loop.md).
- Read the [concepts](concepts/index.md) for the ideas everything else builds on.
- [Write a model](models/index.md) in YAML.
- Look up a [command](cli.md) or the [Python API](api/index.md).

```{toctree}
:hidden:
:caption: Getting started

install
quickstart
mtc-loop
```

```{toctree}
:hidden:
:caption: Guide

concepts/index
models/index
skims
two-zone
cli
performance
```

```{toctree}
:hidden:
:caption: Extensions

extensions/activitysim/index
extensions/demography
extensions/aequilibrae
```

```{toctree}
:hidden:
:caption: Reference

api/index
```
