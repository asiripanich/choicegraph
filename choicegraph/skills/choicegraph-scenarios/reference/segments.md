<!-- Copied from docs/segments.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Segments

Whom does a scenario help, and whom does it hurt? A segment is a part of the population with a name: poorer households, two
counties, work trips by transit. `choicegraph compare` puts runs beside each other for a segment, and so does the
[Results screen](https://cg.amarin.dev/stable/ui-results.html#compare). It counts the rows that the saved runs have, so no run is made again.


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

The app writes the same file: set the filters on the **Results** tab, then [save them with a name](https://cg.amarin.dev/stable/ui-summaries.html#save-a-group).

A filter is written like the `where:` of a [summary](https://cg.amarin.dev/stable/models/summaries.html), over the columns of its table, those that a model
made too (`trips: trip_mode == 'WALK'`). It may follow links to one row: `home_zone_id.county_id` is the county a household
lives in. Several filters of a segment hold together. A row without a value is kept by no comparison, not by `!=` either:
`isnull(workplace_zone_id)` keeps the persons who have no workplace, and `not isnull(workplace_zone_id)` the others.

**A filter reaches down, never up.** It keeps the rows of its own table and what belongs to them:


`commuters` keeps all households, so how many cars they own is then a table of everyone, and `compare` says so. A joint tour is
kept when one of its participants is.

A project that [extends](https://cg.amarin.dev/stable/concepts/changing-a-project.html#extending-another-project) another has its segments too. Of two with the same name the project's own
counts, whole. The Results screen writes a segment into this file for you.

`choicegraph check` checks the filters:

```console
$ choicegraph check .
region: 2 problems
  - segments.yaml:2: low_income: households: households has no column 'incme'; did you mean 'income'?
  - segments.yaml:4: east_bay: households: compares home_zone_id.county_id with 55, which is not one of the codes of zones.county_id (1, 2, 3, 4, 5, 6, 7, 8, 9)
```

## Compare runs for a segment

Three scenarios beside their base, on 5,000 households of the Bay Area:

```console
$ choicegraph compare dearer_driving,fast_transit,free_transit --segment low_income_east_bay
dearer_driving, fast_transit and free_transit beside base, for low_income_east_bay
  households: income < 50000 and home_zone_id.county_id in [4, 5]
  keeps 832 of 5,000 households, 1,725 of 13,074 persons, 1,090 of 8,661 vehicles, 259 of 2,048
    escort_bundles, 2,321 of 18,868 tours, 5,860 of 47,279 trips, 100 of 806 joint_tour_participants

                                           base  dearer_driving      fast_transit     free_transit
escort_bundles                              259      +0.8% ±4.9 ?               0       +2.3% ±4.2 ?
tours                                     2,321      +0.1% ±0.4 ?     +0.04% ±0.4 ?     -0.6% ±0.5  
trips                                     5,860      +0.1% ±0.6 ?      -0.2% ±0.4 ?     -1.1% ±0.7  
person_tours                              2,378      +0.1% ±0.4 ?     +0.04% ±0.4 ?     -0.6% ±0.5  
person_trips                              6,011      +0.2% ±0.6 ?      -0.2% ±0.4 ?     -1.0% ±0.7  
total_vmt                                24,120     -11.0% ±3.0        +0.6% ±2.1 ?     -8.6% ±4.0  
vmt_per_capita                               14     -11.0% ±3.0        +0.6% ±2.1 ?     -8.6% ±4.0  
tours_per_household_count                  2.86      +0.1% ±0.4 ?     +0.04% ±0.4 ?     -0.6% ±0.5  
trips_per_household_count                  7.22      +0.2% ±0.6 ?      -0.2% ±0.4 ?     -1.0% ±0.7  

trip_mode_choice (share): 5,860 trips by trip_mode
  AUTO                                    71.4%   -2.2 ±0.9 pts     -0.1 ±0.7 pts ?  -5.5 ±1.3 pts  
    DRIVEALONEFREE                        38.8%   -0.8 ±0.6 pts     -0.2 ±0.5 pts ?  -3.6 ±1.0 pts  
  NONMOTORIZED                            14.6%   +1.1 ±0.9 pts     -0.2 ±0.5 pts ?  -1.6 ±1.2 pts  
  TRANSIT                                  9.1%   +0.9 ±0.7 pts     +0.3 ±0.7 pts ?  +7.3 ±1.5 pts  
    WALK_EXP                               1.4%   +0.1 ±0.3 pts ?  -0.03 ±0.2 pts ?  +1.3 ±0.7 pts  
    WALK_HVY                               1.8%   +0.1 ±0.3 pts ?   -0.1 ±0.3 pts ?  +2.1 ±0.8 pts  
    WALK_LOC                               4.0%   +0.5 ±0.7 pts ?   +0.2 ±0.6 pts ?  +2.5 ±1.0 pts  
  RIDEHAIL                                 4.9%   +0.3 ±0.6 pts ?  +0.03 ±0.2 pts ?  -0.2 ±0.4 pts ?
  and 15 alternatives that changed less
```

Free transit brings these households' transit share from 9.1% to 16.4%. Of these 7.3 points 5.5 come from cars, and 1.6 from
walking and cycling.

More tables follow. After the totals come the models and [summaries](https://cg.amarin.dev/stable/models/summaries.html) of which most rows changed. Of a model with nests,
the nests come first, each with the alternatives in it that changed most. A model that picks a zone is shown by how far away the
zone is.

Every change has [its range](how-sure.md#chance-shown-by-itself), and a `?` marks one that may be chance. A segment has fewer households than the region, so its ranges are
wider. With one run beside the base, or with [several seeds](how-sure.md#when-to-run-several-seeds) of both, the table has that run's own numbers too. Of what
`choicegraph compare dearer_seeds --base base_seeds --segment low_income_east_bay` prints:

```console
tour_mode_choice (share): 2,186 tours by tour_mode
  AUTO                                    75.7%         74.3%          -1.4 pts   -1.7 to -1.1 pts  
    DRIVEALONEFREE                        30.5%         30.1%          -0.4 pts  -0.8 to -0.03 pts  
    SHARED2FREE                           22.3%         21.6%          -0.7 pts   -1.6 to +0.2 pts ?
  NONMOTORIZED                            10.1%         10.7%          +0.6 pts   +0.3 to +0.8 pts  
    WALK                                   8.4%          8.9%          +0.5 pts   +0.3 to +0.8 pts  
  TRANSIT                                 10.4%         11.2%          +0.8 pts   +0.3 to +1.3 pts  
    WALK_LOC                               4.1%          4.5%          +0.3 pts   +0.2 to +0.5 pts  
  RIDEHAIL                                 3.7%          3.8%          +0.1 pts   -0.2 to +0.4 pts ?
  and 14 alternatives that changed less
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
- A Python summary that [reads tables](https://cg.amarin.dev/stable/models/summaries.html) itself. One that is worked out from other summaries is narrowed with
  them.
- A run that keeps its results only (`save: {state: false}`), and the runs of a [study](studies.md): their rows are gone. They work out
  their tables for the segments that are in `segments.yaml` when they run, so write the segment first.

