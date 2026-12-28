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
memory: 14.1 GB (15.8 GB available at start, less a 10% margin of 1.7 GB on 16.9 GB); 50,000 households fit in one piece (about 2.0 GB)
local.yaml sets inputs_dir=WORK/data, skims_dir=WORK
running mtc_region (micro)
run order: aequilibrae.free_flow → loop demand_supply [activitysim: accessibility .. trips, aequilibrae.assign] → activitysim.outputs
aequilibrae, 3 steps
    time      step                         seconds       rows    memory      peak  engine  chunks
    16:54:38    1  free_flow               running
    16:54:45    1  free_flow                  16.7              0.47 GB   0.50 GB                
  demand_supply, pass 1 of at most 10
activitysim, 45 steps
    time      step                                   seconds       rows    memory      peak  engine  chunks
    16:54:45    1  accessibility_peak                    0.6              0.43 GB   0.57 GB  numpy        4
    16:54:46    2  accessibility_offpeak                 0.7              0.43 GB   0.58 GB  numpy        4
    16:54:47    3  school_location                       1.1     37,187   0.52 GB   0.58 GB  kernel       2
    16:54:49    4  workplace_location                    1.8     69,795   0.51 GB   0.75 GB  kernel       2
    16:54:49    5  auto_ownership                        0.2     50,000   0.56 GB   0.75 GB                
    16:54:49    6  free_parking                          0.1     69,795   0.56 GB   0.75 GB                
    16:54:49    7  initialize_vehicles                   0.0              0.56 GB   0.75 GB                
    16:54:54    8  vehicle_type_choice                   5.5     87,014   0.59 GB   0.75 GB  kernel      17
    16:54:55    9  cdap                                  0.7    131,787   0.62 GB   0.75 GB               3
    16:54:55   10  mandatory_tour_frequency              0.3     78,718   0.63 GB   0.75 GB                
    16:54:59   11  mandatory_tour_scheduling_work        3.8     55,966   0.59 GB   0.75 GB  kernel       6
    16:55:03   12  mandatory_tour_scheduling_school      3.6     25,817   0.58 GB   0.75 GB  kernel       9
    16:55:03   13  school_escort_participants            0.0              0.58 GB   0.75 GB                
    16:55:04   14  school_escorting_outbound             1.2     11,431   0.60 GB   0.75 GB  kernel       3
    16:55:05   15  school_escorting_inbound              1.2     11,431   0.62 GB   0.75 GB  kernel       3
    16:55:06   16  school_escorting_outbound_cond        0.9     11,431   0.59 GB   0.75 GB  kernel       3
    16:55:06   17  school_escort_tours                   0.2              0.63 GB   0.75 GB                
    16:55:07   18  joint_tour_frequency                  0.3     32,583   0.66 GB   0.75 GB                
    16:55:07   19  joint_tour_composition                0.3      3,070   0.65 GB   0.75 GB                
    16:55:07   20  joint_tour_participation              0.3     11,002   0.70 GB   0.75 GB  numpy         
    16:55:07   21  joint_tour_destination                0.2      3,070   0.66 GB   0.75 GB  kernel       2
    16:55:08   22  joint_tour_scheduling                 0.4      3,070   0.65 GB   0.75 GB  kernel       7
    16:55:10   23  non_mandatory_tour_frequency          2.4    116,853   0.67 GB   0.75 GB  kernel       7
    16:55:11   24  renumber_tours                        0.3              0.69 GB   0.75 GB                
    16:55:12   25  non_mandatory_tour_destination        1.9     75,421   0.60 GB   1.15 GB  kernel       2
    16:55:17   26  non_mandatory_tour_scheduling         4.8     91,429   0.63 GB   1.15 GB  kernel      11
    16:55:18   27  vehicle_allocation                    0.9              0.68 GB   1.15 GB  numpy        2
    16:55:21   28  tour_mode_choice                      2.6    176,282   0.65 GB   1.15 GB  kernel       7
    16:55:21   29  school_escort_tour_modes              0.0              0.66 GB   1.15 GB                
    16:55:21   30  atwork_subtour_frequency              0.4     55,966   0.74 GB   1.15 GB                
    16:55:22   31  atwork_subtour_destination            0.4     14,551   0.71 GB   1.15 GB  kernel       3
    16:55:22   32  atwork_subtour_scheduling             0.5     14,551   0.69 GB   1.15 GB  kernel      12
    16:55:22   33  atwork_subtour_mode_choice            0.4     14,551   0.69 GB   1.15 GB  kernel       2
    16:55:24   34  stop_frequency                        1.4    190,833   0.73 GB   1.15 GB  kernel      13
    16:55:24   35  school_escort_trips                   0.3              0.79 GB   1.15 GB                
    16:55:24   36  trip_purpose                          0.3     84,466   0.79 GB   1.15 GB  numpy        2
    16:55:31   37  trip_destination                      6.2     84,463   0.85 GB   1.15 GB  kernel       5
    16:55:31   38  trip_purpose_and_destination          0.5              0.85 GB   1.15 GB  numpy         
    16:55:33   39  trip_scheduling                       1.8    418,962   0.81 GB   1.15 GB               4
    16:55:39   40  trip_mode_choice                      6.3    478,681   0.81 GB   1.15 GB  kernel      20
    16:55:39   41  school_escort_trip_modes              0.0              0.82 GB   1.15 GB                
aequilibrae, 3 steps
    time      step                         seconds       rows    memory      peak  engine  chunks
    16:55:39    2  od_matrices.road_trips      0.2              0.87 GB   1.15 GB                
    16:55:49    3  assign                  running
    16:56:18    3  assign                     38.5              1.06 GB   1.15 GB                
  pass 1 done in 93.4 s
  ...
  demand_supply, pass 4 of at most 10
activitysim, 45 steps
    time      step                                   seconds       rows    memory      peak  engine  chunks
    16:59:42    1  accessibility_peak                    0.6              1.08 GB   1.30 GB  numpy        4
    16:59:43    2  accessibility_offpeak                 0.7              0.97 GB   1.30 GB  numpy        4
    16:59:44    3  school_location                       0.7     37,187   1.00 GB   1.30 GB  kernel       2
    16:59:45    4  workplace_location                    1.5     69,795   1.00 GB   1.30 GB  kernel       2
    16:59:46    5  auto_ownership                        0.2     50,000   1.03 GB   1.30 GB                
    16:59:46    6  free_parking                          0.1     69,795   1.03 GB   1.30 GB                
    16:59:46    7  initialize_vehicles                   0.0              1.03 GB   1.30 GB                
    16:59:51    8  vehicle_type_choice                   4.9     86,983   1.04 GB   1.30 GB  kernel      17
    16:59:51    9  cdap                                  0.6    131,787   1.07 GB   1.30 GB               3
    16:59:51   10  mandatory_tour_frequency              0.3     78,411   1.08 GB   1.30 GB                
    16:59:55   11  mandatory_tour_scheduling_work        3.7     55,707   1.03 GB   1.30 GB  kernel       6
    16:59:58   12  mandatory_tour_scheduling_school      3.0     25,761   1.02 GB   1.30 GB  kernel       9
    16:59:58   13  school_escort_participants            0.1              1.04 GB   1.30 GB                
    16:59:59   14  school_escorting_outbound             1.0     11,405   1.06 GB   1.30 GB  kernel       3
    17:00:00   15  school_escorting_inbound              1.2     11,405   1.06 GB   1.30 GB  kernel       3
    17:00:01   16  school_escorting_outbound_cond        0.8     11,405   1.04 GB   1.30 GB  kernel       3
    17:00:01   17  school_escort_tours                   0.2              1.08 GB   1.30 GB                
    17:00:02   18  joint_tour_frequency                  0.3     32,539   1.10 GB   1.30 GB                
    17:00:02   19  joint_tour_composition                0.2      3,072   1.11 GB   1.30 GB                
    17:00:02   20  joint_tour_participation              0.3     10,999   1.14 GB   1.30 GB  numpy         
    17:00:02   21  joint_tour_destination                0.2      3,072   1.12 GB   1.30 GB  kernel       2
    17:00:03   22  joint_tour_scheduling                 0.3      3,072   1.11 GB   1.30 GB  kernel       7
    17:00:05   23  non_mandatory_tour_frequency          2.5    116,707   1.11 GB   1.30 GB  kernel       7
    17:00:05   24  renumber_tours                        0.2              1.12 GB   1.30 GB                
    17:00:07   25  non_mandatory_tour_destination        1.8     75,549   1.03 GB   1.30 GB  kernel       2
    17:00:12   26  non_mandatory_tour_scheduling         4.9     91,624   1.06 GB   1.30 GB  kernel      11
    17:00:13   27  vehicle_allocation                    0.9              1.11 GB   1.30 GB  numpy        2
    17:00:15   28  tour_mode_choice                      2.3    176,164   1.03 GB   1.30 GB  kernel       7
    17:00:15   29  school_escort_tour_modes              0.0              1.04 GB   1.30 GB                
    17:00:16   30  atwork_subtour_frequency              0.3     55,707   1.14 GB   1.30 GB                
    17:00:16   31  atwork_subtour_destination            0.3     14,511   1.12 GB   1.30 GB  kernel       3
    17:00:17   32  atwork_subtour_scheduling             0.5     14,511   1.08 GB   1.30 GB  kernel      12
    17:00:17   33  atwork_subtour_mode_choice            0.4     14,511   1.06 GB   1.30 GB  kernel       2
    17:00:18   34  stop_frequency                        1.2    190,675   1.14 GB   1.30 GB  kernel      13
    17:00:18   35  school_escort_trips                   0.3              1.19 GB   1.30 GB                
    17:00:19   36  trip_purpose                          0.3     84,479   1.20 GB   1.30 GB  numpy        2
    17:00:24   37  trip_destination                      5.6     84,476   1.14 GB   1.30 GB  kernel       5
    17:00:25   38  trip_purpose_and_destination          0.5              1.14 GB   1.30 GB  numpy         
    17:00:27   39  trip_scheduling                       1.8    418,876   1.11 GB   1.30 GB               4
    17:00:32   40  trip_mode_choice                      5.4    478,209   1.11 GB   1.30 GB  kernel      20
    17:00:32   41  school_escort_trip_modes              0.0              1.12 GB   1.30 GB                
aequilibrae, 3 steps
    time      step                         seconds       rows    memory      peak  engine  chunks
    17:00:32    2  od_matrices.road_trips      0.2              1.17 GB   1.30 GB                
    17:00:42    3  assign                  running
    17:01:08    3  assign                     35.6              1.09 GB   1.30 GB                
  pass 4 done in 86.1 s, demand changed 0.66%
activitysim, 45 steps
    time      step                                   seconds       rows    memory      peak  engine  chunks
    17:01:08   42  od_matrices.trip_matrices             0.2              1.15 GB   1.30 GB                
    17:01:09   43  write_trip_matrices                   1.1              1.06 GB   1.30 GB                
    17:01:10   44  trip_distances                        0.2              1.09 GB   1.30 GB                
    17:01:12   45  write_tables                          2.1              1.35 GB   1.45 GB               2
done in 404.9 s: 3,036,901 choice rows, 1.45 GB peak
slowest: assign 168.9 s, trip_destination 23.1 s, trip_mode_choice 22.8 s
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
│ 1         ┆ null          ┆ 259636.148649 ┆ 40.091596   ┆ 0.000948 ┆ false     │
│ 2         ┆ 0.044887      ┆ 258757.558559 ┆ 26.11629    ┆ 0.000096 ┆ false     │
│ 3         ┆ 0.011259      ┆ 258844.454204 ┆ 23.85363    ┆ 0.000091 ┆ false     │
│ 4         ┆ 0.006583      ┆ 258867.617618 ┆ 19.179905   ┆ 0.000099 ┆ true      │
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

[`choicegraph ui`](ui-run.md#the-limits-of-a-loop) edits `max_iterations` and `demand_change` in the browser.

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
file beside it, which the assignment step can read too:

```yaml
# models/classes.yaml, named by `classes: classes.yaml#classes` under od_matrices: and by the assignment
classes:
  car:   {modes: [drive_alone, shared_ride], occupancy: {shared_ride: 2}, pce: 1}
  truck: {from: trucks, pce: 2.5}      # summed by an od_matrices step with from: trucks
  outside: {trips: OUTSIDE_CARS}       # not summed: the assignment reads them from a file
```

- A class sums the rows whose mode it lists, each counting its weight divided by
  the mode's `occupancy`, so a class counts vehicles where occupancy is given and
  people where it isn't. Keys other than `modes`, `occupancy`, `where` and `from` (here
  `pce` and `trips`) are for the assignment step, so they are taken only in a file of
  their own like this one, and are an error in `models/demand.yaml`.
- A class with no `modes:` counts every row of its table by its `weight` column
  (or 1). A class with `from:` belongs to the `od_matrices` step that reads that
  table, and one with only `trips:` to the assignment, which
  [reads them from a file](https://cg.amarin.dev/stable/extensions/aequilibrae.html#traffic-the-models-dont-make).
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
- `by: {income: person.household.income_segment, purpose: primary_purpose}` also keeps the same trips split by who makes them: a name for each
  split, and the column of its groups. The assignment then says [who uses each road and line](https://cg.amarin.dev/stable/extensions/aequilibrae.html#who-uses-each-road-and-line).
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

`step.report` is for such a step too: in a run in blocks, each block would report its own households' number, so a step that
runs in the blocks and reports is refused.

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
[`method:`](packages.md#how-choices-are-drawn), a chooser moves only to an alternative that gained.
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
