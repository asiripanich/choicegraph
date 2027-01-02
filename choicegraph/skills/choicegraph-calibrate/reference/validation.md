<!-- Copied from docs/validation.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Validation

**`choicegraph validate` says how close the saved base run is to data that neither
[calibration](calibration.md) nor [estimation](estimation.md) used.** You say what to compare and how far off it may be. It
runs no model and moves no coefficient.


![Data A sets the coefficients by estimation and calibration. Then the base is run, and choicegraph validate compares it with data B, which was not used, against your limits](https://cg.amarin.dev/stable/_images/validation.svg)

Only the base model is validated. A scenario is a forecast that no observed data describe, so its run is refused.

```console
$ choicegraph check . --validation    # mistakes in the file, before anything else
$ choicegraph run                     # the base, if it is not saved already
$ choicegraph validate                # compare, and write the report
```

## Write the file

One file, `validation/validation.yaml`, with its CSVs beside it. Each entry under `measures:` is written as a
[calibration target](calibration-file.md) is, with a limit of your own.

```yaml
# validation/validation.yaml
description: the base, against data that no calibration saw
measures:
  cars:                       # a summary written here, beside its CSV
    summary: {from: households, share_of: cars}
    file: cars.csv
    tolerance: 0.02
    source: census
  work_modes:                 # the survey that the calibration also used
    summary: {from: tours, where: purpose == 'work', share_of: tour_mode}
    file: work_modes.csv
    tolerance: 0.02
    source: household travel survey
  screenlines:                # traffic counts, added up along two lines
    counts: counts.csv
    by: [screenline, period]
    tolerance: 10%
    source: traffic counts
  sites:                      # the same counts, one by one
    counts: counts.csv
    by: [link_id, period]
    rmse: 10%
    source: traffic counts
  hourly:
    counts: counts.csv
    by: [link_id, period]
    tolerance: geh 5
    at_least: 85%
    source: traffic counts
```

The CSV has the group columns of its summary and a column `target`: for `share_of: cars`, the columns `cars` and `target`.

| A measure compares | Write | Its limit |
| --- | --- | --- |
| shares or totals from a census or another source | `summary:` and `file:` | `tolerance:` |
| shares worked out from a [survey project](estimation.md) | `summary:` and `survey:` | `tolerance:` |
| a summary that a package already has | the name of the summary, and `file:` | `tolerance:` |
| [traffic counts](calibration-counts.md) | `counts:` and `by:` | `tolerance:`, `tolerance: geh 5` or `rmse:` |

Every measure that is not from a survey needs `source:`, so that the report says where its numbers are from. There is no
default limit.

## The limits

| Limit | A measure is inside when |
| --- | --- |
| `tolerance: 0.02` or `5%` | every row is that close |
| `at_least: 85%`, with a tolerance | that share of the rows is |
| `rmse: 40%` | the root mean square error of the rows is at most 40% of the mean count (counts only) |
| `tolerance: geh 5` | the GEH of the hourly vehicles is at most 5 (counts only; every count needs a period of the assignment) |

## In the app

To talk it over, ask [an AI chat](https://cg.amarin.dev/stable/ai-chat-fit.html#how-near-is-the-model) how near the model is.

The **Run** tab has **Validate it**, and `choicegraph ui` does all of this page without writing a file by hand.


![The page that sets up the observed data: a table of cars per household with a box for each observed share and the limit under it. The box at the top says what to press next](https://cg.amarin.dev/stable/_images/ui-validate-setup.png)

| Step | Where | What you do |
| --- | --- | --- |
| Set up | **Run**, **Validate it**, **Set up** | Add shares or totals, traffic counts or a survey project. Type or paste what was observed, by area too, and set each limit |
| Compare | the box at the top | **Run the base** first if it is not saved, then **Compare**. No model runs again |
| Read | **Results**, **Validation** | How many measures are inside their limits, what is outside, and each measure's rows |

The page that sets up the data **does not show the model's own values**, so that a limit is not chosen to fit them. The app
writes the same `validation.yaml` and CSVs as above, and keeps your comments in the file.

![The result in Results: a card that says how many measures are inside their limits, the ones outside, and one bar for each measure with the worst one opened](https://cg.amarin.dev/stable/_images/ui-validate.png)

### On a map


Open a measure in Results and press **Map**. Blue is where the model is too high and orange where it is too low. The colour is
strong only outside your limit. The list beside the map has the furthest outside first, and a click marks the place.

![Cars by district on a map: four districts in blue or orange by how far the share of households with one car is off, and a list of them with the model's and the observed share](https://cg.amarin.dev/stable/_images/ui-validate-map.png)

| The map of | Is there when | It shows |
| --- | --- | --- |
| Shares by area | `within:` is one column of a zone, such as `home_zone.district`, and `map: zones:` or `x` and `y` say where the zones are | One value at a time, first the one with the worst area |
| Traffic counts | The run assigned the roads and `map: nodes:` says where the road nodes are | One period at a time. A counted road is as wide as its count. A screenline colours all its links alike |

Adding places needs no new run: see what [the map of zones](https://cg.amarin.dev/stable/ui-map.html#what-a-map-needs) and [the map of roads](https://cg.amarin.dev/stable/ui-roads.html#what-the-map-needs) need.

## Read the report

The command prints a line for each measure:

```console
$ choicegraph validate
validation: 3 of 4 independent measures inside their limits
  outside  cars         1.52 of its limit
  inside   screenlines  0.51 of its limit
  inside   sites        0.99 of its limit
  inside   hourly       0.10 of its limit
used in calibration or estimation, not counted above:
  inside   work_modes   0.02 of its limit
report: runs/base/validation/report.html
```

It writes four files to `runs/base/validation/`: `report.html`, a row for each measure (`measures.csv`), every row of every
measure (`rows.csv`) and what was read (`about.json`). The report starts with how many independent measures are inside
their limits, then one bar for each, then its rows. Counts also get a plot of model against observed, by period and by road
kind (a column `road_kind` in the file of counts).

![The top of a report: 3 of 4 independent measures inside their limits, a bar for each measure showing how far it is from its limit, one measure under "Used in calibration or estimation", and a plot of model against observed traffic counts](https://cg.amarin.dev/stable/_images/validation.png)

The numbers of this page are made up from a run of the test city, a few per cent off, so that one measure falls outside.

## Data that were used

A measure that a calibration or an estimation used is shown apart and **not counted**, as the model was moved towards it.
choicegraph reads every `calibrations/*/calibration.yaml` and `estimations/*/estimation.yaml` of the project and of those it
extends, whether or not it was ever run. A measure counts as used when:

- its CSV is a target file of a calibration, or holds the same rows;
- its survey project is one that a calibration or an estimation reads, and it [keeps no homes aside](#keep-some-survey-homes-aside); or
- one of its counts is on a link and period that a calibration counted too.

A target with `objective: false` is only reported, so it uses nothing. choicegraph can't see the same data in another file
with other rows, or a model fitted elsewhere. Write `used: true` on such a measure.

## Keep some survey homes aside


Data from another year or another source is the best check. Often there is only one survey. Keep a share of its homes out of
the model, and check the model against those. One line in the survey's `project.yaml` does it:

```yaml
extends: ..
keep_aside: 1/3        # a third of the households; 25% and 0.25 work too
```

![A survey split in two: two of three homes go to estimate and calibrate, one of three is kept aside, and choicegraph validate compares the run of the base with it](https://cg.amarin.dev/stable/_images/validation-keep-aside.svg)

| | |
| --- | --- |
| [Estimate](estimation.md) and [calibrate](calibration.md) | never read the homes kept aside. A count or a total of the survey is scaled up to all its homes |
| `validate` | works the measures of `survey:` out from those homes alone, and shows them as **Homes kept aside**. They count like the independent ones |
| Fewer homes | a share with few behind it is held [no tighter than twice its sampling error](calibration-targets.md#how-sure-is-a-target) |
| Which homes | by a hash of the household id: never by the seed or the order of the file |
| In the app | **Run**, **Validate it**, **Set up**, **Homes kept aside** |

**Keep homes aside before you estimate or calibrate.** A model that was moved while it saw every home is not checked by some
of them. A result that choicegraph finds in `runs/` from before `keep_aside:` marks its measures as used, and says which to
run again. It cannot tell for a result that has been deleted.

The two parts of one survey are never quite alike. So the report also holds the **rest of the survey** up to the homes kept
aside, in the same limits, as the mark on each bar. A mark past the limit says that the limit is tighter than the survey
itself can tell, so a model outside it may still be right.

## What else to know

| | |
| --- | --- |
| Which run | `runs/base`, or the one that `run:` names. [`promote`](https://cg.amarin.dev/stable/scenarios.html) writes `run:` for you when a scenario of another year becomes the project, so that the base year is still read |
| A sample of households | Shares scale. Counts are refused unless the assignment was expanded to everyone (`expand:` under `od_matrices`) |
| Several seeds | The model's value is their mean |
| An old run | A warning says so; `choicegraph status` says which steps changed |
| Exit code | 0 when every measure was compared, inside or not; 1 when one could not be |
| Every option | [Command line](https://cg.amarin.dev/stable/cli.html#validate) |
