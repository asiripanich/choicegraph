# Auto ownership

**Each household chooses how many cars to own.** Most later choices depend on it.

```{raw} html
:file: ../../../_generated/showcase/model-auto-ownership-facts.html
```

**Coming from ActivitySim:** this is `auto_ownership_simulate`.

## What goes in, and what uses it

```{raw} html
:file: ../../../_generated/showcase/model-auto-ownership-flow.html
```

## What regions put in it

The idea is the same everywhere. What the utility reads differs by region:

```{raw} html
:file: ../../../_generated/showcase/model-auto-ownership-regions.html
```

Two details differ too:

- **How many alternatives.** You choose where to stop. Most models stop at 4 or more cars, Atlanta's at 3 or more.
- **When it runs.** San Diego and Brisbane choose cars before workplaces, the others after.

## In your own project

| To see | In the app | Or type |
| --- | --- | --- |
| its terms and coefficients | **Choice models**, Auto ownership | `choicegraph spec show SPEC` |
| which of your steps use it | | `choicegraph trace households.auto_ownership` |
| why one household chose as it did | **[Explain](../../../explain.md)** | `choicegraph explain RUN auto_ownership --where key=ID` |

## Check and calibrate

- **Homes by number of cars**, against the census. If the totals are off, let [calibration](../../../calibration.md) move the constants, one
  for each number of cars.
- **The same by district.** A gap here is about density or access, not the constants.
- **Homes with fewer cars than workers**, against a household survey.

## Common mistakes

- **Not knowing who counts as a driver.** Most regions count everyone aged 16 or over. Brisbane counts people with a licence.
- **Income in other dollars.** It must be in the dollars of the year that the coefficients were estimated for.
- **Leaving out homes with many cars.** The last alternative means that many or more, so add them to it in your targets.
- **Expecting workplaces to follow.** Where workplaces are chosen first, a change in car ownership does not move them.

## An example: the Bay Area

<div class="mp-tag"><b>MTC example</b> Coefficients of the MTC starter, and one of 5,000 households of San Francisco. Other regions have other numbers.</div>

### How much each thing counts

```{raw} html
:file: ../../../_generated/showcase/model-auto-ownership-counts.html
```

### One household's choice

```{raw} html
:file: ../../../_generated/showcase/model-auto-ownership-example.html
```

The same household, with one thing changed:

```{raw} html
:file: ../../../_generated/showcase/model-auto-ownership-curves.html
```
