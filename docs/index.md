# choicegraph

**See what a policy would do to a whole region's travel, on one ordinary computer.**

choicegraph simulates the daily choices of every household, several times [faster than ActivitySim](performance.md) and in less memory. So you
can run [many scenarios](scenarios.md) and get [a range](how-sure.md) for each forecast, not a single number. Models are plain YAML and CSV
files. [Import one](import-activitysim.md) from ActivitySim, change it in the [browser app](ui.md), or ask it questions from [an AI chat](ai-chat.md).

**[Try it in your browser](in-your-browser.md)**: change a number and run a real model, with nothing to install.

```{raw} html
:file: _generated/showcase/video-promo.html
```

:::{note}
choicegraph is an **early release**: names and file formats may still change, with no backward
compatibility. Much of the code and these docs were written with Claude, an AI model, and not all of it has
been reviewed by a person. Check results against a model you trust before relying on them
([more](status.md#about-this-project)). [Status](status.md) says what works today.
:::

## Where to go

| You want to | Start at |
| --- | --- |
| see how ActivitySim's files and ideas map to choicegraph | [Coming from ActivitySim](activitysim-users.md) |
| run something now | [Quickstart](quickstart.md) |
| change and run a model without installing it | [Run a model in your browser](in-your-browser.md) |
| let an AI agent do it with you | [Agent skills](agent-skills.md) |
| ask from an AI chat what a change would do, and see the chart there | [Ask from an AI chat](ai-chat.md) |
| bring your own ActivitySim configs | [Import your ActivitySim configs](import-activitysim.md) |
| run an ActivitySim model of another region | [ActivitySim's models](activitysim-models.md) |
| see a whole region modelled, step by step | [The Bay Area](bay-area.md), or [Brisbane](brisbane.md) from open data only |
| see what a policy changes, and how sure that is | [Scenarios](scenarios.md), and [How sure is a forecast?](how-sure.md) |
| know what a toll or a fare must be to reach a goal | [Find a value](find-a-value.md) |
| know what works today | [Status](status.md) |

The menu has everything else, in the order you need it: build a model, run it, calibrate it, compare scenarios.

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
which, and the columns between them). `choicegraph graph PROJECT -o page.html` makes this page for your project, and
[`choicegraph status`](cli.md#status) says which steps of a saved run an edit made stale.

<iframe src="graphs/mtc-loop.html" title="The step graph of the MTC example" loading="lazy"
  style="width:100%;height:560px;border:1px solid #ccc;border-radius:6px"></iframe>

<p><a href="graphs/mtc-loop.html">Open it full size</a></p>

</details>

## Faster than ActivitySim, in less memory

choicegraph runs 3 to 7 times faster than ActivitySim 1.6.0 with sharrow, with a half to a fifth of its peak memory on the smaller
tests. The whole MTC region, 2.9 million households, takes **6.3 minutes on 8 cores**
([every figure, and how it was measured](performance.md#v0-1-0-benchmark), and [why it is faster](why-faster.md)).

```{image} _static/performance/v010-region-vs.svg
:alt: Whole MTC region on 8 cores. choicegraph 6.3 minutes with shadow pricing on, against ActivitySim's published 160.6 minutes (a pre-release of 1.3, a different machine). With shadow pricing off, choicegraph 6.3 minutes against ActivitySim 1.6 at 2 hours, run in ten slices.
:width: 100%
```

```{toctree}
:hidden:
:caption: Get started

quickstart
in-your-browser
activitysim-users
videos
agent-skills
ai-chat
```

```{toctree}
:hidden:
:caption: Examples

MTC loop <mtc-loop>
ActivitySim's models <activitysim-models>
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
Compare specifications <compare-specifications>
```

```{toctree}
:hidden:
:caption: Run it

ui
run-output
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
Future years: what if, in 2050? <future-years>
For one group of people <one-group>
With terms of its own <other-terms>
A new base: make a scenario the project <new-base>
Segments: who is affected? <segments>
What did what? <what-did-what>
How sure is a forecast? <how-sure>
Studies: uncertain numbers <studies>
Find a value that meets a goal <find-a-value>
Who gains, in dollars and minutes <who-gains>
```

```{toctree}
:hidden:
:caption: Reference

cli
extensions/activitysim/index
extensions/aequilibrae
api/index
concepts/index
skims
performance
parity
```

```{toctree}
:hidden:
:caption: Developer guide

develop/index
develop/kernels
develop/skims
develop/workflow
develop/extensions
```

```{toctree}
:hidden:
:caption: About

status
What's new <whats-new/index>
roadmap
```
