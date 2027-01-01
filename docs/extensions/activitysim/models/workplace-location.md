# Workplace location

**Each worker chooses the zone they work in.** All their tours to work go there.

```{raw} html
:file: ../../../_generated/showcase/model-workplace-location-facts.html
```

**Coming from ActivitySim:** this is `workplace_location`.

## What goes in, and what uses it

```{raw} html
:file: ../../../_generated/showcase/model-workplace-location-flow.html
```

### How a worker chooses among thousands of zones

Working out the mode choice logsum for every zone would take too long, so each worker looks at a sample:

```{raw} html
:file: ../../../_generated/showcase/model-workplace-location-sample.html
```

Every region here draws 30 zones. Zones that are drawn more easily count for less afterwards, so the sample does not bias the choice.

## What regions put in it

```{raw} html
:file: ../../../_generated/showcase/model-workplace-location-regions.html
```

Two details differ too:

- **Shadow prices.** They make a zone with too many workers less attractive, and the workers choose again, until workplaces match the jobs.
  [Shadow pricing](../../../models/shadow-pricing.md) has the methods.
- **Who works outside the region.** San Diego picks those workers first. They then choose among the region's external stations.

## In your own project

| To see | In the app | Or type |
| --- | --- | --- |
| its terms and coefficients | **Choice models**, Workplace location | `choicegraph spec show SPEC` |
| which of your steps use it | | `choicegraph trace persons.workplace_zone_id` |
| why one worker chose as they did | **[Explain](../../../explain.md)** | `choicegraph explain RUN workplace_location --where key=ID` |

## Check and calibrate

- **How far people commute**, against a survey or the census: the average, and the share in each band of distance. Let
  [calibration](../../../calibration.md) move the distance coefficients.
- **Workers from district to district**, against the census.
- **Workers and jobs in each zone**, side by side, where shadow prices are on.

## Common mistakes

- **More workers than jobs.** Shadow prices can't fill zones to their jobs if the totals differ. Compare them before you run.
- **A zone without jobs in the land use.** Nobody can work there, whatever else it has.
- **Distance in other units.** Brisbane's coefficients are for a kilometre, the American ones for a mile.
- **Counting distance only once.** The mode choice logsum also falls with distance, so a faster road moves workplaces although no distance changed.
- **Reading zones in a small run.** With few households, one zone holds a handful of workers. Look at districts.

## An example: the Bay Area

<div class="mp-tag"><b>MTC example</b> Coefficients of the MTC starter, and one worker of 5,000 households of San Francisco. Other regions have other numbers.</div>

### How much each thing counts

```{raw} html
:file: ../../../_generated/showcase/model-workplace-location-counts.html
```

```{raw} html
:file: ../../../_generated/showcase/model-workplace-location-curves.html
```

### One worker's choice

```{raw} html
:file: ../../../_generated/showcase/model-workplace-location-example.html
```
