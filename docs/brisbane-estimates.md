# The estimates

**The survey's people chose, and the fit finds the coefficients that make those choices most likely.** [`choicegraph estimate`](estimation.md)
fitted 28 models on the years 2017 to 2024: 1,809 coefficients, in nine estimations that take 15 minutes together.

![The mode choice models are fitted first, then the models of where people go, when they work and who drives the children, which read how easy each way is. The others can be fitted at any time](_static/brisbane/order.svg)

The order matters in one place. Where people go depends on how easy a zone is to reach, and the mode choice model works that out. So `modes`
is fitted and accepted first:

```console
$ choicegraph estimate modes project
$ choicegraph estimate modes project --accept
$ choicegraph estimate destinations project
```

## Does it look like Brisbane?

![Share of tours by car, on foot, by bike and by transit for five distances, in the survey and in the model](_static/brisbane/modes-by-distance.svg)

![Share of workers by distance to work, in the survey and in the model](_static/brisbane/to-work.svg)

**Draw this before you believe a fit.** The first version had the right number of transit tours and a good log-likelihood. The
picture showed that it gave tours under 2 km four times too many, and long ones too few. Two terms put it right: hardly anyone takes a bus for a very short
trip, and every kilometre by car costs money.

## What the numbers say

A coefficient by itself says little. Divided by the one of a minute on board, it becomes minutes, for tours to work here:

| For a tour to work | feels like | likely between |
| --- | ---: | ---: |
| a minute walking to a stop or waiting there | 1.9 minutes on board | 1.4 and 2.6 |
| a minute walking the whole way | 3.3 minutes | 2.6 and 4.3 |
| 10 km of driving, beside its time | 11 minutes | 9 and 14 |
| transit since Covid, to someone who walks to the stop | 30 minutes **more** | 20 and 43 |
| fares of 50 cents, since August 2024 | 20 minutes **less** | 5 and 38 |

- **Some of these are uncertain.** [What that does to a forecast](how-sure.md#brisbane-a-forecast-with-its-range) is worked out too. The 50-cent fare has been there for the last five months of the years we fitted on, so its range is wide. The base
  year, which [the calibration](brisbane-calibration.md) uses, will tell more.
- **Working from home** depends most on the industry: common in IT and finance, rare in transport, hotels and restaurants.

## The ways by car are in a nest

**Someone who can't drive alone today takes a lift sooner than the bus.** So the four ways by car share a *nest*: when one of them gets worse, most of its tours go to the
other three.

![Of 100 tours that stop driving alone when it gets a little worse, 69 go on in a car: 55 drive with others and 14 ride along. 14 walk, 11 go by transit, 4 cycle and 2 take a taxi or a school bus](_static/brisbane/by-car-nest.svg)

With no nest the same survey gives 62 in place of 69. How much the four have in common is one more number, the scale of the nest: 0.71, give or take 0.05, where 1 would mean nothing. It makes the choices of the survey much more
likely (log-likelihood -40,168, and -40,259 without it).

```yaml
# models/tour_mode_choice.yaml
type: nested_logit
nests:
  by_car: car       # of sets: DRIVEALONE, SHARED2, SHARED3, RIDE
```

**This is how we found it:** [five ways to write the model](compare-specifications.md), each fitted to the same survey and set beside the others. A nest for bus, train and ferry added
nothing, so there is none.

## What the tour is for counts on every trip of it

**Who drives with others is not with them all the way.** One trip may be alone, before a friend is picked up or after a child is dropped off. How often depends on what the tour is for, so on tours by
car the model of each trip knows it too, in six groups: work, study, taking somebody, errands, leisure, and tours from work. These are the largest differences that it finds:

| Of the trips on these tours | Survey | Model | Without the purpose |
| --- | ---: | ---: | ---: |
| from work, driving with one other person: driven alone | 17% | 17% | 43% |
| to work, driving with two others or more: driven alone | 60% | 60% | 51% |
| taking somebody somewhere, as a passenger: three or more in the car | 63% | 63% | 54% |

```yaml
# models/trip_mode_choice.yaml
keys:
  tour_for: {from: chooser.tour_for, values: [work, study, escort, errands, leisure, atwork]}
utilities:
- p.shared2_for[tour_for, alt] * (chooser.tour_mode == 'SHARED2')
```

Four more groups, one for each purpose, explain little more for the numbers that they add. By bus and train the purpose says too little, so it is not there.

## A parent's workplace counts for the school

**Children of teachers often go to school where the parent teaches.** In the survey, 27 of 100 children with a parent who works in education go to school in the zone where that
parent works. Of other children it is 2 of 100. So workplaces are chosen first, and then the model of schools reads three things about them:

| What counts for a school | For whom |
| --- | --- |
| how far it is from a parent's workplace, the one nearer to the school | every child: a km from there counts for about an eighth to a sixth of a km from home |
| that it is in the zone where a parent works | every child, and most for child care |
| that a parent who works in education works there | pupils of primary and high schools |

- **This needs teachers who work at schools.** Schools and colleges count by themselves for people who work in education, who also live nearer to their work.
- **It is the parent's own workplace that counts.** With a neighbour's in its place, the fit is no better than without any.
- **The survey knows the workplace only of parents who went there that day.** The others count as if it were not known.

## The dwelling and the line of work count

**Where people live says how many cars they have, and what they do for work says where they do it.** So both models read it.

![Cars of a home in the survey: house 1.72, townhouse 1.20, flat 1.15. People who work within 2 km of the city centre: offices 33%, health 10%, trades 9%, shops and food 5%, education 5%](_static/brisbane/who-has-what.svg)

- **Cars.** The model reads the kind of dwelling, who works full time and part time, who works in construction, who has no licence and who is 75 or older.
  Having a car at all is one choice and how many is the next, so the numbers from 1 share a nest.
- **Workplaces.** Each of six lines of work has its own places, its own way with distance and its own share in the city centre. A health worker looks for hospitals and clinics, and someone in a shop
  for shops and cafes.
- **Who works at home more days lives further from work.** A kilometre counts a little less for each day at home.

**Which zones does a worker choose among?** A run draws 30 of the 2,121, with a simpler model that has a price on each km in place of the logsum of mode choice. With nothing in its
place the draws go too far, and the mean way to work is 21.3 km for the survey's workers, who travel 18.6. With the price it is 18.8, and 19.0 among every zone.

**Are commutes learned too short?** The survey knows a workplace only for people who went there that day, and those who stay at home more often live further away. We gave the people who were seen the weight of
those like them who were not: by days at home, hours, industry, sex and year. The mean way to work grows from 18.6 to 18.8 km, so hardly. Nothing here can correct for what the survey does not ask.

## What kind of day it is, and whose

**On a day of work or school, people stay near home for everything else.** The models of the day read what the person does that day, the age and the line of work.

![In the survey, other tours go 6.2 km on a day of work or school and 7.5 on others. Trades leave for work before 7:00 on 62% of work days, health 33%, offices 29%, shops and food 27%, education 22%](_static/brisbane/who-when-where.svg)

| Model | What counts |
| --- | --- |
| Where other tours go | a km weighs more on a day of work or school, for women and for children, and less for people who go together. Shoppers go where many shops, cafes and services are side by side |
| How many other tours | workers who don't go to work that day go out less for leisure or to take somebody. People who live alone, and Fridays, have more meals out and visits. More places within a walk, more tours |
| When people work | schools before the bell and until it rings again, shops later, offices longer. People who work at home on other days have shorter days at work |
| When other tours are | women, people under 35 and workers who don't go to work that day each have their own hours |
| Who goes out | the line of work, and how much there is within a walk |
| Who always works from home | people who live further from the city, more often |

- **The zones for these tours are drawn like those for work**, with a price on each km. So 30 zones give nearly the same distances as every zone: 6.9 and 6.8 km for leisure, 5.9 and 6.0 for shopping.
- **Each was tried on homes that were not in the fit.** Terms stay where the model then says the choices of those homes better. Days at home for office workers did not, and is out.

## The day counts in half hours

**Of 100 pupils, one leaves school between 14:00 and 14:30, and 18 in the half hour after that.** To the hour they would look the same. So a tour leaves home in one of 40 half hours, from 4:00 in
the morning to 23:30, and leaves for home in the same one or a later one.

```{raw} html
:file: _generated/showcase/video-half-hours.html
```

![Share of workers who leave home, and of pupils who leave school, in each half hour: the survey and the model](_static/brisbane/half-hours.svg)

The models number them by twice the clock, so 17 is 8:30. One line tells the app, which then shows times:

```yaml
# entities.yaml, the derived columns of the trips
clock: depart / 2
```

- **More numbers are fitted, and the survey carries them.** Where fewer than 10 people left in a half hour, it shares its number with the next ones.
- **A run takes a little longer.** All 1.47 million homes choose their whole day in 4 and a half minutes on four cores, and in under 4 with whole hours. 100,000 homes take about 40 seconds either way.
- **Minutes would be too fine.** People round when they answer: 46 of 100 trips are said to leave at a full or a half hour, and 91 at a multiple of five minutes.

## How well each model fits

<details>
<summary>All 28 models (two rows hold two that share their coefficients)</summary>

Rho-squared is against equal shares: 0 is no better than a throw of the dice, and 1 is a perfect guess. A model with one common answer, such as "no tours from work",
gets a high one easily, so compare it only between versions of the same model. Where a run draws 30 zones, it is over the drawn ones.

| Model | Estimation | Choices | Fitted coefficients | Rho-squared |
| --- | --- | ---: | ---: | ---: |
| Cars owned | `long_term` | 31,695 | 62 | 0.52 |
| Always works from home | `long_term` | 16,399 | 27 | 0.60 |
| Days a week worked from home | `long_term` | 14,849 | 30 | 0.54 |
| Who goes to work or school, or stays in | `days` | 27,320 | 151 | 0.36 |
| Tours to work and school | `days` | 34,081 | 16 | 0.85 |
| Tours made together | `days` | 14,977 | 23 | 0.65 |
| Adults, children or both | `days` | 6,173 | 25 | 0.55 |
| Who comes along | `days` | 6,173 | 10 | 0.26 |
| Other tours | `days` | 55,501 | 99 | 0.77 |
| Mode of a tour, also from work | `modes` | 58,690 | 217 | 0.59 |
| Mode of a trip | `modes` | 113,077 | 87 | 0.35 |
| Who drives a child to school | `rides` | 9,457 | 28 | 0.45 |
| Who drives a child home | `rides` | 9,408 | 27 | 0.56 |
| School | `destinations` | 12,249 | 32 | 0.48 |
| Workplace | `destinations` | 16,138 | 45 | 0.31 |
| Where other tours go, alone or together | `destinations` | 26,929 | 56 | 0.45 |
| Where tours from work go | `destinations` | 858 | 16 | 0.58 |
| Where stops are | `trips` | 15,526 | 41 | 0.41 |
| Times of school tours | `times` | 12,063 | 149 | 0.50 |
| How long a drive to school and back takes | `times` | 5,335 | 16 | 0.43 |
| Times of joint tours | `times` | 5,836 | 184 | 0.19 |
| Times of other tours | `times` | 24,526 | 283 | 0.20 |
| Times of tours from work | `times` | 1,026 | 20 | 0.22 |
| Times of work tours | `work_times` | 22,322 | 80 | 0.24 |
| Tours from work | `stops` | 22,214 | 35 | 0.89 |
| Stops on the way | `stops` | 70,588 | 50 | 0.73 |

</details>

## When a fit looks wrong

`report.md` in `runs/NAME/estimation/` has every coefficient with its standard error. These are the faults we met, and what we did.

| What the report shows | Why | What we did |
| --- | --- | --- |
| More minutes make a mode better, for one purpose | too few tours of that purpose to tell | one coefficient for several purposes |
| A constant runs far below zero | almost nobody in the survey chose it | made it unavailable, or held it at a small share |
| A constant runs far above zero, and others with it | class was available only to those whose school the survey knows, and they are those who went there that day | made it available to everyone who studies |
| "Too few choices tell" | under 10 people chose it, or could have | left it at its starting value |
| "Only moves together with others" | two terms say the same thing | took one out, or left it at its starting value |
| A long way makes a workplace a little more attractive | past 25 km few people work, and other terms say how far they go | held it at 0 |
| How easy a place is to reach counts more than 1, or less than 0 | the model would react the wrong way to a new road | held it at 1 |
| A nest's scale is 0 or 1, as for bus, train and ferry | the options are the same, or have nothing in common | took the nest out |

## What is not right yet

- **Three terms of the model of where stops are** say nothing. A longer way repels, but the fit cannot tell whether it does so more by transit,
  for people who go together, or for the first kilometres.

## What was left out

- **What a stop is for and when its trips leave**: shares of the survey, by the kind of tour, in place of models.
- **Vehicle type**, and **who drives a child to sport or to a friend**: left out on purpose. [Who drives them to school](brisbane-lifts.md) is in.
- **Free parking at work and transit passes**: the survey does not ask.
- **Money**: the survey has no fares and no fuel, so distance stands for them. Income was asked from 2021 only, and half of the people or more did not say.
