# Road assignment with AequilibraE

`choicegraph.extensions.aequilibrae` is the supply half of a
[demand and supply loop](../models/loops.md): it assigns the loop's trip matrices to a
road network with [AequilibraE](https://www.aequilibrae.com) and writes the congested
times back as a new [skim version](../skims.md#skim-versions), which the models read in
the next iteration. It assigns roads only, not transit.

```bash
pip install "choicegraph[aequilibrae]"
```

The extension needs AequilibraE 2. AequilibraE publishes wheels for Linux and Windows. On
a Mac it is compiled from source, which needs Apple's command line tools and OpenMP:
`brew install libomp`, then install as above.
Its licence asks that work using it references AequilibraE, so cite it in reports made
with this extension.

## The network

The network is one table, `links`, with a row per direction of travel: `link_id`,
`from_node`, `to_node`, and whatever columns the project's assignment needs. Zones are
nodes numbered by their zone id. The project declares its own columns:

```yaml
# packages/roads/entities.yaml
entities:
  links:
    key: link_id
    attrs: [free_flow_time, capacity, toll_AM, toll_PM]
```

and `inputs:` in `project.yaml` names the file (Parquet or CSV):

```yaml
inputs:
  links: {file: inputs/network/links.parquet}
```

A run on some of a network's zones adds an adapter that calls `clip_links(table, zones=,
centroids=)`: `zones` are the ones it has and `centroids` the first and last node number the
network keeps for zones. Links to the other zones are then left out, so no path cuts
through a zone (`examples/mtc_small/adapters.py`).

## The assignment step

The project has a package of its own for the roads, `packages/aequilibrae/`, and lists the
extension's steps in it with `use:`. The extension's `aequilibrae.assign` loads a matrices step
onto the links, and `aequilibrae.free_flow` is the same step with no trips, for the skims of
the empty roads. There is no Python to write, and no `reads:` or `writes:`: the step reads
`links` and `od_matrices.<matrices>`, and writes one skim for each name a class gives under `skims:`.

```yaml
# packages/aequilibrae/package.yaml
package: aequilibrae
steps:
  - stage: assign
    od_matrices:                         # the trips of the classes that drive, summed in the loop
      name: demand
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: models/classes.yaml#classes
  - use: aequilibrae.assign
    with:
      matrices: demand
      periods: {AM: 2, PM: 3}              # the skims' periods, and how many hours each lasts
      links: {time: free_flow_time, capacity: capacity, distance: distance}   # minutes, vehicles an hour; distance optional
      bpr: {alpha: 0.15, beta: 4}          # numbers, or columns of links
      classes: models/classes.yaml#classes        # or the classes written out here
      algorithm: bfw
      gap: 1.0e-4
      max_iterations: 500
      cores: 4
```

```yaml
# packages/aequilibrae/models/classes.yaml: one file for the matrices step and the assignment
classes:
  car:
    modes: [drive_alone]               # what od_matrices sums into the class (occupancy: for people per vehicle)
    cost: "toll_{period}"              # minutes added to the time when choosing a path
    skims: {time: CAR_TIME, distance: CAR_DIST}
```

and project.yaml puts the step where it belongs in the loop (`steps: [travel, aequilibrae.assign]`,
[loops](../models/loops.md)). `aequilibrae.free_flow` takes the same `with:` but no `matrices:` or `scale:`.

| setting | what it is |
| --- | --- |
| `matrices` | the `od_matrices` step to assign (`aequilibrae.assign` needs it; `aequilibrae.free_flow` takes none and writes the skims of the empty network) |
| `classes` | the matrices' classes that drive. A class may also have `closed` (a column, true on links it can't use) and `pce` (how many cars its vehicles count as). Other classes are ignored |
| `skims` | for each class, the skims it writes: `time`, or a column of links added up along the path |
| `scale` | multiplies the trips, for traffic the model doesn't make. A random sample of households is scaled up before this, by `od_matrices` |

There are no defaults for the delay curve, gap, iterations or cores: each changes the
result or the run time, so the project states them.

Each period is assigned on its own, with its classes together on the same roads. Times
follow AequilibraE's BPR curve, `time x (1 + alpha x (volume / capacity)^beta)`. A link
with alpha 0 never slows. A time within a zone is half the time to the nearest other
zone. A pair of zones with no open path stops the run, and an assignment that ends above
its gap gives a warning.

Put an `aequilibrae.free_flow` step before the first model when the project's own
skims come from another network or another program. Otherwise the first iteration reads
one network's times and the second another's, and part of the change in demand is only
that switch.

Sum only the trips the step assigns in the loop's `od_matrices`, and sum the others after
the loop. `until:` counts every trip the loop sums, so walking and transit trips in it
can hide car trips that still move.

## What a run keeps

- `log.loops` gets the assignment's `gap`, `assignment_iterations` (the worst period's)
  and `vehicle_hours` for each iteration of the loop.
- The run's `outputs/aequilibrae/links.parquet` holds the last assignment: each link's
  time, volume and volume over capacity by period, its volume by class, and its distance when
  `links:` names a `distance` column. [`choicegraph compare`](../scenarios.md) sums vehicle
  distance and vehicle hours from it.

`benchmarks/aequilibrae` runs ActivitySim's MTC example this way on MTC's 2015 roads.
