<!-- Copied from docs/quickstart.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Quickstart

Install choicegraph, make a project from the MTC starter, bring ActivitySim's example data
and run it. About five minutes, and about a minute and a half of that is the first run, most of it
compiling the models' kernels.



You need Python 3.11 or newer (see [Install](https://cg.amarin.dev/stable/install.html)). To try choicegraph before you install it,
**[run a model in your browser](https://cg.amarin.dev/stable/in-your-browser.html)**.

## 1. Install and make a project

```console
$ pip install choicegraph
$ choicegraph new myregion --from mtc
$ cd myregion
```

`myregion` is a copy of the MTC starter with its 33 models, and every file in it is yours to change:

```text
myregion/
  README.md                 where to find what
  project.yaml              the input files, and the settings of a run
  constants.yaml            fixed numbers, such as a cost per mile
  packages/activitysim/
    package.yaml            which steps run, in order
    entities.yaml           the columns of the tables
    words.yaml              the plain names that the browser app shows
    models/                 each model, NAME.yaml, and its coefficients beside it, NAME.csv
  inputs/                   your data goes here
  runs/                     each run is saved here
```

## 2. Bring the data

The MTC starter reads ActivitySim's prototype_mtc example: 25 zones of San Francisco and
5,000 households (4.7 MB). Download it into `inputs/`:

```console
$ cd inputs
$ curl -fsSL --remote-name-all "https://raw.githubusercontent.com/ActivitySim/activitysim/main/activitysim/examples/prototype_mtc/data/{land_use.csv,households.csv,persons.csv,skims.omx}"
$ cd ..
```

In Windows PowerShell 5.1, write `curl.exe` in place of `curl`.

These are ActivitySim's files, under ActivitySim's licence. `choicegraph lint .` checks the
project without loading data, and says which files and columns are missing. For a file it shows the command above, with the paths filled in. [The browser app](ui-run.md#when-the-button-is-grey) runs it when you press **Get it**.

## 3. Run it

```console
$ choicegraph run . --sample 1000
```

The terminal shows which step the run is in, and its memory ([more](run-output.md#the-time-and-memory-of-each-step)). The time and
memory of every step are in `run.log`. The first run takes longer: it makes a
float32 skim store from `skims.omx` and compiles the models' kernels, which are cached for
later runs ([more](https://cg.amarin.dev/stable/performance.html#compiled-kernels)). Leave `--sample 1000` out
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

### See it on a map

[The browser app](ui.md) draws the day of each household on MTC's zones. Bring their shapes (3 MB), which no run needs, and open it:

```console
$ cd inputs
$ curl -fsSL --remote-name-all "https://raw.githubusercontent.com/BayAreaMetro/travel-model-one/1b4bea5ae8dc967b99629ce6a2e0857aac575069/utilities/geographies/bayarea_rtaz1454_rev1_WGS84.{shp,dbf,prj}"
$ cd ..
$ choicegraph ui .
```

Its **Explain** tab has a map, the times of the day, and the reasons for each choice:

![Three adults of zone 11 in San Francisco, in the browser app: a map of the zones with a line for each of their 12 trips, to work, for leisure and on
errands; the timeline of their day below it; and beside it who they are and their least likely choices](https://cg.amarin.dev/stable/_images/ui-household-starter.png)

## 5. Make it yours

Change it in the browser app, whose [Project tab](ui-project.md) has the settings and [Models tab](ui.md#editing-a-model) the models, or edit the files.
After an edit by hand, `choicegraph lint` checks them all in a few seconds, and names the file and the
line of a mistake. Put the project in Git first, and `git diff` shows what you changed.

| to change | edit |
| --- | --- |
| a coefficient | the CSV beside the model, such as `packages/activitysim/models/tour_mode_choice.csv` |
| a term of a model | [the model](https://cg.amarin.dev/stable/models/), `tour_mode_choice.yaml` |
| a fixed number, such as a cost per mile | [`constants.yaml`](inputs.md#constants) |
| which models run | the names in `packages/activitysim/package.yaml` ([a model that your region does not have](packages.md#a-model-that-your-region-does-not-have)) |
| the input files, and how a run goes | [`project.yaml`](packages.md#projects) |

To try something and leave the models as they are, write it in `project.yaml`:
[`steps:`](changing-a-project.md#changing-one-step) changes one step, and
[`coefficients:`](changing-a-project.md#changing-a-few-coefficients) a few values. The comments at the end of the file show both.
Take the `# ` off a line to use it, and `choicegraph lint` says what it goes over.

To make a project without a terminal, run `choicegraph ui` in an empty folder ([the first page of the app](ui-start.md)).

`choicegraph new myregion --extends mtc` makes the other kind of project: it holds only what you change and reads the rest from
the starter each time, with its later fixes ([which one to use](https://cg.amarin.dev/stable/cli.html#hold-only-what-you-change)).

### Ask what if

To see what a change does, keep it in a [scenario](scenarios.md): a small file with only what differs from the base. This one, `scenarios/slower_walking.yaml`,
makes people walk more slowly:

```yaml
description: people walk at 2.5 miles an hour, not 3
constants:
  walkSpeed: 2.5
```

Run it, and compare it with the base run:

```console
$ choicegraph run . --sample 1000 --scenario slower_walking
$ choicegraph compare slower_walking
```

## Bigger runs

A larger run uses every core by itself: it divides the households into blocks that fit the free memory.
`--memory 16` holds it to 16 GB, and `--workers 2` to two blocks at once. See [Workers, memory and chunks](workers-memory-chunks.md).

## Next

- [Agent skills](https://cg.amarin.dev/stable/agent-skills.html): ask an AI agent for the change you want, and it knows how choicegraph works.
- [Run the MTC loop example](https://cg.amarin.dev/stable/mtc-loop.html): demand and a road assignment repeating until trips settle.
- [Writing a model](https://cg.amarin.dev/stable/models/) and the [concepts](https://cg.amarin.dev/stable/concepts/) behind them.

