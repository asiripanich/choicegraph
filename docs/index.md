# choicegraph

choicegraph is a discrete choice simulation framework for transport and land use
models. You describe the model system in YAML, keep the estimated numbers in CSV,
and run, check, draw and explain it with one command.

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
- **One data model for travel, land use and demography:** declared entities, links
  between them, and time as a column, so a 15-year run stays close to the size of
  one year.
- **A choice log:** every model writes every choice to one log. Outputs are views of
  it, and `explain` tells you why choosers chose what they chose.
- **Micro or fractional runs:** the same specs run on individual households or on
  weighted population segments that receive choice shares.
- **A fast skim store:** float32 matrices, memory-mapped and shared by every process
  on a machine, with only the matrices a model uses read from disk.
- **A command line:** `lint`, `graph`, `run` and `explain`.

```{image} _generated/graphs/urban.svg
:alt: The example city drawn by choicegraph graph: three packages in run order, with their entities and links
:width: 100%
```

*The example city in `examples/urban`, drawn by `choicegraph graph`.
<a href="graphs/urban.html">Explore which step feeds which</a>.*

## How you work with it

```{raw} html
:file: _generated/showcase/workflow.html
```

Each command prints something you can read. After a run, the choice log answers
questions such as how work tours split by mode in each year of the example city:

```{raw} html
:file: _generated/showcase/mode-shares-by-year.html
```

[Run the example city](quickstart.md) shows every step with its real output.

## Where to start

- [Install](install.md) and [run the example city](quickstart.md).
- Read the [concepts](concepts/index.md) for the ideas everything else builds on.
- [Write a model](models/index.md) in YAML.
- Look up a [command](cli.md) or the [Python API](api/index.md).

```{toctree}
:hidden:
:caption: Getting started

install
quickstart
```

```{toctree}
:hidden:
:caption: Guide

concepts/index
models/index
skims
cli
```

```{toctree}
:hidden:
:caption: Extensions

extensions/activitysim/index
extensions/demography
```

```{toctree}
:hidden:
:caption: Reference

api/index
```
