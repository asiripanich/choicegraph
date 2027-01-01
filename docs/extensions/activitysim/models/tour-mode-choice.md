# Tour mode choice

**Each tour chooses its main mode of travel, for the way out and the way back together.** Trips choose their own mode later, within what the tour
allows.

```{raw} html
:file: ../../../_generated/showcase/model-tour-mode-choice-facts.html
```

**Coming from ActivitySim:** this is `tour_mode_choice_simulate`.

## What goes in, and what uses it

```{raw} html
:file: ../../../_generated/showcase/model-tour-mode-choice-flow.html
```

The **logsum** says how easy a place is to reach by every mode together. So a faster train also changes where people go, not only how.

## What regions put in it

Each region offers its own modes:

```{raw} html
:file: ../../../_generated/showcase/model-tour-mode-choice-modes.html
```

What the utility reads is much the same:

```{raw} html
:file: ../../../_generated/showcase/model-tour-mode-choice-regions.html
```

Three details differ too:

- **How transit is split.** Some regions have a mode for each kind, such as bus and rail. Brisbane has one for all of transit.
- **How alike modes are.** Nests say which modes replace each other first. Every region puts the ways by car together, and all but
  Brisbane also walking with cycling, and the ways by transit.
- **What stands for cost.** Brisbane's survey has no fares or fuel costs, so distance stands for them.

## In your own project

| To see | In the app | Or type |
| --- | --- | --- |
| its terms, coefficients and nests | **Choice models**, Tour mode choice | `choicegraph spec show SPEC` |
| which of your steps use it | | `choicegraph trace tours.tour_mode` |
| why one tour chose as it did | **[Explain](../../../explain.md)** | `choicegraph explain RUN tour_mode_choice --where key=ID` |

## Check and calibrate

- **Tours by mode, for each purpose**, against a household survey. Let [calibration](../../../calibration.md) move the constants of each mode.
- **The same by cars**: homes with no car, with fewer cars than workers, and with enough.
- **Trips by mode and transit boardings**, after trip mode choice. Look at tours first, as trips follow them.

## Common mistakes

- **Comparing tours with trips.** A tour by train can hold a walk to lunch. Compare tours with tours.
- **Costs in other units.** Cents for dollars make a cost count 100 times too much. Check what the skims and the land use hold.
- **Taking a mode that is missing for one that is unpopular.** Where there is no service, a mode is not available, and no constant brings it back.
- **Calibrating only the constants of this model.** They are in the logsum, so destinations and hours move too. Run those models again.

## An example: the Bay Area

<div class="mp-tag"><b>MTC example</b> Coefficients of the MTC starter for work tours, and one tour of 5,000 households of San Francisco. Other regions have other numbers.</div>

### How much each thing counts

```{raw} html
:file: ../../../_generated/showcase/model-tour-mode-choice-minutes.html
```

```{raw} html
:file: ../../../_generated/showcase/model-tour-mode-choice-counts.html
```

### One tour's choice

```{raw} html
:file: ../../../_generated/showcase/model-tour-mode-choice-example.html
```

The same tour, with one thing changed:

```{raw} html
:file: ../../../_generated/showcase/model-tour-mode-choice-curves.html
```
