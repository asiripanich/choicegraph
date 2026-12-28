# The estimates

**The survey's people chose, and the fit finds the coefficients that make those choices most likely.** [`choicegraph estimate`](estimation.md)
fitted 25 models on the years 2017 to 2024: 1,304 coefficients, in eight estimations that take 7 minutes together.

![The mode choice models are fitted first, then the models of where people go and when they work, which read how easy each zone is to reach. The others can be fitted at any time](_static/brisbane/order.svg)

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
| a minute walking to a stop or waiting there | 1.7 minutes on board | 1.3 and 2.2 |
| a minute walking the whole way | 3.0 minutes | 2.4 and 3.8 |
| 10 km of driving, beside its time | 11 minutes | 9 and 13 |
| transit since Covid, to someone who walks to the stop | 28 minutes **more** | 20 and 39 |
| fares of 50 cents, since August 2024 | 16 minutes **less** | 3 and 30 |

- **Some of these are uncertain.** [What that does to a forecast](how-sure.md#brisbane-a-forecast-with-its-range) is worked out too. The 50-cent fare has been there for the last five months of the years we fitted on, so its range is wide. The base
  year, which [the calibration](brisbane-calibration.md) uses, will tell more.
- **Working from home** depends most on the industry: common in IT and finance, rare in transport, hotels and restaurants.

## How well each model fits

<details>
<summary>All 25 models (two rows hold two that share their coefficients)</summary>

Rho-squared is against equal shares: 0 is no better than a throw of the dice, and 1 is a perfect guess. A model with one common answer, such as "no tours from work",
gets a high one easily, so compare it only between versions of the same model.

| Model | Estimation | Choices | Fitted coefficients | Rho-squared |
| --- | --- | ---: | ---: | ---: |
| Cars owned | `long_term` | 31,864 | 44 | 0.52 |
| Always works from home | `long_term` | 16,528 | 26 | 0.60 |
| Days a week worked from home | `long_term` | 14,969 | 30 | 0.54 |
| Who goes to work or school, or stays in | `days` | 27,462 | 143 | 0.37 |
| Tours to work and school | `days` | 32,326 | 15 | 0.89 |
| Tours made together | `days` | 15,177 | 21 | 0.64 |
| Adults, children or both | `days` | 6,415 | 24 | 0.60 |
| Who comes along | `days` | 6,415 | 10 | 0.28 |
| Other tours | `days` | 57,339 | 83 | 0.75 |
| Mode of a tour, also from work | `modes` | 61,665 | 193 | 0.52 |
| Mode of a trip | `modes` | 144,066 | 57 | 0.51 |
| School | `destinations` | 12,264 | 24 | 0.56 |
| Workplace | `destinations` | 16,183 | 15 | 0.33 |
| Where other tours go, alone or together | `destinations` | 32,140 | 50 | 0.51 |
| Where tours from work go | `destinations` | 862 | 16 | 0.58 |
| Where stops are | `trips` | 22,193 | 41 | 0.43 |
| Hours of school tours | `times` | 12,078 | 100 | 0.57 |
| Hours of joint tours | `times` | 6,074 | 120 | 0.21 |
| Hours of other tours | `times` | 29,617 | 154 | 0.26 |
| Hours of tours from work | `times` | 1,030 | 15 | 0.26 |
| Hours of work tours | `work_times` | 22,375 | 46 | 0.30 |
| Tours from work | `stops` | 22,267 | 35 | 0.89 |
| Stops on the way | `stops` | 70,593 | 42 | 0.70 |

</details>

## When a fit looks wrong

`report.md` in `runs/NAME/estimation/` has every coefficient with its standard error. These are the faults we met, and what we did.

| What the report shows | Why | What we did |
| --- | --- | --- |
| More minutes make a mode better, for one purpose | too few tours of that purpose to tell | one coefficient for several purposes |
| A constant runs far below zero | almost nobody in the survey chose it | made it unavailable, or held it at a small share |
| A constant runs far above zero, and others with it | of the 104 students who had a workplace and a school to go to, nobody only worked | held one of them at a high value, and fitted the others |
| "Too few choices tell" | under 10 people chose it, or could have | left it at its starting value |
| "Only moves together with others" | two terms say the same thing | took one out, or left it at its starting value |
| A long way makes a workplace a little more attractive | past 25 km few people work, and other terms say how far they go | held it at 0 |
| How easy a place is to reach counts more than 1, or less than 0 | the model would react the wrong way to a new road | held it at 1 |
| A nest's scale is 0 or 1 | the options are the same, or have nothing in common | took the nest out |

## What is not right yet

- **Three terms of the model of where stops are** say nothing. A longer way repels, but the fit cannot tell whether it does so more by transit,
  for people who go together, or for the first kilometres.

## What was left out

- **What a stop is for and when its trips leave**: shares of the survey, by the kind of tour, in place of models.
- **Vehicle type and which car a tour takes**, and **children escorted to school**: left out on purpose.
- **Free parking at work and transit passes**: the survey does not ask.
- **Money**: the survey has no fares and no fuel, so distance stands for them. Income was asked from 2021 only, and half of the people or more did not say.
