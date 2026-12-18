# Location models and accessibility

## Location models

A location model needs no kind of its own: it is a destination model in the
project's spec, which the core already runs. The extension's definition says who
chooses and which link the choice sets (`link: workplace_zone_id`); the project's spec gives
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
alternatives: [zone]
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
ActivitySim's nontour preprocessor does. Each chooser draws 30 zones from the
sample spec (the same utility without the logsum, ActivitySim's `SAMPLE_SPEC`) and
chooses among them, with ActivitySim's correction for sampling (see
[sampling alternatives](../../models/spec.md#sampling-alternatives)).

School and workplace location use the `location` kind, which adds ActivitySim's
shadow pricing when the step asks for it (see [location](kinds.md#location) under Kinds).
The spec says what each zone supplies, per segment:

```yaml
shadow_pricing:
  segment: chooser.school_segment
  supply: >
    where(chooser.school_segment == 3, dest.COLLFTE + dest.COLLPTE,
          where(chooser.school_segment == 2, dest.HSENROLL, dest.AGE0519))
```

and the step turns it on: `with: {shadow_pricing: {method: simulation}}`. Without
`with:` the step is a plain destination choice, as in both prototype examples.
[Shadow pricing](../../models/shadow-pricing.md) explains each method, and the core's
expected method, which a step can opt in to.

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
alternatives: [zone]
utilities:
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
`tolerance` of its spaces (times the share of households the run sampled, rounded up; `sample_rate` sets another share). At each lot over its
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
          resample: latest, max_iterations: 5, tolerance: 0.95}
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
alternatives: [zone]
utilities:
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

The MTC project holds the step after zone accessibility, with prototype_mtc_extended's
templates (24 households, every origin zone), but leaves it commented out: no model in its
list reads the columns, and the time the step takes grows with the square of the number of
zones when `destinations:` is a share. Uncomment it in package.yaml for a model that reads
them, as SANDAG ABM3's specs do. Its made-up households take the middle draw of the
value of time (`vot_draw` 0), where ActivitySim draws one each. With ActivitySim's
draws put in, and every destination's utilities computed, the logsums of all 600 made-up households
matched ActivitySim 1.6.0's to 1e-7 for work, shopping and other discretionary tours,
after taking prototype_mtc_extended's 10% off employment for external workers (the MTC
project keeps prototype_mtc's full employment). Given the same made-up logsums, the
values merged onto all 5,000 households matched ActivitySim's to 1e-14, the 164 left
empty included.
