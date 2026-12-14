# ActivitySim models

`choicegraph.extensions.activitysim` provides the models of ActivitySim's example
model system (MTC) as a choicegraph extension: car ownership, work from home, daily
activity patterns, tour frequency, destination, scheduling, mode choice and the rest.

The extension works like ActivitySim's own list of models. It defines each model in
`models.yaml`: who chooses, where the choice goes and which kind runs it, for the
steps that plain choices can't express (location, scheduling, generation, group
choices). A project owns only its specs, coefficients, preprocessors (each spec's
`prepare:` block, or columns in its own tables) and the list of steps in order:

```yaml
# packages/activitysim/package.yaml in a project
steps:
  - use: activitysim.auto_ownership
    spec: models/auto_ownership.yaml       # the project's spec; coefficients beside it
```

When a model's choosers are only some rows of a table, `models.yaml` says which with
`filter:`, joined to the spec's own filter, and the choices are logged under the
model's own name. That is how ActivitySim's tour mode choice
and at-work subtour mode choice can share one `tour_mode_choice.yaml`, as they share it
in ActivitySim.

`projects/mtc` in the extension is a starter project to copy, on ActivitySim's
prototype_mtc data, and `projects/mwcog` does the same on prototype_mwcog for the
models MTC doesn't run (work from home, transit passes, free parking, telecommute
frequency, and SANDAG ABM3's telecommute status). They are demonstrations and parity checks, not the scope: the extension
covers every model ActivitySim 1.6.0 registers.

## Specs from ActivitySim's

ActivitySim writes most choice models as a sheet: one row per variable, one column per
alternative, and in each cell the name of that alternative's coefficient.
`benchmarks/activitysim/scripts/asim_spec.py` turns such a sheet and its coefficients
into a choicegraph spec and CSV. A row that gives several alternatives coefficients of
their own becomes one `utilities: all:` term, so the sheet's rows stay rows:

```yaml
base: cars0                              # an alternative whose utility was 0
utilities:
  all:
    - p.coef_drivers_2[alt] * (chooser.num_drivers == 2)
    - p.coef_asc[alt]                    # coef_cars1_asc, coef_cars2_asc ... in one parameter
```

The CSV then holds one row per alternative, or per key and alternative
(`coef_asc,cars1`, `ASC_no_auto,eatout/SHARED3FREE|SHARED3PAY`). A row keeps its alternatives' own
coefficients when one of them is used anywhere else in the spec (a nest scale, another
row, a CDAP interaction), because merging it would copy its value. The rest of a row
stays in each alternative's utility, as before. `share_terms.py` makes the same change
to specs already written, keeping the rest of the file as it is; the MTC and MWCOG
specs went through it, and every choice and probability of both projects stayed the
same (to within 1e-14) on seed 1.

## Alternatives tables

Every ActivitySim alternatives file a project uses becomes a table of the same name,
loaded one way: the project lists the files in `project.yaml`, and its input adapter
hands that list to the extension's `read_alternatives`. The files sit with the specs in
`packages/activitysim/models`, as ActivitySim keeps them beside its configs.

```yaml
options:
  alternatives:      # table: file, paths from the project folder
    tdd_alts: packages/activitysim/models/tour_departure_and_duration_alternatives.csv
    mtf_alts: packages/activitysim/models/mandatory_tour_frequency_alternatives.csv
```

The extension's `entities.yaml` declares each table's key and columns. A table takes its
key from the file's column of that name when the file has one (school escorting's `Alt`);
otherwise its rows are numbered from 0 in file order, as ActivitySim numbers `tdd` and
the tour frequency alternatives. Specs choose among a table with
`alternatives_from: tdd_alts`; generation steps read counts with `counts: mtf_alts`, whose
`alt` column holds the spec's labels (work1, work_and_school).

| table | file |
| --- | --- |
| vehicle_types | vehicle_type_data.csv |
| tdd_alts | tour_departure_and_duration_alternatives.csv |
| mtf_alts | mandatory_tour_frequency_alternatives.csv |
| jtf_alts | joint_tour_frequency_alternatives.csv |
| nmtf_alts | non_mandatory_tour_frequency_alternatives.csv |
| subtour_alts | atwork_subtour_frequency_alternatives.csv |
| stop_alts | stop_frequency_alternatives.csv |
| escort_alts | school_escorting_alts.csv |
| jtfc_alts | joint_tour_frequency_composition_alternatives.csv |
| schedule_alts | trip_scheduling_choice_alternatives.csv (every pair of hours out and back within 23; ActivitySim makes these in code) |

## Models

| group | models | status |
| --- | --- | --- |
| plain choices | auto ownership, work from home, telecommute status, telecommute frequency, transit pass subsidy, transit pass ownership, free parking, vehicle type, vehicle allocation, joint tour composition (done on MTC), trip purpose, tour mode, subtour mode, trip mode | auto ownership, work from home, transit pass subsidy and ownership, free parking, telecommute frequency done (free parking also on MTC); telecommute status done on MWCOG (SANDAG ABM3's spec, its 2-3 days a week counted as 2.5; over 3 seeds the share telecommuting by days a week is within 1.8 standard errors of days / 5); vehicle type choice done on MTC (from prototype_mtc_extended, one vehicle at a time by rounds without a timetable); vehicle allocation done on MTC (from prototype_mtc_extended, kind `allocation`); tour mode and at-work subtour mode done on MTC; trip purpose done on MTC (a `probabilities:` table); trip mode done on MTC |
| location | workplace, school, non-mandatory destination, joint destination, subtour destination, trip destination, parking location, park and ride lot, tour origin and destination | workplace and school done (destination models with a sample of 30 zones and the tour mode logsum); joint tour destination, non-mandatory tour destination and subtour destination done on MTC; trip destination done on MTC (stops kind), with trip purpose and destination's further tries (python step `trips.trip_purpose_and_destination`); tour origin and destination done (od kind, from SANDAG's cross-border model, tested on a small project); park and ride lot done (a plain location model through the lot: `od: via: alt` with the `ov.` `vd.` `dv.` `vo.` legs; no example uses it, so it is checked against ActivitySim's own test data; lot capacity done (the mode kind's `pnr:` option reruns lot and tour mode choice for tours at full lots, checked on a small project), and transit skim eligibility (TRANSIT_SKIMS_FOR_ELIGIBILITY) is a zone column the project gives); parking location done (a plain location model through the parking zone, `od: via: alt`; prototype_arc's spec, which its example leaves switched off, is in tests/data/parking_location and matches ActivitySim's probabilities on that example with parking switched on and made-up parking zones: 3,705 trips, largest difference 8.6e-8, `benchmarks/activitysim/results/arc_parking_parity.json`); shadow pricing done for school and workplace location (`location` kind: ctramp, daysim and simulation methods, checked on a small project) |
| generation | mandatory, non-mandatory, joint and subtour frequency, joint frequency with composition, stop frequency, school escorting | generation kind done; mandatory, joint, non-mandatory and at-work subtour frequency and stop frequency done on MTC; joint frequency with composition done (SANDAG ABM3's spec, runs on MTC in place of joint frequency and composition); school escorting's three choices and its escort tours and trips done on MTC (from prototype_mtc_extended) |
| scheduling | mandatory, non-mandatory, joint and subtour scheduling, probabilistic tour scheduling, trip scheduling, trip scheduling choice, trip departure | round runner done; mandatory tour scheduling done on MTC (work then school step); joint, non-mandatory and subtour scheduling done on MTC; trip scheduling done on MTC (departures kind); trip scheduling choice and trip departure done (ARC's specs, run on MTC in place of trip scheduling; leg_departures kind); probabilistic tour scheduling done (start_end kind, from SANDAG's cross-border model, tested on a small project) |
| group choices | daily activity pattern (CDAP), joint tour participation | CDAP done on MTC (cdap kind); joint tour participation done on MTC (participation kind) |
| accessibility | zone accessibility, disaggregate accessibility | zone accessibility done (accessibility kind); disaggregate accessibility done on MTC (from prototype_mtc_extended, python step `disaggregate.accessibility`) |

## Coverage of ActivitySim 1.6.0

Every step ActivitySim 1.6.0 registers, and where it is here. "Full parity" means the
40-seed comparison of the starter MTC project with ActivitySim on every model (see the
project's README and `benchmarks/activitysim/results/mtc_full_parity.json`).

| ActivitySim step | Here | Checked against ActivitySim |
| --- | --- | --- |
| input_checker | the project's `inputs.py` and entity checks | not compared |
| initialize_landuse, initialize_households | `inputs.py` and derived columns in the project's entities | every column on MTC and MWCOG |
| compute_accessibility | `accessibility` (accessibility kind) | all 10 columns on MTC |
| initialize_proto_population, compute_disaggregate_accessibility | python step `disaggregate.accessibility` | MTC (prototype_mtc_extended) |
| school_location, workplace_location | `school_location`, `workplace_location` (location kind, shadow pricing) | full parity |
| work_from_home, transit_pass_subsidy, transit_pass_ownership, telecommute_frequency | plain models | MWCOG, 5 seeds |
| telecommute_status | plain model | MWCOG with SANDAG ABM3's spec, 3 seeds |
| auto_ownership_simulate, free_parking | `auto_ownership`, `free_parking` | full parity; also MWCOG |
| vehicle_type_choice, vehicle_allocation | plain and allocation kind | full parity (allocation through tour mode) |
| cdap_simulate | `cdap` (cdap kind) | full parity |
| mandatory_tour_frequency, mandatory_tour_scheduling | generation kind, round runner | full parity |
| school_escorting | three plain models and `escorting.*` python steps | full parity |
| joint_tour_frequency, joint_tour_composition, joint_tour_participation | generation, plain, participation kind | full parity |
| joint_tour_frequency_composition | generation kind with `slots:` | utilities to 1e-12 and same tours on MTC with SANDAG ABM3's spec, 3 seeds |
| joint_tour_destination, joint_tour_scheduling | plain models | full parity |
| non_mandatory_tour_frequency, non_mandatory_tour_destination, non_mandatory_tour_scheduling | generation kind, plain models | full parity |
| tour_mode_choice_simulate | `tour_mode_choice` (mode kind) | full parity |
| park_and_ride_lot_choice | plain model through the lot; lot capacity in the mode kind | ActivitySim's unit test data only |
| atwork_subtour_frequency, _destination, _scheduling, _mode_choice | generation kind, plain models | full parity |
| stop_frequency | generation kind | full parity |
| trip_purpose, trip_destination, trip_purpose_and_destination | plain, stops kind, python step `trips.trip_purpose_and_destination` | full parity (no trip fails on MTC, so the retries ran only in tests) |
| trip_scheduling | departures kind | full parity |
| trip_scheduling_choice, trip_departure_choice | plain, leg_departures kind | same utilities to 3e-14 on MTC with ARC's specs |
| trip_mode_choice | plain model | full parity |
| parking_location | plain model through the parking zone | probabilities on prototype_arc to 8.6e-8 |
| tour_od_choice, tour_scheduling_probabilistic, initialize_tours | od and start_end kinds; the project makes the tours | small project only |
| summarize | the core's `summaries.yaml`, and `summaries.*` python for distances, ratios and quantiles | ActivitySim's own expressions on the same MTC trips: all 24 outputs identical |
| write_trip_matrices | the core's `od_matrices` step and python step `matrices.write_trip_matrices` | ActivitySim's own preprocessor expressions on the same MTC trips: all 115 matrices identical |

### Gaps

- MTC's summaries have prototype_mtc's names and numbers, in choicegraph's layout: one
  row a cell, not a column a mode or purpose, and bins as `lo` and `hi`. The trip
  preprocessor's times and costs are not ported, since no output reads them.
- write_trip_matrices counts each trip by its chooser's weight rather than
  dividing by the households' sample_rate, and does not move a drive trip's ends
  to its parking zone (ActivitySim does when parking location ran; a project can
  give od_matrices its own origin and destination columns).
- The cross-border models have not run against ActivitySim's cross-border example,
  which needs SANDAG's own extension code, and no cross-border project ships here.
- Park and ride is checked only on ActivitySim's unit test data; no example uses it.
- Parking location: no example ships parking data. A trip with no parking zone
  available stops the run, where ActivitySim gives it -1.
- Shadow pricing: saved prices (LOAD_SAVED_SHADOW_PRICES) and SCALE_SIZE_TABLE are
  not supported. The ctramp method assumes the size term is log(1 + target) with a
  coefficient of 1.
- Value of time is drawn by a template, not ActivitySim's random draw.
- Disaggregate accessibility has no uniform-zone or k-means sampling of origins.
- ActivitySim's CREATE_TABLES settings are replaced by templates.
- SANDAG's joint tour frequency with composition spec and the CDAP joint term read a
  shopping accessibility that is 0 here.
- ARC's trip timing ignores escort trips.
- School escorting differs on purpose: tour duration is recomputed, an escortee
  dropped off only on the way back starts at school, and a trip's num_escortees is a
  true count (ActivitySim gives 1 to every trip).
- Transit skim eligibility (TRANSIT_SKIMS_FOR_ELIGIBILITY) is a zone column the
  project gives.
- The starter MTC project uses prototype_mtc's specs, so mode choice costs a mile
  (costPerMile) rather than the allocated vehicle's operating cost, and it leaves out
  prototype_mtc_extended's re-estimated non-mandatory scheduling and size terms.
- Full parity over 40 seeds leaves seven cells over 3 standard errors (about 1
  expected), all small: shared ride 3+, TNC and walk trip shares, non-mandatory tours
  by shared ride 3+ and with no stops, eating out stops on school tours and one school
  zone share. The part-time worker gap seen over 10 seeds was chance: CDAP
  probabilities match ActivitySim's to 5e-8.
- A destination model's `cap_at_available: true` draws as ActivitySim does, which is
  no more often than the zones with size. With few such zones, such as two high
  schools, the few draws move the result: MTC's mean distance to high school is 0.94
  miles sampled and 0.965 choosing among every zone, in both.
- Trip scheduling ports only the `choose_most_initial` departure mode, not
  `drop_and_cleanup`, the stop duration and relative modes or logic version 2.

## Location models

A location model needs no kind of its own: it is a destination model in the
project's spec, which the core already runs. The extension's definition says who
chooses and which link the choice sets (`link: work_zone`); the project's spec gives
the rest:

```yaml
model: workplace_location
unit: persons
filter: chooser.is_worker
alternatives_from: zones
od: {orig: chooser.home_zone_id, period: MD}
logsums: {tour_mode_choice: tour_mode_choice.yaml}
sample: {size: 30, spec: workplace_location_sample.yaml}   # SAMPLE_SIZE, SAMPLE_SPEC
prepare:
  derived:                                     # the tour columns the mode logsum reads
    tour_purpose: "'work'"
    out_period: "'AM'"
    # ...
utilities:
  zone:
    - p.dist_0_1 * clip(od.DIST, 0, 1)
    # ... the other distance terms
    - log(1 + p.size_RETEMPN[chooser.income_segment] * dest.RETEMPN + ...)
    - p.mode_logsum * logsum.tour_mode_choice
```

The size term's weights by segment (ActivitySim's
`destination_choice_size_terms.csv`) are rows of the coefficients file, indexed by
the segment. The mode logsum is the project's tour mode spec, evaluated for each
chooser and zone; the `prepare:` block supplies the tour columns it reads, as
ActivitySim's nontour preprocessor does. Each chooser draws 30 zones from the
sample spec (the same utility without the logsum, ActivitySim's `SAMPLE_SPEC`) and
chooses among them, with ActivitySim's correction for sampling (see
[sampling alternatives](../models/spec.md#sampling-alternatives)).

School and workplace location use the `location` kind, which adds ActivitySim's
shadow pricing when the step asks for it (see [location](#location) under Kinds).
The spec says what each zone should attract, per segment:

```yaml
shadow_price:
  segment: chooser.school_segment
  target: >
    where(chooser.school_segment == 3, dest.COLLFTE + dest.COLLPTE,
          where(chooser.school_segment == 2, dest.HSENROLL, dest.AGE0519))
```

and the step turns it on: `with: {shadow_pricing: {method: simulation}}`. Without
`with:` the step is a plain destination choice, as in both prototype examples.

Park and ride lot choice is a location model too, with the lot as the zone the tour
passes through. `via: alt` makes each zone the via zone, and the `ov.` `vd.` `dv.`
`vo.` legs go from the origin to the lot and on to the destination, and back
(ActivitySim's `olt_skims`, `ldt_skims`, `dlt_skims` and `lot_skims`):

```yaml
model: park_and_ride_lot_choice
unit: tours
filter: chooser.pnr_eligible            # CHOOSER_FILTER_EXPR, or as here the destination's
prepare:                                # LANDUSE_COL_FOR_PNR_ELIGIBLE_DEST column
  derived:
    pnr_eligible: destination.pnr_eligible
alternatives_from: zones
od: {orig: chooser.origin, dest: chooser.destination, via: alt,
     period: chooser.out_period, back_period: chooser.in_period}
utilities:
  zone:
    - p.drive * (ov.DRIVE_TIME + vo.DRIVE_TIME)
    - p.transit * (vd.TRANSIT_TIME + dv.TRANSIT_TIME)
availability:
  zone: alt.pnr_spaces > 0              # LANDUSE_PNR_SPACES_COLUMN
```

The choice sets the tour's `pnr_zone` link. A tour mode spec reads the same legs
through the chosen lot with `via: chooser.pnr_zone` in its `od` block, and makes the
park and ride modes unavailable to a tour with no lot (`chooser.pnr_zone > 0`).

Lots have capacity when the tour mode step says so (ActivitySim's
ITERATE_WITH_TOUR_MODE_CHOICE). The tours choose a mode; each lot counts the tours
that chose a park and ride mode through it, and a lot is full once that count reaches
`tolerance` of its spaces (times `sample_rate`, rounded up). At each lot over its
spaces, as many tours as it is over give up the lot, latest start first
(`resample: latest`), or each with chance (count - spaces) / count
(`resample: random`). They choose a lot again with the zones column `full` set to 1 at
full lots, then a mode again, up to `max_iterations` mode choices in all. When every
lot is full they get no lot. The lot reruns are logged as
`park_and_ride_lot_choice_1`, `_2` and so on.

```yaml
- use: activitysim.tour_mode_choice
  spec: models/tour_mode_choice.yaml
  with:
    pnr: {modes: [DRIVE_TRN_PNR], spaces: pnr_spaces, full: pnr_lot_full,
          resample: latest, max_iterations: 5, tolerance: 0.95, sample_rate: 1.0}
```

The project gives `full` as a zones column that is 0 (a formula, `pnr_lot_full: 0`),
and the lot spec makes a full lot unavailable (`alt.pnr_lot_full == 0`) or costly.

Parking location choice is another location model through a via zone: each drive trip
picks the zone it parks in, between its origin and its destination. ActivitySim's
segments become coefficients keyed by the segment column, and its `op_skims` and
`pd_skims` become the `ov.` and `vd.` legs (prototype_arc's spec, in full, is
tests/data/parking_location):

```yaml
model: parking_location_choice
unit: trips
filter: chooser.is_park_eligible            # CHOOSER_FILTER_COLUMN_NAME
alternatives_from: zones
od: {orig: chooser.origin, dest: chooser.destination, via: alt, period: MD}
prepare:
  derived:
    is_park_eligible: destination.areatype == 1 and destination.PARKTOT > 0 and is_drive
    parking_segment: >
      where(tour.tour_category == 'mandatory',
        where(person.free_parking_at_work, 'mandatory_free', 'mandatory_pay'), 'nonmandatory')
utilities:
  zone:
    - p.dist_to_park[chooser.parking_segment] * ov.SOV_FREE_DISTANCE
    - p.dist_from_park[chooser.parking_segment] * vd.SOV_FREE_DISTANCE
    - p.park_at_destination[chooser.parking_segment] * (alt.zone_id == chooser.destination)
availability:
  zone: alt.PARKING_ZONE == 1               # ALTERNATIVE_FILTER_COLUMN_NAME
```

The choice sets the trip's `parking_zone` link; other trips have none (ActivitySim's
-1). A trip with no parking zone open to it stops the run with an error, where
ActivitySim would give it -1.

## Disaggregate accessibility

ActivitySim's disaggregate accessibility (initialize_proto_population,
compute_disaggregate_accessibility and the merge onto the population) is the python step
`disaggregate.accessibility`. It copies a made-up population into each origin zone, runs
the project's own location steps on it for their logsums, with nothing chosen, and
averages them onto the households. Its settings, ActivitySim's
`disaggregate_accessibility.yaml`, go under `with:`:

```yaml
  - python: disaggregate.accessibility
    skims: [DIST]
    reads: [zones, households]
    writes: [households.workplace_location_accessibility, households.school_location_accessibility]
    with:
      templates:                       # FROM_TEMPLATES: one row per made-up household, person and tour
        households: models/proto_households.csv
        persons: models/proto_persons.csv
        tours: models/proto_tours.csv
      origins: {link: households.home_zone, size: 5000, weight: TOTPOP}   # ORIGIN_SAMPLE_SIZE, ORIGIN_WEIGHTING_COLUMN
      destinations: 0.5                                                  # DESTINATION_SAMPLE_SIZE
      columns:                         # households column: the step whose logsums it averages
        workplace_location_accessibility: {step: workplace_location}
        shopping_accessibility: {step: non_mandatory_tour_destination, where: {tour_type: shopping}}
      merge_on: [auto_ownership_input, income_segment]                   # MERGE_ON by, besides the zone
      nearest: {skim: DIST, period: MD}                                  # NEAREST_METHOD skims
```

- **Templates:** written in the project's own columns. A column named after a link
  (a person's `household`, a tour's `person`) holds the template key it points to.
  Columns a template leaves out start empty, and entities.yaml works out the derived
  ones, as ActivitySim's annotate steps do. ActivitySim's other way, `CREATE_TABLES`
  with `VARIABLES` and `mapped_fields`, is written out as templates instead.
- **Origins:** every zone with weight above 0, or a weighted draw of `size` of them.
  ActivitySim's other origin methods (uniform per TAZ, k-means) are not ported.
- **Destinations:** the location steps' sample size for this run: 0 for every zone,
  a share below 1 of the zones, or a number. Shadow pricing is off, as in ActivitySim.
- **Merge:** each made-up household's value is the mean over its choosers. Each
  household of the project then takes the mean over the made-up persons in its nearest
  origin zone whose households match it on `merge_on`, or stays empty with no match.
  The households must declare the columns.

The MTC project runs it after zone accessibility with prototype_mtc_extended's templates
(24 households, every origin zone). Its made-up households take the middle draw of the
value of time (`vot_draw` 0), where ActivitySim draws one each. With ActivitySim's
draws put in, and every destination scored, the logsums of all 600 made-up households
matched ActivitySim 1.6.0's to 1e-7 for work, shopping and other discretionary tours,
after taking prototype_mtc_extended's 10% off employment for external workers (the MTC
project keeps prototype_mtc's full employment). Given the same made-up logsums, the
values merged onto all 5,000 households matched ActivitySim's to 1e-14, the 164 left
empty included. No MTC model reads the columns yet; SANDAG ABM3's specs do.

## Vehicles

`vehicles.initialize_vehicles` is a python step that runs after auto ownership. It
makes one `vehicles` row for each car a household owns, numbered 1..n by
`vehicle_num` and linked by `vehicles.household`. `activitysim.vehicle_type_choice`
then picks among the project's `vehicle_types` table, one vehicle number per round
(`sequence: {rounds: vehicle_num, keep: [...]}`). Each round's choice is written to
the vehicles row, so household counts such as `count(vehicles, body_type == 'Van')`
see the vehicles picked in earlier rounds, as ActivitySim's preprocessor does. Over 10
runs of 5,000 MTC households, the body, fuel and age shares and the mean age and
operating cost all match ActivitySim within 2 standard errors
(`benchmarks/activitysim/scripts/mtc_vehicle_parity.py`).

`activitysim.vehicle_allocation` (kind `allocation`) then picks, for each tour, which of
its household's vehicles it uses, or `non_hh_veh` for one from outside the household. It
runs once for each occupancy level in the step's `with: {levels: [1, 2, 3.5]}`, and
writes the chosen vehicle's type (`Car_3_Gas`) to the tours column `vehicle_occup_1`,
`vehicle_occup_2` or `vehicle_occup_3_5`. The MTC spec reads each vehicle's body, fuel,
age and range from households columns that sum over the vehicles by `vehicle_num`
(`body_type_1 ... Range_4`), the way ActivitySim's preprocessor pivots them. On
ActivitySim's own tours and vehicles over 4 seeds, the chosen types, grouped by body,
fuel and age band, match what our probabilities expect at every level (the largest gap is
2.1 standard errors among the cells with variance over 5). In our own runs about 53.5% of
tours borrow a vehicle at each level, against ActivitySim's 53.8%, and the body and fuel
shares differ no more than ActivitySim's own seeds differ from each other. ActivitySim's
extended tour mode choice reads these columns; our MTC tour mode spec doesn't yet.

## School escorting

ActivitySim's school escorting picks, for each household with children to take to
school, who takes which child and how, three times: on the way there
(`activitysim.school_escorting_outbound`), on the way back
(`activitysim.school_escorting_inbound`), and on the way there again knowing the way
back (`activitysim.school_escorting_outbound_cond`). A python step,
`escorting.participants`, runs first and links each household to its children to escort
(`child1` to `child3`: students under 16 with a mandatory day, youngest first) and to the
adults who could take them (`chauf1`, `chauf2`), as ActivitySim's
determine_escorting_participants ranks them. Each choice is an `escort_alts` row
(ActivitySim's school_escorting_alts.csv: which bundle each child is in and which
chauffeur takes each bundle, 1 or 2 for ride share, 3 or 4 for a pure escort tour),
linked as `households.escort_outbound`, `escort_inbound` and `escort_outbound_cond`.
Later stages read earlier choices through those links (`escort_outbound.chauf1`).

The MTC specs come from `benchmarks/activitysim/scripts/asim_school_escorting.py`, which
turns ActivitySim's preprocessor into each spec's `prepare:` block. It reproduces two
things ActivitySim does by accident: child 1's school start hour is an 8-bit number in
ActivitySim, so the hour times 60 wraps around past 127, and `chauf % 2 == 0` also counts
0 (no chauffeur) as a pure escort. On ActivitySim's own choosers over 4 seeds, every
prepare column matches ActivitySim's preprocessor and every probability matches
ActivitySim's utilities to within 1e-7. In our own runs about 212 of 437 households
choose to escort on seed 1, against ActivitySim's 201 of 429.

Five python steps in `escorting` then build what ActivitySim builds from these choices
(its school_escort_tours_trips.py):

- `escorting.tours` (after `school_escorting_outbound_cond`, `with: {order: ...}` names the
  persons column that orders the children in a bundle, `time_home_to_school` on MTC) makes
  an `escort_bundles` row per bundle, adds a pure escort tour for each pure escort bundle,
  tags the chauffeur's and children's tours (`school_esc_outbound`, `school_esc_inbound`,
  `num_escortees`), moves their start or end to the school times and marks the persons'
  time windows.
- `escorting.number_tours` (after `non_mandatory_tour_frequency`) numbers every person's
  tours again in creation order, as ActivitySim's recompute_tour_count_statistics does.
- `escorting.trips` (after `stop_frequency`) replaces the generated trips on each escorted
  half tour with the bundle's drop-off or pick-up trips (`trips.school_escort`,
  `escort_participants`, `num_escortees`, linked to the bundle) and sets the tours'
  `stop_frequency` again.
- `escorting.tour_modes` (after `tour_mode_choice`) and `escorting.trip_modes` (after
  `trip_mode_choice`) give escorted children their chauffeur's tour and trip mode.

`stop_frequency` sets `school_escort` false on the trips it makes, and trip purpose,
destination and scheduling skip escort trips. The MTC specs take prototype_mtc_extended's
escort terms: pure escort tours skip non-mandatory destination choice and keep their
fixed time in scheduling, escorted half tours get no stops, and drive alone (and shared
ride 2) are not available with one (two) or more children in the car.

As in ActivitySim, a pure escort pick-up tour's way out goes from home to the last school
while its pick-ups start at the first school, so the chauffeur's trips do not join up
there. Three things differ on purpose: an escorted tour's duration is worked out again
from its new start and end, a child escorted only home starts that trip at school (not
at the chauffeur's last stop), and a trip's `num_escortees` counts the children in the
car (ActivitySim gives every trip 1, so drive alone is never available on its trips).

## Scheduling

`activitysim.mandatory_tour_scheduling` picks each mandatory tour's start and end hour
from the `tdd_alts` table (ActivitySim's tour_departure_and_duration_alternatives.csv,
which the MTC inputs load), on the persons' time windows. ActivitySim segments the
model by purpose, so the MTC project uses it twice, a work spec and then a school
spec. The school step continues the work step's windows and tour order, so a
work_and_school person's school tour starts after the work tour ends, as in ActivitySim.
Each spec's `prepare:` block gives the tour the person's columns and what the tour mode
logsum reads; `logsum_inputs` evaluates that logsum once per pair of periods.
`tdd_alts` holds the periods and the logsum's durations by purpose as derived columns.
Over 4 seeds on the full MTC sample, start, end and duration shares by purpose were
within noise of ActivitySim 1.6.0 (77 cells, 4 over 2 se, none over 3).

## Cross-border tours

SANDAG's cross-border model (ActivitySim's prototype_sandag_xborder, last shipped with
ActivitySim 1.2) starts from tours, not households: each tour gets its start and end,
then its origin, a port of entry, together with its destination. Two models do this.

`activitysim.tour_scheduling_probabilistic` draws each tour's start and end from a table
of observed shares (ActivitySim's tour_scheduling_probs.csv, one row per purpose_id and
one column per `<start>_<end>`). The project's spec is that file, unchanged, as a
`probabilities:` spec; the [start_end kind](#start_end) sets the tours' start, end and
duration.

```yaml
model: tour_scheduling_probabilistic
unit: tours
probabilities: {table: tour_scheduling_probs.csv, match: [purpose_id]}   # PROBS_JOIN_COLS
```

`activitysim.tour_od_choice` chooses each tour's origin and destination together. The
project's spec is a destination model from the origin in a chooser column, written as
any other location model (`orig.x` reads the origin zone, such as its port of entry
number or the population it reaches in Mexico); the [od kind](#od) runs it from every
origin and the tour chooses among all the pairs. The project marks the origins with a
zones column, its version of `ORIG_FILTER: original_MAZ > 0`, and its own package
declares the tours link `origin` (`tours: {links: {origin: {to: zones}}}`), which the
household models leave out because they start every tour from home:

```yaml
model: tour_od_choice
unit: tours
alternatives_from: zones
od: {orig: chooser.origin, period: AM}
logsums: {tour_mode_choice: tour_mode_choice.yaml}
sample: {size: 30, spec: tour_od_choice_sample.yaml}   # SAMPLE_SIZE, SAMPLE_SPEC
utilities:
  zone:
    - log(1 + dest.size_term)
    - orig.colonia_pop_accessibility
    - p.otay_mesa[chooser.is_mandatory] * (orig.poe_id == 1)
    # ...
    - p.mode_logsum * logsum.tour_mode_choice
```

```yaml
- use: activitysim.tour_od_choice          # the project's step list
  spec: models/tour_od_choice.yaml
  with: {origins: is_port_of_entry, home: home_zone}
```

Neither has run against ActivitySim's own cross-border example, which needs SANDAG's
extension code; both are checked on a small project (the pairs' shares against the
logit worked out by hand, the start and end shares against the table).

## Joint tours

`activitysim.joint_tour_frequency` lets each household with two or more travel-active
members choose its fully joint tours, after mandatory scheduling. Its tours belong to
the household's point person (ActivitySim takes PNUM 1, which the MTC project declares
as `households.point_person`). The spec reads how long members are free together, as
ActivitySim's hh_time_window_overlap gives it, from a prepare function the extension
supplies:

```yaml
prepare:
  python: windows.household_overlaps
  adds: [time_window_overlap_adult, time_window_overlap_child, time_window_overlap_adult_child]
```

A member is free in an hour unless it lies strictly inside one of their tours, over the
hours of `tdd_alts`. For each pair of members the overlap is the longest run of hours
both are free, and the household takes the longest among adult pairs, child pairs and
adult-child pairs (0 with no such pair). It reads `persons.adult`. The members-by-pattern
counts (`cdap_home_full_max3` and the rest) are household formulas in the MTC project.
Over 4 seeds on the full MTC sample, the choice shares were within noise of ActivitySim
1.6.0 (largest gap 1.5 se, on 1_Eat).

`activitysim.joint_tour_composition` then picks each joint tour's party: adults,
children or mixed (`tours.composition`). Its spec names `windows.tour_overlaps`, the
same overlaps for the household of the tour's person. ActivitySim's spec compares
`tour_type` with `'eat'` and `'disc'`, which never match its purposes (`eatout`,
`othdiscr`); the MTC spec keeps those terms as written, so it runs as ActivitySim does.
Over 4 seeds the shares were within noise (454 and 421 joint tours; largest gap 1.1 se).

`activitysim.joint_tour_frequency_composition` does both at once, as SANDAG ABM3 does:
each household chooses its joint tours and their parties in one choice among the 150
alternatives of `jtfc_alts`. Each alternative lists up to two tours, one slot each: a
purpose code (`purpose1`, `purpose2`) and a party code (`party1`, `party2`). The MTC
project carries SANDAG's spec, coefficients and alternatives; to run it, put its step in
place of the two above (package.yaml shows how). There is no alternative without a tour,
since SANDAG's households choose only when CDAP gave them a joint tour
(`has_joint_tour`, from CDAP's joint tour option, see cdap below); the MTC step, which
runs CDAP without that option, uses `participates_in_jtf_model` instead.
`shopping_accessibility` and `othdiscr_accessibility` come from disaggregate
accessibility. The MTC households now carry them (see Disaggregate accessibility), but
the spec still sets them to 0, as it was when checked against ActivitySim. A few of SANDAG's
terms read a column other than their name says (the spec's header lists them); they are
kept as written. On 2,000 MTC households over 3 seeds, the utilities matched those
ActivitySim 1.6.0 works out from SANDAG's files to 1e-12, and the tours made from the
choices matched ActivitySim's create_joint_tours row for row.

`activitysim.joint_tour_participation` decides who goes, with the `participation` kind.
Each member of the household of the tour's person is a candidate (adults only or children
only rule the others out), as a `tour_participants` row keyed `tour_id * 100 + PNUM`,
linked to its tour and person. The project's spec has unit `tour_participants` and names
`windows.participant_overlaps`, each candidate's longest overlap with the rest of their
household by kind. A tour's draw stands once its party fits: two or more people, and for
a mixed tour at least one adult and one child. The other tours draw again, from the same
probabilities, up to `max_iterations` times:

```yaml
- use: activitysim.joint_tour_participation
  spec: models/joint_tour_participation.yaml
```

Afterwards the rows are the participants (`participant_num` 1.. within each tour), the
tour's person is participant 1, `tours.number_of_participants` counts them and
`tours.participants` links the tour to them. Generation sets `number_of_participants: 1`
on mandatory tours. Over 4 seeds, parties averaged 2.47 people here and 2.41 in
ActivitySim; for each household size the mixed tours took the same number of people.

`activitysim.joint_tour_destination` then picks each joint tour's destination zone and
sets `tours.destination`. ActivitySim runs its non-mandatory destination spec here, one
segment per tour type, so the MTC spec indexes the distance and size coefficients by
`chooser.tour_type` (`non_mandatory_tour_destination.csv`) and draws 30 zones from
`non_mandatory_tour_destination_sample.yaml`. ActivitySim's mode choice logsum sees only
the tour person's columns, not the tour, so it is worked out for a tour that is not
joint, has one participant, leaves and returns in the midday period and lasts no time;
the spec fixes the last two with `logsum_inputs`. Over 4 seeds the mean distance from
home was 0.93 miles here and 0.90 in ActivitySim (0.9 se), within noise for every tour
type.

`activitysim.joint_tour_scheduling` then picks each joint tour's start and end hour. Its
`sequence:` block runs tour 1 of every household before tour 2 (`previous_by: household`,
a prepare: column from the tour's person) and names `participants` as the timetable, so a
tour sees the union of its participants' windows, which mandatory scheduling filled, and
its choice fills each of them. As in ActivitySim there is no mode choice logsum here.
Over 4 seeds the mean start was 12.3 here and 12.4 in ActivitySim and the mean duration
2.56 hours and 2.49 hours, both within noise.

`activitysim.non_mandatory_tour_frequency` then gives each person who goes out that day
(cdap M or N) their non-mandatory tours. The spec chooses among the 96 alternatives of
`nmtf_alts` (ActivitySim's alternatives file, loaded as a table), with every coefficient
indexed by `chooser.ptype` in place of ActivitySim's eight segment files, and the step's
`extend:` adds ActivitySim's extra escort and other tours. `max_window` comes from
`windows.person_windows`: the person's longest run of free hours, counting the joint
tours they go on. Over 4 seeds the share of choosers with a non-mandatory tour was 48.3%
here and 47.6% in ActivitySim (about 2 se), and tours per chooser 0.669 and 0.658; the
spec, coefficients, chooser columns and windows match ActivitySim's, so the full parity run
at the end rechecks it.

`activitysim.non_mandatory_tour_destination` then picks each non-mandatory tour's
destination zone with the same spec, coefficients, sample and `logsum_inputs` as the
joint tour destination step, filtered to `chooser.tour_category == 'non_mandatory'`.
Over 4 seeds the mean distance from home was 0.927 miles here and 0.922 in ActivitySim
(1.1 se), every tour type within noise, and 7.6% and 7.7% of tours stayed in the home
zone.

`activitysim.non_mandatory_tour_scheduling` then picks each non-mandatory tour's start and
end hour. Its `sequence:` block runs each person's first tour before their second on the
person's own windows, which mandatory and joint scheduling filled, and `tt.remaining`
gives ActivitySim's remaining unscheduled hours. As in ActivitySim there is no mode choice
logsum here. Over 4 seeds the mean start was 12.82 here and 12.77 in ActivitySim (1.4 se)
and the mean duration 2.80 hours in both, every tour type within noise.

`activitysim.tour_mode_choice` then picks each tour's main mode with the nested logit in
`tour_mode_choice.yaml`, the spec the location and scheduling models already read for
their logsums. For the step itself the spec's `prepare:` block adds the tour's columns:
its purpose, its out and in skim periods from the scheduled hours, and the flags and
person columns of ActivitySim's preprocessor. Given ActivitySim's own tours (destination,
hours, person and household columns), the logsum here matched ActivitySim's
`mode_choice_logsum` to within 1e-6 on all 36,297 tours of 4 seeds, and ActivitySim's
chosen modes were within noise of the probabilities here (chi-square p = 0.29).

`activitysim.atwork_subtour_frequency` picks each work tour's at-work subtours among the
six alternatives of `atwork_subtour_frequency_alternatives.csv` and makes the eat,
business and maint tours, each linked to its work tour (`parent_tour`) and its person and
numbered within the work tour as ActivitySim numbers them. The spec's `prepare:` block
reads the person's tour counts, the joint tours the person goes on by purpose
(`num_joint_discr` and `num_joint_maint_shop_eat` in the region's persons columns) and
the home zone's retail accessibility, as ActivitySim's persons_merged gives it. Over 4
seeds and about 14,000 work tours, every alternative's share was within noise of
ActivitySim's (no subtours 80.4% here and 80.3% there, one eat subtour 15.7% and 16.0%,
all |z| < 1.2).

`activitysim.atwork_subtour_destination` then picks each subtour's zone from the
person's workplace with `atwork_subtour_destination.yaml`: distance, the atwork size term
(0.742 RETEMPN + 0.258 HEREMPN) and the tour mode logsum, among 30 zones drawn from the
sample spec. As in ActivitySim, the logsum's choosers carry the person's columns and the
atwork purpose but no parent tour. Over 4 seeds the mean distance from the workplace was
0.70 miles here and 0.71 in ActivitySim (1.4 se), with 11.9% and 11.2% in the workplace
zone.

`activitysim.atwork_subtour_scheduling` gives each subtour its start and end hours with
`sequence: {rounds: tour_num, timetable: parent_tour, inside: [start, end]}`: only the
parent work tour's hours are free, so the first subtour fits inside the work tour and the
second around the first. Its `prepare:` block reads the off-peak auto time from the
workplace to the subtour's destination and back. Over 4 seeds no subtour fell outside its
work tour, and the mean start was 11.75 here and 11.71 in ActivitySim (0.8 se), with mean
duration 0.83 and 0.81 hours.

`activitysim.atwork_subtour_mode_choice` runs the project's `tour_mode_choice.yaml`
again, with the extension's filter `chooser.tour_category == 'atwork'`, while
`activitysim.tour_mode_choice` keeps the other tours. The spec's `prepare:` block sets
the atwork purpose, the workplace as origin and the parent tour's mode for subtours. On
ActivitySim's own subtours over 4 seeds, the mode logsum matched ActivitySim's within
3.3e-7 on all 2,772. In full runs walk took 83.7% of subtours in both, and the other
mode shares differed by noise (chi-square 9.7 on 10 degrees of freedom).

## Stops and trips

`activitysim.stop_frequency` picks how many stops each tour makes out and back (16
alternatives, up to 3 each way) and makes the `trips` table: one trip per stop and one
more in each direction, numbered within the direction (`trip_num`, `trip_count`), each
linked to its tour and person. Until trip destination picks the stops, an outbound trip
runs from the tour's origin to its destination and an inbound trip the other way.
ActivitySim keeps one spec and coefficient file per primary purpose; the MTC project has
one `stop_frequency.yaml` whose coefficients are indexed by `chooser.primary_purpose`,
written by `benchmarks/activitysim/scripts/asim_segments.py` from the ten converted
specs. Its probabilities match the ten specs' within 1e-15. `primary_purpose` is a tours
column in the MTC package (univ for a university student's school tour, atwork for a
subtour), so the trip models can read it too.

ActivitySim's preprocessor counts the household's shopping and maintenance tours but looks
the count up by the tour's person id, not its household id, so most tours read another
household's count or 0. The MTC project counts the tour's own household. On ActivitySim's
own tours over 4 seeds, the spec with ActivitySim's lookup predicts ActivitySim's choices
within noise (chi-square 19.5 on 15 degrees of freedom), and with the household's own
count it expects 0.6 points more tours without stops (75.4% against 74.8%).

`activitysim.trip_purpose` gives each stop its purpose. As in ActivitySim, the last trip
of each direction has no choice to make: stop frequency gives it the tour's
`primary_purpose` on the way out and `return_purpose` on the way back (home, or work for
an at-work subtour; the stop frequency spec's `prepare:` names it). The other trips draw
from ActivitySim's `trip_purpose_probs.csv`, unchanged, as a
[probability table](../models/spec.md#probability-tables) matched on the tour's primary
purpose, the direction, the person type and the tour's start hour. On ActivitySim's own
15,519 intermediate trips over 4 seeds, the table predicts ActivitySim's purposes within
noise (chi-square 1.4 on 7 degrees of freedom), and every last trip gets ActivitySim's
rule.

`activitysim.trip_destination` picks each stop's zone with the
[stops kind](#stops): one trip number at a time, so each stop starts where the one before
it ended. The MTC spec is ActivitySim's `trip_destination.csv` with one coefficient
segment per primary purpose: the detour's distance, the trip purpose's size term and the
trip mode logsums of both legs (origin to stop, stop to the half tour's end), among 30
zones drawn from the sample spec. Both logsums use `trip_mode_choice.yaml`, the trip mode
spec, under two names; the second sets the trip's origin to each zone with
`logsum_inputs:`. The trip columns the two specs share (the tour's mode, the person's
value of time, the half tour's end, the origin's density) are in the MTC package's
`entities.yaml`. ActivitySim's spec swaps the work coefficients of its two distance rows
and reads stop-to-home distance on different legs in the sample and main specs; the MTC
spec keeps both as they are.

On ActivitySim's own 15,519 stops over 4 seeds, with ActivitySim's origins, the trip mode
logsums and the sample probabilities match ActivitySim's saved sample within float32
rounding, and given ActivitySim's drawn zones the spec predicts its choices within noise
(chi-square 15.1 on 24 degrees of freedom, seed 1). The stops of our own runs land in the
same zones as ActivitySim's (chi-square 7.7 on 12 degrees of freedom by zone, 49.8 on 58
by purpose and zone). Neither run has a failed stop on MTC, so the next step,
`trips.trip_purpose_and_destination`, has nothing to do there. Where a stop does fail, it
gives the stop's leg (the trips of the same tour and direction) another try, as
ActivitySim's trip_purpose_and_destination does: the purposes again with the project's
`trip_purpose` step, then the zones with its `trip_destination` step, up to
`max_iterations` times (5 on MTC), each try with random numbers of its own and logged
as `trip_purpose.retry1`, `trip_destination.retry1` and so on. What still fails after the
last try is dropped as ActivitySim's cleanup_failed_trips drops it: the rest of the leg is
numbered again, and each trip but the first out starts where the trip before it in the
tour ended.

```yaml
- python: trips.trip_purpose_and_destination
  reads: [trips, log]
  writes: [trips, log]
  with: {purpose: trip_purpose, destination: trip_destination, max_iterations: 5}
```

`activitysim.trip_scheduling` picks the hour each trip leaves with the
[departures kind](#departures). The first trip out leaves when the tour starts, the last
trip back when it ends, and an at-work subtour's trips at its own start and end. The other
trips draw from ActivitySim's `trip_scheduling_probs.csv`, unchanged, as a
[probability table](../models/spec.md#probability-tables) matched on the primary purpose,
the direction, the tour's hour and the trip number. Each draw keeps only the hours its
tour leaves open after the trip before it, and a direction with a trip that has no hour
left draws again, up to 100 times, as in ActivitySim's departure mode. In the last try a
trip with no hour leaves at the first hour it may (`choose_most_initial`). ActivitySim's
version 1 rule that a trip back can't leave before the last trip out is kept, with its
quirk: a tour with no trip out to draw gives its trips back no hour, so they fail every
try and leave at the tour's end.

On ActivitySim's own 93,657 trips over 4 seeds, 20 of our draws predict ActivitySim's
hours within noise: chi-square 14.7 on 16 degrees of freedom out, 15.2 on 18 back, and
145.8 on 142 by primary purpose; every fixed trip leaves at ActivitySim's hour. In our
own runs the drawn trips leave at the same hours as ActivitySim's (chi-square 18.5 on 18
degrees of freedom). By primary purpose the hours differ beyond noise, but so do the tour
hours the trips start from (chi-square 248 on 162), so the gap comes from the tours
before this step. Only ActivitySim's departure mode with `choose_most_initial` is ported;
`drop_and_cleanup`, the stop duration and relative modes and logic version 2 are not.

ARC times trips in two stages instead, and the MTC project carries both specs, converted
from ARC's files, to put in place of `trip_scheduling` (the step list shows how).
`activitysim.trip_scheduling_choice` picks how many hours each tour with stops spends on
its stops out and back, among `schedule_alts`, and links the choice as
`tours.leg_schedule`; ARC's rows of -999 that rule out impossible splits are the spec's
`availability:`. `activitysim.trip_departure_choice` then gives each trip its hour with the
[leg_departures kind](#leg_departures). The tour counts of stops by purpose, the zones
where the main leg starts and ends, and the sine and cosine of the start hour are formulas
in the MTC tours' `entities.yaml` and the spec's `prepare:` block. Two quirks of ARC's
files are kept: the cosine and sine terms divide the start hour by 48, ARC's half hours,
and the departure spec rules out more hours at a stop than the hours out, for trips back
as well.

On ActivitySim's own tours over 4 seeds (about 2,400 a seed with stops, 700 legs with
trips in between), both specs give ActivitySim's utilities for every alternative within
3e-14, and given ActivitySim's chosen splits every trip leaves at ActivitySim's hour. In
our own runs over 4 seeds the hours out and back match ActivitySim's within each tour
duration (chi-square 162.5 on 164 degrees of freedom), and the trips in between leave
at the same hours into their legs (45.3 on 35).

`activitysim.trip_mode_choice` then picks each trip's mode with `trip_mode_choice.yaml`,
the spec trip destination reads for its logsums. For the step itself the spec's
`prepare:` block gives the skim period of the hour the trip leaves. Given ActivitySim's
own 93,657 trips over 4 seeds, the logsum here matched ActivitySim's
`mode_choice_logsum` within 5.2e-7 on every trip, and ActivitySim's chosen modes were
within noise of the probabilities here (chi-square 6.8 on 11 degrees of freedom, 65.3 on
88 by primary purpose). In our own runs the trip modes match ActivitySim's within each
tour mode (chi-square 54.3 on 54); overall shares differ a little (walk 65.8% here
against 66.3%) because the tour modes of the trips do, upstream.

## Kinds

### accessibility

Zone columns summed over every destination zone, as ActivitySim's
compute_accessibility writes them: for each zone, log(1 + the sum over destinations)
of each column's expression. The project's spec uses the usual grammar. Each option
is a column, and its utility is the expression for one origin and destination, with
`od.X` out at `period`, `do.X` back at `back_period` and `dest.X` the destination's
columns. Columns at other periods go in a second spec:

```yaml
model: accessibility_peak
unit: zones
od: {orig: chooser.zone_id, period: AM, back_period: PM}
coefficients: accessibility.csv          # the constants: dispersion_auto, ...
alternatives: [auPkRetail, auPkTotal]
utilities:
  auPkRetail:
    - dest.RETEMPN * exp((od.SOVTOLL_TIME + do.SOVTOLL_TIME) * p.dispersion_auto)
  auPkTotal:
    - dest.TOTEMP * exp((od.SOVTOLL_TIME + do.SOVTOLL_TIME) * p.dispersion_auto)
```

```yaml
- use: activitysim.accessibility
  spec: models/accessibility_peak.yaml
```

The columns go on the zones for the year. Nothing is chosen, so the step logs nothing.

### allocation

Which of the household's vehicles each tour uses, as ActivitySim's vehicle_allocation
picks it. The spec's alternatives are the vehicles by number, `veh_num1` to `veh_numN`,
then `non_hh_veh`. The spec runs once for each occupancy level in `with: levels`, with
the level in the choosers' `occup` column, which the spec's `prepare:` block declares
(`occup: 1`) and the kind sets. Each level is logged as `<model>_<level>` and written to
the tours column `<prefix>_<level>` (prefix `vehicle_occup` by default; 3.5 becomes
`3_5`): the chosen vehicle's `<body_type>_<age>_<fuel_type>` from the vehicles table, or
`non_hh_veh`. A declared tours column is stored; any other lasts for the year.

```yaml
- use: activitysim.vehicle_allocation
  spec: models/vehicle_allocation.yaml
  with: {levels: [1, 2, 3.5]}
```

### cdap

ActivitySim's daily activity pattern. The project's spec is a `type: joint` model
(see [group choices](../models/group-and-scheduling.md)) with its member and
overflow specs beside it. Only the first `max_members` members of a household
interact, so the kind first ranks the members into the spec's `order:` column as
ActivitySim's `assign_cdap_rank` does: up to 2 workers (by person type), up to 3
children (by person type), a random `max_members` of the household, then the rest,
the youngest first within each group. The step names the person types:

```yaml
- use: activitysim.cdap
  spec: models/cdap.yaml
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
Two terms are left at 0: shopping accessibility, which the MTC households now carry from
disaggregate accessibility, and the work tour logsum, which nothing feeds CDAP yet.

### departures

The hour each trip leaves (ActivitySim's trip_scheduling in departure mode). The spec is a
`probabilities:` table with one column per hour from `first_hour`; its filter must pick
exactly the trips that draw (not the first trip out, the last trip back or a subtour's
trips, which leave at their tour's hour). Trips draw out in trip number order and back in
reverse, each within the hours its tour and the trip before it leave open; a direction
with a failed trip draws again, up to `max_iterations` times. It runs in micro mode only.

```yaml
trip_scheduling:                     # the extension's models.yaml
  choosers: trips
  filter: >
    tour.tour_category != 'atwork'
    and ((chooser.direction == 'out' and chooser.trip_num > 1)
         or (chooser.direction == 'in' and chooser.trip_num < chooser.trip_count))
  kind: departures
  as: depart
```

```yaml
- use: activitysim.trip_scheduling   # the project's step list
  spec: models/trip_scheduling.yaml
  with: {first_hour: 5, max_iterations: 100}
```

### generation

A frequency choice that makes new rows, such as tours. Each alternative stands for
counts of row types, read from an alternatives table (see Alternatives tables) whose
`alt` column holds the spec's alternative labels:

```text
alt,work,school
work1,1,0
work_and_school,1,1
```

```yaml
- model: models/mandatory_tour_frequency.yaml
  kind: activitysim.generation
  with:
    makes: tours                 # entity of the new rows
    link: person                 # link from the new rows to the choosers, or
                                 # {person: point_person}: a link that takes the chooser's column
    counts: mtf_alts             # the alternatives table with the counts
    types: [work, school]        # count columns, in the order rows are numbered
    columns: {type: tour_type, num: tour_num, count: tour_count,
              type_num: tour_type_num, type_count: tour_type_count}
    set: {tour_category: mandatory}
    links: {destination: {work: work_zone, school: school_zone}}   # optional
    lasts: year                  # year: the rows are gone next year; forever: they stay
    add: 1                       # optional: rows each type gets beyond its count
    last: {purpose: {out: primary_purpose, in: return_purpose}}   # optional
```

`links:` gives each new row a link, by its type, from the chooser's links: a work
tour's destination is the person's work zone, as ActivitySim sets it. Columns the new
rows' table declares but the kind doesn't fill (a tour's start and end) start empty.
`link: {person: point_person}` links the new rows to whatever the chooser's column
names, so a household's joint tours belong to its point person. The kind runs the
spec's `prepare:` block first, so that column can come from it.

The extension defines `activitysim.mandatory_tour_frequency` with all of these
options but `counts:`, so the MTC project's step names only its spec and the
alternatives table:

```yaml
- use: activitysim.mandatory_tour_frequency
  spec: models/mandatory_tour_frequency.yaml       # filter: chooser.cdap_activity == 'M'
  with: {counts: mtf_alts}
```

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
probabilities file in the package (its path from `package.yaml`'s folder; it holds
probabilities, like a coefficients file, not alternatives) with the `by:` chooser columns,
`nonmandatory_tour_type` (the type's place in `types:`, from 1) and the cumulative
`0_tours`, `1_tours` and `2_tours`. It runs in micro mode only:

```yaml
- use: activitysim.non_mandatory_tour_frequency
  spec: models/non_mandatory_tour_frequency.yaml   # alternatives_from: nmtf_alts
  with:
    extend:
      probs: models/non_mandatory_tour_frequency_extension_probs.csv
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

### leg_departures

The hour each trip leaves, from the hours its tour gave each leg (ARC's
trip_departure_choice). The first trip out leaves at the tour's start and the last trip
out `leg_duration` hours later; the first trip back leaves `leg_duration` hours before
the tour's end and the last at its end. The spec scores each trip in between for every
number of hours at the stop before it, among a grid of `stop_time_duration` values; its
filter picks those trips and its `prepare:` block gives every trip its leg's hours as
`leg_duration`. Each leg then draws one way to split its hours among its stops, scored by
the sum of its trips' utilities, and each trip leaves when the stops before it on the leg
are done. As in ActivitySim the splits are ordered by name (0_10_2 before 0_1_11). It runs
in micro mode only and takes no `with:` options.

```yaml
trip_departure_choice:               # the extension's models.yaml
  choosers: trips
  kind: leg_departures
  as: depart
```

```yaml
- use: activitysim.trip_departure_choice   # the project's step list
  spec: models/trip_departure_choice.yaml  # alternatives_from: {grid: {stop_time_duration: 0..23}}
```

### location

School and workplace location, with ActivitySim's shadow pricing
(`shadow_pricing.yaml`) when the step sets `with: {shadow_pricing: {...}}`. The
options and their defaults are ActivitySim's names in lower case: `method`
(ctramp, daysim or simulation; ctramp), `max_iterations` (5), `size_threshold` (10),
`target_threshold` (20), `percent_tolerance` (5), `fail_threshold` (10), `damping`
(1), `daysim_absolute_tolerance` (50) and `daysim_percent_tolerance` (10).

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
`shadow_price`, and each iteration draws from its own streams. The step's result
carries the prices and the fit by segment and zone (`result.shadow`). As in
ActivitySim with `SCALE_SIZE_TABLE` false, ctramp and daysim compare targets with
counts as they are, so they fit only full samples; simulation compares shares.
`LOAD_SAVED_SHADOW_PRICES` is not read: every run starts from no prices.

### od

Each tour's origin and destination together (ActivitySim's tour_od_choice). The spec
chooses among zones from the origin in the chooser column its `od` block names
(`od: {orig: chooser.origin}`); the kind runs it once for every zone where the zones
column `origins` is true or above 0, with that zone in the column, and each tour draws
one of all the (origin, destination) pairs from a single logit. With `sample:` the
sample spec is run from every origin, each tour draws sample.size pairs from all of
them at once, and the spec scores the drawn pairs with the correction for sampling, as
ActivitySim samples its od pairs. The choice sets the tours links `origin` and
`destination` (with: can name others) and is logged as `<origin>_<destination>`; with
`home`, each household moves to its first tour's origin. Micro mode only; the spec has
no nests.

```yaml
- use: activitysim.tour_od_choice
  spec: models/tour_od_choice.yaml
  with: {origins: is_port_of_entry, origin: origin, destination: destination, home: home_zone}
```

### participation

Who goes on each joint tour. The kind makes the candidates itself (each member of the
household of the tour's person whom the tour's composition allows) as
`tour_participants` rows, runs the spec on them (unit `tour_participants`), and draws
again for the tours whose party doesn't fit until each fits or `max_iterations` is
reached. It runs in micro mode only, and reads `persons.adult` and `persons.PNUM`.

```yaml
- model: models/joint_tour_participation.yaml
  kind: activitysim.participation
  with: {participate: participate, max_iterations: 5000}   # the alternative that means going
```

### start_end

Each tour's start and end, from a spec whose alternatives are named `<start>_<end>`
(ActivitySim's tour_scheduling_probabilistic, whose table names its columns that way).
The kind runs the spec as any other, sets the tours' start, end and duration, and logs
the chosen name. Micro mode only; no `with:` options.

### stops

Each stop's zone, one round at a time (ActivitySim's trip_destination). Trips choose
in ascending order of the `round` column; after each round the chosen zone becomes the
trip's link (`link:`) and the `next` link of the trip with the same `leg` columns and
the next round number. A trip with no zone available fails as in ActivitySim: it keeps
its destination, the next trip starts where it started, and the trip's `failed` column
is set (the chooser table must declare `failed` if any stop fails). It runs in micro
mode only.

```yaml
trip_destination:                    # the extension's models.yaml
  choosers: trips
  filter: chooser.trip_num < chooser.trip_count
  kind: stops
  link: destination
  with: {round: trip_num, leg: [tour, direction], next: origin}
```

:::{note}
This extension is being built. More kinds, the extension's tables and a starter MTC
project to copy follow, with parity against ActivitySim 1.6.0.
:::
