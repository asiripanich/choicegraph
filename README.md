<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/logo/choicegraph-dark.svg">
    <img src="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/logo/choicegraph-light.svg" alt="choicegraph" height="64">
  </picture>
</h1>

<p align="center">
  <a href="https://github.com/asiripanich/choicegraph/actions/workflows/tests.yml"><img src="https://github.com/asiripanich/choicegraph/actions/workflows/tests.yml/badge.svg?branch=main" alt="tests"></a>
  <a href="https://pypi.org/project/choicegraph/"><img src="https://img.shields.io/pypi/v/choicegraph" alt="PyPI"></a>
  <a href="https://pypi.org/project/choicegraph/"><img src="https://img.shields.io/badge/python-3.11%2B-blue" alt="Python 3.11+"></a>
  <a href="https://cg.amarin.dev/"><img src="https://img.shields.io/badge/docs-cg.amarin.dev-blue" alt="documentation"></a>
</p>

**See what a policy would do to a whole region's travel, on one ordinary computer.**

choicegraph simulates the daily choices of every household, faster than ActivitySim's fastest published runs, and in less memory. So you can
run many scenarios and get a range for each forecast, not a single number. Models are plain YAML and CSV files. Import one from
ActivitySim, change it in the app, or ask it questions from an AI chat.

<h3 align="center"><a href="https://cg.amarin.dev/">Read the documentation at cg.amarin.dev</a></h3>

<p align="center">
  <a href="https://cg.amarin.dev/dev/quickstart.html">Quickstart</a> ·
  <a href="https://cg.amarin.dev/dev/activitysim-users.html">Coming from ActivitySim</a> ·
  <a href="https://cg.amarin.dev/dev/examples.html">Examples</a> ·
  <a href="https://cg.amarin.dev/dev/videos.html">Videos</a>
</p>

> **Why I built this.** I work on strategic transport models and have used ActivitySim for several years. choicegraph is my personal experiment in what a platform like it could be: light enough to run often, with a model you can open and see as one connected graph.
>
> With AI, one person can now build what once needed a funded team, and fast models are within everyone's reach. The harder question is what the platform should be.
>
> Matching ActivitySim's results is one of its goals, but it is not meant for production models. My plan runs to version 1.0, which I hope will be complete. I have no plan yet to maintain it after that. 🤷‍♂️

> **Written with AI.** Much of the code and documentation was written with Claude, an AI model, and
> not all of it has been reviewed by a person. Tests and benchmarks were run, but check the results
> against a model you trust before relying on them.

<p align="center">
  <a href="https://cg.amarin.dev/"><img src="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/video/promo.jpg" alt="Watch: halve the fares and make driving dearer, who wins?" width="560"></a><br>
  <a href="https://cg.amarin.dev/">Watch choicegraph in 90 seconds: who wins?</a>
</p>

<!-- feature grid -->
<p align="center"><a href="https://cg.amarin.dev/dev/explain.html"><picture><source
  media="(prefers-reduced-motion: reduce) and (max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/why-phone-dark-still.svg" width="100%"><source
  media="(prefers-reduced-motion: reduce) and (max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/why-phone-light-still.svg" width="100%"><source
  media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/why-dark-still.svg" width="62%"><source
  media="(prefers-reduced-motion: reduce)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/why-light-still.svg" width="62%"><source
  media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/why-phone-dark.svg" width="100%"><source
  media="(max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/why-phone-light.svg" width="100%"><source
  media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/why-dark.svg" width="62%"><img
  src="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/why-light.svg" alt="Why? Follow anyone's day on the map, and see what tipped each choice." width="62%" align="top"></picture></a><a href="https://cg.amarin.dev/dev/ai-chat.html"><picture><source
  media="(prefers-reduced-motion: reduce) and (max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/ai-chat-phone-dark-still.svg" width="100%"><source
  media="(prefers-reduced-motion: reduce) and (max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/ai-chat-phone-light-still.svg" width="100%"><source
  media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/ai-chat-dark-still.svg" width="38%"><source
  media="(prefers-reduced-motion: reduce)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/ai-chat-light-still.svg" width="38%"><source
  media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/ai-chat-phone-dark.svg" width="100%"><source
  media="(max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/ai-chat-phone-light.svg" width="100%"><source
  media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/ai-chat-dark.svg" width="38%"><img
  src="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/ai-chat-light.svg" alt="Ask an AI chat: it runs the model and answers. What if transit cost half as much? Vehicle miles fall by 5.9%. How sure is that? Between 2.1% and 9.6%." width="38%" align="top"></picture></a><a href="https://cg.amarin.dev/dev/scenarios.html"><picture><source
  media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/scenarios-phone-dark.svg" width="100%"><source
  media="(max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/scenarios-phone-light.svg" width="100%"><source
  media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/scenarios-dark.svg" width="38%"><img
  src="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/scenarios-light.svg" alt="Many scenarios: each holds only what it changes. From today to 2050, and from 2050 to each of its policies." width="38%" align="top"></picture></a><a href="https://cg.amarin.dev/dev/who-gains.html"><picture><source
  media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/who-gains-phone-dark.svg" width="50%"><source
  media="(max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/who-gains-phone-light.svg" width="50%"><source
  media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/who-gains-dark.svg" width="31%"><img
  src="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/who-gains-light.svg" alt="Who gains, by income or by place." width="31%" align="top"></picture></a><a href="https://cg.amarin.dev/dev/how-sure.html"><picture><source
  media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/how-sure-phone-dark.svg" width="50%"><source
  media="(max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/how-sure-phone-light.svg" width="50%"><source
  media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/how-sure-dark.svg" width="31%"><img
  src="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/how-sure-light.svg" alt="How sure: a range on every change." width="31%" align="top"></picture></a><a href="https://cg.amarin.dev/dev/validation.html"><picture><source
  media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/validate-phone-dark.svg" width="50%"><source
  media="(max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/validate-phone-light.svg" width="50%"><source
  media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/validate-dark.svg" width="31%"><img
  src="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/validate-light.svg" alt="Validate the model on data it has not seen." width="31%" align="top"></picture></a><a href="https://cg.amarin.dev/app/"><picture><source
  media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/no-install-phone-dark.svg" width="50%"><source
  media="(max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/no-install-phone-light.svg" width="50%"><source
  media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/no-install-dark.svg" width="31%"><img
  src="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/no-install-light.svg" alt="Nothing to install: try it in your browser, at cg.amarin.dev/app." width="31%" align="top"></picture></a><a href="https://cg.amarin.dev/dev/import-activitysim.html"><picture><source
  media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/import-phone-dark.svg" width="100%"><source
  media="(max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/import-phone-light.svg" width="100%"><source
  media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/import-dark.svg" width="38%"><img
  src="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/import-light.svg" alt="Import from ActivitySim: your configs, in one command, choicegraph import activitysim." width="38%" align="top"></picture></a><a href="https://cg.amarin.dev/dev/calibration.html"><picture><source
  media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/calibrate-phone-dark.svg" width="33%"><source
  media="(max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/calibrate-phone-light.svg" width="33%"><source
  media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/calibrate-dark.svg" width="17%"><img
  src="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/calibrate-light.svg" alt="Calibrate to what was observed." width="17%" align="top"></picture></a><a href="https://cg.amarin.dev/dev/estimation.html"><picture><source
  media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/estimate-phone-dark.svg" width="34%"><source
  media="(max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/estimate-phone-light.svg" width="34%"><source
  media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/estimate-dark.svg" width="17%"><img
  src="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/estimate-light.svg" alt="Estimate coefficients from a survey." width="17%" align="top"></picture></a><a href="https://cg.amarin.dev/dev/find-a-value.html"><picture><source
  media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/goal-seek-phone-dark.svg" width="33%"><source
  media="(max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/goal-seek-phone-light.svg" width="33%"><source
  media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/goal-seek-dark.svg" width="16%"><img
  src="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/goal-seek-light.svg" alt="Goal seek." width="16%" align="top"></picture></a><a href="https://cg.amarin.dev/dev/one-group.html"><picture><source
  media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/one-group-phone-dark.svg" width="33%"><source
  media="(max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/one-group-phone-light.svg" width="33%"><source
  media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/one-group-dark.svg" width="16%"><img
  src="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/one-group-light.svg" alt="A policy for one group of people." width="16%" align="top"></picture></a><a href="https://cg.amarin.dev/dev/extensions/aequilibrae.html"><picture><source
  media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/roads-phone-dark.svg" width="34%"><source
  media="(max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/roads-phone-light.svg" width="34%"><source
  media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/roads-dark.svg" width="17%"><img
  src="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/roads-light.svg" alt="Roads and transit." width="17%" align="top"></picture></a><a href="https://cg.amarin.dev/dev/future-years.html"><picture><source
  media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/future-years-phone-dark.svg" width="33%"><source
  media="(max-width: 600px)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/future-years-phone-light.svg" width="33%"><source
  media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/future-years-dark.svg" width="17%"><img
  src="https://raw.githubusercontent.com/asiripanich/choicegraph/claude/project-thread-739f9a/docs/_static/readme-grid/future-years-light.svg" alt="Future years." width="17%" align="top"></picture></a></p>
<!-- end of the feature grid -->

## Faster than ActivitySim, in less memory

choicegraph 0.7 runs the whole MTC region, 2.9 million households, in **4.6 minutes and 25.3 GB** on an Apple M3 Pro laptop, and San Diego, 1.3 million, in **30.0 minutes and 27.6 GB**. Each run was allowed up to 32 GB of memory. The memory shown leaves out the skims, which all processes share. San Diego is most likely slower because its skims, 57.9 GB, do not fit in the Mac's 36 GB of memory, so the run reads them from disk: [why](https://cg.amarin.dev/dev/performance.html#why-san-diego-takes-longer-than-the-bay-area-on-the-mac). ActivitySim's fastest published times are **110 minutes** on 24 processes (the Bay Area) and **141.1 minutes** on 40 processes (San Diego), and its memory **about 145 GB** and **about 540 GB**, from other runs on one process.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/performance/readme-dark.svg">
    <img src="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/performance/readme-light.svg" alt="Two whole regions, choicegraph 0.7 on a laptop beside ActivitySim's fastest published runs. Bay Area: 4.6 minutes and 25.3 GB, ActivitySim 110 minutes on 24 processes, and about 145 GB on one process. San Diego: 30.0 minutes and 27.6 GB, ActivitySim 141.1 minutes on 40 processes, and about 540 GB on one process. The machines differ, so read this as a rough guide." width="760">
  </picture>
</p>

[All the numbers and how they were measured](https://cg.amarin.dev/dev/performance.html).

## Try it in five minutes

Nothing to install. **[Try it in your browser](https://cg.amarin.dev/app/)**. It starts with the San Francisco Bay Area example, 5,000 made-up homes, and a saved run, `base`.

1. **Change a coefficient.** Under **Models**, open `tour_mode_choice` and click the value for bikes, to make cycling more attractive.
2. **Run it.** Under **Run**, press **Start the run**. Every household chooses again, in about half a minute in most examples.
3. **Read the change.** Under **Results**, the new run stands beside `base`, with each change and its range of chance. A dot with a line is a clear change; a hollow dot could be chance.

Everything runs in the tab, on your own computer, and nothing is uploaded.

<p align="center">
  <a href="https://cg.amarin.dev/app/"><picture><source media="(prefers-reduced-motion: reduce)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/in-your-browser.png"><img src="https://raw.githubusercontent.com/asiripanich/choicegraph/917572318e8c30d60b836a733bc5c6c92a43c82d/gif/in-your-browser.gif" alt="Three steps in the browser version: change the constant for bikes in tour_mode_choice, start the run, and read the change beside base, where bike gains 6.6 percentage points" width="760"></picture></a>
</p>

### Run it on your computer

<p align="center">
  <a href="https://cg.amarin.dev/dev/quickstart.html"><img src="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/video/getting-started.jpg" alt="Watch the getting started video, 90 seconds" width="560"></a><br>
  <a href="https://cg.amarin.dev/dev/quickstart.html">Watch it first (90 seconds)</a> or see <a href="https://cg.amarin.dev/dev/videos.html">all the videos</a>
</p>

You need Python 3.11 or newer, on Linux, macOS or Windows. Two commands install choicegraph and open the app:

```
pip install choicegraph
choicegraph ui
```

The rest is in the app:

1. **Make a project.** Keep **Bay Area (MTC)**, type a name and press **Create and download 8 MB**. It is ActivitySim's prototype_mtc example: 25 zones of San Francisco and 5,000 households. The other examples, such as Brisbane, are in the same list.
2. **Run it.** Once the data is there, press **Start the run**. The first run takes a minute or two, most of it compiling the models. Later runs take seconds.
3. **Ask what if.** Under **Scenarios**, make driving cost twice as much, run it, and **Results** shows the change with its range of chance.

[Quickstart](https://cg.amarin.dev/dev/quickstart.html) shows each step, and [the same in a terminal](https://cg.amarin.dev/dev/quickstart.html#in-a-terminal).

## What next

| You want to | Start at |
| --- | --- |
| a step-by-step first run | [Quickstart](https://cg.amarin.dev/dev/quickstart.html) |
| let an AI agent do it with you | [Agent skills](https://cg.amarin.dev/dev/agent-skills.html): `choicegraph skills install` |
| ask from an AI chat what a change would do | [Ask from an AI chat](https://cg.amarin.dev/dev/ai-chat.html): `choicegraph mcp` |
| install, or get the road assignment (AequilibraE) | [Install](https://cg.amarin.dev/dev/install.html) |
| run a demand and supply loop | [Run the MTC loop example](https://cg.amarin.dev/dev/mtc-loop.html) |
| bring your own ActivitySim configs | [Import](https://cg.amarin.dev/dev/import-activitysim.html): `choicegraph import activitysim` |
| see what a policy changes | [Scenarios](https://cg.amarin.dev/dev/scenarios.html): `choicegraph compare` |
| run a whole region on every core, in a fixed amount of memory | [Workers, memory and chunks](https://cg.amarin.dev/dev/workers-memory-chunks.html): nothing to set, or `--memory 16` for a limit; `choicegraph tune` finds the best number of blocks for your computer |
| change a setting, a coefficient or a model | [Make it yours](https://cg.amarin.dev/dev/quickstart.html#make-it-yours) |
| write a model | [Writing a model](https://cg.amarin.dev/dev/models/) |
| make a model match what was observed | [Calibration](https://cg.amarin.dev/dev/calibration.html), [Estimation](https://cg.amarin.dev/dev/estimation.html) (experimental) |
| read and edit a project in the app (experimental) | [The app](https://cg.amarin.dev/dev/ui.html): `choicegraph ui`, or [in your browser](https://cg.amarin.dev/app/) |
| change choicegraph's own code | [Developer guide](https://cg.amarin.dev/dev/develop/) |

Starters for ActivitySim's MTC and SANDAG examples ship with the package
(`choicegraph new myregion --from sandag`). The documentation at <https://cg.amarin.dev> is built from `docs/` with Sphinx.

## Licence

choicegraph is released under the BSD 3-Clause License (see `LICENSE`). Third-party
material, including the ActivitySim-derived starter projects, is listed in `NOTICE`.
