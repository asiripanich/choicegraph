# MTC extended: San Francisco

**ActivitySim's `prototype_mtc_extended`: the MTC models plus vehicles by type and the school run, on 25 zones of San Francisco.**
It is the example to open for questions about which cars people own, or who takes the children to school.

```{raw} html
:file: ../_generated/showcase/asim-model-mtc-extended.html
```

<p><b>Nothing to install:</b> <a class="reference external" href="../in-your-browser/index.html?example=mtc-extended">open San Francisco in the app, online</a>, with some of its homes.</p>

## Get it and run it

```console
$ uv run python examples/activitysim/build.py mtc-extended WORK
$ uv run choicegraph run WORK/mtc-extended --sample 2000
```

```{literalinclude} ../activitysim_models_output/mtc-extended.txt
:language: text
:class: cg-tall
```

On a cloud machine with 4 cores and 16 GB, the first run took 80 seconds, most of it compiling kernels, and later ones about 10
seconds or less. They needed 0.4 GB.

## What is special here

It has 44 steps, 13 more than [plain MTC](mtc.md):

| Added | What it does |
| --- | --- |
| `disaggregate_accessibility` | logsums for made-up households |
| `initialize_vehicles`, `vehicle_type_choice` | a type for every car |
| `vehicle_allocation` | a car for every tour |
| `school_escort_participants`, three `school_escorting` models, `school_escort_tours` | who takes which child to school and back |
| `school_escort_trips`, `school_escort_tour_modes`, `school_escort_trip_modes` | the trips of the school run, and the children travel as their escort does |
| `renumber_tours` | numbers each person's tours again |

### Every car has a type, and every tour takes one

![Four steps: make one row for each car, give it a body, fuel and age, give it to a tour, and choose the tour's mode at that
car's cost per mile](../_static/activitysim-models/mtc-extended-vehicles.svg)

A household's cars are chosen one after the other, so the second car can depend on the first:

```yaml
# models/vehicle_type_choice.yaml
alternatives_from: vehicle_types
sequence:
  rounds: vehicle_num
  keep: [body_type, age, fuel_type, auto_operating_cost, Range, MPG]
```

The cars are in the run's `final_vehicles` table. [Vehicles](../extensions/activitysim/vehicles.md) says how each step works.

### The school run

Three models choose, for each household with children at school: on the way there, on the way back, and on the way there again
knowing the way back. Here is one household of the run above.

![A parent walks a 13-year-old and a 7-year-old to school at 7, goes to university at 13 and picks up the 7-year-old at 17; the
13-year-old comes home alone, and a 12-year-old is not escorted](../_static/activitysim-models/mtc-extended-school-run.svg)

The morning is a tour of the parent's own, made only for the children. The afternoon is a stop on a tour they were making
anyway. [School escorting](../extensions/activitysim/school-escorting.md) has the rest.

### Accessibilities for made-up households

The input has 24 made-up households, of one or two people, four incomes and no, one or two cars. The step puts them in every zone,
computes their logsums to work, shops and leisure, and gives each real household the value of those like it, in the columns
`workplace_location_accessibility`, `shopping_accessibility` and `othdiscr_accessibility`.

No model of this example reads these columns: they are there for your own analysis, or for a term you add. A fourth,
`school_location_accessibility`, is empty, as none of the made-up people is a student, and the run warns about that.

## Try a change: more public chargers

`vehicle_type_choice` reads the chargers per person, `c.CHARGERS_PER_CAP`, so this is a question only a model with a type for
each car can answer. `build.py` has put two things in the project. One is `scenarios/more_chargers.yaml`, which doubles the
chargers:

```{literalinclude} ../../examples/activitysim/mtc-extended/scenarios/more_chargers.yaml
:language: yaml
```

The other is one more [summary](../models/summaries.md), which counts the cars by fuel:

```yaml
# packages/activitysim/models/summaries.yaml, the line added
  vehicles_by_fuel: {from: vehicles, stat: count, by: fuel_type}
```

After the run above, run the scenario and compare the two:

```console
$ uv run choicegraph run WORK/mtc-extended --sample 2000 --scenario more_chargers
$ uv run choicegraph compare more_chargers WORK/mtc-extended
```

```{literalinclude} ../activitysim_models_output/mtc-extended/more_chargers.txt
:language: text
:class: cg-tall
```

Battery and plug-in cars go from 33 to 97 of the 750. How people travel hardly changes: the cars' mean cost per mile falls
only from 21.6 to 21.0 cents, and most households here have no car. The coefficient is ActivitySim's prototype value, so read this as
what the model does, not as a forecast.

## How far it matches ActivitySim

26 of the 28 models compared choose the same as ActivitySim 1.6.0; `stop_frequency` and `trip_mode_choice` differ by faults of
ActivitySim. The disaggregate accessibilities were not compared. [Checking an import](../import-check.md) has the counts.

## With 100,000 households

```{include} ../_generated/showcase/asim-model-mtc-extended-larger.md
```

## What it is not

- **Not a picture of San Francisco.** It has 5,000 households and 25 zones cut out of the region, and most of the households drawn
  here have no car.
- **Not the full data.** ActivitySim's `prototype_mtc_extended_full` covers the whole Bay Area.
- **Not calibrated or fitted here.** The coefficients are the ones ActivitySim ships.
