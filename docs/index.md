# choicegraph

choicegraph runs a travel model system written as YAML specs and CSV coefficients. The
usual run is one model year: the demand models and a road assignment repeat until trips
settle. It aims to beat ActivitySim on speed, on memory, and on how easy a model is to
read and check.

:::{note}
choicegraph is an **alpha**. Names and file formats still change, with no backward
compatibility. [Status](status.md) says what works today.
:::

## Faster than ActivitySim, with the same choices

In the v0.1.0 benchmark, against ActivitySim 1.6.0 with sharrow on the same machine:

- **2.5 to 6 times faster** on 50,000 to 100,000 households, using a half to a sixth of the memory.
- **About 19 times faster on the whole MTC region** (2.9 million households): 6.4 minutes on 8 cores against ActivitySim's 2 hours, which could not run the region in one go.
- **The same choices.** Fed ActivitySim's own random draws, 20 of 24 steps give exactly its choices, and on the whole region every difference beyond chance has a known cause.

```{image} _static/performance/v010-region-vs.svg
:alt: Whole MTC region on 8 cores, shadow pricing off. choicegraph 6.4 minutes in one run. ActivitySim 2 hours, as ten runs of a tenth of the households.
:width: 100%
```

[All the numbers, and how they were measured](performance.md#v0-1-0-benchmark) · [how it agrees with ActivitySim](performance.md#parity-with-activitysim) · [why it is faster](why-faster.md).

## How a run flows

```{raw} html
:file: _generated/showcase/run-flow.html
```

You write the files at the top. Inside a run, the highlighted box does the work: each
model step reads the world and the shared skims, and every choice lands in one log. Road
assignment turns the trips into new skims, and the loop runs again until trips settle.

The same run, step by step, as an interactive graph (the MTC example: which steps feed
which, and the columns between them). Every saved run holds this page as `graph.html`, and
[`choicegraph status`](cli.md#status) says which of its steps an edit made stale.

<iframe src="graphs/mtc-loop.html" title="The step graph of the MTC example" loading="lazy"
  style="width:100%;height:560px;border:1px solid #ccc;border-radius:6px"></iframe>

<p><a href="graphs/mtc-loop.html">Open it full size</a></p>

## Where to go

| You want to | Start at |
| --- | --- |
| run something now | [Quickstart](quickstart.md) |
| see a demand and supply loop | [Run the MTC loop example](mtc-loop.md) |
| see every example project, and how to run each | [Examples](examples.md) |
| add Python or an extension of your own | [Write your own step](models/write-your-own-step.md) |
| know what works today | [Status](status.md) |
| write or change a model | [Writing a model](models/index.md) |
| understand the ideas | [Concepts](concepts/index.md) |
| see why it is faster than ActivitySim | [Why choicegraph is faster](why-faster.md) |
| change choicegraph's own code | [Developer guide](develop/index.md) |

<details>
<summary>What it does, feature by feature</summary>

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
- **A command line:** `new`, `lint`, `graph`, `compile`, `run`, `status` and `explain`.
- **A run in a fixed amount of memory:** `--memory 16` runs the households in blocks,
  and `--workers N` runs N blocks at once, with the same choices as one piece.
- **Choices among any entities:** a model can choose among the rows of any table, with
  capacity that fills up, so a project can add its own choices beside ActivitySim's.

</details>

<details>
<summary>The four commands you use most</summary>

```{raw} html
:file: _generated/showcase/workflow.html
```

`lint` and `graph` read only the YAML, so they answer at once. `explain` reads only the
saved run. [Run an example](mtc-loop.md) shows each with its real output.

</details>

<details>
<summary>The demand and supply loop, step by step</summary>

```{raw} html
:file: _generated/showcase/loop.html
```

Each iteration moves fewer trips than the one before, until the run stops. This is the
[MTC example](mtc-loop.md), captured from a run (`demand_change` is the share of car
trips that moved):

```{literalinclude} mtc_loop_output/loops.txt
:language: pycon
```

</details>

```{toctree}
:hidden:
:caption: Getting started

install
quickstart
mtc-loop
status
```

```{toctree}
:hidden:
:caption: Examples

examples
```

```{toctree}
:hidden:
:caption: User guide

concepts/index
models/index
skims
two-zone
cli
workers-memory-chunks
performance
why-faster
```

```{toctree}
:hidden:
:caption: Extensions

extensions/activitysim/index
extensions/aequilibrae
```

```{toctree}
:hidden:
:caption: Developer guide

develop/index
develop/kernels
develop/workflow
develop/extensions
```

```{toctree}
:hidden:
:caption: Reference

api/index
```
