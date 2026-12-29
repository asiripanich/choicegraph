# Location models and accessibility

## Location models

A location model needs no kind of its own: it is a destination model in the
project's spec, which the core already runs. The extension's definition says who
chooses and which link the choice sets (`link: workplace_zone_id`); the project's spec gives
the rest:

```yaml
# models/workplace_location.yaml
unit: persons
filter: chooser.is_worker
alternatives_from: zones
od: {orig: chooser.home_zone_id, period: MD}
logsums: {tour_mode_choice: tour_mode_choice.yaml}
sample: {size: 30}                             # SAMPLE_SIZE
prepare:
  derived:                                     # the tour columns the mode logsum reads
    tour_purpose: "'work'"
    out_period: "'AM'"
    # ...
utilities:
  - p.dist_0_1 * clip(od.DIST, 0, 1)
  # ... the other distance terms
  - log(1 + p.size_RETEMPN[chooser.income_segment] * dest.RETEMPN)   # + the other size terms
  - p.mode_logsum * logsum.tour_mode_choice
```

The size term's weights by segment (ActivitySim's
`destination_choice_size_terms.csv`) are rows of the coefficients file, indexed by
the segment. The mode logsum is the project's tour mode spec, evaluated for each
chooser and zone; the `prepare:` block supplies the tour columns it reads, as
ActivitySim's nontour preprocessor does. Each chooser draws 30 zones by the same
utility without the logsum, which is what ActivitySim's `SAMPLE_SPEC` holds, and
chooses among them, with ActivitySim's correction for sampling (see
[sampling alternatives](../../models/spec.md#sampling-alternatives), also for a sample
with a spec of its own).

School and workplace location use the `location` kind, which adds ActivitySim's
shadow pricing when the step asks for it (see [location](kinds.md#location) under Kinds).
The spec says what each zone supplies, per segment:

```yaml
shadow_pricing:
  method: simulation
  segment: chooser.school_segment
  supply: >
    where(chooser.school_segment == 3, dest.COLLFTE + dest.COLLPTE,
          where(chooser.school_segment == 2, dest.HSENROLL, dest.AGE0519))
```

`method:` turns it on, and both starters use `simulation`. Without a method the step is a plain destination choice.
[Shadow pricing](../../models/shadow-pricing.md) explains each method, and the core's
expected method.

[Park and ride](park-and-ride.md) lot choice is a location model too, with the lot as the zone the tour passes through.

Parking location choice is another one: each drive trip
picks the zone it parks in, between its origin and its destination. ActivitySim's
segments become coefficients keyed by the segment column, and its `op_skims` and
`pd_skims` become the `ov.` and `vd.` legs (prototype_arc's spec, in full, is
tests/data/parking_location):

```yaml
# models/parking_location_choice.yaml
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
  - p.dist_to_park[chooser.parking_segment] * ov.SOV_FREE_DISTANCE
  - p.dist_from_park[chooser.parking_segment] * vd.SOV_FREE_DISTANCE
  - p.park_at_destination[chooser.parking_segment] * (alt.zone_id == chooser.destination)
availability: alt.PARKING_ZONE == 1         # ALTERNATIVE_FILTER_COLUMN_NAME
```

The choice sets the trip's `parking_zone` link; other trips have none (ActivitySim's
-1). A trip with no parking zone open to it stops the run with an error. Write
`allow_zero_probs: true` for ActivitySim's way, which leaves such a trip without one:
the [import](../../import-activitysim.md#where-a-trip-parks) writes it.

### Cars that park in the trip matrices

The car goes to the parking zone, not to the destination, and that is where the traffic is. The step `activitysim.parked_trip_ends` writes
two columns on the trips that say so, for the trip matrices to read:

```{raw} html
:file: ../../_generated/showcase/parked-trip-ends.html
```

```yaml
# models/parked_trip_ends.yaml
with:
  modes: [DRIVEALONEFREE, SHARED2FREE, SHARED3FREE]   # AUTO_MODES

# models/trip_matrices.yaml
od_matrices:
  from: trips
  mode_column: trip_mode
  origin: matrix_origin
  destination: matrix_destination
  period: depart_period
```

- `matrix_destination` is the trip's parking zone, or its destination if it does not park.
- `matrix_origin` is the zone where the trip before it on the tour parked, if this trip is by one of `modes:`, or else its origin.

List it after `parking_location_choice` and before `trip_matrices` in the run order. The import does all of this for you.
On ARC's example, with made-up parking zones around the centre, this moves about 2,100 of the 5,277 car trips to another cell of the matrices.

## Disaggregate accessibility

ActivitySim's disaggregate accessibility (initialize_proto_population,
compute_disaggregate_accessibility and the merge onto the population) is the step
`activitysim.disaggregate_accessibility`. It copies a made-up population into each origin zone, runs
the project's own location steps on it for their logsums, with nothing chosen, and
averages them onto the households. Its settings, ActivitySim's
`disaggregate_accessibility.yaml`, go under `with:`:

```yaml
# models/disaggregate_accessibility.yaml
with:
  templates:                       # FROM_TEMPLATES: one row per made-up household, person and tour
    households: proto_households.csv
    persons: proto_persons.csv
    tours: proto_tours.csv
  origins: {link: households.home_zone_id, size: 5000, weight: TOTPOP}   # ORIGIN_SAMPLE_SIZE, ORIGIN_WEIGHTING_COLUMN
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

The MTC project has the step's file, with prototype_mtc_extended's
templates (24 households, every origin zone), but its package.yaml doesn't list it: no model in its
list reads the columns, and the time the step takes grows with the square of the number of
zones when `destinations:` is a share. List it after accessibility_offpeak for a model that reads
them, as SANDAG ABM3's specs do. Its made-up households take the middle draw of the
value of time (`vot_draw` 0), where ActivitySim draws one each. With ActivitySim's
draws put in, and every destination's utilities computed, the logsums of all 600 made-up households
matched ActivitySim 1.6.0's to 1e-7 for work, shopping and other discretionary tours,
after taking prototype_mtc_extended's 10% off employment for external workers (the MTC
project keeps full employment in its size terms, and takes 10% off in the supply of its shadow pricing). Given the same made-up logsums, the
values merged onto all 5,000 households matched ActivitySim's to 1e-14, the 164 left
empty included.
