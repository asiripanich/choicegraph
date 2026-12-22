# Estimation bundles

:::{note}
**Experimental.** choicegraph writes the data a model is estimated from. It does not fit the coefficients yet, and
the files may change.
:::

An estimation bundle puts what a survey's people chose beside what a model computes its utilities from:

![The survey project and your project give one bundle per model](_static/estimation-bundle.svg)

The model is the one you run. Its spec, its skims and its engine make the bundle, so an estimated coefficient
means the same in the bundle as in a run.

## Write one

**1. Make a project of the survey.** It [extends](concepts/packages.md#extending-another-project) yours and has the
survey's own tables, with the choices as columns:

```yaml
# survey/project.yaml
extends: ../my_project
skims: ../../my_project/inputs/skims.omx    # from the survey's inputs/ folder
inputs:
  zones: {file: land_use, rename: {TAZ: zone_id}}
  households: {file: households}
  persons: {file: persons, links: {household: household_id}}
  tours: {file: tours, links: {person: person_id, parent_tour: parent_tour_id}}
  trips: {file: trips, links: {tour: tour_id, person: person_id}}
```

Its package.yaml lists only the steps that make a column the survey lacks. The models themselves need not be there:

```yaml
# survey/packages/activitysim/package.yaml
package: activitysim
steps:
  accessibility: [accessibility_peak, accessibility_offpeak]
```

**2. Name the models**, in your project:

```yaml
# my_project/estimations/modes/estimation.yaml
survey: ../../../survey                 # from this file's folder
models:
  tour_mode_choice:                     # observed in the column the model writes, tours.tour_mode
  trip_mode_choice:
    observed: trips.reported_mode       # or in another column
    weight: trips.expansion_factor      # leave out to count every chooser once
```

**3. Check it, then write the bundles:**

```console
$ choicegraph lint my_project --estimation modes
$ choicegraph estimate modes my_project --bundle-only
modes: 2 models on the tables of /work/survey
  runs first: accessibility_peak, accessibility_offpeak
  tour_mode_choice  observed: tours.tour_mode
  trip_mode_choice  observed: trips.reported_mode, weighted by trips.expansion_factor
tour_mode_choice: 35,609 of 35,788 choosers written
  left out 179: the observed alternative is not available to them: DRIVE_HVY 54, WALK_HVY 22, WALK_LRF 20, ...
...
```

`lint --estimation` loads no data. `estimate` checks each observed choice.

## Who is left out

A chooser is left out of a bundle, and counted, when the model could not have made its choice:

| Reason | Usually |
| --- | --- |
| no observed choice | the question was not answered |
| no weight, or one that is not above 0 | |
| the observed choice is not an alternative of the model | another code or spelling: recode the survey's column |
| a utility is blank | a value the model reads is missing |
| no alternative is available to them | |
| the observed alternative is not available to them | the survey and the model disagree: a transit trip where the skims have no transit |
| the observed alternative is switched off | the same, where the spec uses a -999 term |

`left_out.parquet` in each bundle names them. Many of one kind point at the spec, the skims or the coding.

## What is in a bundle

`runs/modes/estimation/<model>/` holds:

| File | A row per | Holds |
| --- | --- | --- |
| `utilities/*.parquet` | chooser and alternative it can choose | `chosen`, `fixed`, and a column per coefficient: what it multiplies |
| `choosers.parquet` | chooser | `observed`, `weight`, `household` and the columns the model reads |
| `coefficients.csv` | value | the model's coefficients and constants, as they are now |
| `parameters.parquet` | chooser | which row of `coefficients.csv` each coefficient reads (they may differ by purpose or income) |
| `bundle.json` | | the alternatives, the nests, each coefficient's formula, what is held, and counts |
| `left_out.parquet`, `spec.yaml` | | who is not in the bundle, and the spec |

The utility is `fixed` plus each column times its coefficient. In Python, with your own values if you like:

```python
from choicegraph.core.bundle import Bundle

b = Bundle("my_project/runs/modes/estimation/tour_mode_choice")
values = b.coefficients["value"].to_numpy().copy()  # one per row of coefficients.csv
values[0] *= 1.1
b.utilities(values)  # tour_id, alternative, chosen, utility
```

`held` in `bundle.json` names the values that no column stands for, because they are inside a term (a Box-Cox power).
`logsums_of` names the models whose logsum this one reads, computed with their coefficients as they are now.

## What it cannot do yet

- **Fit.** `estimate` without `--bundle-only` stops.
- **Models in rounds** (tour scheduling), CDAP, stops, trip destination, participation and vehicle allocation have no
  bundle: they cannot be [called on their own](models/call.md) as a plain choice.
- **Free hours.** Joint tour frequency and composition and non-mandatory tour frequency read the hours left free by the tours
  scheduled so far. The survey has every tour of the day, so these hours can come out shorter than in a run. Lint says so.
- **Shadow prices** are off: a location model's bundle has the spec's utilities alone.
- **Destinations** list every zone for each chooser. 15,453 tours over 1,454 zones make 183 MB.
