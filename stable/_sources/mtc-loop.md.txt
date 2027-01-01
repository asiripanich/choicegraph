# Run the MTC loop example

**This walkthrough runs the MTC models on the whole Bay Area, with demand and supply repeated until they
agree.** The models make the day's trips, AequilibraE assigns the car trips to MTC's own 2015 road network, and
the congested times go back to the models, until under 1% of the car trips move. The run took four passes:
**6 minutes 19 seconds and 2.1 GB at its peak**, on a cloud machine with 4 cores and 16 GB.

```{raw} html
:file: _generated/showcase/video-loop.html
```

`examples/mtc/loop-region` is ActivitySim's prototype_mtc_full example (1,454 zones) on choicegraph's models. The run simulates 50,000
households (131,787 people), a random 1.7% of the region's 2.88 million.

**Without installing anything:** [a small one runs in the no-install version](in-your-browser.md#traffic-on-the-roads), with 25 zones, made-up traffic and no transit lines.

The commands here run from a clone of the repository; without one, [`choicegraph new --from bay-area-roads`](cli.md#new-from-an-example) makes the small one. To run the MTC models alone, from
`pip install choicegraph`, use the [quickstart](quickstart.md).

```{raw} html
:file: mtc_loop_output/time.html
```

| | |
| --- | --- |
| run time | 379 s: 19 s of set-up, passes of 64, 83, 81 and 77 s (30 to 37 s of models, the rest road assignment), and 55 s for who uses each road and the outputs |
| memory | peak 2.1 GB by the run's own count, all its processes together; the 3.0 GB skim store is mapped from disk and shared with every other run on the machine |
| passes | 4: 4.50%, 1.13% and 0.65% of the car trips moved after passes 2, 3 and 4, under the 1% that stops the loop |
| road assignment | settled in every pass, in 20, 45, 19 and 8 AequilibraE iterations of the busiest period: [a pass goes on from the last one's roads](extensions/aequilibrae.md#in-a-loop) |

<details>
<summary>How it was measured</summary>

On 2026-12-29, on Linux with Python 3.13, with the kernels compiled and the skim store made. The same run took 5 minutes
37 seconds and 6 minutes 40 seconds at other times that day, as cloud machines are not equally fast all day. The first run on a
machine compiles the kernels and turns the 734 MB skims file into the 3.0 GB store, which adds a minute or two. The machine's own figure for memory is
higher, because it counts the operating system's file cache.

</details>

Four commands take you from the project folder to an answer.

```{raw} html
:file: _generated/showcase/workflow.html
```

`check` and `graph` read only the YAML, and `explain` only the saved run, so you can ask as many questions as you like without
running again.

## Before you start

You need Python 3.11 or newer, a clone of the repository and AequilibraE (on a Mac, first `brew install libomp`, see
[install](install.md#road-assignment)). One script then downloads the data, once only, draws the households and writes the project:

```console
$ uv sync --extra aequilibrae
$ uv run python examples/mtc/loop-region/build.py WORK --households 50000
```

`--households` is the sample's size (`all` for the 2.88 million) and `--passes` the loop's most passes (10 by
default). The downloads are ActivitySim's data (1.0 GB), MTC's road and transit networks (14 MB) and the shapes of its zones (3 MB). MTC's
files are not in this repository, because their source states no licence.

:::{important}
**The sample stands for the whole region.** The assignment step takes `scale: 57.5`, which is every household of the
region over the sample's 50,000. Trucks, commercial vehicles and trips from outside the region are not in the models, so the
roads are lighter than the real ones (`benchmarks/aequilibrae/README.md` checks the network against ActivitySim's skims).
:::

The output on this page is from a run of this project (`docs/capture_mtc_loop.py` makes it again).

## 1. The setting files

`build.py` writes `WORK/project`, which [`extends:`](concepts/changing-a-project.md#extending-another-project) `examples/mtc/loop` and holds
only what the region changes. That one extends the [MTC starter project](extensions/activitysim/index.md) (33 models, with
their specs and coefficients) and adds the loop and the road assignment.

**`WORK/project/local.yaml`** says where this machine has the data and the skim store:

```{literalinclude} mtc_loop_output/region-local.yaml
:language: yaml
:caption: WORK/project/local.yaml
```

**`WORK/project/project.yaml`** points at the road network, sets the loop's limit of passes and the assignment's `scale:`, and takes the
transit lines out (`build.py --transit` keeps them). It keeps the reasons of one household for `choicegraph explain`: the first of 3
or more people with a worker, unless `--explain` picks another.

```{literalinclude} mtc_loop_output/region-project.yaml
:language: yaml
:caption: WORK/project/project.yaml
```

**`examples/mtc/loop/project.yaml`** is what it extends. It adds the road network's files to the starter's `inputs:`, and gives the
order of the run:

```{literalinclude} ../examples/mtc/loop/project.yaml
:language: yaml
:caption: examples/mtc/loop/project.yaml
```

**`packages/aequilibrae/entities.yaml`** adds the columns of the road network to the extension's `links` table, which has a row
for each direction of a road: its free-flow time, its capacity, the delay curve's `alpha`, and for each class and period its toll and
whether it may use the link. The `links` entry under `inputs:` fills the table, and the one Python function it names cuts the
network to the zones the run has (all 1,454 here, so it keeps all 33,815 links):

```{literalinclude} ../examples/mtc/loop/adapters.py
:language: python
:caption: examples/mtc/loop/adapters.py
:start-at: "def region_links"
```

**The demand models** are the starter's `activitysim` package, so this example has no file of its own for them: 41 steps from
accessibility to trip mode choice, and 4 that write the outputs. The package knows nothing of roads.

**`packages/aequilibrae/package.yaml`** is the supply side, a package of its own, with the
[extension's steps](extensions/aequilibrae.md#the-assignment-step):

- `free_flow` puts the empty roads' times and distances into the skims before the loop, so that every model reads skims of
  one network. Its file has the settings of the roads.
- `road_trips` sums the drivers' trips into matrices.
- `assign` assigns them. It takes the settings of `free_flow` (`like: free_flow`) and writes one skim for each name a class gives.
- `drivers` and `road_users` run once, after the last pass, and write [who uses each road](extensions/aequilibrae.md#who-uses-each-road-and-line) by
  income and purpose.

```{literalinclude} ../examples/mtc/loop/packages/aequilibrae/package.yaml
:language: yaml
:caption: examples/mtc/loop/packages/aequilibrae/package.yaml
```

```{literalinclude} ../examples/mtc/loop/packages/aequilibrae/models/free_flow.yaml
:language: yaml
:caption: examples/mtc/loop/packages/aequilibrae/models/free_flow.yaml
```

```{literalinclude} ../examples/mtc/loop/packages/aequilibrae/models/assign.yaml
:language: yaml
:caption: examples/mtc/loop/packages/aequilibrae/models/assign.yaml
```

`classes.yaml` beside them has the six classes of driver: the modes each sums, its cost, the links closed to it and the skims it
writes. The loop sums no other trips, so it stops when the *car* trips settle.

## 2. Check it

`check` checks names, links, models and measures without loading any data:

```{literalinclude} mtc_loop_output/check.txt
:language: console
```

When something is wrong it lists each problem with its file and line. Notes are information, not problems, such as a skim store that
is not there yet. Input files that are missing come last, each with [the command that brings it](cli.md#what-a-run-needs).
[The command line page](cli.md#check) has the rest.

`check --verbose` also says what the compiled kernels are given: `its kernel is given from NumPy: logsum.tour_mode_choice` means that NumPy
computes that one term of the utilities, and the kernel everything around it.

## 3. Draw it

```console
$ choicegraph graph examples/mtc/loop -o loop.html
```

Open the page in a browser, and click a step to see what feeds it and what it feeds.
<a href="graphs/mtc-loop.html">Here is this example's page</a>; the region's project is the same graph.

## 4. One pass of the loop

A pass takes a little over a minute, more than half of it the assignment.

```{raw} html
:file: _generated/showcase/mtc-cycle.html
```

1. **The MTC models run** on the skims they have: the empty roads' in the first pass, the last assignment's after that. Every pass
   chooses everything again, from where people work and study and how many cars they own to the mode of each trip, as MTC's own
   Travel Model One does.
2. **They produce the trip matrices.** `od_matrices.road_trips` sums the trips whose mode drives, for each class and period (EA, AM,
   MD, PM, EV). It counts vehicles where occupancy is given, else people. The loop [averages](models/loops.md#averaging) them with the earlier
   passes', leaving out the first.
3. **AequilibraE assigns them.** `aequilibrae.assign` scales the matrices up to the region's households and loads them onto the
   roads with the Frank-Wolfe variant `bfw`, until the gap is under 1e-4.
4. **The skims go back.** The congested times and distances between the zones become a new version of the skims (`SOV_TIME`,
   `HOV2_TIME` and the rest), which the next pass's models read.

## 5. Run it

```console
$ uv run choicegraph run WORK/project --out WORK/run
```

```{literalinclude} mtc_loop_output/run-short.txt
:language: console
:class: cg-tall
```

This is what a file or a pipe gets, without the middle passes. The households go through the models
[in four blocks at once](workers-memory-chunks.md#a-demand-and-supply-loop-in-blocks), one for each core, and `assign` puts the trips of all
four on the roads. The [log](run-output.md#the-time-and-memory-of-each-step) has a row for each step. On a terminal you see
[one screen](cli.md#run) instead. `run` checks first and stops if `check` finds a problem.

The [time chart](#run-the-mtc-loop-example) is made from the run's `progress.jsonl` and `steps.csv`. The assignment costs
the most in the second pass, which works its roads out afresh; the third and fourth go on from the last ones.

## 6. See the loop settle

The choice log keeps one row for each pass:

```{literalinclude} mtc_loop_output/loops.txt
:language: pycon
```

| column | here |
| --- | --- |
| `demand_change` | the share of car trips that moved since the average of the passes before. The loop stops when it falls under the `until:` of `project.yaml`, 1% |
| `trips` | the sample's car trips a day, before the scaling |
| `skim_change` | the most minutes any skim cell moved. A cell is one pair of zones in one period, so a single route that flips counts |
| `gap` | AequilibraE's own gap in the last assignment; the target is 1e-4, and 1e-3 in the first pass |

```{raw} html
:file: mtc_loop_output/convergence.html
```

The roads show the same thing, here in the PM peak on the region's 33,815 links. The first three maps show how much each link's time
moved, each on its own colour scale. The biggest move is 8.2 minutes on one link from empty roads to the first pass, 3.7 from the first
to the second and 0.4 from the third to the fourth. The last map shows the roads after the last pass: a link's width is its flow
and its colour how full it is (volume over capacity). The busiest link carries 41,879 vehicles in the four hours, and 84 are over
capacity.

```{image} mtc_loop_output/network.svg
:alt: Four maps of the Bay Area's roads. The first three colour the change in each link's PM time: from empty roads to pass 1, from pass 1 to pass 2 and from pass 3 to pass 4, each on its own scale, shrinking from nearly half a minute to a hundredth of a minute. The last colours the roads by volume over capacity in the PM peak after pass 4, with the width of each link showing its flow, and shows the freeways and bridges carrying the most.
:width: 100%
```

The roads are the Metropolitan Transportation Commission's
[2015 base network](https://github.com/BayAreaMetro/TM1_2015_Base_Network); the volumes and times are this run's.

### Do the long-term choices move?

A little, and less in every pass. Draws are keyed by model and person, not by pass, so a person's choice changes only when the
roads make another option better for them. This is how many changed from one pass to the next:

| passes | workers who changed work zone | students who changed school | households who changed cars | vehicles of another type |
| --- | --- | --- | --- | --- |
| 1 to 2 | 531 of 69,795 (0.76%) | 103 of 37,187 (0.28%) | 30 of 50,000 (0.06%) | 9 of 86,976 |
| 2 to 3 | 151 (0.22%) | 27 (0.07%) | 10 (0.02%) | 4 |
| 3 to 4 | 45 (0.06%) | 12 (0.03%) | 2 | 0 |

Choosing them again costs about 6 seconds of a pass (8%), with the same peak memory. A project that keeps them fixed puts their
stages before the loop: [Demand and supply loops](models/loops.md#in-project-yaml) has the details.

## 7. Read the results

What you open is in `WORK/run/outputs/`: ActivitySim's final tables, trip matrices and summaries, AequilibraE's loaded links, and
`loop.parquet`, the loop's record.

<details>
<summary>The whole run folder</summary>

```{literalinclude} mtc_loop_output/run-folder.txt
:language: text
```

[What a run writes](run-output.md#the-folder) says what each part holds.

</details>

Summaries are CSV files. These are ActivitySim's own, under its names:

```{literalinclude} mtc_loop_output/summary.txt
:language: console
```

The shares of the tours' modes come from the log:

```{raw} html
:file: mtc_loop_output/explain-shares.html
```

```{raw} html
:file: mtc_loop_output/mode-shares.html
```

## 8. Ask why

`explain` says why any choice was made. The choices of one household:

```{raw} html
:file: mtc_loop_output/explain-household.html
```

And why one of its tours went the way it did:

```{raw} html
:file: mtc_loop_output/explain-tour.html
```

`--detail` shows the numbers, and `--where option=WALK` asks about everyone who walked.
[Explain a choice](explain.md) shows how to read the answers, with pictures.

## The same in Python

```python
import choicegraph as cg

done = cg.run("WORK/project", out="WORK/run")  # as `choicegraph run` does, in blocks when they help
project = done.load()

project.log.loops  # one row per iteration
shares = project.log.where(model="tour_mode_choice").shares()
modes = project.log.view("tour_mode_choice")  # key, tour_mode_choice, prob
```

## What it needs and what it leaves out

- **Memory grows with the households** in a run of one piece. A large run goes
  [in blocks](workers-memory-chunks.md#what-a-run-picks) by itself. All 2.9 million households took
  76 minutes and 6.5 GB on 4 cores with `--workers 4 --blocks 12`
  ([figures](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc/loop-region#the-whole-region)).
- **School and workplace location run without shadow pricing** unless `build.py` is given `--shadow-pricing`. With it the
  loop still settles in four passes, and zones get the workers and pupils they have room for. ActivitySim's methods can be
  named instead, but on a sample the loop does not settle with them
  ([figures](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc/loop-region#with-shadow-pricing)).
- **Trucks, commercial vehicles and trips from outside the region are left out**, unless `build.py` is given `--other-traffic`
  ([the run beside the traffic counts](bay-area-counts.md) has them). The roads use MTC's 2015
  network with one `bpr` delay curve (MTC uses Akcelik's off the freeways).

## The small version

`examples/mtc/loop` is the same project on ActivitySim's prototype_mtc example: 25 zones of downtown San Francisco and
5,000 households. It downloads 22 MB, takes a little over a minute on 4 cores once its kernels are compiled, peaks near 1 GB, and
settles in three passes. Unlike the region's run it also assigns transit riders. Its traffic is scaled up by 120 more to load the
roads, so it shows that the parts fit together and says nothing about San Francisco. [Examples](examples.md#mtcloop) has the commands and the
expected output. `examples/mtc/loop-region` extends it, so a change to it is a change to this one.

## Other ways to run

### Population segments

The same specs run on [weighted population segments](concepts/micro-fractional.md): `--option segment_size=50` groups households into
weighted rows, and each row receives choice shares. A project whose steps make a column from a choice (`as:`) needs micro
simulation, as this one does. The travel package of the small test city, `tests/data/city`, has none:

```console
$ choicegraph run tests/data/city --packages travel --mode fractional --option segment_size=50
```

Next: the [concepts](concepts/index.md) behind entities, links and the choice log.
