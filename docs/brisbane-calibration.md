# Calibrate, and test on what it has not seen

**The models learned from 2017 to 2024. Calibration moves some of their constants, so that a run does what people did in 2025 and 2026.**
Then the only fair question is how the model does on something that it was not adjusted to. So we kept some back.

![Two thirds of the households of 2025 and 2026 give the targets of six calibrations, which move the constants of the estimated models. The run is tested on the other third, on tickets and on the census](_static/brisbane/calibrate.svg)

## Is it better?

**Yes, in 11 of the 14 things that we count.** The other three (tours made together, how far tours go that are not to work or school, and when tours leave) are up to a
point further off than before the calibration. In 13 of the 14 the run is now within a point of how close the rest of the survey is, and in when tours leave it is 1.4 points
further. The largest gain is how far from home people work: half of the tours to work go further than 12.5 km. The survey says 12.4, and the estimated
models said 15.4.

![For fourteen things that are counted, how much of the run differs from the households kept aside, before and after the calibration](_static/brisbane/nearer.svg)

**How to read it.** 10% means that one in ten tours, trips or people would have to be in another group for the run to match. The black
line is how far the *survey's own* other households are from the ones kept aside. Two samples of people never agree completely, so
no model can be expected to get far left of it. (Some of the households of the run were copied from
the ones kept aside, so this tests what people do, and not who they are.)

![Share of trips by the half hour in which they leave, in the survey kept aside and in the run before and after the calibration](_static/brisbane/calibrated-hours.svg)

### On tickets, which are no survey at all

Translink publishes how often its cards and tickets are used. No target knows of them, so they test the model from outside.

![Boardings of buses, trains, trams and ferries on a weekday, in thousands, by tickets and in the run before and after](_static/brisbane/boardings.svg)

**The total is 6% too high**: 627,000 boardings, and 592,000 by the tickets. Before the calibration it was 18% too high. And the day has the
wrong shape: too many board in the two peaks, and too few in the middle of the day and in the evening. The survey has the same fault. It has 25% of its riders on
transit between 8:30 and 15:00, and the tickets have 33%. A calibration to a survey copies what the survey misses, and only another
source can show it. Visitors to the city are one group that no household survey asks.

### On the census, suburb by suburb

The census counted the cars of every home in 2021.

![Homes by number of cars, in the census and in the run before and after the calibration, and for each of 318 suburbs the share of homes with two cars or more, in the census and in the calibrated run](_static/brisbane/cars-by-suburb.svg)

- **How many cars there are is a target, from the census.** The survey of 2025 and 2026 hears from too few homes with three cars or
  more: it has 9% of them, where the census has 20%. So a calibration to the survey would take them away.
- **Where they are is still a test.** No model was given the cars of a suburb. From suburb to suburb the run goes up and down with the census (a correlation of
  0.81 to 0.93, for each number of cars), and 6% of a suburb's homes have another number of cars than in the census.

**A calibration is as good as its targets.** Where a count of everyone exists, take it before a survey of 5,000 homes.

## Six stages, in the order of the day

A model that chooses early changes everything after it. So each stage starts from what the one before it found, and moves only its own models.

**The roads come first.** The models as estimated go round [the loop with the roads](brisbane-roads.md) until the travel times settle, and all six stages read those
times. So a run of the calibrated models, which makes its own traffic, starts close to where it ends.

| Stage | What a run must match | What may move | Matched |
| --- | --- | --- | ---: |
| `homes` | cars (to the census), who works at home and how often, how far work and school are | constants, and how a kilometre counts | 47 of 47 |
| `rides` | [who drives the children](brisbane-lifts.md) to school, and home, at three ages | constants by who drives, on the way or only for it | 18 of 18 |
| `day` | who goes to work, goes out or stays, how many tours for what | constants by kind of person and purpose | 57 of 57 |
| `hours` | when tours leave, and leave for home | one number for each half hour or group of them | 159 of 168 |
| `tours` | how far other tours go, and how all travel but the children whom a parent drives | constants by mode, and how a kilometre counts | 74 of 74 |
| `trips` | stops on the way, and how each trip travels | constants by stop and mode | 47 of 49 |

A number counts as matched when it is within its tolerance, or within twice the error that the survey itself has with so few people.
**The estimates stay as they were.** What moved is in a project of its own,
[`calibrated/`](https://github.com/asiripanich/choicegraph/tree/main/examples/brisbane/calibrated), which takes everything else from
`project/`.

```console
$ uv run --extra aequilibrae choicegraph run examples/brisbane/calibrated --name base
$ uv run --extra aequilibrae python examples/brisbane/check.py examples/brisbane/calibrated/runs/base
```

[Make the model again](brisbane-reproduce.md) has the one command that does all six. [Calibration](calibration.md) says how
`choicegraph calibrate` works.

## What did not come right

11 of the 413 numbers stayed outside, and nothing that may move brings them all in. `calibrate` takes the smallest sum of squared gaps that it finds, so
bringing one of them in would take others further from the survey. Most rest on few people or few hours. These say something:

- **Two hours with one number.** Nine of the eleven are hours. Of the tours that people of a home make together, 12% start for home between 19:00 and 20:00 in the survey,
  and 6% in the model, which then has too many an hour later. One number moves both hours, so what one gains the other loses.
- **Tours by kiss-and-ride and ridehail.** Some of their trips are by another mode than in the survey. Few people in the survey go this way.
- **Numbers that the survey hardly holds.** `calibrate` warns of 41 of the 226 shifts, because the targets [would hardly show it](calibration-targets.md#does-anything-hold-this-shift) if they
  were far off. Most are for modes that few people take, and for hours when few tours leave or end. School tours that leave after 17:00 are 0.2% of all in the survey, and in the
  model almost none.
- **Transit by the hour**, as the tickets show. We left it as it is, because the tickets are for the test.

## What is left to check against

The survey of 2025 and 2026 has now been used. That it agrees with the model says little, because we made it agree. Nothing was
adjusted to these, and **they should stay out of any calibration, or nothing is left to say whether the model is right**:

| Not calibrated to | What it tests | Now |
| --- | --- | --- |
| **The third of the households kept aside**, 1,527 of them | every step of the day, but with the same questions and faults as the rest of the survey | tested above |
| **Tickets** of buses, trains, trams and ferries | how many ride, and when | tested above |
| **Where people work, census 2021** | who goes from which area to which. (How many work in each area is given to the run) | 94% of the workers go between the same two areas, and 91% before |
| **Traffic counts** on state roads | the number of cars, and where | next, now that [the model's own trips make the traffic](brisbane-roads.md) |
| **Which suburbs have the cars, census 2021** | who owns none, one, or more. (How many there are in all is a target) | tested above: 6% of a suburb's homes are off |

Two thirds and one third come from the same survey, so if it missed a kind of person, both parts did. Tickets and counts do not have
that fault, which is why the next step is the counts.

We did look at the third kept aside and at the tickets while we worked. They showed [faults in the tables and the models](brisbane-run.md#what-only-a-run-could-show),
which we corrected, and then did everything again. No number was moved to fit them.

## Do the same in your project

- **Keep some aside before you start**, and choose it by a rule: here, every third household by its number. We thought of adjusting
  to one year and testing on the other. But the survey's two years differ from each other (44% and 39% of the households have one car), so
  that would have tested the survey and not the model.
- **Give each number the tolerance it deserves.** One that rests on 70 people moves by chance, and a model that follows it learns noise.
- **Leave out what nothing may move.** How people travel on tours from work was a target of ours at first. The survey has 55 such tours, and none of
  the constants that may move is theirs. It ended a hair outside its tolerance. To win that hair, `calibrate` took six other constants to their limits.
- **Count only those whom a constant can move.** A child whom a parent drives is a passenger, whatever the constants of the modes are. When we counted these children
  too, a ride with somebody else's parent went up to 26% of the children whom nobody of the home drives, and the survey has 12%. So the target for the modes to school leaves
  out the children whom a parent drives.
- **Set limits.** Without a bound, some of our shifts made a longer way to school attractive. And a mode's constant may move by 2 at most, so that a way of
  travel which few people of the survey chose stays a choice in your scenarios.
- **Look at what moved a lot.** A big shift is a message from a model. One of ours took 4.4 from the constant of a day with both work and class,
  because the fit [knew a school only of those who went there that day](brisbane-run.md#what-only-a-run-could-show). We repaired the model, and not only
  its constant.
