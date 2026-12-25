# Estimate on ActivitySim's example survey

The survey of ActivitySim's own estimation example, fitted with `choicegraph estimate`: 2,000 households of San
Francisco (190 zones) with 5,778 tours and 14,352 trips.

```bash
uv sync
uv run python examples/mtc_estimation/build.py WORK          # downloads 97 MB once
uv run choicegraph estimate modes WORK/project               # how people travel, 18 s
uv run choicegraph estimate destinations WORK/project        # where they go, 10 s
uv run choicegraph estimate frequencies WORK/project         # how many cars and tours, 4 s
```

`WORK` is a folder of your choosing. The times are of 4 cores. Each command prints what it did, and writes
`WORK/project/runs/NAME/estimation/report.md`.

ActivitySim made this survey with a model run, so it shows that the tool works, not how San Francisco travels.

## What is in it

`build.py` makes two projects:

| | |
| --- | --- |
| `WORK/project/` | the model: `choicegraph import activitysim` on the example's configs, with ActivitySim's coefficients, and the three folders of `estimations/` here |
| `WORK/survey/` | the survey: the example's five tables and `survey/` here |

In `survey/`:

- `project.yaml` names the survey's files and their links.
- `adapters.py` adds the columns that a run works out as it goes: how long a tour lasts, how many people make it, how many
  trips it has.
- `packages/activitysim/package.yaml` lists the one step the models need first, accessibility.

For a survey of your own, start from these three files.

## Compared with ActivitySim

ActivitySim's tests hold its estimation tool (Larch) to published answers for this survey. Its version is the one `build.py`
downloads (commit 7a1b2a4).

**The utilities are the same.** With the coefficients the project starts with, every utility here is that of ActivitySim's
own estimation tables, for every tour and trip by every mode, and for the zones that ActivitySim samples for
its destination models (155,000 pairs of a person or tour and a zone). The largest difference is 0.000004.

**The estimates are the same where both fit the same rows**, but for six terms of car ownership:

| | Log-likelihood at the start | | Fitted | |
| --- | --- | --- | --- | --- |
| | ActivitySim | choicegraph | ActivitySim | choicegraph |
| Car ownership | -1,752.41 | -1,752.41 | -1,732.44 | -1,732.58 |
| Free parking at work | -486.13 | -486.13 | -484.09 | -484.09 |

Of 55 coefficients, 49 are within a tenth of a standard error. The other six are the constants and two terms of four
cars. There the published answer runs off (one coefficient is 568, where ours is 10), as nobody's choice says how far to
go. `choicegraph estimate` holds the coefficients that too few choices tell.

**Destinations are fitted to different rows**: ActivitySim draws 30 times from the zones for each person or tour, and we take all 190. All 39
coefficients of distance and of the tour mode logsum are within 1.1 standard errors.

**Tour and trip modes differ on purpose.** ActivitySim's tool does not fit quite the model that ActivitySim runs:

| ActivitySim's tool | A run of ActivitySim, and choicegraph |
| --- | --- |
| the scale of an inner nest is its own coefficient (0.5) | it is multiplied by that of the nest around it (0.72 x 0.5 = 0.36) |
| university tours and trips are fitted with the school coefficients | they have coefficients of their own |
| trips of at-work subtours are left out | they are in |

With these three copied, the log-likelihoods at the start are the published ones (-6,470.37 for tours, -10,094.90 for
trips), and Larch and `choicegraph estimate` agree on every coefficient within 0.005 standard errors when they fit the same
ones.

105 tours and 158 trips are left out by both: they are on light or heavy rail where the example's travel times have none.

Two published answers are not compared: at-work subtour frequency starts at -339.26, but ActivitySim's own tables for this
survey give -1,351.90, as here. Mandatory tour frequency starts at the same -434.78, but its published fit also moves 23
coefficients that we hold.

`docs/capture_estimation_example.py` draws the chart in [docs/estimation.md](../../docs/estimation.md).
