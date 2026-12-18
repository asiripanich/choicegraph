# Run the MTC loop example

This one runs from a clone of the repository (`git clone`, then `uv sync --extra aequilibrae`), because the example
folder is not in the pip package. To run the MTC models alone, from `pip install choicegraph`, use the
[quickstart](quickstart.md).

`examples/mtc_loop` is ActivitySim's prototype_mtc example (25 zones of downtown San
Francisco, 5,000 households) on choicegraph's models, run the way most runs go: one year,
with demand and supply repeated until they agree. The models make the day's trips,
AequilibraE assigns the car trips to MTC's own 2015 road network, and the congested times
go back to the models, until under 1% of the car trips move. Where people work and study
and how many cars they own are chosen again in every pass, on the latest skims. It takes
under a minute on 4 cores once its kernels are compiled, and peaks under 1 GB.

Four commands take you from the project folder to an answer.

```{raw} html
:file: _generated/showcase/workflow.html
```

`lint` and `graph` read only the YAML, so they answer at once. `explain` reads only the
saved run, so you can ask as many questions as you like without running again.

## Before you start

You need ActivitySim's data for the
example (and on a Mac, `brew install libomp`, see [install](install.md#road-assignment)), and
MTC's road network, which one script downloads (11 MB, once; it is not in
this repository because its source states no licence):

```console
$ uv sync --extra aequilibrae
$ activitysim create -e prototype_mtc -d /tmp/asim
$ uv run python benchmarks/aequilibrae/network.py /tmp/cache examples/mtc_loop/inputs/network/links.parquet
```

:::{important}
**The traffic is scaled up by 120.** The example's 5,000 households are a sample, and
its roads also carry the rest of the region's traffic, which the example doesn't have.
Left alone, the sample puts about 350 car trips on 28,000 links and the roads stay empty,
so the loop would have nothing to settle. The assignment step takes `scale: 1169.83`,
which is 9.7486 (the example's households to every household of the 25 zones) times 120
(traffic invented to load the roads). The run shows that the parts fit together, and that
times and trips answer each other. It says nothing about San Francisco. Set
`scale: 9.7486` to run without the extra traffic.
:::

The output below was captured from a run of this project on a 4-core cloud machine
(`docs/capture_mtc_loop.py` makes it again). The docs build can't run it, because it
needs the data and the download.

## 1. The setting files

The project is the [MTC starter project](extensions/activitysim/index.md) (33 models,
with their specs and coefficients) plus the files below. Everything that makes it a loop
is in plain YAML, with one small Python file for the assignment.

**`project.yaml`** lists the packages (`aequilibrae` is the road assignment's extension),
which file fills which table under `inputs:`, the road network among them, and whose reasons
the log keeps:

```{literalinclude} ../examples/mtc_loop/project.yaml
:language: yaml
:caption: examples/mtc_loop/project.yaml
```

**`packages/aequilibrae/entities.yaml`** adds to the extension's `links` table (a row
for each direction of a road) the columns of the road network: its its free-flow time, capacity, the delay curve's
`alpha`, and for each class and period its toll cost and whether it may use the link.
The `links` entry under `inputs:` fills it from the network file. The one Python function it
names cuts the network to the zones the run has:

```{literalinclude} ../examples/mtc_loop/adapters.py
:language: python
:caption: examples/mtc_loop/adapters.py
:start-at: "def region_links"
```

**`packages/activitysim/package.yaml`** is the starter project's but for the shadow pricing of the two
location models (a sample is too small for it): every model from accessibility to trip mode
choice, 43 steps in their stages, the long-term choices among them (where people work and
study, how many cars they own and what type). It knows nothing of roads.

**`packages/aequilibrae/package.yaml`** is the supply side, a package of its own. Its first step
puts the empty roads' times and distances into the skims, so that every model reads skims of
one network (its stage, `free_flow`). Its `with:` is the assignment's settings, which the loop's
assignment step reuses (`&roads`): the periods and how many hours each lasts, which links columns
are the time and the capacity, the delay curve, the six classes of driver, and when AequilibraE
stops. The steps are the extension's own (`use: aequilibrae.free_flow` and `aequilibrae.assign`), so the
package lists no reads, writes or Python: the step reads `links` and the road trips, and
writes one skim for each name a class gives. Between the two, in the `assign` stage, an
`od_matrices` step sums the drivers' trips:

```{literalinclude} ../examples/mtc_loop/packages/aequilibrae/package.yaml
:language: yaml
:caption: examples/mtc_loop/packages/aequilibrae/package.yaml
```

`classes.yaml` is the one file of classes. Each class names the modes it sums (the six that
drive, so that the loop stops when the *car* trips settle; most of this sample walks, and
would hide them) and what the assignment does with it: its cost, the links closed to it and
the skims it writes.

## 2. Check it

`lint` reads the project's YAML and checks names, links, models and measures
without loading any data:

```{literalinclude} mtc_loop_output/lint.txt
:language: console
```

When something is wrong it lists each problem with its file and line, as the
[command line page](cli.md#lint) shows.

## 3. Draw it

```console
$ choicegraph graph examples/mtc_loop -o mtc_loop.html
```

Open the page in a browser. An arrow says the second step reads what the first
writes: click a step to see what feeds it and what it feeds. With 33 models it is too big
for a picture; <a href="graphs/mtc-loop.html">open this example's page</a>.

## 4. One pass of the loop

Each pass goes round four stops. A pass takes about 15 seconds, a third of it the assignment.

```{raw} html
:file: _generated/showcase/mtc-cycle.html
```

1. **The MTC models run** on the skims they have: the empty roads' in the first pass, the
   last assignment's after that. First the long-term choices (the zones' accessibilities,
   where each person works or studies, how many cars each household owns and which
   vehicles), then the day's tours and trips for the 5,000 households, the last of them
   `trip_mode_choice`. Every pass chooses all of them again, as MTC's own Travel Model One
   does in each feedback pass, so that people can react to congestion.
2. **They produce the trip matrices.** `od_matrices.road_trips` sums the trips whose mode
   drives into a matrix for each class and period (EA, AM, MD, PM, EV), counting people, or
   vehicles where occupancy is given. The loop averages them with the earlier passes' and
   `scale` scales them up (see the note above).
3. **They pass to AequilibraE.** `aequilibrae.assign` loads each period's matrices onto the
   roads with the Frank-Wolfe variant `bfw`, until the gap is under 1e-4: up to 141 of its
   own iterations in the busiest pass.
4. **AequilibraE feeds the skims back.** The congested times and distances between the
   zones become a new version of the skims (`SOV_TIME`, `HOV2_TIME` and the rest), and
   the next pass's models read them.

## 5. Run it

```{literalinclude} mtc_loop_output/run-short.txt
:language: console
:class: cg-tall
```

Each step prints its time and memory as it ends (the middle pass is left out
here; [more on these rows](cli.md#run)). `run` lints first and stops if lint finds a problem. The run is saved to `runs/base` in the project (`--name` picks another name, `--out` another folder, `--no-save`
keeps nothing): the world, the
choice log and the project's [summaries](models/summaries.md), so you can query them
later.

## 6. See the loop settle

The choice log keeps one row for each pass:

```{literalinclude} mtc_loop_output/loops.txt
:language: pycon
```

`demand_change` is the share of car trips that moved since the average of the passes
before. The loop stops when it falls under the `until:` in `project.yaml`'s `run:`: here it takes
three passes: 1.1% of the car trips move after the first and 0.3% after the second. `skim_change` is the most minutes any skim cell moved, and `gap` is AequilibraE's own gap in the last
assignment (the target is 1e-4). `trips` counts the sample's car trips a day, before the
scaling. The sample has only about 340 car trips, so a single trip is 0.3% of them.

```{raw} html
:file: mtc_loop_output/convergence.html
```

The roads show the same thing. The maps are the PM peak on the links that the sample's
drivers load, 468 of the network's 28,500 between the zones. The first shows how full they
are after the first pass (volume over capacity). The other three show how much each
link's time moved: from empty roads to the first pass, then from each pass to the next.
Each map has its own colour scale, given under it: the biggest move is 0.6 minutes on
one link, then 0.12, then 0.06.

```{image} mtc_loop_output/network.svg
:alt: Four maps of the roads the sample's drivers load. The first colours them by volume over capacity in the PM peak after pass 1. The next three colour the change in each link's PM time: from empty roads to pass 1, from pass 1 to pass 2 and from pass 2 to pass 3, each on its own scale, shrinking from nearly a minute to a few hundredths.
:width: 100%
```

### Do the long-term choices move?

Each pass chooses where people work and study and how many cars they own again, on the
skims of the pass before. Draws are keyed by model and person, not by pass, so a person's
choice changes only when the roads move another option's utility, plus that person's own
error term for it, past the one they chose.
This is how many changed, comparing each pass with the one before:

| passes | workers who changed work zone | students who changed school | households who changed cars | free parking, vehicle types |
| --- | --- | --- | --- | --- |
| 1 to 2 | 2 of 4,361 (0.05%) | 0 of 1,633 | 3 of 5,000 (0.06%) | none, beyond those 3 households' vehicles |
| 2 to 3 | 0 | 0 | 1 | none, beyond that household's vehicles |

This example is 25 zones of downtown San Francisco, where even the scaled-up traffic
changes times by under a minute, so almost nobody has a reason to move. The point is
that they can: on a region where congestion changes the zones' accessibilities, these
choices follow it. Choosing them again costs about 1.5 seconds a pass here (15 seconds against
13.5), with the same peak memory.

[Demand and supply loops](models/loops.md) has the details.

## 7. Read the results

What you open is in `runs/mtc_loop/outputs/`: a folder for each package (ActivitySim's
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

```{literalinclude} mtc_loop_output/explain-shares.txt
:language: console
```

```{raw} html
:file: mtc_loop_output/mode-shares.html
```

## 8. Ask why

Every choice is in the log. The project keeps the reasons of household 72220 (a run keeps
none by default, see `log: reasons:` in `project.yaml`), so `explain` lists each of its
choices with its probability, and the terms of the utility that pulled hardest:

```{literalinclude} mtc_loop_output/explain-household.txt
:language: console
```

[The choice log](concepts/choice-log.md#explain) says how to read the reasons.

## The same in Python

```python
import choicegraph as cg

project = cg.open(
    "examples/mtc_loop",
    data_dir="/tmp/asim/prototype_mtc/data",
    links="examples/mtc_loop/inputs/network/links.parquet",
)
project.simulate()
project.save("runs/mtc_loop")

project.log.loops  # one row per iteration
shares = project.log.where(model="tour_mode_choice").shares()
modes = project.log.view("tour_mode_choice")  # key, tour_mode, prob
```

The tests use a small synthetic city instead, `tests/data/city` (no downloads, a few
seconds); the pages of the guide that show its YAML say so.

## At full size: the whole region

`examples/mtc_region` is this example at full size: all 1,454 zones, a
sample of the region's households (50,000 by default), the same models and the same loop.
On a 4-core cloud machine it took 10 minutes and peaked at 6.4 GB, and every road
assignment settled. With the loop's current settings it settles by itself in four passes
(under 1% of car trips moving), in under 9 minutes.

```{image} _static/region/where-time-goes.svg
:alt: Where 610 seconds went for 50,000 households: 174 seconds of set-up, 217 of models over four passes, 219 of road assignment over four passes.
:width: 100%
```

<details>
<summary>How to run it</summary>

```console
$ uv sync --extra aequilibrae                                          # on a Mac, first: brew install libomp
$ uv run python examples/mtc_region/build.py WORK --households 50000   # downloads 1.0 GB once
$ uv run choicegraph run WORK/project --out WORK/run
```

`build.py` draws the households, makes the road network table and writes `WORK/project`,
a project that extends `examples/mtc_loop` and reads them. `--households` is the number of households
(`all` for the 2.9 million) and `--passes` the loop's most passes.

</details>

<details>
<summary>The numbers</summary>

2026-12-16, 4 vCPU and 15 GB, the first run of a fresh checkout (it converts the skims
and compiles the kernels), 50,000 households, 4 passes:

| | |
| --- | --- |
| run time | 610 s |
| peak memory | 6.4 GB (the run's own count); about 2 GB of it is private to the run |
| skim store on disk | 3.0 GB, shared by every run on the machine |
| assignment per pass | 54 to 60 iterations, gap under 1e-4, about 55 s |
| car trips that moved | 10.1%, 5.7%, 4.1% after passes 2, 3 and 4: the limit, not settled |

That run drew choices with one draw against the probabilities and kept the empty-roads
pass in the loop's average. Since then choices are drawn with explicit error terms and the
first pass leaves the average ([loops](models/loops.md#averaging)). A later run, the same
day and machine with warm kernels and skim store, on the data pack's 50,000 households and
a limit of 10 passes:

| | |
| --- | --- |
| run time | 513 s: about 50 s of set-up, 150 s for the first pass, about 104 s for each of the next three |
| peak memory | 5.5 GB (the run's own count) |
| car trips that moved | 4.56%, 1.13%, 0.67% after passes 2, 3 and 4: settled, stopped at pass 4 |

</details>

<details>
<summary>What it needs and what it leaves out</summary>

- The sample stands for the whole region: the assignment multiplies its trips by 57.5
  (2.87 million households over 50,000), so the roads carry the region's traffic without
  anything invented. Trucks, commercial vehicles and trips from outside the region are
  left out.
- Memory grows with the households. This example has not been run above 50,000 households.
  The MTC models alone have run on all 2.9 million in under 12 GB, in blocks
  ([figures](performance.md#less-memory-say-how-much-you-have)); `--memory` keeps a run of this
  example inside a budget the same way, pass by pass.
- School and workplace location run without shadow pricing: on a sample the method
  closes most zones for good.

</details>

## Other ways to run

### Population segments

The same specs run on weighted population segments: `--option segment_size=50` groups
households into weighted rows, and each row receives choice shares. A project whose steps
make a column from a choice (`as:`) needs micro simulation; the travel package of the
test city, `tests/data/city`, has none:

```console
$ choicegraph run tests/data/city --packages travel --mode fractional --option segment_size=50
```

Read how a [run holds one year](concepts/entities.md#one-year), and open
<a href="graphs/mtc-loop.html">this example's graph</a>.

Next: the [concepts](concepts/index.md) behind entities, links and the choice log.
