# Run the MTC loop example

**This walkthrough runs the MTC models on the whole Bay Area, with demand and supply repeated until they
agree.** The models make the day's trips, AequilibraE assigns the car trips to MTC's own 2015 road network, and
the congested times go back to the models, until under 1% of the car trips move. The run below simulates 50,000
households and settled in four passes: **6 minutes 45 seconds, with a peak of 1.5 GB** for the run itself, on a cloud machine with
4 cores and 16 GB.

```{raw} html
:file: _generated/showcase/video-loop.html
```

`examples/mtc_region` is ActivitySim's prototype_mtc_full example (1,454 zones) on choicegraph's models. Where
people work and study and how many cars they own are chosen again in every pass, on the latest skims. The
50,000 households (131,787 people) are a random 1.7% of the region's 2.88 million.

It runs from a clone of the repository (`git clone`, then `uv sync --extra aequilibrae`), because the example
folders are not in the pip package. To run the MTC models alone, from `pip install choicegraph`, use the
[quickstart](quickstart.md).

```{raw} html
:file: mtc_loop_output/time.html
```

| | |
| --- | --- |
| run time | 405 s: 18 s of set-up, passes of 93, 110, 93 and 86 s (about 53 s of models, the rest road assignment), 4 s of outputs |
| memory | peak 1.5 GB by the run's own count; the 3.0 GB skim store is mapped from disk and shared with every other run on the machine |
| passes | 4: 4.49%, 1.13% and 0.66% of the car trips moved after passes 2, 3 and 4, under the 1% that stops the loop |
| road assignment | settled in every pass (gap under 1e-4; under 1e-3 in the first, whose trips the second replaces), in 20, 45, 17 and 8 AequilibraE iterations of the busiest period: [a pass goes on from the last one's roads](extensions/aequilibrae.md#in-a-loop) |

<details>
<summary>How it was measured</summary>

Measured on 2026-12-25 on a cloud machine with 4 cores and 16 GB (Linux, Python 3.13), with warm kernels and a warm skim store.
The first run on a machine also compiles the kernels and turns the 734 MB skims file into the 3.0 GB store, which adds a minute or
two. The machine's own figure for memory is higher, because it counts the operating system's file cache for the skims and the
tables.

</details>

Four commands take you from the project folder to an answer.

```{raw} html
:file: _generated/showcase/workflow.html
```

`lint` and `graph` read only the YAML, so they answer at once. `explain` reads only the
saved run, so you can ask as many questions as you like without running again.

## Before you start

You need Python 3.11 or newer, a clone of the repository and AequilibraE (on a Mac, first `brew install libomp`, see
[install](install.md#road-assignment)). One script then downloads ActivitySim's data (1.0 GB, checked against
ActivitySim's own fingerprints, and once only), MTC's road and transit networks (14 MB) and the shapes of its zones (3 MB; none of MTC's files is in this
repository, because their source states no licence), draws the households and writes the project:

```console
$ uv sync --extra aequilibrae
$ uv run python examples/mtc_region/build.py WORK --households 50000
```

`--households` is the sample's size (`all` for the 2.88 million) and `--passes` the loop's most passes (10 by
default; this run stopped at the fourth).

:::{important}
**The sample stands for the whole region.** The assignment step takes `scale: 57.5`, which is every household of the
region (2,875,192) over the sample's 50,000, so the roads carry the region's households and nothing is invented. Trucks,
commercial vehicles and trips from outside the region are not in the models, so the roads are lighter than the real
ones (`benchmarks/aequilibrae/README.md` has the checks of the network against ActivitySim's skims). The 25-zone
example, [below](#the-small-version), scales its traffic by 120 more to load its roads; this one does not.
:::

The output on this page was captured from a run of this project (`docs/capture_mtc_loop.py` makes it again). The docs
build can't run it, because it needs the data, the download and about ten minutes.

## 1. The setting files

`build.py` writes `WORK/project`, a project that `extends:` `examples/mtc_small` and holds only what the region
changes. The models, the loop and the road assignment are the loop
example's, which in turn is the [MTC starter project](extensions/activitysim/index.md) (33 models, with their specs and
coefficients) plus a few files. Everything that makes it a loop is in plain YAML, with one small Python file for the
assignment.

**`WORK/project/local.yaml`** says where this machine has the data and the skim store:

```{literalinclude} mtc_loop_output/region-local.yaml
:language: yaml
:caption: WORK/project/local.yaml
```

**`WORK/project/project.yaml`** points at the road network, keeps the reasons of one
household (the first of 3 or more people with a worker, `--explain` picks another) for `choicegraph explain`, and gives
the loop its limit of passes. Its `run:` is the loop example's:

```{literalinclude} mtc_loop_output/region-project.yaml
:language: yaml
:caption: WORK/project/project.yaml
```

**`examples/mtc_small/project.yaml`** is what it extends: the packages (`aequilibrae` is the road assignment's
extension), the road network's files under `inputs:`, beside the starter's tables, and the order of the run:

```{literalinclude} ../examples/mtc_small/project.yaml
:language: yaml
:caption: examples/mtc_small/project.yaml
```

**`packages/aequilibrae/entities.yaml`** adds to the extension's `links` table (a row
for each direction of a road) the columns of the road network: its free-flow time, capacity, the delay curve's
`alpha`, and for each class and period its toll cost and whether it may use the link.
The `links` entry under `inputs:` fills it from the network file. The one Python function it
names cuts the network to the zones the run has (all 1,454 here, so it keeps all 33,815 links):

```{literalinclude} ../examples/mtc_small/adapters.py
:language: python
:caption: examples/mtc_small/adapters.py
:start-at: "def region_links"
```

**The demand models** are the `activitysim` package of the starter project `activitysim/mtc`, which `examples/mtc_small`
extends, so this example has no file of its own for them: 41 steps from accessibility to trip mode choice, the long-term
choices among them (where people work and study, how many cars they own and what type), and 4 that write the outputs.
`steps:` in `project.yaml` takes the shadow pricing out of the two location models (see the end of this page). The
package knows nothing of roads.

**`packages/aequilibrae/package.yaml`** is the supply side, a package of its own. Its first step
puts the empty roads' times and distances into the skims, so that every model reads skims of
one network (its stage, `free_flow`). Its file has the assignment's settings, from which the loop's
assignment step starts (`like: free_flow`): the periods and how many hours each lasts, which links columns
are the time and the capacity, the delay curve, the six classes of driver, and when AequilibraE
stops. The steps are the extension's own (the package has its name), so they
need no reads, writes or Python: the step reads `links` and the road trips, and
writes one skim for each name a class gives. Between the two, in the `assign` stage, an
`od_matrices` step (`road_trips`) sums the drivers' trips:

```{literalinclude} ../examples/mtc_small/packages/aequilibrae/package.yaml
:language: yaml
:caption: examples/mtc_small/packages/aequilibrae/package.yaml
```

```{literalinclude} ../examples/mtc_small/packages/aequilibrae/models/free_flow.yaml
:language: yaml
:caption: examples/mtc_small/packages/aequilibrae/models/free_flow.yaml
```

```{literalinclude} ../examples/mtc_small/packages/aequilibrae/models/assign.yaml
:language: yaml
:caption: examples/mtc_small/packages/aequilibrae/models/assign.yaml
```

The region differs from this in two settings, which its project.yaml sets under `steps:`: the assignment's `scale:`, and no
`transit:`, as `build.py` puts the transit lines in only with `--transit`.

`classes.yaml` is the one file of classes. Each class names the modes it sums (the six that
drive, so that the loop stops when the *car* trips settle; walking and transit trips are left out) and what the
assignment does with it: its cost, the links closed to it and the skims it writes.

## 2. Check it

`lint` reads the project's YAML and checks names, links, models and measures
without loading any data:

```{literalinclude} mtc_loop_output/lint.txt
:language: console
```

`lint` may also print notes, which are information and not problems, such as a skim store that is not there yet.
Input files that are missing come last, each with [the command that brings it](cli.md#what-a-run-needs).
`lint --verbose` adds what the project replaces and what the compiled kernels are given: `its kernel is given from
NumPy: logsum.tour_mode_choice` means that one term of the model's utilities, here the logsum of another model, or a
timetable term such as `tt.fits` in scheduling, is computed in NumPy a block of choosers at a time and handed to the
compiled kernel. Everything around that term stays in the kernel.

When something is wrong it lists each problem with its file and line, as the
[command line page](cli.md#lint) shows.

## 3. Draw it

```console
$ choicegraph graph examples/mtc_small -o mtc_small.html
```

Open the page in a browser. An arrow says the second step reads what the first
writes: click a step to see what feeds it and what it feeds. With 33 models it is too big
for a picture; <a href="graphs/mtc-loop.html">open this example's page</a> (the region's project
is the same graph).

## 4. One pass of the loop

Each pass goes round four stops. A pass takes about a minute and a half for 50,000 households, a little under half of it the assignment.

```{raw} html
:file: _generated/showcase/mtc-cycle.html
```

1. **The MTC models run** on the skims they have: the empty roads' in the first pass, the
   last assignment's after that. First the long-term choices (the zones' accessibilities,
   where each person works or studies, how many cars each household owns and which
   vehicles), then the day's tours and trips for the 50,000 households, the last of them
   `trip_mode_choice`. Every pass chooses all of them again, as MTC's own Travel Model One
   does in each feedback pass, so that people can react to congestion.
2. **They produce the trip matrices.** `od_matrices.road_trips` sums the trips whose mode
   drives into a matrix for each class and period (EA, AM, MD, PM, EV), counting people, or
   vehicles where occupancy is given. The loop averages them with the earlier passes' (the first pass, on empty
   roads, is left out of the average) and `scale` scales them up to the region's households.
3. **They pass to AequilibraE.** `aequilibrae.assign` loads each period's matrices onto the
   roads with the Frank-Wolfe variant `bfw`, until the gap is under 1e-4. It starts from the roads of the pass before, so
   the last pass takes 8 of its own iterations in the busiest period where empty roads would take 48.
4. **AequilibraE feeds the skims back.** The congested times and distances between the
   zones become a new version of the skims (`SOV_TIME`, `HOV2_TIME` and the rest), and
   the next pass's models read them.

## 5. Run it

```console
$ uv run choicegraph run WORK/project --out WORK/run
```

```{literalinclude} mtc_loop_output/run-short.txt
:language: console
:class: cg-tall
```

This is what a file or a pipe gets: each step's time and memory as it ends (the middle passes are left out
here). On a terminal you see [one screen](cli.md#run) instead, and these rows go to `run.log`. `run` lints first and stops if lint finds a problem. `--out` saves the run
to that folder (`--name` saves it to `runs/NAME` in the project instead, `--no-save` keeps nothing): the world, the
choice log and the project's [summaries](models/summaries.md), so you can query them later.

The time chart above is made from the run's `steps.csv`. The models cost the same in every pass. The assignment costs the most in
the second: the first pass's trips are made on empty roads and don't count, so the second works its roads out afresh, and the third
and fourth go on from the last ones.

## 6. See the loop settle

The choice log keeps one row for each pass:

```{literalinclude} mtc_loop_output/loops.txt
:language: pycon
```

`demand_change` is the share of car trips that moved since the average of the passes
before. The loop stops when it falls under the `until:` in `project.yaml`'s `run:`: here it takes
four passes: 4.5% of the car trips move after the second, 1.1% after the third and 0.66% after the fourth.
`skim_change` is the most minutes any skim cell moved (one of the 1,454 by 1,454 origin and destination pairs in one
of the five periods, so a single route that flips counts), and `gap` is AequilibraE's own gap in the last
assignment (the target is 1e-4). `trips` counts the sample's car trips a day, before the scaling: about 259,000, so a
single trip is 0.0004% of them.

```{raw} html
:file: mtc_loop_output/convergence.html
```

The roads show the same thing. The maps are the PM peak, on the region's whole network
(33,815 links, 26,979 of which carry cars in some pass). The first three show how much each link's time moved: from
empty roads to the first pass, from the first pass to the second, and from the third to the fourth. Each map has its
own colour scale, given under it, and a link that moved by less than a sixth of the scale keeps its grey: the biggest
move is 8.2 minutes on one link in the first, 3.6 in the second and 0.25 in the last, with a mean of 0.0004 minutes. The
last map shows where the roads end up, in the last pass: each link's width is its flow and its colour how full it is
(volume over capacity). The busiest link carries 41,903 vehicles in the PM period (four hours), and 84 are over
capacity.

```{image} mtc_loop_output/network.svg
:alt: Four maps of the Bay Area's roads. The first three colour the change in each link's PM time: from empty roads to pass 1, from pass 1 to pass 2 and from pass 3 to pass 4, each on its own scale, shrinking from nearly half a minute to a hundredth of a minute. The last colours the roads by volume over capacity in the PM peak after pass 4, with the width of each link showing its flow, and shows the freeways and bridges carrying the most.
:width: 100%
```

The roads are those of the Metropolitan Transportation Commission's
[2015 base network](https://github.com/BayAreaMetro/TM1_2015_Base_Network) for Travel Model One; the volumes and times
are this run's.

### Do the long-term choices move?

Each pass chooses where people work and study and how many cars they own again, on the
skims of the pass before. Draws are keyed by model and person, not by pass, so a person's
choice changes only when the roads move another option's utility, plus that person's own
error term for it, past the one they chose.
This is how many changed, comparing each pass with the one before (the final tables of
runs stopped after one, two, three and four passes):

| passes | workers who changed work zone | students who changed school | households who changed cars | vehicles of another type |
| --- | --- | --- | --- | --- |
| 1 to 2 | 531 of 69,795 (0.76%) | 103 of 37,187 (0.28%) | 30 of 50,000 (0.06%) | 9 of 86,976 |
| 2 to 3 | 157 (0.22%) | 27 (0.07%) | 10 (0.02%) | 4 |
| 3 to 4 | 37 (0.05%) | 9 (0.02%) | 1 | 0 |

Most people stay where they are, but some people's best option changes with the roads, and fewer do in every pass as the
roads settle. Choosing them again costs about 7 seconds of a
pass of about a minute and a half (8%), with the same peak memory. A project that keeps them fixed puts their stages before the
loop.

[Demand and supply loops](models/loops.md) has the details.

## 7. Read the results

What you open is in `WORK/run/outputs/`: a folder for each package (ActivitySim's
final tables, trip matrices and summaries; AequilibraE's loaded links) and `loop.parquet`,
the loop's record. `state/` beside it is what choicegraph reads back, such as the choice log.

<details>
<summary>The whole run folder</summary>

```{literalinclude} mtc_loop_output/run-folder.txt
:language: text
```

[The run's folder](cli.md#run) says what each part holds.

</details>

Summaries are CSV files, ready for a spreadsheet. These are ActivitySim's own
summaries, under its names:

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

Every choice is in the log, so `explain` can say why any of them was made. The choices of one household:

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

done = cg.run("WORK/project", out="WORK/run")  # as `choicegraph run` does, in blocks when memory asks for them
project = done.load()

project.log.loops  # one row per iteration
shares = project.log.where(model="tour_mode_choice").shares()
modes = project.log.view("tour_mode_choice")  # key, tour_mode_choice, prob
```

The tests use a small synthetic city instead, `tests/data/city` (no downloads, a few
seconds); the pages of the guide that show its YAML say so.

## What it needs and what it leaves out

- **Memory grows with the households**, unless the run takes them in blocks. All 2.9 million households took 76 minutes and 6.5 GB on 4
  cores with `--workers 4 --blocks 12`
  ([figures](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc_region#the-whole-region)); `--memory` picks the blocks
  for a budget. Scenarios on one machine read the one skim store, so each adds only its own few GB.
- **School and workplace location run without shadow pricing** unless `build.py` is given `--shadow-pricing`. With it the
  loop still settles in four passes, and zones get the workers and pupils they have room for. ActivitySim's methods can be
  named instead, but on a sample the loop does not settle with them
  ([figures](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc_region#with-shadow-pricing)).
- **Trucks, commercial vehicles and trips from outside the region are left out**, unless `build.py` is given `--other-traffic`
  ([the run beside the traffic counts](bay-area-counts.md) has them). The roads use MTC's 2015
  network with one `bpr` delay curve (MTC uses Akcelik's off the freeways).

## The small version

`examples/mtc_small` is the same project on ActivitySim's prototype_mtc example: 25 zones of downtown San Francisco and
5,000 households, with the traffic scaled up by 120 to load its roads. It downloads ActivitySim's own
4.7 MB of data and 17 MB for the roads, the transit lines and the shapes of the zones, takes a little over a minute on 4 cores once its kernels are
compiled, peaks near 1 GB, and settles in three passes. Unlike the region's run it also assigns transit riders. It
shows that the parts fit and that times and trips answer each other; it says nothing about San Francisco. Its
[README](https://github.com/asiripanich/choicegraph/tree/main/examples/mtc_small) has the commands, and
[Examples](examples.md#mtc_small) its expected output. `examples/mtc_region` extends it, so a change to the loop
example is a change to this one.

## Other ways to run

### Population segments

The same specs run on weighted population segments: `--option segment_size=50` groups
households into weighted rows, and each row receives choice shares. A project whose steps
make a column from a choice (`as:`) needs micro simulation; the travel package of the
test city, `tests/data/city`, has none:

```console
$ choicegraph run tests/data/city --packages travel --mode fractional --option segment_size=50
```

Read how a [run holds one state](concepts/entities.md#one-state), and open
<a href="graphs/mtc-loop.html">this example's graph</a>.

Next: the [concepts](concepts/index.md) behind entities, links and the choice log.
