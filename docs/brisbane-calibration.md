# Calibrate, and test on what it has not seen

**The models learned from 2017 to 2024. Calibration moves some of their constants, so that a run does what people did in 2025 and 2026.**
Then the only fair question is how the model does on something that it was not adjusted to. So we kept some back.

![Two thirds of the households of 2025 and 2026 give the targets of five calibrations, which move the constants of the estimated models. The run is tested on the other third, on tickets and on the census](_static/brisbane/calibrate.svg)

## Is it better?

**Yes, in 12 of the 15 things that we count.** The other three (what other tours are for, how far they go, and tours made
together) are up to a point further off than before. In all 15 the run is now within a point of how close the rest of the survey is. The
largest gain is how far from home people work: half of the tours to work go further than 12.5 km. The survey says 12.4, and the estimated
models said 15.5.

![For fifteen things that are counted, how much of the run differs from the households kept aside, before and after the calibration](_static/brisbane/nearer.svg)

**How to read it.** 10% means that one in ten tours, trips or people would have to be in another group for the run to match. The black
line is how far the *survey's own* other households are from the ones kept aside. Two samples of people never agree completely, so
no model can be expected to get far left of it. (Some of the synthetic households were copied from
the ones kept aside, so this tests what people do, and not who they are.)

![Share of trips by hour of departure, in the survey kept aside and in the run before and after the calibration](_static/brisbane/calibrated-hours.svg)

### On tickets, which are no survey at all

Translink publishes how often its cards and tickets are used. No target knows of them, so they test the model from outside.

![Boardings of buses, trains, trams and ferries on a weekday, in thousands, by tickets and in the run before and after](_static/brisbane/boardings.svg)

**The total is as far off as before, on the other side**: 7% too many before the calibration, and 6% too few after. And the day has the
wrong shape: too many board early, and too few in the middle of the day and in the evening. The survey has the same fault. It has 23% of its trips by
transit between 8:30 and 15:00, and the tickets have 33%. A calibration to a survey copies what the survey misses, and only another
source can show it. Visitors to the city are one group that no household survey asks.

## Five stages, in the order of the day

A model that chooses early changes everything after it. So each stage starts from what the one before it found, and moves only its own models.

| Stage | What a run must match | What may move | Matched |
| --- | --- | --- | ---: |
| `homes` | cars, who works at home and how often, how far work and school are | constants, and how a kilometre counts | 47 of 47 |
| `day` | who goes to work, goes out or stays, how many tours for what | constants by kind of person and purpose | 51 of 57 |
| `hours` | when tours leave, and leave for home | one number for each hour or group of hours | 176 of 191 |
| `tours` | how far other tours go, and how all tours travel | constants by mode, and how a kilometre counts | 76 of 76 |
| `trips` | stops on the way, and how each trip travels | constants by stop and mode | 50 of 53 |

A number counts as matched when it is within its tolerance, or within twice the error that the survey itself has with so few people.
**The estimates stay as they were.** What moved is in a project of its own,
[`calibrated/`](https://github.com/asiripanich/choicegraph/tree/main/examples/brisbane/calibrated), which takes everything else from
`project/`.

```console
$ uv run choicegraph run examples/brisbane/calibrated --name base
$ uv run --extra aequilibrae python examples/brisbane/check.py examples/brisbane/calibrated/runs/base
```

[Make the model again](brisbane-reproduce.md) has the one command that does all five. [Calibration](calibration.md) says how
`choicegraph calibrate` works.

## What did not come right

24 of the 424 numbers stayed outside, and nothing that may move brings them all in. By our estimate about 12 of them could come in, but
the others would then be further from the survey: the sum of the squared gaps would more than double. Most rest on few people or few hours. These say something:

- **Students who go to work.** Of the university students who went to work or class on a day, one in four went to work, and one in twenty in
  the model. Their constants are shared with school pupils who may work. Only 75 students stand behind that number, so we did not give them
  their own.
- **Pick-ups at 13:00.** The model has twice as many as the survey, because it has one number for 12:00 to 14:00.
- **Tours by park-and-ride and ridehail.** Some of their trips are by another mode than in the survey. Few people in the survey go this way.
- **Transit by the hour**, as the tickets show. We left it as it is, because the tickets are for the test.

## What is left to check against

The survey of 2025 and 2026 has now been used. That it agrees with the model says little, because we made it agree. Nothing was
adjusted to these, and **they should stay out of any calibration, or nothing is left to say whether the model is right**:

| Not calibrated to | What it tests | Now |
| --- | --- | --- |
| **The third of the households kept aside**, 1,527 of them | every step of the day, but with the same questions and faults as the rest of the survey | tested above |
| **Tickets** of buses, trains, trams and ferries | how many ride, and when | tested above |
| **Where people work, census 2021** | who goes from which area to which. (How many work in each area is given to the run) | 94% of the workers go between the same two areas, and 91% before |
| **Traffic counts** on state roads | the number of cars, and where | after the model's own trips make the traffic |
| **The census tables of people**, from January 2027 | cars and workers in each suburb | when they replace the synthetic people |

Two thirds and one third come from the same survey, so if it missed a kind of person, both parts did. Tickets and counts do not have
that fault, which is why the next step is the roads.

We did look at the third kept aside and at the tickets while we worked. They showed [a fault in the survey's tables](brisbane-run.md#what-only-a-run-could-show),
which we corrected for all years, and then did everything again. No number was moved to fit them.

## Do the same in your project

- **Keep some aside before you start**, and choose it by a rule: here, every third household by its number. We thought of adjusting
  to one year and testing on the other. But the survey's two years differ from each other (44% and 39% of the households have one car), so
  that would have tested the survey and not the model.
- **Give each number the tolerance it deserves.** One that rests on 70 people moves by chance, and a model that follows it learns noise.
- **Do not let a shift turn a sign around.** Without a bound, some of ours made a longer way to school attractive.
- **Look at what moved a lot.** A big shift is a message from a model. In our model one in four students
  who went out both worked and studied that day, and in the survey one in 400. The fit had only seen the places that people went to
  that day, so it never learned how rare that is.
