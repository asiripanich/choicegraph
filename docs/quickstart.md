# Quickstart

Install choicegraph, make a project from the MTC starter, bring ActivitySim's example data
and run it. About five minutes, and about a minute and a half of that is the first run, most of it
compiling the models' kernels.

```{raw} html
:file: _generated/showcase/quickstart-steps.html
```

```{raw} html
<figure class="cg-video">
  <video controls playsinline preload="metadata" width="1280" height="720"
    poster="_static/video/getting-started.jpg" aria-label="Getting started with choicegraph, a video of three minutes"
    src="https://github.com/user-attachments/assets/ADD-THE-VIDEO"></video>
  <figcaption>Getting started, 3 minutes: install, run, read the results, try a scenario. Recorded with
  choicegraph 0.1.0; the voice is computer-generated, and every sentence is also on screen.</figcaption>
</figure>
```

You need Python 3.11 or newer (see [Install](install.md)).

## 1. Install and make a project

```console
$ pip install choicegraph
$ choicegraph new myregion --from mtc
$ cd myregion
```

`myregion` is a project that extends the MTC starter and its 33 models. Its `project.yaml` has one setting,
`extends: activitysim/mtc`, and from there on holds only [what you change](#5-make-it-yours).

## 2. Bring the data

The MTC starter reads ActivitySim's prototype_mtc example: 25 zones of San Francisco and
5,000 households (4.7 MB). Download it into `inputs/`:

```console
$ cd inputs
$ B=https://raw.githubusercontent.com/ActivitySim/activitysim/main/activitysim/examples/prototype_mtc/data
$ curl -fsSLO $B/land_use.csv -O $B/households.csv -O $B/persons.csv -O $B/skims.omx
$ cd ..
```

These are ActivitySim's files, under ActivitySim's licence. `choicegraph lint .` checks the
project without loading data, and says which columns are missing.

## 3. Run it

```console
$ choicegraph run . --sample 1000
```

The terminal shows which step the run is in, and its memory ([more](cli.md#run)). The time and
memory of every step are in `run.log`. The first run takes longer: it makes a
float32 skim store from `skims.omx` and compiles the models' kernels, which are cached for
later runs ([more](install.md#compiled-kernels)). Leave `--sample 1000` out
to run all 5,000.

## 4. Read the results

The run is saved in `runs/base/`. What you open is in `runs/base/outputs/`, one folder for each package that
writes some: ActivitySim's final tables (`final_trips` and the rest, as Parquet) and the trip matrices in
`outputs/activitysim/`, its summaries as CSV files in `outputs/activitysim/summaries/`. Beside `outputs/` are a
`graph.html` of the steps and the time and memory of each step. Look inside the folder for the file names.

```console
$ choicegraph list
$ choicegraph explain runs/base tour_mode_choice --shares
$ choicegraph explain runs/base tour_mode_choice --where option=WALK
```

```python
import polars as pl

trips = pl.read_parquet("runs/base/outputs/activitysim/final_trips.parquet")
print(trips.group_by("trip_mode").len().sort("len", descending=True))
```

A rerun replaces `runs/base` once it finishes; `--name other` keeps both.

## 5. Make it yours

Start small, and go down the table only when you need to:

| to change | do | your project then holds |
| --- | --- | --- |
| a setting of a step | [`steps:`](concepts/packages.md#changing-one-step) in `project.yaml` | one line |
| a few coefficients | [`coefficients:`](concepts/packages.md#changing-a-few-coefficients) in `project.yaml` | a CSV of the changed rows |
| a model | `choicegraph copy tour_mode_choice`, then edit the [spec](models/index.md) | that model's files |
| most of it | start again with `choicegraph new myregion --copy` | every file |

`choicegraph config` shows every setting and the file it comes from.

## Bigger runs

`--memory 16` keeps a run inside 16 GB by running households in blocks, and `--workers 4`
runs four blocks at once. See [Workers, memory and chunks](workers-memory-chunks.md).

## Next

- [Run the MTC loop example](mtc-loop.md): demand and a road assignment repeating until trips settle.
- [Writing a model](models/index.md) and the [concepts](concepts/index.md) behind them.
