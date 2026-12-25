# Road and transit assignment

`choicegraph.extensions.aequilibrae` is the supply half of a
[demand and supply loop](../models/loops.md): it assigns the loop's trip matrices to a
road network and writes the congested
times back as a new [skim version](../skims.md#skim-versions), which the models read in
the next iteration. The same step can skim the transit lines on those roads
([transit skims](#transit-skims)), and another assigns transit trips to the lines
([transit assignment](#transit-assignment)), to count each line's riders.

**Coming from ActivitySim:** ActivitySim writes trip matrices for an assignment tool that runs outside it.
Here the assignment is a step of the run, so the models and the assignment repeat inside one
`choicegraph run`.

There is nothing more to install. The extension has the name of [AequilibraE](https://www.aequilibrae.com), which did this
work before choicegraph had a road and a transit assignment of its own; the tests still compare the two.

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
  links: {file: network/links}
```

A run on some of a network's zones adds an adapter that calls `clip_links(table, zones=,
centroids=)`: `zones` are the ones it has and `centroids` the first and last node number the
network keeps for zones. Links to the other zones are then left out, so no path cuts
through a zone (`examples/mtc_small/adapters.py`).

## The assignment step

The project has a package of its own for the roads, `packages/aequilibrae/`, and lists the
extension's steps in it by name. The extension's `aequilibrae.assign` loads a matrices step
onto the links, and `aequilibrae.free_flow` is the same step with no trips, for the skims of
the empty roads. There is no Python to write, and no `reads:` or `writes:`: the step reads
`links` and `od_matrices.<matrices>`, and writes one skim for each name a class gives under `skims:`.

```yaml
# packages/aequilibrae/package.yaml
steps:
  assign: [demand, assign]
```

```yaml
# packages/aequilibrae/models/demand.yaml: the trips of the classes that drive, summed in the loop
od_matrices:
  from: tours
  mode: tour_mode
  origin: home_zone
  destination: dest_zone
  period: period
  classes: classes.yaml#classes
```

```yaml
# packages/aequilibrae/models/assign.yaml: the assignment
with:
  matrices: demand
  periods: {AM: 2, PM: 3}              # the skims' periods, and how many hours each lasts
  links: {time: free_flow_time, capacity: capacity, distance: distance}   # minutes, vehicles an hour; distance optional
  bpr: {alpha: 0.15, beta: 4}          # numbers, or columns of links
  classes: classes.yaml#classes        # or the classes written out here
  gap: 1.0e-4                          # stop when drivers could save under 0.01% of their time and costs
  max_iterations: 500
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
[loops](../models/loops.md)). `aequilibrae.free_flow` takes the same `with:` but no `matrices:` or `scale:`,
so a package with both steps writes the settings once and has the other step start from them, `like: free_flow`.

| setting | what it is |
| --- | --- |
| `matrices` | the `od_matrices` step to assign (`aequilibrae.assign` needs it; `aequilibrae.free_flow` takes none and writes the skims of the empty network) |
| `classes` | the matrices' classes that drive. A class may also have `closed` (a column, true on links it can't use) and `pce` (how many cars its vehicles count as, 1 if left out). Other classes are ignored |
| `skims` | for each class, the skims it writes: `time`, or a column of links added up along the path |
| `trips` | for a class, matrices of vehicles to add to its own: [traffic the models don't make](#traffic-the-models-dont-make) |
| `scale` | multiplies the trips the run made, when its households stand for more than themselves. A random sample of households is scaled up before this, by `od_matrices` |

There are no defaults for the delay curve, the gap or the iterations: each changes the
result or the run time, so the project states them. The steps use every core the run may ([`--cores`](../cli.md#run)), and
the result does not depend on how many.

Each period is assigned on its own, with its classes together on the same roads, until no driver could save time on
another path (a user equilibrium, found by bi-conjugate Frank-Wolfe). Times
follow the BPR curve, `time x (1 + alpha x (volume / capacity)^beta)`. A link
with alpha 0 never slows. The gap is the share of all their time and costs that drivers would save if each took the path
that is cheapest at the final times, a vehicle counting by its `pce`. A time within a zone is half the time to the nearest other
zone. Trips with no open path stop the run, as does a pair of zones without one, and an assignment that ends above
its gap gives a warning.

In a loop, the assignment does not start afresh in each pass:

```{raw} html
:file: ../_generated/showcase/pass-start.html
```

| pass | starts from | stops at |
| --- | --- | --- |
| first | empty roads | 10 times `gap:`, since the second pass's trips [replace these](../models/loops.md#averaging) |
| second | the times that the first ended with | `gap:` |
| later ones | the last pass's volumes: the trips that are new are put on the roads, and those that are gone are taken off the paths they were on | `gap:` |

The less the trips change, the less there is left to do: on the Bay Area's roads with 50,000 households, the third pass looks
for cheaper paths 7 times and the fourth twice, where an assignment from empty roads needs about 50. When more trips are gone
between two zones than those paths can give back, part of the volumes stays and the other trips are loaded afresh.

That, and path finding of its own, is why a pass takes about a sixth of the time it took in 0.1.0, which ran AequilibraE
afresh in every pass:

```{raw} html
:file: ../_generated/showcase/loop-pass-time.html
```

The choices stay the same but for what the loop leaves open: 0.26% of the car trips differ between the two, where the
loop stops as soon as under 1% of them move.

Put an `aequilibrae.free_flow` step before the first model when the project's own
skims come from another network or another program. Otherwise the first iteration reads
one network's times and the second another's, and part of the change in demand is only
that switch.

Sum only the trips the step assigns in the loop's `od_matrices`, and sum the others after
the loop. `until:` counts every trip the loop sums, so walking and transit trips in it
can hide car trips that still move.

## Traffic the models don't make

Trucks, and cars that come from outside the region, take room on the roads too.

```{raw} html
:file: ../_generated/showcase/traffic-trips.html
```

Give their trips as matrices, one per name and period, in an OMX file with the zones of the skims (`SMALL_TRUCKS__AM`,
`SMALL_TRUCKS__PM`, ...), in vehicles. List the file after the skims, and name its matrices under `trips:`:

```yaml
# project.yaml
skims: [skims.omx, other_traffic.omx]
```

```yaml
# packages/aequilibrae/models/classes.yaml
classes:
  car:
    modes: [drive_alone]
    trips: OUTSIDE_CARS                  # added to the cars that the households drive
    cost: "toll_{period}"
    skims: {time: CAR_TIME, distance: CAR_DIST}
  truck: {trips: [SMALL_TRUCKS, LARGE_TRUCKS], cost: "truck_toll_{period}", pce: 2}   # no trips of the models, and no skims
```

- A class with `trips:` alone takes none of the run's trips. One that writes skims as well says `modes: []`.
- They are the same in every pass of a loop, and `demand_change` doesn't count them.
- They are for the whole region: `scale:`, and the share of households in a sample, leave them alone.
- Traffic that uses the same roads at the same cost belongs in one class: each class costs a path search per iteration.
- A [scenario](../scenarios.md) with other trucks names another small file, `skims: [skims.omx, more_trucks.omx]`, and
  shares the skims with the base run.

## Transit skims

With `transit:`, `aequilibrae.assign` (and `aequilibrae.free_flow`) also skims the transit lines in each period, on the
roads as it just assigned them, and writes the transit skims into the same skim version as the road skims (the models
read one version at a time, so the two always come from the same pass):

```yaml
# packages/aequilibrae/models/assign.yaml
with:
  # ... the road settings
  transit:
    classes: classes.yaml#transit   # each class: the line types it rides, and its skims
    walk:
      speed: 3
      access: 0.75     # miles to a stop
      transfer: 0.75
      access_by_type: {heavy_rail: 1.1}   # farther to a stop of these line types
    wait: 0.5          # the share of the headway a rider waits on average
    per_minute: 100    # the skims' units a minute (MTC's are hundredths); boardings are counts
    ride_share: 0.4    # an `in_vehicle on` time counts where this many boardings a rider are on those lines
    key_within: 3      # or where riding a class's key lines alone feels at most 3 minutes slower
    perceived: {walk: 2, wait: 2, transfer: 5}   # how minutes feel when riders pick a strategy
```

```yaml
# packages/aequilibrae/models/classes.yaml
transit:
  bus:
    lines: [local]
    skims: {in_vehicle: BUS_IVT, first_wait: BUS_IWAIT, boardings: BUS_BOARDS}
  rail:
    lines: [local, heavy_rail]
    skims: {in_vehicle: RAIL_TOTIVT, in_vehicle on heavy_rail: RAIL_KEYIVT, total: [RAIL_TIME, ANY_TIME]}
    perceived: {ride: {local: 1.5}}   # for rail riders, a minute on a bus feels like 1.5
    key: [heavy_rail]                 # the lines that make this class what it is
```

A skim is what a rider can expect over the lines of the class's best strategy (optimal strategies, below): `total`
(walks, waits and rides), `in_vehicle`, `in_vehicle on TYPE, TYPE` (on those line types alone), `wait`, `first_wait`,
`transfer_wait`, `access`, `egress`, `transfer_walk` (minutes) and `boardings`. A measure may go to several skims. Within a
zone, and between zones no line joins within the walks, every skim is 0, as in MTC's skims. A strategy may wait for any
of several lines at a stop, so a line type most riders never take still adds a little time on average; `ride_share`
writes `in_vehicle on` only where at least that many boardings a rider are on those types, as one best path would.
A class with `key:` lines is also worked out a second time on those lines alone (walking on to them, say, past a
quicker bus). Between zones where that strategy feels at most `key_within` minutes slower than the best one and the
best one rides the key lines too little for `ride_share`, every skim of the class is the key lines' strategy, as
MTC's best path by mode is (a mode is there for riders who choose it, even if the bus is a little quicker). This
doubles the class's skim time; left out, `key_within` is 0. `access_by_type` lets riders walk farther to the stops
of some line types (MTC's scripts allow 1.1 miles to rail and ferry stops, 0.75 to buses).
The waits are split between the first and the later ones by the lines a rider could board at each stop.

`perceived` sets how the minutes feel when riders pick their strategy: `walk` and `wait` multiply walking and waiting
minutes, `ride` multiplies the minutes on each line type, and `transfer` adds minutes to every boarding after the first.
A class's own `perceived` is laid over the step's (its `ride` factors merged by line type). Riders pick by the felt
minutes, but the skims are the real minutes of the strategy they picked. Left out, every factor is 1 and there is no
penalty. `aequilibrae.transit_assign` takes the same `perceived`, `ride_share`, `key_within` and `access_by_type`,
so riders are assigned to the lines they would pick: a class's trips between zones where its skims are the key lines'
ride those lines alone.

A piece of a line whose `road_link` names a link of the road network takes that link's time in the period plus its
`delay` (the minutes a bus adds to a car's), so buses on streets slow down with the traffic; other pieces keep
their `minutes`. Each class in each period is a run of optimal strategies to every zone. On MTC's 1,454 zones and 1,369
lines that takes 0.3 to 0.5 s on 4 cores, so five classes (four of them with `key:` lines) in five periods add about 20 s
to each pass of the region, with the skims written; on 25 zones a period of them takes 0.4 s. The first run on a
machine compiles the kernel that finds the strategies, in about 5 s. Each class and period is written as soon as it is
found, so the skims never sit in memory together.

## Transit assignment

`aequilibrae.transit_assign` puts a matrices step's transit trips on the lines, by optimal strategies (Spiess and
Florian): at each stop a rider boards whichever of the useful lines comes first, so lines that run more often get more
riders. Where several ways feel equally short, riders take one of them, the same with any number of cores: they change
lines at the last stop where the change is as good. Transit times don't change with the riders (there is no crowding), so the step writes no skims and needs
to run only once, after the loop, on its last trips. With `buses: assigned`, buses on streets take the times of the
package's last road assignment (its `links.parquet`), as the skims did:

```yaml
# packages/aequilibrae/package.yaml
steps:
  assign: [demand, assign]
  transit: [transit_trips, transit_assign]
```

```yaml
# packages/aequilibrae/models/transit_trips.yaml: the trips of the classes that ride, summed after the loop
od_matrices:
  from: trips
  mode_column: trip_mode
  origin: origin
  destination: destination
  period: depart_period
  classes: classes.yaml#transit
```

```yaml
# packages/aequilibrae/models/transit_assign.yaml
with:
  matrices: transit_trips
  periods: [AM, MD, PM]                # a line runs in a period when its headway_<period> is above 0
  classes: classes.yaml#transit
  walk: {speed: 3, access: 0.75, transfer: 0.75}   # miles an hour; the farthest walks to a stop and between stops
  wait: 0.5                            # the share of the headway a rider waits on average
  buses: assigned                      # buses on streets: the last road assignment's times
```

```yaml
# packages/aequilibrae/models/classes.yaml, beside the road classes
transit:
  bus: {modes: [WALK_BUS], lines: [local]}         # the line types the class may ride
  rail: {modes: [WALK_RAIL]}                       # every line type
```

and `run:` names the stage after the loop (`run: [..., loop: {...}, aequilibrae.transit, ...]`). The step reads two
tables that the extension declares and the project's `inputs:` fill:

| table | a row is | columns |
| --- | --- | --- |
| `transit_segments` | a piece of a line between two nodes, in the line's order | `segment_id`, `line`, `type`, `seq` (from 0), `from_node`, `to_node`, `board` and `alight` (whether riders get on at `from_node` and off at `to_node`), `minutes`, and a `headway_<period>` (minutes between vehicles, 0 when it doesn't run) for each period, which the project declares; optionally `road_link` and `delay` (a bus on a street) |
| `walk_links` | a direction of a street or path people walk on | `walk_id`, `from_node`, `to_node`, `distance` (miles) |

A zone is the node of its number. A rider walks from the zone to a stop within `access` miles, boards, rides, and
gets off, then walks to another stop within `transfer` miles (the same stop too) or to the zone within `access`
miles. Every trip boards at least once, and a trip between zones that no line joins within these walks rides
nowhere: the step counts those trips in a warning. Only the zones a class's trips end in are worked out,
so a sample's trips cost less than a full matrix (a class with `key:` lines is first skimmed between all zones, to find
where its riders take those lines). `benchmarks/aequilibrae/transit.py` makes the two tables from MTC's
2015 transit network (Travel Model One's line files), with the rules of MTC's own scripts.

## What a run keeps

- `log.loops` gets the assignment's `gap`, `assignment_iterations` (how many times it looked for cheaper paths, in the worst period)
  and `vehicle_hours` for each iteration of the loop.
- The run's `outputs/aequilibrae/links.parquet` holds the last assignment: each link's
  time, volume (vehicles) and volume over capacity (each vehicle counted by its `pce`) by period, its volume by class,
  and its distance when `links:` names a `distance` column. [`choicegraph compare`](../scenarios.md) sums vehicle
  distance and vehicle hours from it.
- `outputs/aequilibrae/transit.parquet` holds the transit assignment: for each piece of a line and period it runs
  in, its minutes (and `distance` when `transit_segments` has one), the riders who board at its first node
  (`boardings`), get off at its last (`alightings`) and ride it (`load`), in all and by class (`load_<class>`).
  `choicegraph compare` sums boardings, passenger hours and passenger distance from it.

`benchmarks/aequilibrae` runs ActivitySim's MTC example this way on MTC's 2015 roads, and
`examples/mtc_small` adds MTC's 2015 transit lines.
