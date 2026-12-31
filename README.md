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

> **Early release.** Until 1.0, names and file formats may change between releases, with no upgrade steps.
> [What works today](https://cg.amarin.dev/dev/status.html).

> **Written with AI.** Much of the code and documentation was written with Claude, an AI model, and
> not all of it has been reviewed by a person. Tests and benchmarks were run, but check the results
> against a model you trust before relying on them.

<p align="center">
  <a href="https://cg.amarin.dev/"><img src="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/video/promo.jpg" alt="Watch: halve the fares and make driving dearer, who wins?" width="560"></a><br>
  <a href="https://cg.amarin.dev/">Watch choicegraph in 90 seconds: who wins?</a>
</p>

## Faster than ActivitySim, in less memory

choicegraph 0.6 runs the whole MTC region, 2.9 million households, in **5.1 minutes and 12.0 GB** on an Apple M3 Pro laptop, and San Diego, 1.3 million, in **109 minutes and 17.1 GB**. The memory leaves out the skims, which all processes share. San Diego is slower because its skims, 57.9 GB, do not fit in the Mac's 36 GB of memory, so the run reads them from disk: [why](https://cg.amarin.dev/dev/performance.html#why-san-diego-takes-longer-than-the-bay-area-on-the-mac). ActivitySim's fastest published times are **110 minutes** on 24 processes (the Bay Area) and **141.1 minutes** on 40 processes (San Diego), and its memory **about 145 GB** and **about 540 GB**, from other runs on one process.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/performance/readme-dark.svg">
    <img src="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/performance/readme-light.svg" alt="Two whole regions, choicegraph 0.6 on a laptop beside ActivitySim's fastest published runs. Bay Area: 5.1 minutes and 12.0 GB, ActivitySim 110 minutes on 24 processes, and about 145 GB on one process. San Diego: 109 minutes and 17.1 GB, ActivitySim 141.1 minutes on 40 processes, and about 540 GB on one process. The machines differ, so read this as a rough guide." width="760">
  </picture>
</p>

[All the numbers and how they were measured](https://cg.amarin.dev/dev/performance.html).

## Try it in five minutes

Nothing to install. Open **[the app, online](https://cg.amarin.dev/app/)** in a browser tab. It starts with the San Francisco Bay Area example, 5,000 made-up homes, and a saved run, `base`.

1. **Change a coefficient.** Under **Models**, open `tour_mode_choice` and click the value for bikes, to make cycling more attractive.
2. **Run it.** Under **Run**, press **Start the run**. Every household chooses again, in about half a minute in most examples.
3. **Read the change.** Under **Results**, the new run stands beside `base`, with each change and its range of chance. A dot with a line is a clear change; a hollow dot could be chance.

Everything runs in the tab, on your own computer, and nothing is uploaded.

<p align="center">
  <a href="https://cg.amarin.dev/app/"><img src="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/in-your-browser.png" alt="The app online on the Results screen: more-bikes beside base, with the saved runs at the left and each change with its range of chance" width="760"></a>
</p>

### Run it on your computer

<p align="center">
  <a href="https://cg.amarin.dev/dev/quickstart.html"><img src="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/video/getting-started.jpg" alt="Watch the getting started video, 4 minutes" width="560"></a><br>
  <a href="https://cg.amarin.dev/dev/quickstart.html">Watch it first (4 minutes)</a> or see <a href="https://cg.amarin.dev/dev/videos.html">all the videos</a>
</p>

You need Python 3.11 or newer, on Linux, macOS or Windows. This runs ActivitySim's prototype_mtc example (25 zones of
San Francisco, 1,000 of its 5,000 households) on choicegraph's models.

```
pip install choicegraph
choicegraph new myregion --from mtc
cd myregion/inputs
curl -fsSL --remote-name-all "https://raw.githubusercontent.com/ActivitySim/activitysim/v1.6.0/activitysim/examples/prototype_mtc/data/{land_use.csv,households.csv,persons.csv,skims.omx}"
cd ..
choicegraph run . --sample 1000
```

`myregion` is a copy of the MTC starter, yours to change: each model, with its coefficients beside it, is in
`packages/activitysim/models/`. The download is 4.7 MB. The first run takes
about a minute, most of it compiling the models' kernels (Numba); they are cached on disk, so later runs start warm.

The run is saved under `runs/base/`: ActivitySim's final tables, its summaries, trip
matrices, and the time and memory of each step. [Quickstart](https://cg.amarin.dev/dev/quickstart.html)
says where to find them.

**See the results, then change something:**

```
choicegraph ui .
```

This opens the app. **Results** shows how people travel, such as the share of tours by car. Then make a scenario, for example with driving at twice the cost, run it, and see the change with its range of chance.

Prefer the terminal? `choicegraph explain runs/base tour_mode_choice --shares`

## What next

| You want to | Start at |
| --- | --- |
| a slower, step-by-step first run | [Quickstart](https://cg.amarin.dev/dev/quickstart.html) |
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
| read and edit a project in the app (experimental) | [The app](https://cg.amarin.dev/dev/ui.html): `choicegraph ui`, or [online](https://cg.amarin.dev/app/) |
| change choicegraph's own code | [Developer guide](https://cg.amarin.dev/dev/develop/) |

Starters for ActivitySim's MTC and SANDAG examples ship with the package
(`choicegraph new myregion --from sandag`). The documentation at <https://cg.amarin.dev> is built from `docs/` with Sphinx.

## Licence

choicegraph is released under the BSD 3-Clause License (see `LICENSE`). Third-party
material, including the ActivitySim-derived starter projects, is listed in `NOTICE`.
