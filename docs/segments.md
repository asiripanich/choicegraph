# Segments

Whom does a scenario help, and whom does it hurt? A segment is a part of the population with a name: poorer households, two
counties, work trips by transit. `choicegraph compare` puts runs beside each other for a segment, and so does the
[Results screen](ui-results.md#compare). It counts the rows that the saved runs have, so no run is made again.

```{raw} html
:file: _generated/showcase/compare-segment.html
```

Free transit brings everyone's transit share up by 4.4 points, and that of poorer households in two counties by 7.3: the
average hides who gains.

A segment changes nothing in the model. To change something, write a [scenario](scenarios.md), for everybody or [for a segment alone](one-group.md); to see how sure a result is,
write a [study](studies.md).

## Write one

Segments stand in one file, `segments.yaml` in the project, a name and its filters each:

```yaml
# segments.yaml
low_income:
  description: households under $50,000
  households: income < 50000

low_income_east_bay:
  households: income < 50000 and home_zone_id.county_id in [4, 5]

commuters:
  description: full-time workers' work tours
  persons: ptype == 1
  tours: tour_type == 'work'
```

The browser app writes the same file: set the filters on the **Results** tab, then [save them with a name](ui-summaries.md#save-a-group).

A filter is written like the `where:` of a [summary](models/summaries.md), over the columns of its table, those that a model
made too (`trips: trip_mode == 'WALK'`). It may follow links to one row: `home_zone_id.county_id` is the county a household
lives in. Several filters of a segment hold together. A row without a value is kept by no comparison, not by `!=` either:
`isnull(workplace_zone_id)` keeps the persons who have no workplace, and `not isnull(workplace_zone_id)` the others.

**A filter reaches down, never up.** It keeps the rows of its own table and what belongs to them:

```{raw} html
:file: _generated/showcase/segment-reach.html
```

`commuters` keeps all households, so how many cars they own is then a table of everyone, and `compare` says so. A joint tour is
kept when one of its participants is.

A project that [extends](concepts/changing-a-project.md#extending-another-project) another has its segments too. Of two with the same name the project's own
counts, whole. The Results screen writes a segment into this file for you.

`choicegraph lint` checks the filters:

```console
$ choicegraph lint .
region: 2 problems
  - segments.yaml:2: low_income: households: households has no column 'incme'; did you mean 'income'?
  - segments.yaml:4: east_bay: households: compares home_zone_id.county_id with 55, which is not one of the codes of zones.county_id (1, 2, 3, 4, 5, 6, 7, 8, 9)
```

## Compare runs for a segment

Three scenarios beside their base, on 5,000 households of the Bay Area:

```{literalinclude} compare_output/segment.txt
:language: console
:class: cg-wide
:end-before: tour_mode_choice (share)
```

Free transit brings these households' transit share from 9.1% to 16.4%. Of these 7.3 points 5.5 come from cars, and 1.6 from
walking and cycling.

More tables follow. After the totals come the models and [summaries](models/summaries.md) of which most rows changed. Of a model with nests,
the nests come first, each with the alternatives in it that changed most. A model that picks a zone is shown by how far away the
zone is.

Every change has [its range](how-sure.md#chance-shown-by-itself), and a `?` marks one that may be chance. A segment has fewer households than the region, so its ranges are
wider. With one run beside the base, or with [several seeds](how-sure.md#when-to-run-several-seeds) of both, the table has that run's own numbers too. Of what
`choicegraph compare dearer_seeds --base base_seeds --segment low_income_east_bay` prints:

```{literalinclude} compare_output/seeds.txt
:language: console
:class: cg-wide
:start-at: tour_mode_choice (share)
:end-before: trip_by_income_category_major_mode
```

```{raw} html
:file: _generated/showcase/compare-seeds.html
```

## The files

Each run gets a folder of its own for the segment, `runs/<run>/compare/<segment>/`:

| file | what it holds |
| --- | --- |
| `models/<model>.csv` | the alternatives of each model, or the bins of a distance: each value as `<value>_base`, `<value>_scenario` and `<value>_change`, and its range as `<value>_low` and `<value>_high` |
| `summaries/<name>.csv` | the project's summaries, in the same columns |
| `seeds.csv` | with several seeds: each seed's totals |
| `compare.json` | the two runs, the segment's filters, how many rows of each table they keep, `ranges`, which says what the ranges are worked out from, and `not_narrowed`: what no filter reaches, which has no file here |

## What a segment does not reach

- The trips in the matrices, the volumes on the roads, the transit riders, and a run's time and memory: these are not kept
  by household.
- A Python summary that [reads tables](models/summaries.md) itself. One that is worked out from other summaries is narrowed with
  them.
- A run that keeps its results only (`save: {state: false}`), and the runs of a [study](studies.md): their rows are gone. They work out
  their tables for the segments that are in `segments.yaml` when they run, so write the segment first.

```{toctree}
:hidden:

Who gains <who-gains>
Effect of each change <what-did-what>
```
