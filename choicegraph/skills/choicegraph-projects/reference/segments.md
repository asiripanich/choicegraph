<!-- Copied from docs/segments.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Segments

Whom does a scenario help, and whom does it hurt? A segment is a part of the population with a name: poorer households, two
counties, work trips by transit. `choicegraph compare` puts runs beside each other for a segment, and so does the
[Compare screen](https://cg.amarin.dev/stable/ui.html#compare). It counts the rows that the saved runs have, so no run is made again.


Free transit brings everyone's transit share up by 4.1 points, and that of poorer households in two counties by 7.2: the
average hides who gains.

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

A filter is written like the `where:` of a [summary](https://cg.amarin.dev/stable/models/summaries.html), over the columns of its table, those that a model
made too (`trips: trip_mode == 'WALK'`). It may follow links to one row: `home_zone_id.county_id` is the county a household
lives in. Several filters of a segment hold together. A row without a value is kept by no comparison, not by `!=` either:
`isnull(workplace_zone_id)` keeps the persons who have no workplace, and `not isnull(workplace_zone_id)` the others.

**A filter reaches down, never up.** It keeps the rows of its own table and what belongs to them:


`commuters` keeps all households, so how many cars they own is then a table of everyone, and `compare` says so. A joint tour is
kept when one of its participants is.

A project that [extends](packages.md#extending-another-project) another has its segments too. Of two with the same name the project's own
counts, whole. The Compare screen writes a segment into this file for you.

`choicegraph lint` checks the filters:

```console
$ choicegraph lint .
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
  keeps 832 of 5,000 households, 1,725 of 13,074 persons, 1,081 of 8,677 vehicles, 288 of 2,179
    escort_bundles, 2,320 of 18,847 tours, 5,902 of 47,328 trips, 84 of 734 joint_tour_participants

                                              base  dearer_driving  fast_transit  free_transit
vehicles                                     1,081           -0.1%         -0.8%         +0.1%
escort_bundles                                 288           +0.3%         -1.0%         -0.7%
tours                                        2,320          -0.04%         -0.2%         -0.4%
trips                                        5,902           -0.5%         -0.5%         -1.2%
person_tours                                 2,371          -0.04%         -0.2%         -0.4%
person_trips                                 6,041           -0.4%         -0.4%         -1.1%
total_vmt                                   22,153          -10.5%         -0.9%         -6.8%
vmt_per_capita                                12.8          -10.5%         -0.9%         -6.8%
tours_per_household_count                     2.85          -0.04%         -0.2%         -0.4%
trips_per_household_count                     7.26           -0.4%         -0.4%         -1.1%

trip_mode_choice (share): 5,902 trips by trip_mode
  AUTO                                       71.1%        -2.8 pts      -0.4 pts      -5.4 pts
    DRIVEALONEFREE                           38.8%        -1.6 pts      -0.2 pts      -4.0 pts
  NONMOTORIZED                               13.9%        +1.5 pts     +0.01 pts      -1.8 pts
  TRANSIT                                     9.3%        +0.9 pts      +0.5 pts      +7.2 pts
    DRIVE_HVY                                 1.3%        +0.1 pts     +0.04 pts      +1.5 pts
    WALK_HVY                                  1.8%        +0.1 pts      +0.1 pts      +1.6 pts
    WALK_LOC                                  4.7%        +0.4 pts      +0.3 pts      +2.2 pts
  RIDEHAIL                                    5.8%        +0.4 pts      -0.2 pts      0.00 pts
  and 13 alternatives that changed less
```

Free transit brings these households' transit share from 9.3% to 16.4%. Of these 7.2 points 5.4 come from cars, and 1.8 from
walking and cycling.

More tables follow. After the totals come the models and [summaries](https://cg.amarin.dev/stable/models/summaries.html) of which most rows changed. Of a model with nests,
the nests come first, each with the alternatives in it that changed most. A model that picks a zone is shown by how far away the
zone is.

With one run beside the base, the table has that run's own numbers too. Over [several seeds](scenarios.md#is-the-change-real-or-chance)
it has the range of each change, and a `?` marks a change that may be chance. Of what
`choicegraph compare dearer_seeds --base base_seeds --segment low_income_east_bay` prints:

```text
tour_mode_choice (share): 2,211 tours by tour_mode
  AUTO                                  75.7%         73.2%            -2.6 pts   -2.9 to -2.3 pts
    DRIVEALONEFREE                      30.4%         29.4%            -0.9 pts   -1.1 to -0.7 pts
    SHARED2FREE                         21.7%         21.0%            -0.7 pts   -1.0 to -0.4 pts
    SHARED3FREE                         23.5%         22.5%            -1.0 pts   -1.2 to -0.7 pts
  NONMOTORIZED                          10.2%         11.4%            +1.2 pts   +0.7 to +1.7 pts
    WALK                                 8.3%          9.3%            +1.0 pts   +0.4 to +1.5 pts
  TRANSIT                               10.7%         11.8%            +1.1 pts   +0.8 to +1.4 pts
  RIDEHAIL                               3.4%          3.7%            +0.3 pts   -0.1 to +0.7 pts ?
  and 14 alternatives that changed less
```


## The files

Each run gets a folder of its own for the segment, `runs/<run>/compare/<segment>/`:

| file | what it holds |
| --- | --- |
| `models/<model>.csv` | the alternatives of each model, or the bins of a distance: each value as `<value>_base`, `<value>_scenario` and `<value>_change` |
| `summaries/<name>.csv` | the project's summaries, in the same columns |
| `seeds.csv` | with several seeds: each seed's totals |
| `compare.json` | the two runs, the segment's filters, how many rows of each table they keep, and `not_narrowed`: what no filter reaches, which has no file here |

## What a segment does not reach

- The trips in the matrices, the volumes on the roads, the transit riders, and a run's time and memory: these are not kept
  by household.
- A Python summary that [reads tables](https://cg.amarin.dev/stable/models/summaries.html) itself. One that is worked out from other summaries is narrowed with
  them.
- A run that keeps its results only (`save: {state: false}`), and the runs of a [study](studies.md): their rows are gone. They work out
  their tables for the segments that are in `segments.yaml` when they run, so write the segment first.
