# Run the example city

`examples/urban` is a small synthetic city with three packages on one core:

- **demography:** survival, births, starting work, moving home and choosing a zone.
- **land use:** firms deciding to move and choosing a building, with rents that
  balance floorspace.
- **travel:** work tours, tour mode choice, and accessibility published by zone for
  the other two packages to read.

It runs 2026 to 2040 in a few seconds.

Four commands take you from the project folder to an answer. The output on this page
is what they print today: the docs build runs each one on the example city.

```{raw} html
:file: _generated/showcase/workflow.html
```

`lint` and `graph` read only the YAML, so they answer at once. `explain` reads only the
saved run, so you can ask as many questions as you like without running again.

## 1. Check it

`lint` reads the project's YAML and checks names, links, models and measures
without loading any data:

```{literalinclude} _generated/showcase/lint.txt
:language: console
```

When something is wrong it lists each problem with its file and line, as the
[command line page](cli.md#lint) shows.

## 2. Draw it

```{literalinclude} _generated/showcase/graph.txt
:language: console
```

Open the page in a browser. An arrow says the second step reads what the first
writes: click a step to see what feeds it and what it feeds. The page also holds the
lint result and the Mermaid text, and needs no network.
<a href="graphs/urban.html">Open the example city's page</a>.

With `-o urban.svg` the same command writes a picture. This is the one it draws for
the example city: the three packages as lanes with their steps in run order, and the
entities on the right. Scroll sideways to follow it.

<div class="cg-scroll">

```{image} _generated/graphs/urban.svg
:alt: The example city drawn by choicegraph graph: skims and the published accessibility on the left, a lane each for demography, land use and travel with their steps numbered in run order, and the entities with their links on the right
```

</div>

## 3. Run it

```{literalinclude} _generated/showcase/run.txt
:language: console
```

`run` lints first and stops if lint finds a problem. `--out` saves the world and the
choice log so you can query them later. The folder it writes:

```{literalinclude} _generated/showcase/run-folder.txt
:language: text
```

`world/` holds every entity and link with its history, `log/` every choice each model
made, and `summaries/` one CSV for each of the project's
[summaries](models/summaries.md):

```{literalinclude} _generated/showcase/summary.txt
:language: console
```

## 4. Ask why

Every choice is in the log, so results are questions asked of it. Mode shares for one
year:

```{literalinclude} _generated/showcase/explain-shares.txt
:language: console
```

```{raw} html
:file: _generated/showcase/mode-shares.html
```

The same question for every year of the run shows what the simulation did over time.
Hover over a point for its value.

```{raw} html
:file: _generated/showcase/mode-shares-by-year.html
```

`explain` without `--shares` says why. For the firms that chose a building in zone 412:

```{literalinclude} _generated/showcase/explain-zone.txt
:language: console
```

Each reason is a term of the model's utility and how far it pulled toward the chosen
option. Narrow the question to one household and `explain` lists each choice with its
probability:

```{literalinclude} _generated/showcase/explain-household.txt
:language: console
```

[The choice log](concepts/choice-log.md#explain) says how to read the reasons.

## 5. Run it fractionally

The travel package also runs on weighted population segments. `segment_size=50`
groups households into weighted rows, and each row receives choice shares:

```console
$ choicegraph run examples/urban --packages travel --years 2026 --mode fractional --option segment_size=50
```

## The same in Python

```python
import choicegraph as cg

project = cg.open("examples/urban")
project.simulate()
project.save("runs/urban")

shares = project.log.where(model="tour_mode", year=2031).shares()
modes = project.log.view("tour_mode", year=2031)  # key, tour_mode, prob
```

Next: the [concepts](concepts/index.md) behind entities, links and the choice log.
