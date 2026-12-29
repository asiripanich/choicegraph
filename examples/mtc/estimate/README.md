# Estimate on ActivitySim's example survey

The survey of ActivitySim's own estimation example, fitted with `choicegraph estimate`: 2,000 households of San
Francisco (190 zones) with 5,778 tours and 14,352 trips.

```bash
uv sync
uv run python examples/mtc/estimate/build.py WORK          # downloads 97 MB once
uv run choicegraph estimate modes WORK/project               # how people travel, 18 s
uv run choicegraph estimate destinations WORK/project        # where they go, 10 s
uv run choicegraph estimate frequencies WORK/project         # how many cars and tours, 4 s
uv run choicegraph estimate days WORK/project                # day patterns, joint tours, and when tours are made, 33 s
uv run choicegraph estimate stops WORK/project               # the stops on the way, 28 s
```

`WORK` is a folder of your choosing. The times are of 4 cores. The first run takes about 40 seconds longer, as it compiles. Each command prints what it did, and writes
`WORK/project/runs/NAME/estimation/report.md`.

ActivitySim made this survey with a model run, so it shows that the tool works, not how San Francisco travels.

## What is in it

`build.py` makes two projects:

| | |
| --- | --- |
| `WORK/project/` | the model: `choicegraph import activitysim` on the example's configs, with ActivitySim's coefficients, and the five folders of `estimations/` here |
| `WORK/survey/` | the survey: the example's five tables and `survey/` here |

In `survey/`:

- `project.yaml` names the survey's files and their links.
- `adapters.py` adds the columns that a run works out as it goes: how long a tour lasts, how many people make it, its
  number among the person's tours, how many trips it has.
- `packages/activitysim/package.yaml` lists the one step the models need first, accessibility.

For a survey of your own, start from these three files.

## Compared with ActivitySim

ActivitySim's tests hold its estimation tool (Larch) to published answers for this survey. Its version is the one `build.py`
downloads (commit 7a1b2a4).

**The utilities are the same.** With the coefficients the project starts with, every utility here is that of ActivitySim's
own estimation tables, for every tour and trip by every mode, and for the zones that ActivitySim samples for
its destination models (155,000 pairs of a person or tour and a zone, without its correction for the sampling). The largest
difference is 0.000004.

**The estimates are the same where both fit the same rows**:

| | Log-likelihood at the start | | Fitted | |
| --- | --- | --- | --- | --- |
| | ActivitySim | choicegraph | ActivitySim | choicegraph |
| Car ownership | -1,752.41 | -1,752.41 | -1,732.44 | -1,732.58 |
| Free parking at work | -486.13 | -486.13 | -484.09 | -484.09 |
| Work and school tours a day | -434.78 | -434.78 | -422.93 * | -422.93 |
| Tours from work | -1,351.90 * | -1,351.90 | -1,338.41 * | -1,338.41 |

\* not published: ActivitySim's tool, run with the same coefficients free as here. The estimates are within 0.003 standard
errors. The published fit of work and school tours also moves 23 coefficients that `choicegraph estimate` holds, as too few choices
tell them. The published one of tours from work starts at -339.26, as the tool loses the alternative "no tour" there, and with it 1,664 of
the 2,124 work tours.

Of the 55 coefficients of cars and free parking, 49 are within a tenth of a standard error. The other six say the same in another way:

- **The constants of one to four cars.** Everyone in this survey lives in San Francisco, so a constant only counts together
  with its San Francisco one. We hold the San Francisco one and ActivitySim moves both. The sums agree within 0.005 for one
  to three cars.
- **Four cars, with three drivers and with four or more.** Nobody with one driver has four cars, so nothing stops the constant of
  ActivitySim's fit from falling (to -375), and the terms of more drivers rise as much (to 564 and 568; here they are 6 and 10). The
  sums agree within 0.05.

**Destinations are fitted to different rows**: ActivitySim draws zones up to 30 times for each person or tour, and we take
all 190. For work it also stops the size weights at a lower limit. All 39 coefficients of distance and of the tour mode logsum
are within 1.1 standard errors. Joint tours are not compared: ActivitySim fits them together with the other tours.

**The survey's destinations look almost random.** All five destination models, fitted, are still less likely than an equal chance for
every zone (-14,378 against -13,548 for work). It is so in ActivitySim's fits too, so it is the survey: don't
read anything into these coefficients.

**Tour and trip modes differ on purpose.** ActivitySim's tool does not fit quite the model that ActivitySim runs:

| ActivitySim's tool | A run of ActivitySim, and choicegraph |
| --- | --- |
| the scale of an inner nest is its own coefficient (0.5) | it is multiplied by that of the nest around it (0.72 x 0.5 = 0.36) |
| university tours and trips are fitted with the school coefficients | they have coefficients of their own |
| trips of at-work subtours are left out | they are in |

With these three copied, the log-likelihoods at the start are the published ones (-6,470.37 for tours, -10,094.90 for
trips), and Larch and `choicegraph estimate` agree on every coefficient within 0.005 standard errors when they fit the same
ones.

105 tours and 158 trips are left out by both: they are on light or heavy rail where the example's travel times
have none at that time of day.

**A household's day and its stops**, at the coefficients the project starts with:

| Log-likelihood | ActivitySim, published | choicegraph | Why they differ |
| --- | --- | --- | --- |
| Joint tour frequency | -434.09 | -434.09 | |
| Non-mandatory tour frequency | -5,531.4 | -5,531.4 | |
| Joint tour scheduling | -185.18 | -185.18 | |
| At-work tour scheduling | -6,733.94 | -1,353.60 | the published one is not that of ActivitySim's own data, which give -1,353.60 |
| Work, school and other tour scheduling | -8,343.74, -2,372.12, -9,330.03 | -8,375.26, -2,382.51, -9,325.74 | ActivitySim's data give a second tour the first one's *simulated* hours, and ours the hours people reported |
| Day patterns | -2,414.06 | -2,378.42 | the tool looks for a pair of person types in one order, so it misses `2, 1` when the term says `1, 2`. A run of ActivitySim does not |
| Joint tour participation | -83.97 | -58.32 | [the party chooses as one](../../../docs/estimation-models.md#choices-made-together). Each candidate apart gives -83.97 |
| Stop frequency | -6,184.42 | -6,185.56 | ActivitySim looks up the household's shopping and maintenance tours by the person's number. `build.py`'s import does not |
| Trip destination | | | not comparable: ActivitySim fits samples of 30 zones, we take all 190. The distances and logsums are the same |

With ActivitySim's way copied, the day patterns start at -2,414.0585, the published number.

A nightly job (`.github/workflows/nightly.yml`) fits the 24 models again when code changed. It fails when a log-likelihood moves by more than 0.02,
or when one of the 39 destination coefficients is no longer within 1.1 standard errors of ActivitySim's.

`docs/capture_estimation_example.py` draws the chart in [docs/estimation.md](../../../docs/estimation.md).
