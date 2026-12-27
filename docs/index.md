# choicegraph

**choicegraph runs ActivitySim's travel models faster and in less memory.** The models are the same
ones, written as YAML specs with CSV coefficients. A run is usually a demand and supply loop: the models
and a road assignment repeat until trips settle. These docs are written for people who know ActivitySim.

```{raw} html
:file: _generated/showcase/video-promo.html
```

:::{note}
choicegraph v0.2.0 is an **early release**: names and file formats may still change, with no backward
compatibility. Much of the code and these docs were written with Claude, an AI model, and not all of it has
been reviewed by a person. Check results against a model you trust before relying on them
([more](status.md#about-this-project)). [Status](status.md) says what works today.
:::

## Where to go

| You want to | Start at |
| --- | --- |
| see how ActivitySim's files and ideas map to choicegraph | [Coming from ActivitySim](activitysim-users.md) |
| run something now | [Quickstart](quickstart.md) |
| click through the app without installing it | [Try the app](demo.md) |
| let an AI agent do it with you | [Agent skills](agent-skills.md) |
| watch how it works | [Videos](videos.md), two to three minutes each |
| bring your own ActivitySim configs | [Import your ActivitySim configs](import-activitysim.md) |
| see a demand and supply loop on the whole Bay Area | [Run the MTC loop example](mtc-loop.md) |
| see how close a real region comes to its counts and surveys | [The Bay Area, step by step](bay-area.md) |
| build a model of your own city from open data | [Brisbane, step by step](brisbane.md) |
| change a model | [Writing a model](models/index.md) |
| fit coefficients to a survey (experimental) | [Estimation](estimation.md) |
| read, edit and run a project in the browser (experimental) | [The browser app](ui.md) |
| run a big region | [Workers, memory and chunks](workers-memory-chunks.md) |
| know why someone chose what they chose | [Explain a choice](explain.md) |
| calibrate coefficients to observed targets | [Calibration](calibration.md) |
| see what a policy changes | [Scenarios](scenarios.md) |
| see whom it helps and whom it hurts | [Segments](segments.md) |
| know how sure a forecast is | [Studies](studies.md) |
| see what a new release lets you do | [What's new](whats-new/index.md), with videos |
| know what works today | [Status](status.md) |
| know what comes next | [Roadmap](roadmap.md) |
| see why it is faster | [Why choicegraph is faster](why-faster.md) |
| change choicegraph's own code | [Developer guide](develop/index.md) |

## How a run flows

```{raw} html
:file: _generated/showcase/run-flow.html
```

You write the files at the top. Inside a run, the highlighted box does the work: each model step reads
the tables (the "world": households, persons, tours and trips) and the shared skims, and every choice lands
in one log. Road assignment turns the trips into new skims, and the loop runs again until trips settle.

<details>
<summary>The same run as an interactive step graph</summary>

The same run, step by step, as an interactive graph (the MTC example: which steps feed
which, and the columns between them). Every saved run holds this page as `graph.html`, and
[`choicegraph status`](cli.md#status) says which of its steps an edit made stale.

<iframe src="graphs/mtc-loop.html" title="The step graph of the MTC example" loading="lazy"
  style="width:100%;height:560px;border:1px solid #ccc;border-radius:6px"></iframe>

<p><a href="graphs/mtc-loop.html">Open it full size</a></p>

</details>

## Faster than ActivitySim, in less memory

In the v0.1.0 benchmark choicegraph ran 3 to 7 times faster than ActivitySim 1.6.0 with sharrow, with a
half to a fifth of its peak memory on the smaller tests. The whole MTC region (2.9 million households) ran in
**6.3 minutes on 8 cores** with shadow pricing off, against 2 hours for ActivitySim 1.6.0, which could not run
it in one go. Our figures were measured on 23 December 2026 (ActivitySim's on 17 and 18 December).

```{image} _static/performance/v010-region-vs.svg
:alt: Whole MTC region on 8 cores. choicegraph 6.3 minutes with shadow pricing on, against ActivitySim's published 160.6 minutes (a pre-release of 1.3, a different machine). With shadow pricing off, choicegraph 6.3 minutes against ActivitySim 1.6 at 2 hours, run in ten slices.
:width: 100%
```

<details>
<summary>The two whole-region runs, side by side</summary>

The two runs we made, side by side (whole region, 2,875,192 households, 8 cores, shadow pricing off). Both ran on an Apple M3 Pro MacBook with 36 GB, inside Docker with 8 cores and 31 GB, one run at a time and each capped at 32 GB:

| | choicegraph | ActivitySim 1.6 |
| --- | --- | --- |
| Time | **6.3 min**, all households in one run | **2 hours**, ten runs of a tenth each, one after another |
| Memory of its own processes | 14.4 to 14.9 GB | 16.0 to 17.6 GB per run (a tenth of the households) |
| Peak with skim files and file cache | 23.0 to 23.6 GB | 18.1 to 18.9 GB per run |

[ActivitySim's published figure](https://activitysim.github.io/activitysim/v1.6.0/users-guide/example_performance.html) (still on the page in its 1.6.0 documentation) is from a
pre-release of ActivitySim 1.3 (spring 2024) on a 24-core server with 500 GB of memory, so it is a rough guide, not a like-for-like run. [The numbers, the memory charts and how they were
measured](performance.md#v0-1-0-benchmark) are on the Performance page.

</details>

<details>
<summary>What it does, feature by feature</summary>

- **Models in YAML:** multinomial and nested logit, destination and entity choice,
  group choices such as daily activity patterns, and scheduling, all in one spec
  format. Coefficients sit beside each spec in a CSV.
- **Demand and supply in a [loop](models/loops.md):** the models run on the skims, an
  assignment step turns their trips into new skims, and the two repeat until demand
  stops moving.
- **A choice log:** every model writes every choice to one log. Outputs are views of
  it, and [`explain`](explain.md) tells you why choosers chose what they chose.
- **Micro or fractional runs:** a model runs on individual households, or on
  weighted population segments that receive choice shares. The ActivitySim starters run on
  individuals only.
- **A fast skim store:** float32 matrices, memory-mapped and shared by every process
  on a machine, with only the matrices a model uses read from disk.
- **A command line** for all of it: [`run`, `lint`, `explain`, `compare`, `study`, `calibrate` and more](cli.md). `choicegraph ui`
  opens a project in the browser.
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
:caption: Get started

demo
install
quickstart
agent-skills
videos
activitysim-users
status
roadmap
```

```{toctree}
:hidden:
:caption: What's new

Release by release <whats-new/index>
0.3, not released yet <whats-new/0.3>
0.2 <whats-new/0.2>
0.1 <whats-new/0.1>
Every change <whats-new/changelog>
```

```{toctree}
:hidden:
:caption: Examples

MTC loop <mtc-loop>
All examples <examples>
The Bay Area <bay-area>
Build a model from open data (Brisbane) <brisbane>
```

```{toctree}
:hidden:
:caption: Build your model

import-activitysim
concepts/packages
models/inputs
models/index
```

```{toctree}
:hidden:
:caption: Estimation

Fit a model to a survey <estimation>
```

```{toctree}
:hidden:
:caption: Run it

ui
cli
models/loops
workers-memory-chunks
explain
```

```{toctree}
:hidden:
:caption: Calibration

Match observed targets <calibration>
```

```{toctree}
:hidden:
:caption: Compare scenarios

Scenarios: what if? <scenarios>
Segments: who is affected? <segments>
Studies: how sure is it? <studies>
```

```{toctree}
:hidden:
:caption: How it works

concepts/index
skims
two-zone
why-faster
performance
```

```{toctree}
:hidden:
:caption: Model reference

extensions/activitysim/index
extensions/aequilibrae
api/index
```

```{toctree}
:hidden:
:caption: Developer guide

develop/index
develop/kernels
develop/workflow
develop/extensions
```
