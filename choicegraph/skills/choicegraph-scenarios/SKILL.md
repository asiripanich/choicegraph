---
name: choicegraph-scenarios
description: Answer what-if questions with a choicegraph project - write a scenario (a fare, a toll, a cost, a new service, a future year, a policy for one group of people), run it beside the base, compare runs in the terminal or in a Python script, say who gains and how sure the change is, study uncertainty, and find the value that meets a goal. Use when someone asks what would happen if something changed, wants two or more runs compared, or asks how far off a forecast could be.
---

# Scenarios, comparisons and studies

A scenario is the project with a few things changed, in one file. You run it beside the base and report the change **with its range**.
The project has to run first: see the `choicegraph-projects` skill. To change a model's terms, see `choicegraph-specs`.

Read a reference page when you need its rules, not all of them first. `choicegraph COMMAND --help` has every option of a command.

- `reference/scenarios.md`: write a scenario, compare it, warm starts; `reference/scenario-reuse.md`: which steps it takes from the base run.
- `reference/one-group.md`: a change for some people alone; `reference/segments.md`: compare runs for a part of the population.
- `reference/future-years.md`: a year with its own people and roads, and its policies; `reference/new-base.md`: make a scenario the project.
- `reference/other-terms.md`: a model with other terms.
- `reference/who-gains.md`: what a scenario is worth to people.
- `reference/how-sure.md`: the range of a change; `reference/studies.md` and `reference/ui-studies.md`: many runs with uncertain numbers drawn.
- `reference/find-a-value.md`: the value of one number that meets a goal.

Before you write one, say which numbers you will change and what you assume, such as the year of the money. If the project has nothing that stands for
what the user asks, say so: do not change another number in its place.

## Write and compare one

A scenario is the project with a few things changed, in `scenarios/NAME.yaml` (`reference/scenarios.md`):

```yaml
description: driving costs 25 cents a mile
constants: {costPerMile: 25}
coefficients:
  tour_mode_choice:
    coef_ivt[work]: -0.03   # name[index/alternative]; for many, a CSV beside this file: tour_mode_choice: dearer.csv
```

It may also hold `inputs:`, `skims:` and `options:`. A scenario cannot change the seed, method, steps or household sample: that is another project,
which `extends:` the base. `--scenario` also takes the path of a scenario file kept elsewhere, which ends in `.yaml`.

- **A future year:** write it once, with its own `inputs:` and `skims:`, and each policy of that year as a scenario that says `extends: 2050`
  (`reference/future-years.md`).
- **A policy for some people alone**, such as free fares from age 65, goes under `groups:`: the name of a segment of `segments.yaml`, and its own
  `skims: {times: }` and `constants:` (`reference/one-group.md`).
- **Other terms in a model:** copy its spec and CSV into `scenarios/NAME/PACKAGE/models/`, change the copy, and name the folder with `specs: NAME`
  (`reference/other-terms.md`). Compare a policy only with a run on the same model, so start the policy from that scenario.
- **Another shadow pricing method:** `steps: {school_location: {shadow_pricing: {method: expected}}}`; nothing else of a step can change there. A policy
  with that method says `extends:` of that scenario, and is compared with its run. For a study, or a run on a sample of the households, prefer `expected`.
- **When the user works from 2050 from now on,** `choicegraph promote 2050 --keep-as today` makes it the project: every scenario keeps its numbers and the
  saved runs stay good. `choicegraph new ../bay_2050 --from . --scenario 2050 --with-inputs` saves it as a project of its own, to give away or to change its
  model alone (`reference/new-base.md`).

1. `choicegraph check . --scenario NAME`.
2. Run the base and the scenario with the same sample and seed: `choicegraph run .`, then `choicegraph run . --scenario NAME`
   (`--scenario a,b` runs several, at the same time when they fit in memory). A scenario with households of its own needs a sample in percent, `--sample 10%`.
3. `choicegraph compare NAME` prints the change of every total and summary with its 95% range, from one run of each side.
   **Report a change with its range. A line marked `?` may be chance: never report it as an effect of the scenario.** One marked `*` (traffic, transit
   riders) has no range: run both with `--seeds 4` for one (saved to `runs/base/seed_K/` and `runs/NAME/seed_K/`). The range holds chance alone, not how
   sure the coefficients and inputs are: say so, and see the next section. The tables are in `runs/NAME/compare/`. It stops when the two runs are of
   another sample or seed. `--models` adds what every model chose, and `choicegraph compare A,B,C` puts several side by side, each beside the scenario that it `extends:`, else the project. In a notebook or a script, `choicegraph.compare(".", ["A", "B"])` gives the same tables as Polars data frames (`found.totals`, `found.summaries[NAME]`, `found.models[NAME]`), with the remarks in `found.notes`. A script needs the Python that choicegraph is installed in, which may not be the `python` of the shell. The total of a nest, such as all of transit, is printed by `choicegraph compare --models` alone: those tables hold the single alternatives.
4. **Who gains from it:** `choicegraph compare NAME --benefits`, in money and minutes a day by income, or `--by persons.age` (`reference/who-gains.md`). It needs `method: eet` in both runs and a `benefits:` block in the trip mode choice. The ActivitySim starters set `monte_carlo`: put `method: eet` in `project.yaml`, run both again, and say that you did (a rerun replaces `runs/base`, so ask first if the user needs the old one). When a policy's run found its shadow prices again, people change workplace or school for that reason too, and the command says so: run it with `--option keep_shadow_prices=true`, unless jobs or homes moved. That needs a method that leaves a price to keep, such as `expected`, in both runs ("Keep the shadow prices" in the same page). Another `compare` of the scenario can replace its `benefits.csv`: copy what you report. Report the minutes and the share of income beside the money, and what is left out: costs of the scenario, tolls and fares received, crashes, emissions.
5. Whom does it help? Name a part of the population in `segments.yaml` (`low_income: {households: income < 50000}`) and add `--segment low_income`: no run is made again (`reference/segments.md`). `--parts` says how much each of its changes did, on average over their orders.
6. What must a toll or a fare be to reach a goal? Don't try scenarios by hand: `choicegraph find costPerMile --between 18 73 --until 'trip_mode_choice[AUTO]' --is -5%` makes 4 to 10 runs, in the background (`reference/find-a-value.md`). Report the value **with its range**; on exit code 1 no value gives the goal: say the nearest.

A scenario runs only the steps from its change on and takes the ones before from `runs/base`; the first line says how many (`taking 33 of 45 steps from runs/base`), or why every step runs. So run the project as it is first, with the same version and data.
Its loop and shadow prices start from those of `runs/base`, or of the run of the scenario that it starts from, when that run matches, and `compare` uses
the same run. `--base RUN` names another base run for all of this, and `--cold` runs every step afresh. `--option keep_shadow_prices=true` keeps the base's prices as they are.

## How sure a result is: a study

When the question is how far a result could be off, or which assumption matters most, don't write many scenarios: write one
`studies/NAME.yaml` (`reference/studies.md`):

```yaml
description: how far could transit demand be from our forecast?
runs: 100
scenarios: [free_transit]   # optional: run with the same draws, for the range of what it changes
vary:
  constants: {costPerMile: {from: -20%, to: +50%}}
  skims: {"*_FAR": {from: -20%, to: +20%, name: fares}}
  coefficients: {tour_mode_choice: {coef_ivt: {sd: 10%}}}
  estimations: [modes]      # every coefficient that this estimation fitted, by the errors of its fit
```

1. `choicegraph study NAME --plan` checks it and says how many runs it takes; `choicegraph study NAME --runs 5` tries it.
2. `choicegraph study NAME` makes the runs. It is a long command: run it in the background, and don't edit the project
   meanwhile. Stopped, it carries on when it is given again without `--again`; a higher `--runs` adds runs. In Python, `choicegraph.study(".", "NAME")` does the same and gives tables (`done.ranges["totals"]`); `choicegraph.load_study("runs/NAME")` opens one that ran.
3. Report the range beside the project's own value, and what moves it most. **Never report `moved most by` for a line with a
   `?`**, and say which numbers were varied: what the study does not vary is not in the range.

Ask the user for the ranges, or say that they are your own guess: they decide the answer. For coefficients that were fitted prefer `estimations:`, which reads the `estimations/NAME/covariance.csv` that `choicegraph estimate NAME --accept` writes.

The Results tab of `choicegraph ui` puts several studies side by side, with each run behind a number.

## Tell the user

Say what you changed, the households and seeds of the runs, each change with its range, which lines may be chance, and what is in no range: the errors
of the model itself. Say what the scenario leaves out, such as its costs or crowding. Every number comes from a run, never from what you know of
other places. Tell totals and groups of 20 people or more, never a single household: its records may be a real one's. An AI chat (`choicegraph mcp`)
answers such questions too, for a user who wants no files.
