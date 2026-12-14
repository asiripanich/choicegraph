# Run an example

`examples/travel_loop` is the most common kind of run in small: one year, with demand
and supply repeated until they agree. About 2,600 workers in a synthetic city of 25
zones choose how to travel to work. The cars they drive slow the roads, the slower
roads change their choices, and the run repeats until the two settle. It takes a few
seconds.

Four commands take you from the project folder to an answer. The output on this page
is made when the docs are built, by running each command.

```{raw} html
:file: _generated/showcase/workflow.html
```

`lint` and `graph` read only the YAML, so they answer at once. `explain` reads only the
saved run, so you can ask as many questions as you like without running again.

## 1. Look at the project

```{literalinclude} ../examples/travel_loop/packages/travel/package.yaml
:language: yaml
:caption: examples/travel_loop/packages/travel/package.yaml
```

The steps run in order. Those under `loop:` repeat: the mode choice makes the demand,
`od_matrices` sums it, and `assign` turns it into new car times for the next iteration.

```{raw} html
:file: _generated/showcase/loop.html
```

## 2. Check it

`lint` reads the project's YAML and checks names, links, models and measures
without loading any data:

```{literalinclude} _generated/showcase/lint.txt
:language: console
```

When something is wrong it lists each problem with its file and line, as the
[command line page](cli.md#lint) shows.

## 3. Draw it

```{literalinclude} _generated/showcase/graph.txt
:language: console
```

Open the page in a browser. An arrow says the second step reads what the first
writes: click a step to see what feeds it and what it feeds.
<a href="graphs/travel-loop.html">Open this example's page</a>.

With `-o travel.svg` the same command writes a picture: the steps in run order, with
the skims they read on the left and the entities on the right.

```{image} _generated/graphs/travel-loop.svg
:alt: The example drawn by choicegraph graph: skims on the left, the travel package's steps numbered in run order, and the entities with their links on the right
:width: 100%
```

## 4. Run it

```{literalinclude} _generated/showcase/run-short.txt
:language: console
```

Each step prints its time and memory as it ends (the middle iterations are left out
here; [more on these lines](cli.md#run)). `run` lints first and stops if lint finds a problem. `--out` saves the world, the
choice log and the project's [summaries](models/summaries.md) so you can query them
later.

## 5. See the loop settle

The choice log keeps one row for each iteration:

```{literalinclude} _generated/showcase/loops.txt
:language: pycon
```

`demand_change` is the share of trips that moved since the average of the iterations
before. The loop stops when it falls under the `until:` in `package.yaml`.

```{raw} html
:file: _generated/showcase/convergence.html
```

[Demand and supply loops](models/loops.md) has the details.

## 6. Read the results

Summaries are CSV files, ready for a spreadsheet:

```{literalinclude} _generated/showcase/summary.txt
:language: console
```

```{raw} html
:file: _generated/showcase/mode-shares.html
```

## 7. Ask why

Every choice is in the log. Narrow the question to one household and `explain` lists
each choice with its probability, and the terms of the utility that pulled hardest:

```{literalinclude} _generated/showcase/explain-household.txt
:language: console
```

[The choice log](concepts/choice-log.md#explain) says how to read the reasons.

## The same in Python

```python
import choicegraph as cg

project = cg.open("examples/travel_loop")
project.simulate()
project.save("runs/travel")

project.log.loops  # one row per iteration
shares = project.log.where(model="tour_mode").shares()
modes = project.log.view("tour_mode", year=2025)  # key, tour_mode, prob
```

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
