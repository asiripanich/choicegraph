# Calibrate, and test on what it has not seen

**The models learned from 2017 to 2024. Calibration moves some of their constants, so that a run does what people did in 2025 and 2026.**
Then the only fair question is how the model does on something that it was not adjusted to. So we kept some back.

![Two thirds of the households of 2025 and 2026 give the targets of five calibrations, which move the constants of the estimated models. The run is tested on the other third, on tickets and on the census](_static/brisbane/calibrate.svg)

## Is it better?

**Yes, in 12 of the 14 things that we count.** The other two (tours made together, and how far tours go that are not to work or school) are up to a
point further off than before the calibration. In 13 of the 14 the run is now within a point of how close the rest of the survey is. The
largest gain is how far from home people work: half of the tours to work go further than 12.6 km. The survey says 12.4, and the estimated
models said 15.5.

![For fourteen things that are counted, how much of the run differs from the households kept aside, before and after the calibration](_static/brisbane/nearer.svg)

**How to read it.** 10% means that one in ten tours, trips or people would have to be in another group for the run to match. The black
line is how far the *survey's own* other households are from the ones kept aside. Two samples of people never agree completely, so
no model can be expected to get far left of it. (Some of the households of the run were copied from
the ones kept aside, so this tests what people do, and not who they are.)

![Share of trips by hour of departure, in the survey kept aside and in the run before and after the calibration](_static/brisbane/calibrated-hours.svg)

### On tickets, which are no survey at all

Translink publishes how often its cards and tickets are used. No target knows of them, so they test the model from outside.

![Boardings of buses, trains, trams and ferries on a weekday, in thousands, by tickets and in the run before and after](_static/brisbane/boardings.svg)

**The total is 4% too high**: 617,000 boardings, and 592,000 by the tickets. Before the calibration it was 14% too high. But the day has the
wrong shape: too many board early, and too few in the middle of the day and in the evening. The survey has the same fault. It has 25% of its riders on
transit between 8:30 and 15:00, and the tickets have 33%. A calibration to a survey copies what the survey misses, and only another
source can show it. Visitors to the city are one group that no household survey asks.

### On the census, suburb by suburb

The census counted the cars of every home in 2021.

![Homes by number of cars, in the census and in the run before and after the calibration, and for each of 318 suburbs the share of homes with two cars or more, in the census and in the calibrated run](_static/brisbane/cars-by-suburb.svg)

- **How many cars there are is a target, from the census.** The survey of 2025 and 2026 hears from too few homes with three cars or
  more: it has 9% of them, where the census has 20%. So a calibration to the survey would take them away.
- **Where they are is still a test.** No model was given the cars of a suburb. From suburb to suburb the run goes up and down with the census (a correlation of
  0.82 to 0.93, for each number of cars), and 6% of a suburb's homes have another number of cars than in the census.

**A calibration is as good as its targets.** Where a count of everyone exists, take it before a survey of 5,000 homes.

## Five stages, in the order of the day

A model that chooses early changes everything after it. So each stage starts from what the one before it found, and moves only its own models.

**The roads come first.** The models as estimated go round [the loop with the roads](brisbane-roads.md) until the travel times settle, and all five stages read those
times. So a run of the calibrated models, which makes its own traffic, starts close to where it ends.

| Stage | What a run must match | What may move | Matched |
| --- | --- | --- | ---: |
| `homes` | cars (to the census), who works at home and how often, how far work and school are | constants, and how a kilometre counts | 44 of 47 |
| `day` | who goes to work, goes out or stays, how many tours for what | constants by kind of person and purpose | 52 of 57 |
| `hours` | when tours leave, and leave for home | one number for each hour or group of hours | 176 of 191 |
| `tours` | how far other tours go, and how all tours travel | constants by mode, and how a kilometre counts | 76 of 76 |
| `trips` | stops on the way, and how each trip travels | constants by stop and mode | 50 of 53 |

A number counts as matched when it is within its tolerance, or within twice the error that the survey itself has with so few people.
**The estimates stay as they were.** What moved is in a project of its own,
[`calibrated/`](https://github.com/asiripanich/choicegraph/tree/main/examples/brisbane/calibrated), which takes everything else from
`project/`.

```console
$ uv run --extra aequilibrae choicegraph run examples/brisbane/calibrated --name base --blocks 4 --workers 2
$ uv run --extra aequilibrae python examples/brisbane/check.py examples/brisbane/calibrated/runs/base
```

[Make the model again](brisbane-reproduce.md) has the one command that does all five. [Calibration](calibration.md) says how
`choicegraph calibrate` works.

## What did not come right

26 of the 424 numbers stayed outside, and nothing that may move brings them all in. `calibrate` takes the smallest sum of squared gaps that it finds, so
bringing one of them in would take others further from the survey. Most rest on few people or few hours. These say something:

- **Students who go to work.** Of the university students who went to work or class on a day, one in four went to work, and almost nobody in
  the model. Of the students of 2017 to 2024 who had a workplace and a school to go to, nobody only worked, so the fit took it for something that does not
  happen. Their constants are shared with school pupils who may work. Only 75 students stand behind that one in four, so we did not give them
  their own.
- **Pick-ups at 13:00.** The model has twice as many as the survey, because it has one number for 12:00 to 14:00.
- **Tours by park-and-ride and ridehail.** Some of their trips are by another mode than in the survey. Few people in the survey go this way.
- **More cars out than there are.** In 3% of the homes, at some hour more cars are away than the home has. In the survey it is under 1%. Each
  person chooses a mode alone, as in ActivitySim, and does not see that the car is taken.
- **Numbers that the survey hardly holds.** `calibrate` warns of 31 of the 213 shifts, because the targets [would hardly show it](calibration-targets.md#does-anything-hold-this-shift) if they
  were far off. Most are for hours when few tours leave or end, and for places within 2 km. School tours that leave after 17:00 are 0.2% of all in the survey, and in the model
  almost none.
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
- **Do not let a shift turn a sign around.** Without a bound, some of ours made a longer way to school attractive.
- **Look at what moved a lot.** A big shift is a message from a model. In our model one in four university students
  who went to work or class did both on that day, and in the survey one in 400. The fit had only seen the places that people went to
  that day, so it never learned how rare that is.
