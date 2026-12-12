# Packages and extensions

## Projects

A project folder holds `project.yaml` and one folder per package:

```yaml
name: urban
packages: [demography, landuse, travel]
base_year: 2025
seed: 42
run:
  base: [travel]          # packages run once in the base year
  years: 2026-2040
  each_year: [demography, landuse, travel]
```

`choicegraph run` runs the base-year packages, then each year's packages in order.
`seed` sets the keyed random streams, so the same project and seed give the same
choices.

## Packages

A package is a part of the model system with its own entities, models and steps:

```
packages/travel/
  package.yaml        steps in run order, and the measures it publishes
  entities.yaml       entities and links the package uses
  models/tour_mode.yaml + tour_mode.csv
  steps.py            the package's Python steps
```

`package.yaml` lists the steps in order:

```yaml
package: travel
description: Workers make a work tour and choose its mode.
publishes:
  logsum: {key: zones, by: [purpose]}
steps:
  - python: steps.make_tours
  - model: models/tour_mode.yaml
  - python: steps.accessibility
```

A model step logs its choices and can then:

- `as: relocating` make the choice a column of the chooser for the rest of the year,
- `link: building` move the chooser to the chosen entity, as a dated link,
- `then: steps.post_rents` call a Python function with the result.

Packages share entities through the world. Land use and travel can both declare
`zones`, each listing the attributes it reads.

## Extensions

Extensions are packages of ready-made models that ship with choicegraph as
modules, such as [`choicegraph.extensions.activitysim`](../extensions/activitysim.md)
for the ActivitySim example model system. They are written against the same core
and spec format as your own packages, so the code a reviewer reads stays small.
