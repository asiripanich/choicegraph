# MTC with a road assignment loop

ActivitySim's prototype_mtc example (25 zones of downtown San Francisco, 5,000 households)
on choicegraph's models, with AequilibraE assigning the car trips to MTC's own 2015 road
network. The congested times go back to the models until the trips settle, and so do walk to
transit skims of MTC's 2015 transit lines, whose buses slow down with the traffic. Then the walk to
transit trips are assigned to the lines, to count each line's riders. It is the MTC
starter project (`choicegraph/extensions/activitysim/projects/mtc`) with the loop added,
so the models, specs and coefficients are the starter's: the project `extends: activitysim/mtc` and holds only the
files below that differ (`choicegraph lint --verbose examples/mtc_small` lists them, `choicegraph config examples/mtc_small` says which file each setting comes from).

```bash
uv sync --extra aequilibrae
B=https://raw.githubusercontent.com/ActivitySim/activitysim/main/activitysim/examples/prototype_mtc/data
(mkdir -p examples/mtc_small/inputs && cd examples/mtc_small/inputs &&
  curl -fsSLO $B/land_use.csv -O $B/households.csv -O $B/persons.csv -O $B/skims.omx)
(cd examples/mtc_small/inputs && curl -fsSL --remote-name-all "https://raw.githubusercontent.com/BayAreaMetro/travel-model-one/1b4bea5ae8dc967b99629ce6a2e0857aac575069/utilities/geographies/bayarea_rtaz1454_rev1_WGS84.{shp,dbf,prj}")
uv run python benchmarks/aequilibrae/network.py /tmp/cache examples/mtc_small/inputs/network/links.parquet
uv run python benchmarks/aequilibrae/transit.py /tmp/cache examples/mtc_small/inputs/network
uv run choicegraph run examples/mtc_small --name mtc_small
```

On a Mac, run `brew install libomp` first. The downloads are 4.7 MB of example data, 3 MB for the shapes of the
zones, 11 MB for the roads and 3 MB for the transit lines, once each.

The run takes a little over a minute on 4 cores once its kernels are compiled (15 s for the empty roads and their
transit skims, 15 s a pass, and 8 s for the transit assignment), and peaks near 1 GB. The
loop stops after three passes, when under 1% of the car trips moved. Every pass chooses the long-term choices
again (accessibility, school and work location, car ownership, vehicles) on the latest
skims, as MTC's Travel Model One does in each feedback pass; on this small sample almost no
one changes ([the walkthrough](../../docs/mtc-loop.md#6-see-the-loop-settle) shows a run of the region).

## What differs from the MTC starter project

| File | Change |
| --- | --- |
| `project.yaml` | adds the `aequilibrae` package to `run:` and the road network to `inputs:`, keeps the reasons of household 72220 for `choicegraph explain`, and draws with explicit error terms (the default) where the starter sets `method: monte_carlo` to compare with ActivitySim |
| `packages/aequilibrae/entities.yaml` | adds the road network's columns to the extension's `links` table |
| `adapters.py` | cuts the road network (one more entry under `inputs:`) to the zones a run has |
| `packages/aequilibrae/package.yaml` and the steps' files in `models/` | the road assignment, as the extension's two steps: `free_flow` (the skims of the empty roads), then the road trips (`od_matrices`, the drivers' trips summed inside the loop) and `assign`. Its settings (periods, delay function, algorithm) are in `free_flow.yaml`, from which `assign.yaml` starts, adding the scale |
| `packages/aequilibrae/models/classes.yaml` | the classes that drive: the modes each sums (for the road trips) and the costs, closed links and skims each is assigned with; under `transit:`, the classes that ride: one for each walk to transit mode, the line types each may ride and the MTC skims each writes |
| `free_flow.yaml`, `transit_trips.yaml`, `transit_assign.yaml` | `transit:` on the road steps (the transit skims, on the roads each assigned); the transit assignment, stage `transit`: the transit trips (`od_matrices`, summed once the loop is over) and `transit_assign`, with the walks' limits and the scale |
| `packages/aequilibrae/entities.yaml` | adds the transit lines' minutes between vehicles in each period (`headway_EA` to `headway_EV`), and a bus's street and delay (`road_link`, `delay`), to the extension's `transit_segments` table |
| `project.yaml` | `run:`: the empty roads, then a `loop:` over every stage of activitysim but its outputs, then the assignment; after the loop the transit assignment, then the outputs. `inputs:` adds the two transit tables |
| `project.yaml` | `steps:` takes the shadow pricing out of the two location models (it needs more choosers per zone than a sample has); every other step is the starter's, with no copy of its `package.yaml` |
| `scenarios/dearer_driving.yaml` | a [scenario](../../docs/scenarios.md): driving at 25 cents a mile instead of 18.29; run it with `--scenario dearer_driving` |
| `studies/fares_and_fuel.yaml` | a [study](../../docs/studies.md): fares, the cost of driving and the coefficient of travel time are uncertain; `choicegraph study fares_and_fuel` |
| `segments.yaml` | two [segments](../../docs/segments.md), households under $50,000 and households without a car: `choicegraph compare dearer_driving --segment low_income` |

## The map

`choicegraph ui examples/mtc_small` draws the day of a household on MTC's own zones (its [Households](../../docs/ui-results.md#households) tab).
The shapefile in `inputs/` is Travel Model One's, with all 1,454 zones of the Bay Area, of which these 25 are the first, and `map:` in the starter's
`project.yaml` names it. No run reads the file, so runs that you already have show the map too.

The script that builds the roads also writes `nodes.parquet`, the places of their nodes, for [the map of the roads and the transit lines](../../docs/ui-roads.md).

## The traffic is scaled by 120

The 5,000 households are a sample of the 25 zones' households; their roads also carry the
rest of the region's traffic, which the example doesn't have. Left alone, the sample puts
about 350 car trips on a network of 28,000 links and the roads stay empty. So the assignment
step takes `scale: 1169.83`, which is 9.7486 (the example's households to every household of
the 25 zones, from `TOTHH`) times 120 (more traffic, invented to load the roads). This tests
that the parts fit together and that times and trips respond to each other. It says nothing
about San Francisco. For no extra traffic set `scale: 9.7486`.

`benchmarks/aequilibrae/README.md` has the checks of the network against the example's
own skims, and the whole region run.

## Transit riders

`benchmarks/aequilibrae/transit.py` turns MTC's 2015 transit network (Travel Model One's line files, from the
same commit as the roads, never copied into this repository) into two tables: `transit_segments.parquet`, a row
for each piece of each of its 1,369 lines between two nodes with its minutes and the minutes between vehicles in
each period, and `walk_links.parquet`, the streets and station paths people walk on. It follows MTC's own
scripts: line types by mode number, a bus's minutes on a street (the car's time and a delay a mile by area
type), and the stops where a line only picks riders up or only lets them off (so Golden Gate Transit carries no
trips within San Francisco). Like MTC's skims, it leaves out a line's own end to end time.

Each mode may ride its own line type and the ones below it (local bus; light rail and ferry; express bus; BART;
commuter rail), as in Travel Model One, and walks at most 0.75 miles to a bus stop and between stops. Every pass, the
road assignment skims each mode on the roads it found, by optimal strategies, into MTC's walk to transit skims
(`WLK_LOC_WLK_TOTIVT` and the rest, in hundredths of a minute; `WLK_TRN_WLK` is any line). A mode's key time
(`KEYIVT`, which says whether the mode is available) counts where at least 40% of its riders take its key lines.
Like MTC's skims, which find a best path for each mode, a mode's own lines also count where riding them alone (walking
on to a BART station, say) feels at most 3 minutes slower than the best mix of lines (`key:` and `key_within:`);
without it BART was almost never available on these zones, as a bus is usually a little quicker to reach. Rail and
ferry stops may be up to 1.1 miles away, as in MTC's scripts.
Riders pick their lines as MTC's skims do: a minute walking or waiting feels like two, each boarding after the
first like 5 more minutes, and a minute on another mode's line up to 1.5 (`perceived:`); the skims hold the
real minutes. (MTC's script says 20 minutes for the second boarding in one place and 5 in its comment; 5 gives
MTC's own boardings, 1.20 against 1.19 a local bus trip, where 20 gives 1.00 and keeps riders off light rail.)
Fares, and drive to transit skims, are still the example's own.

After the loop, `transit_assign` puts the walk to transit trips on the lines, with the last pass's bus times. It
scales the trips by 9.7486 only (all the households of the 25 zones, no invented extra). The run's
`outputs/aequilibrae/transit.parquet` has each piece of a line's boardings, alightings and riders by period and
mode, and `choicegraph compare` adds up boardings and passenger hours. On the 5,000 households, about 73,000
boardings a day (the busiest lines are Muni's 38R, F, 30 and 45). Drive to transit trips are not assigned yet.

The stage `users` then says who uses each road: `drivers.yaml` sums the last pass's road trips by income and purpose (`by:`), and
`road_users.yaml` puts each group on the paths of the last assignment (`road_users.parquet`). `transit_trips.yaml` has the same `by:`, so
`transit_users.parquet` says who rides. `choicegraph ui` shows both under Results, Roads and transit.
