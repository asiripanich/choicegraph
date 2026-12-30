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

choicegraph simulates the daily choices of every household, several times faster than ActivitySim and in less memory. So you can
run many scenarios and get a range for each forecast, not a single number. Models are plain YAML and CSV files. Import one from
ActivitySim, change it in the browser app, or ask it questions from an AI chat.

<h3 align="center"><a href="https://cg.amarin.dev/">Read the documentation at cg.amarin.dev</a></h3>

<p align="center">
  <a href="https://cg.amarin.dev/dev/quickstart.html">Quickstart</a> ·
  <a href="https://cg.amarin.dev/dev/activitysim-users.html">Coming from ActivitySim</a> ·
  <a href="https://cg.amarin.dev/dev/examples.html">Examples</a> ·
  <a href="https://cg.amarin.dev/dev/videos.html">Videos</a>
</p>

**Try it in your browser at [cg.amarin.dev/app](https://cg.amarin.dev/app/)**: change a number and run a real model, with nothing to install.

> **Early release.** Until 1.0, names and file formats may change between releases, with no upgrade steps. For a project that
> must stay the same, pin the version you use: `choicegraph==X.Y.Z`. [What works today](https://cg.amarin.dev/dev/status.html).

> **Written with AI.** Much of the code and documentation was written with Claude, an AI model, and
> not all of it has been reviewed by a person. Tests and benchmarks were run, but check the results
> against a model you trust before relying on them.

<p align="center">
  <a href="https://cg.amarin.dev/"><img src="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/video/promo.jpg" alt="Watch: halve the fares and make driving dearer, who wins?" width="560"></a><br>
  <a href="https://cg.amarin.dev/">Watch choicegraph in 90 seconds: who wins?</a>
</p>

## Faster than ActivitySim, in less memory

On the MTC region, choicegraph ran 100,000 households **about 7 times faster** than ActivitySim with sharrow, in
**a third to a half of the memory**. The whole region, 2.9 million households, takes **4.8 minutes** on 8 cores of a
laptop (choicegraph 0.6). Set against ActivitySim with shadow pricing off, 0.1.0 took 6.3 minutes against 2 hours.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/performance/v010-readme-dark.svg">
    <img src="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/performance/v010-readme-light.svg" alt="MTC, 100,000 households. Run time on 1 core: choicegraph 65 s, ActivitySim 437 s. On 4 cores: 32 s and 222 s. Peak memory on 1 core: 5.1 GB and 13.6 GB. On 4 cores: 7.1 GB and 14.3 GB. The whole region on 8 cores: choicegraph 6.3 minutes in one run, ActivitySim 2 hours in ten runs of a tenth of the households." width="760">
  </picture>
</p>

ActivitySim could not run the whole region in one go on this laptop, so it ran a tenth of the households at a time.
Each of those runs peaked at 18 to 19 GB; choicegraph held all the households at once in 23 to 24 GB. Shadow pricing
was off in both.

The comparison was measured in December 2026 with choicegraph 0.1.0 and ActivitySim 1.6.0, on an Apple M3 Pro with 36 GB.
[All the numbers and how they were measured](https://cg.amarin.dev/dev/performance.html).

## Try it in five minutes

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
curl -fsSL --remote-name-all "https://raw.githubusercontent.com/ActivitySim/activitysim/main/activitysim/examples/prototype_mtc/data/{land_use.csv,households.csv,persons.csv,skims.omx}"
cd ..
choicegraph run . --sample 1000
```

`myregion` is a copy of the MTC starter, yours to change: each model, with its coefficients beside it, is in
`packages/activitysim/models/`. The download is 4.7 MB. The first run takes
about a minute, most of it compiling the models' kernels (Numba); they are cached on disk, so later runs start warm.

The run is saved under `runs/base/`: ActivitySim's final tables, its summaries, trip
matrices, and the time and memory of each step. [Quickstart](https://cg.amarin.dev/dev/quickstart.html)
says where to find them. To list the saved runs, see the tour mode shares, ask why people walked and draw the model system:

```
choicegraph list
choicegraph explain runs/base tour_mode_choice --shares
choicegraph explain runs/base tour_mode_choice --where option=WALK
choicegraph graph . -o model.html
```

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
| run a whole region on every core, in a fixed amount of memory | [Workers, memory and chunks](https://cg.amarin.dev/dev/workers-memory-chunks.html): nothing to set, or `--memory 16` for a limit |
| change a setting, a coefficient or a model | [Make it yours](https://cg.amarin.dev/dev/quickstart.html#make-it-yours) |
| write a model | [Writing a model](https://cg.amarin.dev/dev/models/) |
| make a model match what was observed | [Calibration](https://cg.amarin.dev/dev/calibration.html), [Estimation](https://cg.amarin.dev/dev/estimation.html) (experimental) |
| read and edit a project in the browser (experimental) | [The browser app](https://cg.amarin.dev/dev/ui.html): `choicegraph ui` |
| change choicegraph's own code | [Developer guide](https://cg.amarin.dev/dev/develop/) |

Starters for ActivitySim's MTC and SANDAG examples ship with the package
(`choicegraph new myregion --from sandag`). The documentation at <https://cg.amarin.dev> is built from `docs/` with Sphinx.

## Licence

choicegraph is released under the BSD 3-Clause License (see `LICENSE`). Third-party
material, including the ActivitySim-derived starter projects, is listed in `NOTICE`.
