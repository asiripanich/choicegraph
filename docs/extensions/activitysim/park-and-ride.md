# Park and ride

A tour can drive to a lot and take the train or bus from there. Three choices know about the lots: where to go, which lot, and
which mode.

```{raw} html
:file: ../../_generated/showcase/video-park-and-ride.html
```

```{raw} html
:file: ../../_generated/showcase/park-and-ride.html
```

The two bars are the same made-up city, run twice: 4,000 workers and two workplaces with the same jobs. Only the logsum differs.

| Choice | What it knows of the lots | Written as |
| --- | --- | --- |
| Where to go | its logsum goes through a lot drawn for each destination | `logsum_via:` in the tour mode choice's spec |
| Which lot | the drive to it, the ride from it, its spaces and cost | the spec `park_and_ride_lot_choice.yaml` |
| Which mode | the way through the tour's lot; a full lot sends tours on | `via: chooser.pnr_zone` and `with: {pnr: ...}` |

[An import](#from-activitysims-configs) of ActivitySim configs with park and ride writes all of it.

## Choose the lot

The lot choice is a location model, with each zone as the zone on the way (`via: alt`). Four legs lead through it:

| Leg | From | To | ActivitySim's name |
| --- | --- | --- | --- |
| `ov.` | origin | lot | `olt_skims`, `ol_skims` |
| `vd.` | lot | destination | `ldt_skims`, `ld_skims` |
| `dv.` | destination | lot, on the way back | `dlt_skims` |
| `vo.` | lot | origin, on the way back | `lot_skims` |

```yaml
# models/park_and_ride_lot_choice.yaml
model: park_and_ride_lot_choice
unit: tours
filter: chooser.has_car and dest.near_rail         # who chooses a lot
alternatives_from: zones
od: {orig: chooser.origin, dest: chooser.destination, via: alt,
     period: chooser.out_period, back_period: chooser.in_period}
alternatives: [lot]
utilities:
  - p.drive * (ov.DRIVE_TIME + vo.DRIVE_TIME)
  - p.transit * (vd.TRANSIT_TIME + dv.TRANSIT_TIME)
  - p.cost * alt.lot_fee
availability:
  lot: alt.pnr_spaces > 0 and alt.pnr_lot_full == 0  # a zone with a lot that has room
allow_zero_probs: true                               # a tour that no lot suits gets none
```

List the step before the tour mode choice, and `atwork_park_and_ride_lot_choice` before the at-work mode choice if tours from
work can use a lot. Each writes the tour's lot as the link `pnr_zone`, blank for a tour without one.

## Ride from it

The tour mode choice reads the same four legs through the lot that the tour has, and the lot's own columns as `via.X`:

```yaml
# models/tour_mode_choice.yaml
od: {orig: chooser.origin, dest: chooser.destination, via: chooser.pnr_zone,
     period: chooser.out_period, back_period: chooser.in_period}
utilities:
  - is_ride * p.time * (ov.DRIVE_TIME + vd.TRANSIT_TIME + dv.TRANSIT_TIME + vo.DRIVE_TIME)
  - is_ride * p.cost * via.lot_fee
availability:
  ride: not isnull(chooser.pnr_zone)
```

## Let destination choice see the lots

A worker who weighs up a workplace has no tour yet, so no lot. One line in the tour mode choice's spec says where its logsum
gets one:

```yaml
logsum_via: park_and_ride_lot_choice.yaml
```

Each destination model that reads this logsum then **draws one lot for each destination**, with the lot choice's own
probabilities, and works out the logsum through it. A destination that no lot suits, or a person that the lot choice's `filter:`
leaves out, gets the logsum without a lot. The draw depends only on the chooser and the destination, so a scenario that changes
other zones doesn't change it.

Without the line, a model that reads the logsum has to say that there is no lot: `pnr_zone: None` under its `prepare: derived:`.

<details>
<summary>Why one lot is drawn, and not the best one taken</summary>

ActivitySim draws one, and so do we: coefficients that were estimated or calibrated with it then keep their meaning. A best lot, or a
logsum over all lots, would raise the logsum of every destination with several lots, and the size of that change is not in the
coefficients.

</details>

## When a lot is full

```{raw} html
:file: ../../_generated/showcase/park-and-ride-full.html
```

Lots have capacity when the tour mode choice says so:

```yaml
# models/tour_mode_choice.yaml, at its top
with:
  pnr: {modes: [ride], spaces: pnr_spaces, full: pnr_lot_full}
```

| Setting | What it says | Default |
| --- | --- | --- |
| `modes` | the modes that take a space | |
| `spaces` | the zones column with the spaces of each lot | |
| `full` | the zones column that is 1 at a full lot while tours choose again. Give it as a formula: `pnr_lot_full: 0` | |
| `max_iterations` | mode choices in all, the first one counted | 5 |
| `tolerance` | a lot counts as full from this share of its spaces | 0.95 |
| `resample` | who gives up a lot over its spaces: `latest`, those that leave last, or `random` | `latest` |
| `sample_rate` | the share of households in the run, by which the spaces are scaled | the run's own |

When every lot is full, the tours that choose again get no lot. The choices of a round are logged as
`park_and_ride_lot_choice_1`, `_2` and so on. Households meet at a full lot, so a run in blocks does the steps up to this
one [together](../../workers-memory-chunks.md).

## From ActivitySim's configs

[The import](../../import-activitysim.md) reads `park_and_ride_lot_choice.yaml`, its spec and preprocessors, and what
`tour_mode_choice.yaml` says of the lots:

| ActivitySim's setting | Here |
| --- | --- |
| `LANDUSE_PNR_SPACES_COLUMN` | `availability:` of the lot choice, and `spaces:` |
| `TRANSIT_SKIMS_FOR_ELIGIBILITY` | a first step, `park_and_ride_destinations`, that finds the zones with transit from a lot; and the lot choice's `filter:` |
| `LANDUSE_COL_FOR_PNR_ELIGIBLE_DEST` | the `filter:`, in place of that step |
| `CHOOSER_FILTER_EXPR` | the `filter:` |
| `ALLOW_ZERO_PROBS` | `allow_zero_probs:` |
| `ITERATE_WITH_TOUR_MODE_CHOICE`, `MAX_ITERATIONS`, `ACCEPTED_TOLERANCE`, `RESAMPLE_STRATEGY`, `PARK_AND_RIDE_MODES` | `with: {pnr: ...}` of the tour mode choice |
| `include_pnr_for_logsums` | `logsum_via:` |
| `run_atwork_pnr_lot_choice` | the step `atwork_park_and_ride_lot_choice` |
| `pnr_zone_id` in a row, -1 for none | `chooser.pnr_zone`, blank for none |

**Checked against ActivitySim.** None of its examples has park and ride, so we added lots, a lot choice and a mode by park and ride
to its 25-zone example, with made-up numbers. ActivitySim's main version of December 2026 (`7a1b2a47`) ran it on 5,000 households, and
`choicegraph compare activitysim` made each choice again with the same random numbers:

| Choices | Compared | Differ |
| --- | --- | --- |
| workplaces and schools, with a lot drawn for each zone in the logsum | 5,994 | 0 |
| destinations of non-mandatory tours | 4,513 | 0 |
| lots | 3,675 | 0 |
| tour modes, chosen up to four times at full lots | 9,096 | 0 |
| lots and modes of tours from work | 1,009 | 0 |

A second run with other settings (a land use column for the eligible zones, no rounds) on 2,000 households gave no difference either.
