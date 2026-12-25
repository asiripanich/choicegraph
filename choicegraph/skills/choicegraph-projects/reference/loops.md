<!-- Copied from docs/models/loops.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Demand and supply loops

**A `loop:` entry in project.yaml's `run:` repeats its stages until the demand they make stops changing, so
the skims the models read and the demand an assignment loads agree.**

**Coming from ActivitySim:** ActivitySim leaves this loop to an outside script that runs ActivitySim, then the
assignment, then ActivitySim again. Here the loop is part of the run, and the run keeps a record of each pass.

A loop runs its steps in order, again and again. Each iteration:

1. runs the demand models (destination, mode) on the current skims,
2. sums their trips into origin-destination matrices (`od_matrices`),
3. averages those matrices with the earlier iterations' average (MSA; see
   [averaging](#averaging)),
4. runs a step that assigns the averaged matrices and writes congested skims as a
   new [skim version](https://cg.amarin.dev/stable/skims.html#skim-versions),
5. measures how far demand moved, and stops when it moved less than `until:` or
   after `max_iterations`.


`examples/mtc_small`, the MTC example, is built around one (here run on the whole region with 50,000
households, as [Run an example](https://cg.amarin.dev/stable/mtc-loop.html) does). It stops when under 1% of its car trips moved,
after four passes:

```console
$ choicegraph run WORK/project --out WORK/run
memory: 14.2 GB (15.8 GB available at start, less a 10% margin of 1.7 GB on 16.9 GB); 50,000 households fit in one piece (about 2.0 GB)
local.yaml sets inputs_dir=WORK/data, skims_dir=WORK
running mtc_region (micro)
run order: aequilibrae.free_flow → loop demand_supply [activitysim: accessibility .. trips, aequilibrae.assign] → activitysim.outputs
aequilibrae, 3 steps
    time      step                         seconds       rows    memory      peak  engine  chunks
    11:52:01    1  free_flow                   5.2              0.33 GB   0.33 GB                
  demand_supply, pass 1 of at most 10
activitysim, 45 steps
    time      step                                   seconds       rows    memory      peak  engine  chunks
    11:52:01    1  accessibility_peak                    0.7              0.33 GB   0.50 GB  numpy        4
    11:52:02    2  accessibility_offpeak                 0.9              0.32 GB   0.55 GB  numpy        4
    11:52:03    3  school_location                       1.2     37,187   0.49 GB   0.55 GB  kernel       2
    11:52:06    4  workplace_location                    2.1     69,795   0.47 GB   0.71 GB  kernel       2
    11:52:06    5  auto_ownership                        0.3     50,000   0.52 GB   0.71 GB                
    11:52:06    6  free_parking                          0.1     69,795   0.53 GB   0.71 GB                
    11:52:06    7  initialize_vehicles                   0.0              0.53 GB   0.71 GB                
    11:52:12    8  vehicle_type_choice                   6.6     87,014   0.54 GB   0.71 GB  kernel      17
    11:52:13    9  cdap                                  0.6    131,787   0.57 GB   0.71 GB               3
    11:52:13   10  mandatory_tour_frequency              0.3     78,718   0.57 GB   0.71 GB                
    11:52:18   11  mandatory_tour_scheduling_work        4.7     55,966   0.52 GB   0.71 GB  kernel       6
    11:52:21   12  mandatory_tour_scheduling_school      2.8     25,817   0.52 GB   0.71 GB  kernel       9
    11:52:21   13  school_escort_participants            0.0              0.52 GB   0.71 GB                
    11:52:22   14  school_escorting_outbound             1.0     11,431   0.55 GB   0.71 GB  kernel       3
    11:52:23   15  school_escorting_inbound              1.4     11,431   0.55 GB   0.71 GB  kernel       3
    11:52:25   16  school_escorting_outbound_cond        1.1     11,431   0.52 GB   0.71 GB  kernel       3
    11:52:25   17  school_escort_tours                   0.2              0.57 GB   0.71 GB                
    11:52:25   18  joint_tour_frequency                  0.3     32,583   0.58 GB   0.71 GB                
    11:52:25   19  joint_tour_composition                0.3      3,070   0.59 GB   0.71 GB                
    11:52:26   20  joint_tour_participation              0.4     11,002   0.63 GB   0.71 GB  numpy         
    11:52:26   21  joint_tour_destination                0.3      3,070   0.59 GB   0.71 GB  kernel       2
    11:52:26   22  joint_tour_scheduling                 0.4      3,070   0.59 GB   0.71 GB  kernel       7
    11:52:29   23  non_mandatory_tour_frequency          2.5    116,853   0.61 GB   0.71 GB  kernel       7
    11:52:29   24  renumber_tours                        0.2              0.62 GB   0.71 GB                
    11:52:31   25  non_mandatory_tour_destination        2.2     75,421   0.55 GB   1.09 GB  kernel       2
    11:52:37   26  non_mandatory_tour_scheduling         5.7     91,429   0.57 GB   1.09 GB  kernel      11
    11:52:38   27  vehicle_allocation                    1.0              0.63 GB   1.09 GB  numpy        2
    11:52:40   28  tour_mode_choice                      2.2    176,282   0.60 GB   1.09 GB  kernel       7
    11:52:40   29  school_escort_tour_modes              0.0              0.60 GB   1.09 GB                
    11:52:41   30  atwork_subtour_frequency              0.3     55,966   0.69 GB   1.09 GB                
    11:52:41   31  atwork_subtour_destination            0.4     14,551   0.67 GB   1.09 GB  kernel       3
    11:52:42   32  atwork_subtour_scheduling             0.6     14,551   0.64 GB   1.09 GB  kernel      12
    11:52:42   33  atwork_subtour_mode_choice            0.3     14,551   0.65 GB   1.09 GB  kernel       2
    11:52:44   34  stop_frequency                        1.6    190,833   0.69 GB   1.09 GB  kernel      13
    11:52:44   35  school_escort_trips                   0.3              0.73 GB   1.09 GB                
    11:52:44   36  trip_purpose                          0.3     84,466   0.73 GB   1.09 GB  numpy        2
    11:52:51   37  trip_destination                      6.9     84,463   0.79 GB   1.09 GB  kernel       5
    11:52:52   38  trip_purpose_and_destination          0.5              0.78 GB   1.09 GB  numpy         
    11:52:54   39  trip_scheduling                       2.1    418,962   0.75 GB   1.09 GB               4
    11:52:59   40  trip_mode_choice                      5.0    478,681   0.75 GB   1.09 GB  kernel      20
    11:52:59   41  school_escort_trip_modes              0.0              0.77 GB   1.09 GB                
aequilibrae, 3 steps
    time      step                         seconds       rows    memory      peak  engine  chunks
    11:52:59    2  od_matrices.road_trips      0.2              0.81 GB   1.09 GB                
    11:53:08    3  assign                      9.0              0.88 GB   1.09 GB                
  pass 1 done in 67.3 s
  ...
  demand_supply, pass 4 of at most 10
activitysim, 45 steps
    time      step                                   seconds       rows    memory      peak  engine  chunks
    11:55:35    1  accessibility_peak                    0.8              0.87 GB   1.41 GB  numpy        4
    11:55:36    2  accessibility_offpeak                 1.2              0.80 GB   1.41 GB  numpy        4
    11:55:37    3  school_location                       1.0     37,187   0.88 GB   1.41 GB  kernel       2
    11:55:39    4  workplace_location                    2.2     69,795   0.88 GB   1.41 GB  kernel       2
    11:55:39    5  auto_ownership                        0.3     50,000   0.91 GB   1.41 GB                
    11:55:39    6  free_parking                          0.1     69,795   0.91 GB   1.41 GB                
    11:55:39    7  initialize_vehicles                   0.0              0.91 GB   1.41 GB                
    11:55:48    8  vehicle_type_choice                   8.7     86,984   0.89 GB   1.41 GB  kernel      17
    11:55:49    9  cdap                                  0.8    131,787   0.91 GB   1.41 GB               3
    11:55:49   10  mandatory_tour_frequency              0.3     78,411   0.91 GB   1.41 GB                
    11:55:54   11  mandatory_tour_scheduling_work        4.6     55,707   0.88 GB   1.41 GB  kernel       6
    11:55:56   12  mandatory_tour_scheduling_school      2.5     25,761   0.89 GB   1.41 GB  kernel       9
    11:55:56   13  school_escort_participants            0.1              0.90 GB   1.41 GB                
    11:55:58   14  school_escorting_outbound             1.3     11,405   0.91 GB   1.41 GB  kernel       3
    11:55:59   15  school_escorting_inbound              1.4     11,405   0.91 GB   1.41 GB  kernel       3
    11:56:00   16  school_escorting_outbound_cond        1.0     11,405   0.89 GB   1.41 GB  kernel       3
    11:56:00   17  school_escort_tours                   0.2              0.94 GB   1.41 GB                
    11:56:01   18  joint_tour_frequency                  0.4     32,539   0.95 GB   1.41 GB                
    11:56:01   19  joint_tour_composition                0.3      3,073   0.95 GB   1.41 GB                
    11:56:01   20  joint_tour_participation              0.5     10,996   0.99 GB   1.41 GB  numpy         
    11:56:02   21  joint_tour_destination                0.2      3,073   0.96 GB   1.41 GB  kernel       2
    11:56:02   22  joint_tour_scheduling                 0.4      3,073   0.96 GB   1.41 GB  kernel       7
    11:56:06   23  non_mandatory_tour_frequency          3.8    116,708   0.98 GB   1.41 GB  kernel       7
    11:56:06   24  renumber_tours                        0.2              0.99 GB   1.41 GB                
    11:56:09   25  non_mandatory_tour_destination        2.5     75,543   0.88 GB   1.42 GB  kernel       2
    11:56:15   26  non_mandatory_tour_scheduling         6.5     91,621   0.90 GB   1.42 GB  kernel      11
    11:56:16   27  vehicle_allocation                    1.2              0.99 GB   1.42 GB  numpy        2
    11:56:19   28  tour_mode_choice                      2.7    176,162   0.92 GB   1.42 GB  kernel       7
    11:56:19   29  school_escort_tour_modes              0.0              0.93 GB   1.42 GB                
    11:56:19   30  atwork_subtour_frequency              0.4     55,707   1.01 GB   1.42 GB                
    11:56:20   31  atwork_subtour_destination            0.4     14,512   0.98 GB   1.42 GB  kernel       3
    11:56:20   32  atwork_subtour_scheduling             0.6     14,512   0.96 GB   1.42 GB  kernel      12
    11:56:21   33  atwork_subtour_mode_choice            0.3     14,512   0.96 GB   1.42 GB  kernel       2
    11:56:22   34  stop_frequency                        1.6    190,674   1.00 GB   1.42 GB  kernel      13
    11:56:23   35  school_escort_trips                   0.3              1.07 GB   1.42 GB                
    11:56:23   36  trip_purpose                          0.3     84,496   1.05 GB   1.42 GB  numpy        2
    11:56:29   37  trip_destination                      6.5     84,493   0.99 GB   1.42 GB  kernel       5
    11:56:30   38  trip_purpose_and_destination          0.5              0.97 GB   1.42 GB  numpy         
    11:56:32   39  trip_scheduling                       2.3    418,885   0.95 GB   1.42 GB               4
    11:56:38   40  trip_mode_choice                      5.3    478,217   0.97 GB   1.42 GB  kernel      20
    11:56:38   41  school_escort_trip_modes              0.0              0.98 GB   1.42 GB                
aequilibrae, 3 steps
    time      step                         seconds       rows    memory      peak  engine  chunks
    11:56:38    2  od_matrices.road_trips      0.3              1.02 GB   1.42 GB                
    11:56:45    3  assign                      7.4              0.95 GB   1.42 GB                
  pass 4 done in 71.5 s, demand changed 0.65%
activitysim, 45 steps
    time      step                                   seconds       rows    memory      peak  engine  chunks
    11:56:46   42  od_matrices.trip_matrices             0.3              1.02 GB   1.42 GB                
    11:56:47   43  write_trip_matrices                   1.4              0.90 GB   1.42 GB                
    11:56:47   44  trip_distances                        0.4              0.93 GB   1.42 GB                
    11:56:50   45  write_tables                          2.6              1.17 GB   1.42 GB               2
done in 295.5 s: 3,036,939 choice rows, 1.42 GB peak
slowest: assign 39.0 s, vehicle_type_choice 31.0 s, trip_destination 26.9 s
saved the world and the choice log and 10 tables, with steps.csv, to run
```

```pycon
>>> import choicegraph as cg
>>> cg.load("WORK/run").log.loops.select("iteration", "demand_change", "trips", "skim_change", "gap", "converged")
shape: (4, 6)
┌───────────┬───────────────┬───────────────┬─────────────┬──────────┬───────────┐
│ iteration ┆ demand_change ┆ trips         ┆ skim_change ┆ gap      ┆ converged │
│ ---       ┆ ---           ┆ ---           ┆ ---         ┆ ---      ┆ ---       │
│ i32       ┆ f64           ┆ f64           ┆ f64         ┆ f64      ┆ bool      │
╞═══════════╪═══════════════╪═══════════════╪═════════════╪══════════╪═══════════╡
│ 1         ┆ null          ┆ 259636.148649 ┆ 39.892182   ┆ 0.000955 ┆ false     │
│ 2         ┆ 0.04455       ┆ 258763.261261 ┆ 26.229296   ┆ 0.000099 ┆ false     │
│ 3         ┆ 0.011309      ┆ 258852.252252 ┆ 23.08775    ┆ 0.000093 ┆ false     │
│ 4         ┆ 0.006535      ┆ 258881.448949 ┆ 22.0373     ┆ 0.000086 ┆ true      │
└───────────┴───────────────┴───────────────┴─────────────┴──────────┴───────────┘
```

[Run an example](https://cg.amarin.dev/stable/mtc-loop.html) goes through it step by step.

Every iteration starts from the tables as they stood before the loop. The tours,
trips, links, columns and time windows that the loop's steps made are dropped, and the
steps make them again on the new skims. So a loop can hold any step, tour frequency
included, and a person may make fewer tours in a later iteration. What carries over:

- the skims the loop's steps wrote,
- the measures they published, which a step early in the loop reads from the iteration before,
- the averaged matrices,
- what a Python step or an extension's step keeps for itself (`step.keep`, [below](#a-python-step-in-a-loop)), such as an
  assignment's volumes to start from.

A column does not carry over: to pass a value to the next iteration, publish it as a
measure.

## In project.yaml

A loop is not a step. It is an entry of `run:` in project.yaml over the packages and stages it
repeats, so the steps stay in their packages and a loop can hold stages of several of them. A
`loop:` in a package.yaml is refused, with a message that says where it goes.

```yaml
# packages/travel/package.yaml: plain steps, in stages
steps:
  tours: [make_tours]
  demand_supply: [tour_mode, demand, roads]
  measures: [accessibility]            # runs once, after the loop, on the final choices
```

```yaml
# packages/travel/models/demand.yaml: the trips, summed into matrices
od_matrices:
  from: tours
  mode: tour_mode                      # the model whose choices give each row's mode
  origin: home_zone
  destination: dest_zone
  period: period                       # or {outbound: start_period, return: end_period}
classes:
  car: {modes: [drive_alone, shared_ride], occupancy: {shared_ride: 2}}
```

```yaml
# packages/travel/models/roads.yaml: the assignment
python: assign.roads
reads: [od_matrices.demand]
writes: [skims.CAR_TIME]
```

```yaml
# project.yaml
run:
  - travel.tours                       # once, before the loop
  - loop:
      name: demand_supply              # required
      max_iterations: 8                # required
      until: {demand_change: 0.01}     # stop under 1%; leave out to run every iteration
      average: {matrices: msa}         # the default, and the only averaging for now
      keep_versions: 2                 # skim versions kept (2: final and previous), or all
      steps: [travel.demand_supply]    # packages and stages, in the order they run
  - travel.measures
```

`steps:` lists what the loop repeats: `package.stage` or a bare `package` (every stage that no
other entry of `run:` names), in the order they run. A loop does not hold another loop, and
each stage is in one place of the run. `choicegraph lint` prints the order this makes, and
checks that a loop's `until: {demand_change}` has an `od_matrices` step to measure, and
warns of a loop whose steps write nothing that an earlier step of it reads (nothing would
change from one pass to the next).

Long-term choices such as car ownership or work location sit before the loop unless the project puts their
stages inside, so that they react to the skims too. `examples/mtc_small` puts accessibility, school and work
location, car ownership and vehicles inside, as MTC's Travel Model One does in each feedback pass. Put them
before the loop when a project should keep them fixed, or to save the time of choosing them again (about 9% of
a pass in that example).

`choicegraph graph` shows each step of a loop with the loop's name. `choicegraph lint` checks the loop's
settings, the `od_matrices` columns, and that every `od_matrices.NAME` a step reads is summed by an
`od_matrices` step. A saved run records its run order, and `choicegraph status` calls every step from the first
place where it differs from the project's stale.

## od_matrices

An `od_matrices` step sums the rows of a table (tours or trips) into matrices, zones
by zones, one per class and period, in the zone order of the skims. A matrix
holds only the cells that have trips, so memory follows the trips and not the zones
squared. The step listed as `demand` makes the matrices `demand`, which other steps read as
`od_matrices.demand`. Its classes are the `classes:` of its own file, `models/demand.yaml`, or of a
file beside it (`classes: classes.yaml#classes` under `od_matrices:`), which the assignment step can read too:

```yaml
classes:
  car:   {modes: [drive_alone, shared_ride], occupancy: {shared_ride: 2}, pce: 1}
  truck: {from: trucks, pce: 2.5}      # summed by an od_matrices step with from: trucks
```

- A class sums the rows whose mode it lists, each counting its weight divided by
  the mode's `occupancy`, so a class counts vehicles where occupancy is given and
  people where it isn't. Keys other than `modes`, `occupancy` and `from` are for
  the assignment step.
- A class with no `modes:` counts every row of its table by its `weight` column
  (or 1). A class with `from:` belongs to the `od_matrices` step that reads that
  table.
- `mode:` names a model run before the step. Its choices give each row's mode: in
  a micro run, the drawn mode with the row's weight; in a fractional run, every
  mode with the row's weight times its probability.
- `mode_column: trip_mode` reads each row's mode from a column in place of
  `mode:`, for a table a step has changed since the model chose.
- `weight: party_size` names a column that multiplies each row's count, such as
  the people on a joint tour.
- `expand: true`, the default, divides the rows of a random sample by the share of
  households the run drew, so a 10% run still assigns everyone's trips. It applies to
  tables that link to the sampled one (trips, tours, persons) and not to others
  (trucks), and does nothing in a full run. Set `expand: false` for the sample's own
  trips, or when the rows' weights already stand for the whole population.
- A class with `where: outbound` counts only the rows whose column `outbound` is
  true.
- `period: {outbound: start_period, return: end_period}` adds each row twice:
  origin to destination in the outbound period, and destination to origin in the
  return period. Without `period:`, a class has one period named `all`.
- Origins and destinations are zone ids, as columns of the table (a derived
  column such as `person.household.home_zone` counts). A zone that isn't in the
  skims, or a missing one, stops the run with the count of rows affected.

### A Python step in a loop


A python step reads the matrices with `step.matrices("demand")`, naming
`od_matrices.demand` under `reads:`:

```python
def roads(step):
    m = step.matrices("demand")  # inside a loop: the average so far
    with step.write_skims() as w:
        for cls, period in m.keys():
            w.add("CAR_TIME", period, congested(m.dense((cls, period))))
    step.report(gap=final_gap, vehicle_hours=vht)  # adds columns to log.loops
```

A step can start from where it ended in the last pass: what it gives to `step.keep(...)` is what `step.kept()` hands it in
the next pass (`None` in the first). `step.goes_on` is true in the first pass of a loop that may run more: the next pass
replaces what the step finds there, so a rougher answer will do. `keep` is for a step that one process runs in each pass, as
a step that reads the loop's matrices is; a step that several processes share the households of is refused.

## Averaging

The first iteration's matrices are made on the skims from before the loop, often empty roads, far from where
the loop settles. So they are assigned once and then left out: the second iteration's matrices replace them,
and from then on iteration *k* moves the average 1/(*k* − 1) of the way to its own matrices. MTC's Travel Model
One averages its feedback iterations the same way.

Why: kept in at 1/*k*, the first iteration would hold the average, and the change below, away from the models'
own demand for many iterations. On 50,000 households of the whole MTC region with `method: eet`, the models'
demand had settled by the fourth iteration, but the change read 1.7% there and 1% only at the seventh. With the
first iteration left out, it read 0.7% at the fourth and the loop stopped.

## When it stops

The demand change of iteration $k$ is

$$
\Delta_k = \frac{\sum_{\text{cells}} \left| T_k - \bar{T}_{k-1} \right|}{\sum_{\text{cells}} \bar{T}_{k-1}}
$$

where $T_k$ is this iteration's trips and $\bar{T}_{k-1}$ the previous average, summed
across every `od_matrices` step in the loop. It is measured against the trips the
models made this iteration, not against the new average: the average moves by
$1/(k-1)$ of that gap, so measuring the average would shrink with *k* alone and could
stop a loop whose demand still moves. So the change asks whether the demand the models
make on the skims equals the demand that made them.

Draws are keyed by step and chooser, not by iteration, so a chooser draws the
same numbers every iteration and its choices move only when its utilities move.
A loop whose skims stop moving therefore stops on the next iteration.

How choices are drawn matters as much. With explicit error terms, the default
[`method:`](packages.md), a chooser moves only to an alternative that gained.
With `method: monte_carlo`, one draw against the running probabilities, a small change in
any alternative's share can move a chooser to an unrelated one, so a large model keeps
reshuffling: on the 50,000 MTC households about 1% of car trips moved every pass even when
road times moved under 0.1%. Error terms moved a quarter as many trips for the same change
in the roads, and the loop settled under 1% at the fourth pass where one draw was still at
4%.

## What a run keeps

- **Choices:** the last iteration's. A model run again in the same run
  replaces its rows, so each tour keeps one mode. A model that logged nothing in the
  last iteration has no choices in the log. `log.skims` records the skim
  version each model read, with its iteration.
- **log.loops:** one row per iteration: `demand_change` (null on the first),
  `trips` (the average's total), `skim_change` (the largest change in any skim
  cell a step wrote), `converged`, and any numbers steps reported with
  `step.report`, such as the assignment's gap and vehicle hours.
- **log.demand:** the final averaged matrices of each `od_matrices` step in the
  loop, the demand the last assignment loaded, as rows of name, class, period,
  origin, destination and trips (cells with trips only), saved as
  `state/log/demand.parquet` in the run folder (`loop.parquet` holds `log.loops`).
- **Skim versions:** the newest `keep_versions`. The loop starts from the catalog's skims. `run_until` a step of
  the loop keeps every version of that run, as the step read an earlier one than the last.

Matrices summed outside a loop last the run: a finished run does not keep them, and a
[checkpoint](https://cg.amarin.dev/stable/models/call.html#carrying-on-from-a-checkpoint) does, for the steps still to run.
