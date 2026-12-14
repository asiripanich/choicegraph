# Run the example city

`examples/urban` is a small synthetic city with three packages on one core:

- **demography:** survival, births, starting work, moving home and choosing a zone.
- **land use:** firms deciding to move and choosing a building, with rents that
  balance floorspace.
- **travel:** work tours, tour mode choice, and accessibility published by zone for
  the other two packages to read.

It runs 2026 to 2040 in a few seconds.

## 1. Check it

`lint` reads the project's YAML and checks names, links, models and measures
without loading any data:

```console
$ choicegraph lint examples/urban
urban: no problems in 3 packages and 7 models (names and links checked; data is not loaded)
```

## 2. Draw it

```console
$ choicegraph graph examples/urban -o urban.html
```

Open the page in a browser. An arrow says the second step reads what the first
writes: click a step to see what feeds it and what it feeds. The page also holds the
lint result and the Mermaid text, and needs no network.
<a href="graphs/urban.html">See the example city's graph</a>.

## 3. Run it

```console
$ choicegraph run examples/urban --out runs/urban
running urban (micro)  2025  2026  2027 ... 2040
done in 2.8 s: 224,480 choice rows
saved the world and the choice log to runs/urban
```

`run` lints first and stops if lint finds a problem. `--out` saves the world and the
choice log so you can query them later.

## 4. Ask why

```console
$ choicegraph explain runs/urban tour_mode --year 2031 --shares
$ choicegraph explain runs/urban firm_location --year 2031 --where chosen_zone=412
```

The first prints mode shares for 2031. The second gives a line such as
"18 firms chose zone 412; top reasons: access +1.5, rent -1.1".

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
