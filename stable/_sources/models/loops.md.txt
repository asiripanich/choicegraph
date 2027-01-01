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
   new [skim version](../skims.md#skim-versions),
5. measures how far demand moved, and stops when it moved less than `until:` or
   after `max_iterations`.

```{raw} html
:file: ../_generated/showcase/loop.html
```

`examples/mtc/loop`, the MTC example, is built around one (here run on the whole region with 50,000
households, as [Run an example](../mtc-loop.md) does). It stops when under 1% of its car trips moved,
after four passes:

```{literalinclude} ../mtc_loop_output/run-short.txt
:language: console
:class: cg-tall
```

```{literalinclude} ../mtc_loop_output/loops.txt
:language: pycon
```

[Run an example](../mtc-loop.md) goes through it step by step.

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

[`choicegraph ui`](../ui-run.md#the-limits-of-a-loop) edits `max_iterations` and `demand_change` in the browser.

`steps:` lists what the loop repeats: `package.stage` or a bare `package` (every stage that no
other entry of `run:` names), in the order they run. A loop does not hold another loop, and
each stage is in one place of the run. `choicegraph check` prints the order this makes, and
checks that a loop's `until: {demand_change}` has an `od_matrices` step to measure, and
warns of a loop whose steps write nothing that an earlier step of it reads (nothing would
change from one pass to the next).

Long-term choices such as car ownership or work location sit before the loop unless the project puts their
stages inside, so that they react to the skims too. `examples/mtc/loop` puts accessibility, school and work
location, car ownership and vehicles inside, as MTC's Travel Model One does in each feedback pass. Put them
before the loop when a project should keep them fixed, or to save the time of choosing them again (about 9% of
a pass in that example).

`choicegraph graph` shows each step of a loop with the loop's name. `choicegraph check` checks the loop's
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
  [reads them from a file](../extensions/aequilibrae.md#traffic-the-models-dont-make).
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
  split, and the column of its groups. The assignment then says [who uses each road and line](../extensions/aequilibrae.md#who-uses-each-road-and-line).
- Origins and destinations are zone ids, as columns of the table (a derived
  column such as `person.household.home_zone` counts). A zone that isn't in the
  skims, or a missing one, stops the run with the count of rows affected.

### A Python step in a loop

```{raw} html
:file: ../_generated/showcase/step-keep.html
```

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
[`method:`](../concepts/packages.md#how-choices-are-drawn), a chooser moves only to an alternative that gained.
With `method: monte_carlo`, one draw against the running probabilities, a small change in
any alternative's share can move a chooser to an unrelated one, so a large model keeps
reshuffling: on the 50,000 MTC households about 1% of car trips moved every pass even when
road times moved under 0.1%. Error terms moved a quarter as many trips for the same change
in the roads, and the loop settled under 1% at the fourth pass where one draw was still at
4%.

## Look inside each pass

```{raw} html
:file: ../_generated/showcase/video-loop-passes.html
```

A loop that does not settle, or settles on something odd, is easier to read pass by pass. Ask the run to keep its passes:

```bash
choicegraph run . --option save.passes=all        # or in project.yaml: save: {passes: all}
```

```text
 tables before the loop ──► pass 1 ──────────► pass 2 ──────────► pass 3
                              │                  │                  │
                              ▼                  ▼                  ▼
                        state/passes/1     state/passes/2     state/passes/3
                                     └────────┬─────────┴────────┘
                                              ▼
                                  outputs/loop_changes.csv
                                  outputs/loop_trips_moved.csv
```

**Start with `outputs/loop_changes.csv`.** It says, for each model and pass, how many choosers chose otherwise than in the
pass before. Draws are the same in every pass, so a choice that changed did so because its utilities changed.

| column | what it says |
|---|---|
| `loop`, `iteration`, `model` | the pass and the model; pass 1 has no row, as nothing came before it |
| `choosers` | those who chose in this pass and in the one before |
| `changed`, `share` | how many of them chose otherwise. In a fractional run: how much of their shares moved |
| `new`, `gone` | choosers that only this pass has, or only the one before, such as tours a pass newly makes |

`outputs/loop_trips_moved.csv` says the same of the trips: for each class and period, the trips the models made in the pass
(before they are averaged) and how many are in other origin and destination pairs than the pass before made them.

**Then look inside a pass.** `state/passes/2/` is the run as pass 2 left it:

```bash
choicegraph explain runs/base tour_mode_choice --pass 2 --where key=1001
```

```python
second = choicegraph.load("runs/base/state/passes/2")
second.log.where(model="tour_mode_choice").shares()
second.log.demand  # the averaged trips that pass 2 assigned
```

It holds the tables, the choices, the road times that the pass read and wrote, and the trips both as summed
(`log/demand_raw.parquet`) and averaged (`log/demand.parquet`). With several loops the folders are `state/passes/<loop>/2/`.

| setting | keeps |
|---|---|
| `passes: all` | every pass |
| `passes: [1, 2]` | those passes, when the loop gets that far (the run says which it did not) |
| `passes: {last: 3}` | the last 3 passes, deleting older ones as it goes |

A pass stays when a later one fails. It is not a [checkpoint](call.md#checkpoints-as-the-run-goes): a run cannot carry on
from it. The two tables compare each pass with the one before it, whichever you keep.

**Cost.** On 50,000 households of the MTC region, without transit, a pass took about 0.3 seconds to save and 0.6 GB of
disk, of which 0.5 GB is road times. Memory: a run also holds each pass's trip matrices as summed until the next pass.

## What a run keeps

- **Choices:** the last iteration's. A model run again in the same run
  replaces its rows, so each tour keeps one mode. A model that logged nothing in the
  last iteration has no choices in the log. `log.skims` records the skim
  version each model read, with its iteration.
- **log.loops:** one row per iteration: `demand_change` (null on the first),
  `until` (the change under which the loop stops), `trips` (the average's total), `skim_change` (the largest change in any skim
  cell a step wrote), `converged`, and any numbers steps reported with
  `step.report`, such as the assignment's gap and vehicle hours.
- **log.demand:** the final averaged matrices of each `od_matrices` step in the
  loop, the demand the last assignment loaded, as rows of name, class, period,
  origin, destination and trips (cells with trips only), saved as
  `state/log/demand.parquet` in the run folder (`loop.parquet` holds `log.loops`).
- **Skim versions:** the newest `keep_versions`. The loop starts from the catalog's skims. `run_until` a step of
  the loop keeps every version of that run, as the step read an earlier one than the last.

Matrices summed outside a loop last the run: a finished run does not keep them, and a
[checkpoint](call.md#carrying-on-from-a-checkpoint) does, for the steps still to run.
