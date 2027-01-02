# choicegraph

**See what a policy would do to a whole region's travel, on one ordinary computer.**

choicegraph simulates the daily choices of every household, [faster than ActivitySim's fastest published runs](performance.md), and in less memory. So you
can run [many scenarios](scenarios.md) and get [a range](how-sure.md) for each forecast, not a single number. Models are plain YAML and CSV
files. [Import one](import-activitysim.md) from ActivitySim, change it in [the app](ui.md), or ask it questions from [an AI chat](ai.md).

**[Try it in your browser](in-your-browser.md)**: change a coefficient and run a real model, with nothing to install. Everything runs on your own computer.

```{raw} html
:file: _generated/showcase/video-promo.html
```

:::{note}
choicegraph is an **early release**: names and file formats may still change, with no backward
compatibility. Much of the code and these docs were written with Claude, an AI model, and not all of it has
been reviewed by a person. Check results against a model you trust before relying on them
([more](status.md#about-this-project)). [Status](status.md) says what works today.
:::

## What it does

```{raw} html
:file: _generated/showcase/readme-grid.html
```

## Where to go

| You want to | Start at |
| --- | --- |
| see how ActivitySim's files and ideas map to choicegraph | [Coming from ActivitySim](activitysim-users.md) |
| run something now | [Quickstart](quickstart.md) |
| change and run a model without installing it | [Try it in your browser](in-your-browser.md) |
| let an AI agent do it with you | [Agent skills](agent-skills.md) |
| ask an AI what a change would do, or let it guide you in the app | [Work with AI](ai.md) |
| bring your own ActivitySim configs | [Import your ActivitySim configs](import-activitysim.md) |
| run an ActivitySim model of another region | [ActivitySim's models](activitysim-models.md) |
| see a whole region modelled, step by step | [The Bay Area](bay-area.md), or [Brisbane](brisbane.md) from open data only |
| see what a policy changes, and how sure that is | [Scenarios](scenarios.md), and [How sure is a forecast?](how-sure.md) |
| know what a toll or a fare must be to reach a goal | [Goal seek](find-a-value.md) |
| see what Python, the command line, the app and an AI chat can each do | [What you can do, and where](features.md) |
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

The whole MTC region, 2.9 million households, takes **4.6 minutes and 25.3 GB** on a laptop, and San Diego **30.0 minutes and 27.6 GB**, each allowed up to 32 GB. ActivitySim's fastest published times are
110 minutes (the Bay Area, 24 processes) and 141.1 minutes (San Diego, 40 processes), and its memory about 145 and 540 GB, from other runs ([every figure, and how it was measured](performance.md#against-activitysim), and
[why choicegraph is faster](why-faster.md)).

```{image} _static/performance/region-vs.svg
:alt: Two whole regions, choicegraph 0.7 on a laptop and on GitHub's free Linux runner, beside ActivitySim's fastest published runs. Bay Area: 4.6 minutes and 25.3 GB on the laptop, 21.3 minutes and 5.8 GB on GitHub (15.5 to 22.5 minutes on three runners), ActivitySim 110 minutes on 24 processes, and about 145 GB on one process. San Diego: 30.0 minutes and 27.6 GB on the laptop, 168 minutes and 8.1 GB on GitHub, ActivitySim 141.1 minutes on 40 processes, and about 540 GB on one process. The machines differ, so read this as a rough guide.
:width: 100%
```

```{toctree}
:hidden:
:caption: Get started

quickstart
in-your-browser
activitysim-users
videos
```

```{toctree}
:hidden:
:caption: Work with AI

Start here <ai>
Ask what a change would do <ai-chat>
Let it guide you in the app <ai-chat-guide>
Change and fit models <ai-models>
```

```{toctree}
:hidden:
:caption: Examples

All examples <examples>
The Bay Area <bay-area>
Brisbane, from open data <brisbane>
ActivitySim's models <activitysim-models>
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
Validate the base run <validation>
```

```{toctree}
:hidden:
:caption: Compare scenarios

Set up and run a scenario <scenarios>
Who is affected, and why? <segments>
How sure is it? <how-sure>
```

```{toctree}
:hidden:
:caption: Reference

features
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
develop/rules/index
```

```{toctree}
:hidden:
:caption: About

status
What's new <whats-new/index>
roadmap
```
