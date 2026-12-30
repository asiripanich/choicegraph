# Cars of a household

**A home with one car can't drive to work and to school at the same time.** With `cars:` on the tour mode choice, the people of
each home share its cars: none is in two places at once, and a car goes where the home gains the most by it.

```{raw} html
:file: ../../_generated/showcase/video-household-cars.html
```

![The day of a home with one car, twice. First everybody chooses as if the car were there: Ann drives to work from 7:00 to 16:00, and Ben drives a child to school at 8:00 and goes to the shops at 17:00, so at 8:00 the one car would be in two places. The car is worth 0.9 to the tour to work, 3.2 to the one to school and 1.1 to the one to the shops. The home gains the most, 4.3, when the car goes to school and then to the shops. Ann chooses again without it, and takes the bus](../../_static/household-cars.svg)

What a car is worth to a tour is a difference of utilities: that of its choice, less that of the best it can do without the car.

**Coming from ActivitySim:** there each tour chooses its mode alone, so two tours can drive the one car at the same time. A model without
`cars:` does the same here.

## Turn it on

**1. Say which modes take a car, and let each of them ask whether one is there.**

```yaml
# models/tour_mode_choice.yaml
with:
  cars: {modes: [DRIVEALONE, PARK_RIDE]}
attributes:
  a_car: where(chooser.is_atwork_subtour, work_tour_is_SOV, chooser.car_available)
availability:
  DRIVEALONE: a_car and chooser.licence
  PARK_RIDE: a_car and chooser.licence and dest.near_rail
```

| Setting | What it says | Default |
| --- | --- | --- |
| `modes` | the modes that take a car of the home, from the hour when the tour starts to the hour when it ends | |
| `owned` | the households column that says how many cars a home has | `auto_ownership` |

Tours from work read the same spec, and take no part: whoever went to work by car has it there. So `a_car` asks for the mode of the work tour
in their case.

**2. Say what holds before the tour mode choice.** Where to work and when to go read its logsum, and nobody has a car yet when they
choose. They go by whether the home has one at all. `choicegraph lint` names each model that lacks the line.

```yaml
# models/workplace_location.yaml, and each other model before it that reads the logsum
prepare:
  derived:
    # where tours choose, and not people: person.household.auto_ownership > 0
    car_available: household.auto_ownership > 0
```

**3. Draw the choices with `method: eet`**, [the default](../../concepts/packages.md#how-choices-are-drawn). What a car is worth counts
the error terms, and `monte_carlo` has none. The MTC and SANDAG starters say `method: monte_carlo` in `project.yaml`, to draw as
ActivitySim does: take that line out.

## What the tours hold

| Column of `tours` | What it says |
| --- | --- |
| `car_available` | whether a car was there for the tour: false where the home has none, and where the others have them all |
| `car` | which car of the home it takes: 1, 2 and so on, and 0 for none |

Both are blank for tours from work. Later models can read them, and so can a [summary](../../models/summaries.md), such as how many tours
of each kind find a car:

```yaml
# models/summaries.yaml
summaries:
  finds_a_car:
    {from: tours, share_of: car_available, within: [tour_type], where: tour_category != 'atwork'}
```

In the browser app, [the day of a household](../../ui-results.md#explain) shows how many cars are out at each hour. The trips say which of
them take one:

```yaml
# entities.yaml
entities:
  trips:
    key: trip_id
    derived:
      uses_car: tour.car > 0
```

## How the cars are shared

1. **Everybody chooses as if a car were there.** A home that has a car for each tour that wants one is done.
2. **The cars go to the tours that gain the most together**, of every way to share them over the day. A car that is back at 16:00 can
   leave again at 16:00.
3. **The others choose again, without a car.** Their error terms stay, so each takes the next best.

It costs little, as only homes with too few cars at some hour are worked out. In [Brisbane's model](../../brisbane-cars.md) those
were 4 in 100, and 100,000 households took 0.3 seconds more, in a run of half a minute on 4 cores.

The idea is that of Toronto's TASHA, where a home shares its cars so that its total utility is the largest
([Miller, Roorda and Carrasco, 2005](https://doi.org/10.1007/s11116-004-7962-3)).

<details>
<summary>Why the car doesn't go to whoever leaves first</summary>

Who leaves first is often at work all day. The car then stands there, while someone at home could use it three times.

</details>

<details>
<summary>What if a tour can't be made without a car?</summary>

It goes before those that have another way. When two such tours need the one car at the same time, one of them finds none: it keeps its
mode, with `car` 0, and the run says how many there are. Give such tours another mode if you can, such as a taxi.

</details>

<details>
<summary>A mode that holds drivers and passengers</summary>

A mode such as SHARED2 often holds both, and only the driver takes a car. If your survey says who drove, give the passengers a mode of
their own, as [Brisbane's model](../../brisbane-cars.md#drive-or-ride-along) does, and list the modes of the drivers. If it doesn't, list only the modes that take a car for certain, such as driving alone and
park and ride.

</details>

## Estimate and calibrate it

A survey says who took a car, and from when to when. So [`choicegraph estimate`](../../estimation.md) works out whether one was left for
each of the others, and the survey need not say it. Where it has a column `car_available` with a value, that value counts.

[`choicegraph calibrate`](../../calibration.md) goes by how people travel once the cars are shared, not by who wished for one.

## What it leaves out

- **Lifts.** Someone who finds no car isn't offered a ride by the one who has it.
- **Which car it is.** The cars are only numbered. [`vehicle_allocation`](vehicles.md) says what type of vehicle a tour would use.
- **Another place or hour.** A tour that finds no car changes its mode, not where or when it goes.
- **Full lots.** `cars:` and [`pnr:`](park-and-ride.md#when-a-lot-is-full) don't work together yet.
