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
  <a href="https://cg.amarin.dev/stable/"><img src="https://img.shields.io/badge/docs-stable-blue" alt="docs"></a>
</p>

Choice simulation for strategic transport models, built to be faster than ActivitySim and to use
less memory. The demand models are YAML specs and CSV coefficients, with a road assignment that
repeats until trips settle. In the v0.1.0 benchmark it ran 100,000 MTC households 6.7 times faster than
ActivitySim with sharrow (65 s against 437 s on one core) and the whole MTC region (2.9 million
households) in 31 min on one core and 6.3 min on eight. On the whole region without shadow pricing it took
6.3 min on eight cores against ActivitySim's 2 hours
([details](https://cg.amarin.dev/stable/performance.html#v0-1-0-benchmark)). These figures were measured on
23 and 24 December 2026 (ActivitySim's on 17 and 18 December).

> **Early release.** Names and file formats may still change, with no backward compatibility.
> [What works today](https://cg.amarin.dev/stable/status.html).

> **Written with AI.** Much of the code and documentation was written with Claude, an AI model, and
> not all of it has been reviewed by a person. Tests and benchmarks were run, but check the results
> against a model you trust before relying on them.

## Try it in five minutes

<p align="center">
  <a href="https://cg.amarin.dev/stable/quickstart.html"><img src="https://raw.githubusercontent.com/asiripanich/choicegraph/main/docs/_static/video/getting-started.jpg" alt="Watch the getting started video, 3 minutes" width="560"></a><br>
  <a href="https://cg.amarin.dev/stable/quickstart.html">Watch it first (3 minutes)</a> or see <a href="https://cg.amarin.dev/stable/videos.html">all fifteen videos</a>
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

`myregion` extends the MTC starter and holds only what you change. The download is 4.7 MB. The first run takes
about a minute, most of it compiling the models' kernels (Numba); they are cached on disk, so later runs start warm.

The run is saved under `runs/base/`: ActivitySim's final tables, its summaries, trip matrices, a
graph of the steps and the time and memory of each step. [Quickstart](https://cg.amarin.dev/stable/quickstart.html)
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
| a slower, step-by-step first run | [Quickstart](https://cg.amarin.dev/stable/quickstart.html) |
| install, or get the road assignment (AequilibraE) | [Install](https://cg.amarin.dev/stable/install.html) |
| run a demand and supply loop | [Run the MTC loop example](https://cg.amarin.dev/stable/mtc-loop.html) |
| run a whole region in a fixed amount of memory | [Workers, memory and chunks](https://cg.amarin.dev/stable/workers-memory-chunks.html): `--memory 16`, `--workers 4` |
| change a setting, a coefficient or a model of the starter | [Make it yours](https://cg.amarin.dev/stable/quickstart.html#make-it-yours) |
| write a model | [Writing a model](https://cg.amarin.dev/stable/models/) |
| make a model match what was observed | [Calibration](https://cg.amarin.dev/stable/calibration.html), [Estimation](https://cg.amarin.dev/stable/estimation.html) (experimental) |
| read and edit a project in the browser (experimental) | [The browser app](https://cg.amarin.dev/stable/ui.html): `choicegraph ui` |
| change choicegraph's own code | [Developer guide](https://cg.amarin.dev/stable/develop/) |

Starters for ActivitySim's MTC and SANDAG examples ship with the package
(`choicegraph new myregion --from sandag`). The documentation is at <https://cg.amarin.dev>, built from `docs/` with Sphinx.

## Licence

choicegraph is released under the BSD 3-Clause License (see `LICENSE`). Third-party
material, including the ActivitySim-derived starter projects, is listed in `NOTICE`.
