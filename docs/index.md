# choicegraph

choicegraph runs a travel model system faster than ActivitySim and in less memory. The models
are YAML specs and CSV coefficients. The usual run is a demand and supply loop: the demand
models and a road assignment repeat until trips settle.

:::{note}
choicegraph v0.1.0 is an **early release**. Names and file formats may still change, with no
backward compatibility. [Status](status.md) says what works today.
:::

:::{note}
**Written with AI.** Much of the code and documentation was written with Claude, an AI model, and not
all of it has been reviewed by a person. Tests and benchmarks were run, but check the results against a
model you trust before relying on them. [More](status.md#about-this-project).
:::

## Faster than ActivitySim, in less memory

In the v0.1.0 benchmark choicegraph ran 3 to 7 times faster than ActivitySim 1.6.0 with
sharrow, with a half to a fifth of its peak memory on the smaller tests. The whole MTC region (2.9 million
households) ran in **6.5 minutes on 8 cores** with shadow pricing off, against 2 hours for ActivitySim 1.6.0 on the same
setting (which could not run it in one go). With shadow pricing on it took 6.3 minutes, against the 2.7 hours ActivitySim publishes for its own
full-region run ([its benchmark page](https://activitysim.github.io/activitysim/v1.6.0/users-guide/example_performance.html)).
Our figures were measured on 23 December 2026 (ActivitySim's on 17 and 18 December).

```{image} _static/performance/v010-region-vs.svg
:alt: Whole MTC region on 8 cores. choicegraph 6.3 minutes with shadow pricing on, against ActivitySim's published 160.6 minutes (a pre-release of 1.3, a different machine). With shadow pricing off, choicegraph 6.5 minutes against ActivitySim 1.6 at 2 hours, run in ten slices.
:width: 100%
```

The two runs we made, side by side (whole region, 2,875,192 households, 8 cores, shadow pricing off). Both ran on an Apple M3 Pro MacBook with 36 GB, inside Docker with 8 cores and 31 GB, one run at a time and each capped at 32 GB:

| | choicegraph | ActivitySim 1.6 |
| --- | --- | --- |
| Time | **6.5 min**, all households in one run | **2 hours**, ten runs of a tenth each, one after another |
| Memory of its own processes | 19.1 to 20.7 GB | 16.0 to 17.6 GB per run (a tenth of the households) |
| Peak with skim files and file cache | 26.2 to 27.9 GB | 18.1 to 18.9 GB per run |

[ActivitySim's published figure](https://activitysim.github.io/activitysim/v1.6.0/users-guide/example_performance.html) (still on the page in its 1.6.0 documentation) is from a
pre-release of ActivitySim 1.3 (spring 2024) on a 24-core server with 500 GB of memory, so it is a rough guide, not a like-for-like run. [The numbers, the memory charts and how they were
measured](performance.md#v0-1-0-benchmark) are on the Performance page.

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
- **Micro or fractional runs:** a model runs on individual households, or on
  weighted population segments that receive choice shares. The ActivitySim starters run on
  individuals only.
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
[MTC example](mtc-loop.md) on the whole Bay Area with 50,000 households, captured from a run
(`demand_change` is the share of car trips that moved):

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
cli
scenarios
skims
workers-memory-chunks
performance
why-faster
two-zone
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
