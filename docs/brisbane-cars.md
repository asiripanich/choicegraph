# Whose car is it?

**A home with one car and two drivers has to share it.** So this model knows who drives and who rides along, brings every car home again,
and never has more cars out than the home owns.

```{raw} html
:file: _generated/showcase/video-brisbane-cars.html
```

![The day of a home of the run with one car and two drivers: who is out at each hour, by what, and where the car is](_static/brisbane/one-car.svg)

*Another home of the run, in Hendra, with names that we made up.* At 7:00 Ann drives to Clayfield station and leaves the car there. Ben would like it for his own way to work, but
the home gains more when Ann has it, so he goes by bike. At 15:00 she is back with the car, and at 15:30 he drives to his second time at work.

How the home shares them is on [Cars of a household](extensions/activitysim/household-cars.md): when two people want the same car, it goes
where the home gains the most by it, and the other chooses again without it.

## Drive, or ride along

The survey says [who was at the wheel](brisbane-survey.md#who-drove). So a passenger has a mode of their own, which needs no licence and no car of the home.

| Mode of a tour | In the survey | Takes a car of the home |
| --- | ---: | --- |
| **Drive alone** | 39% | yes |
| **Drive**, with others in the car for some of the way | 28% | yes |
| **Park and ride**: drive to a station, and go on by train or ferry | 1% | yes |
| **Passenger**: somebody else drives | 17% | no |
| on foot, by bike, by transit, school bus or taxi | 15% | no |

**Why it matters.** With drivers and passengers in one mode, a passenger's tour would take the car too. It would stand at a school or a cinema, and whoever
could drive it would have to take the bus.

## Every car comes home

Whoever leaves in a car comes back in it, because it stands where they left it:

- **On a tour by car every trip is by car.** Only a walk within a zone leaves the car where it is, such as to a shop around the corner.
- **Park and ride has [one station](brisbane-network.md#check-the-times-before-you-use-them)**, for the way there and the way home. A stop on the way home is reached
  from there.

It takes no code. The travel times have a table of the best stations, and the specs go by way of it: `ov.` is the way to the station, and
`vd.` the way on from it.

```yaml
# models/trip_mode_choice.yaml
od: {orig: chooser.origin, dest: chooser.destination, via: chooser.station, period: chooser.trip_period}
attributes:
  PARK_RIDE:
    ride: where(chooser.outbound, ov.CAR_TIME + vd.TRANSIT_RIDE, ov.TRANSIT_RIDE + vd.CAR_TIME)
```

## Does it agree with the survey?

![Share of the drivers' tours that take a car of the home where it has fewer cars than drivers, by what the tour is for, in the survey and in the run](_static/brisbane/takes-the-car.svg)

In seven of the nine kinds of tours the model is within 3 points of the survey. Two have the car too often: tours to take somebody somewhere, 95% of
them and 89% in the survey, and leisure, 55% and 50%. No model was fitted to any of these numbers.

| In the run of [the calibrated models](brisbane-calibration.md) | |
| --- | ---: |
| Homes with a car where a tour finds none | 4.5% |
| These tours go as somebody's passenger | 50% |
| by transit | 26% |
| on foot or by bike | 21% |
| by taxi or school bus | 3% |
| **Homes with a car that have more out than they own** | **none** |

A driver brings 0.39 passengers on average, and between 0.40 and 0.43 in the survey.

## On the roads

[The region's traffic](brisbane-roads.md) gets one car for each trip that somebody drives, to a station too. A passenger adds none, as they are in one of those.

## What it leaves out

- **Who drives the passenger**, but for a child on the way to school or home, [who goes with a parent](brisbane-lifts.md). For other lifts the model doesn't pair the two. [Another example](brisbane-tasha.md) does.
- **A car from work, or a friend's**, beside the home's own. In 1% of the survey's homes with a car more of them are out at once than the home owns, and in none of
  the run's. (Who has no car at home drives now and then, as in the survey.)
- **Which car it is.** All cars of a home are the same here.
