# Kinds

## accessibility

Zone columns summed over every destination zone, as ActivitySim's
compute_accessibility writes them: for each zone, log(1 + the sum over destinations)
of each column's expression. The project's spec uses the usual grammar. Each option
is a column, and its utility is the expression for one origin and destination, with
`od.X` out at `period`, `do.X` back at `back_period` and `dest.X` the destination's
columns. A destination that `availability:` rules out for a column adds nothing to it, and a zone with no
destination left has 0. Columns at other periods go in a second spec:

```yaml
# models/accessibility_peak.yaml
unit: zones
od: {orig: chooser.zone_id, period: AM, back_period: PM}
coefficients: accessibility.csv          # the constants: dispersion_auto, ...
attributes:
  auPkRetail: {auto_jobs: dest.RETEMPN}
  auPkTotal: {auto_jobs: dest.TOTEMP}
alternatives: [auPkRetail, auPkTotal]
utilities:
  - auto_jobs * exp((od.SOVTOLL_TIME + do.SOVTOLL_TIME) * p.dispersion_auto)
```

```yaml
# models/accessibility_peak.yaml, at its top
use: accessibility
```

The columns go on the zones. Nothing is chosen, so the step logs nothing.

## allocation

Which of the household's vehicles each tour uses, as ActivitySim's vehicle_allocation
picks it. The spec's alternatives are the vehicles by number, `veh_num1` to `veh_numN`,
then `non_hh_veh`. The spec runs once for each occupancy level in `with: levels`, with
the level in the choosers' `occup` column, which the spec's `prepare:` block declares
(`occup: 1`) and the kind sets. Each level is logged as `<model>_<level>` and written to
the tours column `<prefix>_<level>` (prefix `vehicle_occup` by default; 3.5 becomes
`3_5`): the chosen vehicle's `<body_type>_<age>_<fuel_type>` from the vehicles table, or
`non_hh_veh`. A declared tours column is stored; any other lasts for the run.

```yaml
# models/vehicle_allocation.yaml, at its top
with: {levels: [1, 2, 3.5]}
```

`keep: [auto_operating_cost]` also writes those columns of the chosen vehicle, such as
`vehicle_occup_1_auto_operating_cost`, for later models to read; they are null for
`non_hh_veh`.

## cdap

ActivitySim's daily activity pattern. The project's spec is a `type: activitysim.joint` model
(see [group choices](../../models/group-and-scheduling.md)) with its member and
overflow specs beside it. Only the first `max_members` members of a household
interact, so the kind first ranks the members into the spec's `order:` column as
ActivitySim's `assign_cdap_rank` does: up to 2 workers (by person type), up to 3
children (by person type), a random `max_members` of the household, then the rest,
the youngest first within each group. The step names the person types:

```yaml
# models/cdap.yaml, at its top
with: {workers: [1, 2], children: [6, 7, 8]}   # ActivitySim's PERSON_TYPE_MAP
```

The choice goes to `persons.cdap_activity`, which the MTC project declares, so its
household counts (`num_travel_active` and the others from `annotate_households_cdap.csv`)
read it.

With a `group_option:` in the spec (ActivitySim's `ADD_JOINT_TOUR_UTILITY`), the kind also
writes whether each household takes the joint tour option to `households.has_joint_tour`
(1 or 0). The MTC project's cdap.yaml carries the option as a commented block, since
prototype_mtc runs without it; uncomment it to run it. Its member spec
`cdap_joint_tour.yaml` and coefficients `cdap_joint_tour.csv` come from SANDAG ABM3's
`cdap_joint_tour_coefficients.csv`. On 2,000 MTC households over 3 seeds, every joint
utility matches ActivitySim's for households of 2 to 5 members (largest difference 7e-15),
with the two inputs below at 0 on both sides.
The MTC project leaves two terms at 0: shopping accessibility, which comes from disaggregate accessibility (off there), and
the work tour logsum. The SANDAG project has both.

## departures

The hour each trip leaves (ActivitySim's trip_scheduling in departure mode). The spec is a
`probabilities:` table with one column per hour from `first_hour`; its filter must pick
exactly the trips that draw (not the first trip out, the last trip back or a subtour's
trips, which leave at their tour's hour). Trips draw out in trip number order and back in
reverse, each within the hours its tour and the trip before it leave open; a direction
with a failed trip draws again, up to `max_iterations` times. It runs in micro mode only.

With `relative: true` (ActivitySim's relative mode, which SANDAG's ABM3 uses) a trip draws how many periods it leaves
after the trip before it, not its hour, and `first_hour` is the periods the first column stands for. Both directions go in
trip number order, no trip fails, and the spec can read the trip's window as the chooser columns `earliest` and `latest`.

```yaml
trip_scheduling:                     # the extension's models.yaml
  choosers: trips
  filter: >
    tour.tour_category != 'atwork' and not chooser.school_escort
    and ((chooser.outbound and chooser.trip_num > 1)
         or (not chooser.outbound and chooser.trip_num < chooser.trip_count))
  kind: departures
  as: depart
```

```yaml
# models/trip_scheduling.yaml, at its top
with: {first_hour: 5, max_iterations: 100}      # SANDAG's: {first_hour: 0, relative: true}
```

## generation

A frequency choice that makes new rows, such as tours. Each alternative stands for
counts of row types, read from an alternatives table (see Alternatives tables) whose
`alt` column holds the spec's alternative labels:

```{csv-table}
:header-rows: 1

alt,work,school
work1,1,0
work_and_school,1,1
```

```yaml
# models/my_tour_frequency.yaml, at its top
kind: activitysim.generation
with:
  makes: tours                 # entity of the new rows
  link: person                 # link from the new rows to the choosers, or
                               # {person: point_person}: a link that takes the chooser's column
  counts: mtf_alts             # the alternatives table with the counts; left out, the spec's one table (files:)
  types: [work, school]        # count columns, in the order rows are numbered
  columns: {type: tour_type, num: tour_num, count: tour_count,
            type_num: tour_type_num, type_count: tour_type_count}
  set: {tour_category: mandatory}
  links: {destination: {work: workplace_zone_id, school: school_zone_id}}   # optional
  add: 1                       # optional: rows each type gets beyond its count
  last: {purpose: {out: primary_purpose, in: return_purpose}}   # optional
```

`links:` gives each new row a link, by its type, from the chooser's links: a work
tour's destination is the person's work zone, as ActivitySim sets it. Columns the new
rows' table declares but the kind doesn't fill (a tour's start and end) start empty.
`type_values:` gives the value the type column stores for each type, where the table
does not hold the type's name: stop_frequency's types are `out` and `in` (the count
columns of its alternatives file), and `type_values: {out: true, in: false}` makes
the column `trips.outbound`, ActivitySim's, a boolean. `links:` and `last:` still name
the types.
`link: {person: point_person}` links the new rows to whatever the chooser's column
names, so a household's joint tours belong to its point person. The kind runs the
spec's `prepare:` block first, so that column can come from it.

The extension defines `activitysim.mandatory_tour_frequency` with the options
it needs but `counts:`, and the MTC project's spec has one table (`files: {mtf_alts: ...}`), so the step needs no
settings: `mandatory_tour_frequency` in package.yaml is all of it.

`slots:` takes the place of `types:` when each alternative lists its rows one at a
time, as joint tour frequency with composition's alternatives do. Each key names a
column of the new rows, with the alternatives' columns that hold it (one per slot) and
what each code means. The key that `columns: type:` names decides which slots make a
row; the other keys fill the same slot's row. Rows are numbered in slot order, as
ActivitySim's create_joint_tours numbers them. `extend:` and `add:` need `types:`.

```yaml
slots:
  tour_type:
    columns: [purpose1, purpose2]
    values: {5: shopping, 6: othmaint, 7: eatout, 8: social, 9: othdiscr}
  composition:
    columns: [party1, party2]
    values: {1: adults, 2: children, 3: mixed}
```

When the spec chooses among a table (`alternatives_from: nmtf_alts`), `counts:` can be
left out: the table's columns named in `types:` are the counts. `extend:` is
ActivitySim's extend_tour_counts: for a chooser whose total is 1 to 4, each type at its
largest count across the alternatives may get up to two more rows, drawn from a
probabilities file in the package (beside the spec; it holds
probabilities, like a coefficients file, not alternatives) with the `by:` chooser columns,
`nonmandatory_tour_type` (the type's place in `types:`, from 1) and the cumulative
`0_tours`, `1_tours` and `2_tours`. A model whose `types:` the extension sets takes another
order of them from `order:` in the step's `with:`, for a project whose file counts the types
in another order. It runs in micro mode only:

```yaml
# models/non_mandatory_tour_frequency.yaml, at its top
with:
  extend:
    probs: non_mandatory_tour_frequency_extension_probs.csv
    by: [ptype, has_mandatory_tour, has_joint_tour]
```

`add: 1` gives each type one row more than its count, as stop frequency's trips: a tour
leg has one trip more than it has stops. `last:` gives the last row of each type a column
from the chooser's columns, by type, and leaves the other rows empty: a leg's last trip
takes the tour's purpose. `columns:` needs `type`; the numbering columns
are optional. In a micro run each
chooser gets the rows of its chosen alternative. In a fractional run a segment gets
the rows of every alternative, each weighted by the segment's weight times the
alternative's probability.

## leg_departures

The hour each trip leaves, from the hours its tour gave each leg (ARC's
trip_departure_choice). The first trip out leaves at the tour's start and the last trip
out `leg_duration` hours later; the first trip back leaves `leg_duration` hours before
the tour's end and the last at its end. The spec computes utilities for each trip in between for every
number of hours at the stop before it, among a grid of `stop_time_duration` values; its
filter picks those trips and its `prepare:` block gives every trip its leg's hours as
`leg_duration`. Each leg then draws one way to split its hours among its stops, with a utility that is
the sum of its trips' utilities, and each trip leaves when the stops before it on the leg
are done. As in ActivitySim the splits are ordered by name (0_10_2 before 0_1_11). It runs
in micro mode only and takes no `with:` options.

```yaml
trip_departure_choice:               # the extension's models.yaml
  choosers: trips
  kind: leg_departures
  as: depart
```

The project lists `trip_departure_choice`, and its spec has
`alternatives_from: {grid: {stop_time_duration: 0..23}}`.

## location

School and workplace location, with ActivitySim's shadow pricing
(`shadow_pricing.yaml`) when the spec's `shadow_pricing:` block has a `method:`. The block's
settings and their defaults are ActivitySim's names in lower case: `method`
(ctramp, daysim or simulation), `max_iterations` (5), `size_threshold` (10),
`target_threshold` (20), `percent_tolerance` (5), `fail_threshold` (10), `damping`
(1), `daysim_absolute_tolerance` (50) and `daysim_percent_tolerance` (10).
`method: expected` runs the core's method instead, with the core's options
([shadow pricing](../../models/shadow-pricing.md)). ActivitySim's methods take
`balance: match` only.

`with: {keep: {workplace_modechoice_logsum: tour_mode_choice}}` also stores, on each
chooser, that logsum of the spec's `logsums:` at the zone chosen
(`MODE_CHOICE_LOGSUM_COLUMN_NAME`), for a later model to read.
`with: {logsum_as: workplace_location_logsum}` stores the logsum of the location model itself (`DEST_CHOICE_LOGSUM_COLUMN_NAME`).

- ctramp multiplies each zone's size term by a factor that starts at 1 and becomes
  factor × (1 + (target / modelled − 1) × damping). The spec's size term must be
  log(1 + target) with coefficient 1, as in ActivitySim's specs; the factor then
  adds log(1 + factor × target) − log(1 + target) to the utility.
- daysim adds an adjustment that starts at 0 and moves by log(goal / modelled), the
  goal being the target held within the two daysim tolerances.
- simulation closes zones whose share of the choices is above their share of the
  target (adjustment −999, never reopened), and the choosers there choose again,
  each with chance 1 − target share / modelled share. Segments with the same target
  count together. It needs micro mode.

The adjustment applies to the sample model too, is explained as the term
`shadow_price`. The step's result carries the prices and the fit by segment and zone
(`result.shadow`), and a saved run keeps them in `state/shadow_prices/<model>.parquet`.

**Reading a simulation result.** Compare shares, never headcounts:

- `target` is the spec's target as written, not scaled to the number of choosers, and it
  repeats on every segment that shares it, while `modelled` is one segment's choosers. So
  add `modelled` over the segments that share a target, take that target once, and compare
  each zone's share of the two totals. Target totals that differ from the number of
  choosers are harmless: MTC's workplace targets are 90% of jobs, and the factor cancels
  in the shares.
- A `value` of −999 on nearly every zone is the usual end: a zone closes once it is at its
  share or above (within `percent_tolerance`), and never reopens.
- `converged` is false when more than `fail_threshold` percent of zones are more than
  `percent_tolerance` percent off their share (zones with a target of `target_threshold`
  or less are not judged). It does not say how far off they are, so a near miss and a bad
  fit look the same. Zones left short can stay short: the method only moves people out of
  full zones, and cannot pull them into a particular one.
- `fail_threshold` and `percent_tolerance` also decide when the iterations stop, so
  changing them can change choices, not only the flag.

**Samples.** ctramp and daysim scale each segment's targets to the number of people
choosing, so they also fit a run on a sample of households. ActivitySim does this only
with `SCALE_SIZE_TABLE`; `scale_targets: false` compares the targets as given, its
default. The simulation method compares shares and needs no scaling.

**Saved prices.** ctramp and daysim start from prices already found, when there are any:

- inside a [loop](../../models/loops.md), each iteration starts from the prices of the
  one before. Every iteration uses the same draws, so if the skims didn't change, the
  choices don't either;
- a run starts from an earlier run's prices when it names that run's folder, relative to
  the project: `choicegraph run . --option shadow_prices=runs/base`. Several scenarios
  can read one base run at the same time;
- a scenario's run starts from the prices of its base run, for each zone whose target is the same in the scenario.
  `--cold` turns this off.

A zone or segment the saved prices don't have starts as usual. `max_iterations_saved`
limits the iterations from saved prices (ActivitySim's `MAX_ITERATIONS_SAVED`); left
out, it is `max_iterations`, and the step stops as soon as the fit is good enough.

The simulation method always starts afresh. It closes zones once they are over their
share, and most are closed by the end, so its last state says nothing about where the
next run should start.

## mode

Tour mode choice: a plain choice. With `with: {pnr: ...}` the tours at a [full park and ride lot](park-and-ride.md#when-a-lot-is-full) choose
again, and with `with: {cars: ...}` a household [shares its cars](household-cars.md).

## od

Each tour's origin and destination together (ActivitySim's tour_od_choice). The spec
chooses among zones from the origin in the chooser column its `od` block names
(`od: {orig: chooser.origin}`); the kind runs it once for every zone where the zones
column `origins` is true or above 0, with that zone in the column, and each tour draws
one of all the (origin, destination) pairs from a single logit. With `sample:` the
sample model is run from every origin, each tour draws sample.size pairs from all of
them at once, and the spec computes utilities for the drawn pairs with the correction for sampling, as
ActivitySim samples its od pairs. A tour that can go nowhere from one origin takes a pair of
another; a tour with no pair at all stops the run. The choice sets the tours links `origin` and
`destination` (with: can name others) and is logged as `<origin>_<destination>`; with
`home`, each household moves to its first tour's origin. Micro mode only; the spec has
no nests.

```yaml
# models/tour_od_choice.yaml, at its top
with: {origins: is_port_of_entry, origin: origin, destination: destination, home: home_zone_id}
```

## participation

Who goes on each joint tour. The kind makes the candidates itself (each member of the
household of the tour's person whom the tour's composition allows) as
`joint_tour_participants` rows, runs the spec on them (unit `joint_tour_participants`), and draws
again for the tours whose party doesn't fit until each fits or `max_iterations` is
reached. It runs in micro mode only, and reads `persons.adult` and `persons.PNUM`.

```yaml
# at the top of a spec of your own; activitysim.joint_tour_participation has these already
kind: activitysim.participation
with: {participate: participate, max_iterations: 5000}   # the alternative that means going
```

With `force: true`, a tour whose party still doesn't fit after `max_iterations` draws takes
every candidate who could go (a probability above 0), in place of an error.

## start_end

Each tour's start and end, from a spec whose alternatives are named `<start>_<end>`
(ActivitySim's tour_scheduling_probabilistic, whose table names its columns that way).
The kind runs the spec as any other, sets the tours' start, end and duration, and logs
the chosen name. Micro mode only; no `with:` options.

## stops

Each stop's zone, one round at a time (ActivitySim's trip_destination). Trips choose
in ascending order of the `round` column; each round starts the trip with the same `leg`
columns and the next round number at the zone chosen (its `next` link). The rounds work
on one table of the trips, so only the round's trips are prepared and the derived columns
that read the `next` link are worked out again for them; the zones become the trips' link
(`link:`) and the `next` links once, after the last round. A trip with no zone available fails as in ActivitySim: it keeps
its destination, the next trip starts where it started, and the trip's `failed` column
is set (the chooser table must declare `failed` if any stop fails). It runs in micro
mode only.

```yaml
trip_destination:                    # the extension's models.yaml
  choosers: trips
  filter: chooser.trip_num < chooser.trip_count and not chooser.school_escort
  kind: stops
  link: destination
  with: {round: trip_num, leg: [tour, outbound], next: origin}
```
