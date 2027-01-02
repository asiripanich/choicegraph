# Brisbane, the TASHA way

**One car, two parents who work, and a child who has to be at school. Who gets the car, and who drives the child?** In most activity-based
models each person chooses alone, so the car can be in two places at once. In TASHA, the model of Toronto by Eric Miller and his group,
the home plans its day together. [`examples/brisbane/tasha`](https://github.com/asiripanich/choicegraph/tree/main/examples/brisbane/tasha)
does that with choicegraph, for the people of [Brisbane](brisbane.md).

```{raw} html
:file: _generated/showcase/video-brisbane-tasha.html
```

![One home from 5 in the morning to 5 in the afternoon. Before six, Anna drives Ben to work and comes home again. Later she takes Leo to school and goes on to her own work. Ben walks from work to a shop, and rides home with somebody else. At half past three Anna fetches Leo with the car](_static/brisbane/tasha-day.svg)

*A home of the model, with names that we made up.* Ben and Anna both want the car in the morning, and it is worth most to Anna. But when Ben leaves, she and
the car are still at home, so she drives him. Then she drives to work herself, and to take Leo to school first costs her only nine more minutes. When Ben goes home, the car
is at Anna's work, and he rides with somebody else.

**It is here to learn from, and to take parts from.** For a forecast of Brisbane use [the calibrated model](brisbane-calibration.md), which is closer to the
survey.

## How a home plans its day

| | What happens | How |
| --- | --- | --- |
| **1. The kind of day** | who works, studies, goes out or stays home, and what they do together | Brisbane's own models, as they are |
| **2. Work and school** | when they begin and end. Some parents fit their hours to a child's | drawn from the survey |
| **3. What else** | errands, sport, visits. The longer somebody works, the less they do besides | a model, `own_activities` |
| **4. Into the day** | each activity finds its place: on the way to work, on the way back, or by itself. Where it happens is chosen in the same moment, between the place before and the one after | a planner in Python, and a model, `activity_place` |
| **5. The cars** | they go to the tours that make the utility of the whole home largest, [as in the calibrated model](brisbane-cars.md) | a model, `take`, and Python |
| **6. Lifts** | who has no car gets a lift from someone of the home who really drives, or finds another way for each trip | a model, `trip_way`, and Python |
| **7. The clock** | a train takes longer than a car, so whoever takes it leaves earlier and gets home later | Python |

**The four models are ordinary ones**, each a [spec](models/spec.md) and its coefficients. `choicegraph estimate` fits them to the survey, and `choicegraph calibrate` moves
their constants. What has to fit together, such as a day or the cars of a home, is in [steps of the project's own](models/write-your-own-step.md).

## What it gets right, and where it falls short

![Of 100 rides of children to other places than school, someone of the home drives at that hour for 95 in the survey, 38 in the calibrated model and 85 in this example. For every 1,000 people a day, there are 128 tours only to take someone somewhere in the survey, 139 in the calibrated model and 148 in this example](_static/brisbane/tasha.svg)

Both models are compared with homes of the survey that neither has seen. Both share the cars of a home, so no home with a car has more out than it owns. And in both a parent
really [takes the child to school](brisbane-lifts.md). But only here does somebody drive the child to sport, to a friend or to a shop too.

- **It makes too many tours to drive someone.** So people make 1.11 tours a day, and 1.07 in the survey. A parent who takes a child to a shop or to sport
  stays there too 9 times out of 10 in the survey, and 7 times out of 10 here. The others drive home, and come back.
- **When people leave is further from the survey**: the shares of the half hours in which tours leave differ by 16%, where the calibrated model's differ by 13%. That one was calibrated
  in six stages, hours included, and this one in two, without hours. How people travel is nearly as close: 9%, and 7% in the calibrated model.
- **Its cars don't go on the roads.** It takes the travel times that people gave in the survey.

With choicegraph 0.8 on a cloud machine with 4 cores and 16 GB, all 3.78 million people take 4 to 4 and a half minutes and 8 to 9 GB of memory. With `--workers 4 --blocks 16` it is
4.5 GB, and a little slower.

## Try it

In the app, pick **Brisbane, the TASHA way** under [New project](ui-start.md#a-new-project).

```{raw} html
:file: _generated/showcase/video-tasha-new-project.html
```

Or with three commands:

```console
$ choicegraph new my_tasha --from brisbane-tasha
$ choicegraph fetch my_tasha --all --run          # about 540 MB
$ choicegraph run my_tasha --sample 100000
```

```text
pick it  ──►  Create and download  ──►  Start the run  ──►  Results  ──►  Explain one home's day
```

Explain does not show the choices that the planner's own steps make as it fills a day, such as who takes the car and who gets a lift.

### Beside the survey

After [the build of Brisbane](brisbane-reproduce.md), these lines make the tables that the planner draws from, run 100,000 households in about a minute, and compare
them with the survey and with the calibrated model:

```console
$ uv run --extra aequilibrae --with access-parser==0.0.6 python examples/brisbane/tasha/survey_days.py
$ uv run choicegraph run examples/brisbane/tasha --name base --sample 100000
$ uv run choicegraph run examples/brisbane/calibrated --name models --flow models
$ uv run --extra aequilibrae python examples/brisbane/tasha/compare.py
```

[Its README](https://github.com/asiripanich/choicegraph/tree/main/examples/brisbane/tasha#readme) has the lines that fit and calibrate it again, and says what each file does.

## What is as in TASHA, and what is not

| | TASHA | Here |
| --- | --- | --- |
| **How much people do** | drawn from tables of the survey | a choice. It depends on free time, cars, children and what is near |
| **When, and for how long** | drawn from tables, then moved, shortened or drawn again until it fits | the same |
| **Where** | chosen as the activity goes into the day | the same |
| **Tours** | come out by themselves: people go home when there is time for it | the same |
| **Cars and lifts** | where the utility of the home is largest. First come drivers who are on the road anyway, then those at home | the same |
| **Modes** | each trip has its own, and a car that leaves home comes back | the same |
| **Chance** | normal errors | Gumbel errors, partly shared by the trips of one tour. So the choices are logit models, which `choicegraph estimate` can fit |

The method is from TASHA's papers and its documentation. No code of it is here.

## If you build one

- **Let parents fit their hours to a child's.** Half of the working mothers whose partner is not free that day leave together with a child. So the model decides that first,
  and then draws hours that suit the school.
- **Check what a long day at work leaves.** In the survey, workers who are away for up to 4 hours do about one more thing for themselves. After 10 to 12 hours it is one in seven.
  Our first version hardly told them apart.
- **Look at whole days, not only at shares.** Shares can be right while children ride to school and nobody drives them. [`compare.py`](https://github.com/asiripanich/choicegraph/blob/main/examples/brisbane/tasha/compare.py) counts how often that happens.

## Read more

- Roorda, Miller and Habib (2008), [Validation of TASHA: a 24-h activity scheduling microsimulation model](http://hdl.handle.net/1807/73956)
- Miller (2025), [A deep dive into an operational activity/travel demand model system](https://tmg.utoronto.ca/wp-content/uploads/2025/09/ABM-Workshop_EJMiller_UNSW_Sept-02-25.pdf), slides of a workshop
- Miller and Roorda (2003), A prototype model of household activity-travel scheduling, *Transportation Research Record* 1831
- Miller, Roorda and Carrasco (2005), A tour-based model of travel mode choice, *Transportation* 32
