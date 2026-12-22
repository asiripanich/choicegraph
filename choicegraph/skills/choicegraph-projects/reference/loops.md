<!-- Copied from docs/models/loops.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Demand and supply loops

**A `loop:` entry in project.yaml's `run:` repeats its stages until the demand they make stops changing, so
the skims the models read and the demand an assignment loads agree.**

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
memory: 25.3 GB (28.5 GB available at start, less a 10% margin of 3.2 GB on 32.0 GB); 50,000 households fit in one piece (about 1.1 GB)
extends examples/mtc_small -> activitysim/mtc
packages/aequilibrae: replaces 1 file of examples/mtc_small: package.yaml
running mtc_region (micro)
run order: aequilibrae.free_flow → loop demand_supply [activitysim: accessibility .. trips, aequilibrae.assign] → activitysim.outputs
aequilibrae, 3 steps
    time      step                         seconds       rows    memory      peak  engine
    02:11:03    1  free_flow                   9.6              0.61 GB   0.61 GB        
  demand_supply, pass 1 of at most 10
activitysim, 45 steps
    time      step                                   seconds       rows    memory      peak  engine
    02:11:03    1  accessibility_peak                    0.6              0.61 GB   0.81 GB  numpy 
    02:11:04    2  accessibility_offpeak                 0.5              0.64 GB   0.82 GB  numpy 
    02:11:04    3  school_location                       0.8     37,187   0.76 GB   0.82 GB  kernel
    02:11:06    4  workplace_location                    1.3     69,795   0.79 GB   1.07 GB  kernel
    02:11:06    5  auto_ownership                        0.3     50,000   0.90 GB   1.07 GB        
    02:11:06    6  free_parking                          0.0     69,795   0.91 GB   1.07 GB        
    02:11:06    7  initialize_vehicles                   0.0              0.91 GB   1.07 GB        
    02:11:08    8  vehicle_type_choice                   2.0     87,014   0.93 GB   1.07 GB  kernel
    02:11:09    9  cdap                                  0.5    131,787   0.94 GB   1.07 GB        
    02:11:09   10  mandatory_tour_frequency              0.3     78,718   0.92 GB   1.07 GB        
    02:11:11   11  mandatory_tour_scheduling_work        2.3     55,966   0.90 GB   1.07 GB  kernel
    02:11:13   12  mandatory_tour_scheduling_school      2.0     25,817   0.90 GB   1.07 GB  kernel
    02:11:13   13  participants                          0.0              0.91 GB   1.07 GB        
    02:11:14   14  school_escorting_outbound             0.4     11,431   0.96 GB   1.07 GB  kernel
    02:11:14   15  school_escorting_inbound              0.3     11,431   0.94 GB   1.07 GB  kernel
    02:11:14   16  school_escorting_outbound_cond        0.3     11,431   0.95 GB   1.07 GB  kernel
    02:11:15   17  tours                                 0.1              0.97 GB   1.07 GB        
    02:11:15   18  joint_tour_frequency                  0.2     32,583   1.00 GB   1.07 GB        
    02:11:15   19  joint_tour_composition                0.2      3,070   1.02 GB   1.07 GB        
    02:11:15   20  joint_tour_participation              0.2     11,002   1.04 GB   1.07 GB  numpy 
    02:11:15   21  joint_tour_destination                0.2      3,070   1.04 GB   1.07 GB  kernel
    02:11:16   22  joint_tour_scheduling                 0.3      3,070   0.97 GB   1.07 GB  kernel
    02:11:17   23  non_mandatory_tour_frequency          1.1    116,853   1.01 GB   1.07 GB  kernel
    02:11:17   24  number_tours                          0.1              1.04 GB   1.07 GB        
    02:11:18   25  non_mandatory_tour_destination        1.4     75,421   0.91 GB   1.49 GB  kernel
    02:11:21   26  non_mandatory_tour_scheduling         2.7     91,429   0.96 GB   1.49 GB  kernel
    02:11:22   27  vehicle_allocation                    0.6              1.01 GB   1.49 GB  numpy 
    02:11:23   28  tour_mode_choice                      1.1    176,282   0.97 GB   1.49 GB  kernel
    02:11:23   29  tour_modes                            0.0              0.98 GB   1.49 GB        
    02:11:23   30  atwork_subtour_frequency              0.3     55,966   1.07 GB   1.49 GB        
    02:11:23   31  atwork_subtour_destination            0.3     14,551   1.04 GB   1.49 GB  kernel
    02:11:24   32  atwork_subtour_scheduling             0.4     14,551   0.97 GB   1.49 GB  kernel
    02:11:24   33  atwork_subtour_mode_choice            0.2     14,551   1.00 GB   1.49 GB  kernel
    02:11:25   34  stop_frequency                        1.1    190,833   1.11 GB   1.49 GB  kernel
    02:11:25   35  trips                                 0.2              1.16 GB   1.49 GB        
    02:11:25   36  trip_purpose                          0.2     84,465   1.20 GB   1.49 GB  numpy 
    02:11:30   37  trip_destination                      4.3     84,462   1.31 GB   1.49 GB  kernel
    02:11:30   38  trip_purpose_and_destination          0.2              1.31 GB   1.49 GB  numpy 
    02:11:31   39  trip_scheduling                       1.0    418,961   1.28 GB   1.49 GB        
    02:11:33   40  trip_mode_choice                      2.2    478,680   1.30 GB   1.49 GB  kernel
    02:11:33   41  trip_modes                            0.0              1.31 GB   1.49 GB        
aequilibrae, 3 steps
    time      step                         seconds       rows    memory      peak  engine
    02:11:33    2  od_matrices.road_trips      0.1              1.35 GB   1.49 GB        
    02:11:43    3  assign                  running
    02:12:05    3  assign                     31.9              2.27 GB   2.35 GB        
  pass 1 done in 62.5 s
  ...
  demand_supply, pass 4 of at most 10
activitysim, 45 steps
    time      step                                   seconds       rows    memory      peak  engine
    02:14:03    1  accessibility_peak                    0.3              2.40 GB   2.61 GB  numpy 
    02:14:03    2  accessibility_offpeak                 0.4              2.41 GB   2.61 GB  numpy 
    02:14:04    3  school_location                       0.6     37,187   2.16 GB   2.61 GB  kernel
    02:14:05    4  workplace_location                    1.2     69,795   2.16 GB   2.61 GB  kernel
    02:14:05    5  auto_ownership                        0.3     50,000   2.22 GB   2.61 GB        
    02:14:05    6  free_parking                          0.0     69,795   2.22 GB   2.61 GB        
    02:14:05    7  initialize_vehicles                   0.0              2.22 GB   2.61 GB        
    02:14:07    8  vehicle_type_choice                   2.0     86,982   2.24 GB   2.61 GB  kernel
    02:14:08    9  cdap                                  0.5    131,787   2.25 GB   2.61 GB        
    02:14:08   10  mandatory_tour_frequency              0.2     78,412   2.28 GB   2.61 GB        
    02:14:11   11  mandatory_tour_scheduling_work        2.5     55,708   2.20 GB   2.61 GB  kernel
    02:14:12   12  mandatory_tour_scheduling_school      1.6     25,761   2.19 GB   2.61 GB  kernel
    02:14:12   13  participants                          0.0              2.19 GB   2.61 GB        
    02:14:12   14  school_escorting_outbound             0.3     11,405   2.27 GB   2.61 GB  kernel
    02:14:13   15  school_escorting_inbound              0.3     11,405   2.28 GB   2.61 GB  kernel
    02:14:13   16  school_escorting_outbound_cond        0.2     11,405   2.23 GB   2.61 GB  kernel
    02:14:13   17  tours                                 0.1              2.29 GB   2.61 GB        
    02:14:13   18  joint_tour_frequency                  0.2     32,538   2.31 GB   2.61 GB        
    02:14:14   19  joint_tour_composition                0.2      3,073   2.31 GB   2.61 GB        
    02:14:14   20  joint_tour_participation              0.2     10,996   2.35 GB   2.61 GB  numpy 
    02:14:14   21  joint_tour_destination                0.2      3,073   2.32 GB   2.61 GB  kernel
    02:14:14   22  joint_tour_scheduling                 0.3      3,073   2.33 GB   2.61 GB  kernel
    02:14:15   23  non_mandatory_tour_frequency          1.1    116,707   2.32 GB   2.61 GB  kernel
    02:14:15   24  number_tours                          0.1              2.34 GB   2.61 GB        
    02:14:17   25  non_mandatory_tour_destination        1.4     75,545   2.24 GB   2.61 GB  kernel
    02:14:20   26  non_mandatory_tour_scheduling         2.7     91,621   2.25 GB   2.61 GB  kernel
    02:14:20   27  vehicle_allocation                    0.6              2.33 GB   2.61 GB  numpy 
    02:14:21   28  tour_mode_choice                      1.1    176,163   2.26 GB   2.61 GB  kernel
    02:14:21   29  tour_modes                            0.0              2.27 GB   2.61 GB        
    02:14:22   30  atwork_subtour_frequency              0.3     55,708   2.35 GB   2.61 GB        
    02:14:22   31  atwork_subtour_destination            0.3     14,512   2.26 GB   2.61 GB  kernel
    02:14:22   32  atwork_subtour_scheduling             0.5     14,512   2.26 GB   2.61 GB  kernel
    02:14:23   33  atwork_subtour_mode_choice            0.2     14,512   2.30 GB   2.61 GB  kernel
    02:14:24   34  stop_frequency                        1.0    190,675   2.43 GB   2.61 GB  kernel
    02:14:24   35  trips                                 0.2              2.46 GB   2.61 GB        
    02:14:24   36  trip_purpose                          0.2     84,495   2.47 GB   2.61 GB  numpy 
    02:14:28   37  trip_destination                      4.2     84,492   2.39 GB   2.61 GB  kernel
    02:14:28   38  trip_purpose_and_destination          0.2              2.40 GB   2.61 GB  numpy 
    02:14:30   39  trip_scheduling                       1.2    418,890   2.34 GB   2.61 GB        
    02:14:32   40  trip_mode_choice                      2.2    478,221   2.36 GB   2.61 GB  kernel
    02:14:32   41  trip_modes                            0.0              2.37 GB   2.61 GB        
aequilibrae, 3 steps
    time      step                         seconds       rows    memory      peak  engine
    02:14:32    2  od_matrices.road_trips      0.1              2.41 GB   2.61 GB        
    02:14:42    3  assign                  running
    02:15:01    3  assign                     29.6              2.91 GB   3.00 GB        
  pass 4 done in 59.0 s, demand changed 0.67%
activitysim, 45 steps
    time      step                                   seconds       rows    memory      peak  engine
    02:15:02   42  od_matrices.trip_matrices             0.1              2.96 GB   3.00 GB        
    02:15:04   43  write_trip_matrices                   2.2              2.84 GB   3.00 GB        
    02:15:04   44  trip_distances                        0.2              2.88 GB   3.00 GB        
    02:15:05   45  write_tables                          1.2              3.51 GB   3.51 GB        
done in 254.3 s: 3,036,952 choice rows, 3.51 GB peak
slowest: assign 120.9 s, trip_destination 17.0 s, non_mandatory_tour_scheduling 10.8 s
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
│ 1         ┆ null          ┆ 259436.399399 ┆ 41.544091   ┆ 0.000098 ┆ false     │
│ 2         ┆ 0.04478       ┆ 258510.60961  ┆ 25.881721   ┆ 0.000097 ┆ false     │
│ 3         ┆ 0.011105      ┆ 258632.906156 ┆ 23.09775    ┆ 0.000099 ┆ false     │
│ 4         ┆ 0.006703      ┆ 258667.370871 ┆ 18.097286   ┆ 0.000095 ┆ true      │
└───────────┴───────────────┴───────────────┴─────────────┴──────────┴───────────┘
```

[Run an example](https://cg.amarin.dev/stable/mtc-loop.html) goes through it step by step.

Every iteration starts from the tables as they stood before the loop. The tours,
trips, links, columns and time windows that the loop's steps made are dropped, and the
steps make them again on the new skims. So a loop can hold any step, tour frequency
included, and a person may make fewer tours in a later iteration. What carries over:

- the skims the loop's steps wrote,
- the measures they published, which a step early in the loop reads from the iteration before,
- the averaged matrices.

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

Long-term choices such as car ownership or work location sit before the loop
unless the project puts their stages inside, so that they react to the skims too: `examples/mtc_small`
puts accessibility, school and work location, car ownership and vehicles inside, as MTC's
Travel Model One does in each feedback pass. Put them before the loop when a project
should keep them fixed, or to save the time of choosing them again (about 9% of a pass in
that example). `choicegraph graph` shows each step of a loop
with the loop's name, and `choicegraph lint` checks the loop's settings, the
`od_matrices` columns and that every `od_matrices.NAME` a step reads is summed by
an `od_matrices` step. A saved run records its run order, and `choicegraph status` calls every
step from the first place where it differs from the project's stale.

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

## Averaging

The first iteration's matrices are made on the skims from before the loop, often empty
roads, far from where the loop settles. They are assigned once and then left out: the
second iteration's matrices replace them, and from then on iteration *k* moves the average
1/(*k* − 1) of the way to its own matrices. MTC's Travel Model One averages its feedback
iterations the same way. Kept in at 1/*k*, the first iteration would hold the average,
and the change below, away from the models' own demand for many iterations: on 50,000
households of the whole MTC region with `method: eet`, the models' demand had settled by
the fourth iteration but the change read 1.7% there and 1% only at the seventh. With the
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
[`method:`](https://cg.amarin.dev/stable/concepts/packages.html), a chooser moves only to an alternative that gained.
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
- **Skim versions:** the newest `keep_versions`. The loop starts from the catalog's skims.

Matrices summed outside a loop last the run and are not saved.
