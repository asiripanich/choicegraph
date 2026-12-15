# Run an example

`examples/mtc_loop` is ActivitySim's prototype_mtc example (25 zones of downtown San
Francisco, 5,000 households) on choicegraph's models, run the way most runs go: one year,
with demand and supply repeated until they agree. The models make the day's trips,
AequilibraE assigns the car trips to MTC's own 2015 road network, and the congested times
go back to the models, until under 1% of the car trips move. It takes about 90 seconds
on 4 cores and peaks near 1 GB.

Four commands take you from the project folder to an answer.

```{raw} html
:file: _generated/showcase/workflow.html
```

`lint` and `graph` read only the YAML, so they answer at once. `explain` reads only the
saved run, so you can ask as many questions as you like without running again.

## Before you start

You need Linux or Windows (AequilibraE has no macOS wheels), ActivitySim's data for the
example, and MTC's road network, which one script downloads (11 MB, once; it is not in
this repository because its source states no licence):

```console
$ uv sync --extra aequilibrae
$ activitysim create -e prototype_mtc -d /tmp/asim
$ uv run python benchmarks/aequilibrae/network.py /tmp/cache examples/mtc_loop/network/links.parquet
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

## 1. Look at the project

The project is the [MTC starter project](extensions/activitysim/index.md) with the loop
added: an `Empty roads` step first, so that every model reads skims of one network, and
the models from the daily pattern to trip mode choice inside a `loop:` that ends with the
assignment.

```{literalinclude} ../examples/mtc_loop/packages/activitysim/package.yaml
:language: yaml
:caption: examples/mtc_loop/packages/activitysim/package.yaml, the loop (the models in the middle are left out)
:start-at: "  - loop:"
:end-at: "      steps:"
```

```{literalinclude} ../examples/mtc_loop/packages/activitysim/package.yaml
:language: yaml
:start-at: "        - od_matrices:"
:end-at: "            scale: 1169.83"
```

The steps run in order. Those under `loop:` repeat: the mode choice makes the demand,
`od_matrices` sums the drivers' trips, and `assign` turns them into new car times for the
next iteration.

```{raw} html
:file: _generated/showcase/loop.html
```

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

## 4. Run it

```{literalinclude} mtc_loop_output/run-short.txt
:language: console
```

Each step prints its time and memory as it ends (the middle passes are left out
here; [more on these rows](cli.md#run)). `run` lints first and stops if lint finds a problem. `--out` saves the world, the
choice log and the project's [summaries](models/summaries.md) so you can query them
later. Most of the time goes to the road assignment.

## 5. See the loop settle

The choice log keeps one row for each iteration:

```{literalinclude} mtc_loop_output/loops.txt
:language: pycon
```

`demand_change` is the share of car trips that moved since the average of the iterations
before. The loop stops when it falls under the `until:` in `package.yaml`: here it takes
three passes, with 1.7% and then 0.85% of the car trips moving. `skim_change` is how many
minutes the skims moved on average, and `gap` is AequilibraE's own gap in the last
assignment (the target is 1e-4). `trips` counts the sample's car trips a day, before the
scaling.

[Demand and supply loops](models/loops.md) has the details.

## 6. Read the results

Summaries are CSV files, ready for a spreadsheet. These are ActivitySim's own
summaries, under its names:

```{literalinclude} mtc_loop_output/summary.txt
:language: console
```

The shares of the tours' modes come from the log:

```{literalinclude} mtc_loop_output/explain-shares.txt
:language: console
```

## 7. Ask why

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
    links="examples/mtc_loop/network/links.parquet",
)
project.simulate()
project.save("runs/mtc_loop")

project.log.loops  # one row per iteration
shares = project.log.where(model="tour_mode_choice").shares()
modes = project.log.view("tour_mode_choice", year=2025)  # key, tour_mode, prob
```

The smaller `examples/travel_loop` (about 2,600 workers in a synthetic city, a few
seconds, no downloads) is the same kind of run in small; every page that shows output
other than this one uses it.

## Other ways to run

### Population segments

The same specs run on weighted population segments. With the travel package of
`examples/urban`, `segment_size=50` groups households into weighted rows, and each row
receives choice shares:

```console
$ choicegraph run examples/urban --packages travel --years 2025 --no-base --mode fractional --option segment_size=50
```

### Many years

A project can also run year after year, with land use and demography beside travel.
`examples/urban` adds both to the same city and runs 2026 to 2040:

```{literalinclude} _generated/showcase/run-years.txt
:language: console
```

```{raw} html
:file: _generated/showcase/mode-shares-by-year.html
```

`explain` takes a `--year`. Here it says why firms chose a building in zone 412:

```{literalinclude} _generated/showcase/explain-zone.txt
:language: console
```

<a href="graphs/urban.html">Open this city's graph</a>, or read how
[time is stored](concepts/entities.md#time-is-a-column).

Next: the [concepts](concepts/index.md) behind entities, links and the choice log.
