---
name: choicegraph-calibrate
description: Make a choicegraph model match what was observed - calibrate coefficients to targets, a survey or traffic counts, estimate them from a survey's choices, compare specifications, and validate the base run against data that was not used. Use when someone says the model has too many or too few of something, wants to match targets, counts, a census or a survey, has a survey to estimate from, or asks whether the model is validated.
---

# Calibrate, estimate and validate

| The user has | Do |
|---|---|
| totals or shares that the model should meet, or traffic counts | calibrate: `choicegraph calibrate` moves constants until they are met |
| a survey of what people chose | estimate: `choicegraph estimate` finds the coefficients that make those choices most likely |
| data that neither of the two used | validate: `choicegraph validate` says how close the base run is |

The project has to run first: see the `choicegraph-projects` skill.

**Survey and household files can hold real people.** All that you print goes to the company that runs your model. Print the header alone first
(`head -1 FILE`), then load only the columns that the job needs, and print totals and shares, never rows. Never print names, phone
numbers, addresses or coordinates. Leave out groups of fewer than 20 people. If a file holds such columns, tell the user that choicegraph
does not need them, and suggest a copy without them, kept out of Git.

Read a reference page when you need its rules, not all of them first. `choicegraph COMMAND --help` has every option of a command.

- `reference/calibration.md`: `choicegraph calibrate` step by step; `reference/calibration-targets.md`: targets from a survey or any number,
  how sure one is, several models, a loop; `reference/calibration-counts.md`: traffic counts; `reference/calibration-file.md`: every key of `calibration.yaml`.
- `reference/estimation.md`: fit coefficients to a survey's choices; `reference/estimation-models.md`: destinations, tour schedules, day patterns, joint
  tours, stops and vehicles; `reference/compare-specifications.md`: a model written in several ways, and which one fits best.
- `reference/validation.md`: every key of `validation.yaml`, and its report.
- `reference/summaries.md`: the `summary:` that a target or a measure is written with; `reference/ui-summaries.md`: one written in the app; `reference/ui-estimate.md`: an estimation in the app.

## Five steps, with the user

Calibration and estimation are the modeller's work, done together. **Stop after each step and talk**: what you saw, what you would do, what they want.

1. **Choose** the model, and the targets or the survey. Ask where the targets come from.
2. **Look** at what was observed beside the base run: `choicegraph calibrate NAME --look [COLUMN]`, `choicegraph estimate NAME --look`. By column it needs a survey project.
3. **Agree** on what may move and how far, on tolerances, or on which terms and nests to try: `choicegraph calibrate NAME --moves`,
   `choicegraph estimate NAME --coefficients`. These tell what this model has and nothing of other models, as choicegraph recommends no values. **Search the web yourself** for what
   models in use by agencies have, best of this region, and for studies that pool many. Give the link of each, and say when there is one source
   alone. If you can't search, say so, and that what you remember is not checked. Say which ideas are your own.
4. **Try** it, and each other way beside it. **Run nothing before targets, tolerances and ranges are agreed.**
5. **Judge.** Tell each line of `warnings.csv` and what it may mean, and where a number is far from what you found published. Recommend one way, or none.

One that is set up already can be read or run at once when the user asks for just that. In Python, `cg.Calibration(PROJECT, NAME)` and
`cg.Estimation(PROJECT, NAME)` do the same. The result waits in a scenario: `--accept` makes it the project's own, **only when the user asks**. Never say that the
project is calibrated because a target is met in a scenario.

## A calibration

One folder, `calibrations/NAME/`, holds `calibration.yaml` and its target CSVs:

```yaml
description: cars owned, to the household survey
targets:
  cars:
    summary: {from: households, value: auto_ownership, bins: [0, 0.5, .inf]}   # no car, one or more
    file: cars.csv
    tolerance: 0.01           # one percentage point
    widen: false              # hold to it, though the survey is less sure than that
parameters:                   # no more shifts than the targets can hold
  - {rows: {auto_ownership: "coef_asc[1|2|3|4]"}, name: any car}
```

```csv
lo,hi,target,n
0,0.5,0.688,832
0.5,inf,0.312,832
```

**Targets**

- A target is a `summary:` with a `file:` (a CSV of the summary's group columns and `target`) and a `tolerance:`, or the name of a summary that has a
  target in `models/summaries.yaml` (every run then prints `targets: NAME: N of M target rows inside`).
- `share_of: COLUMN` has a row for each value, in a CSV of that column and `target`. The model's top value, such as 4 cars, may stand for "4 or more": look at
  the alternatives of its spec. `bins:` hold values above their lower edge up to and including their upper, and the first also its lower edge, which is why
  the example cuts whole numbers at the halves (`reference/summaries.md`).
- **With a survey project** (the one an estimation reads), write `survey: ../../../survey` at the top and leave `file:` out: each target with a `tolerance:`
  is worked out from the survey, `n` included. Expansion weights, which a count or a sum needs, go in `survey: {project: ..., weights: {tours: COLUMN}}`.
- **With only numbers from a survey**, give the CSV an `n` column: all the observations of the row's group (every work tour of the car group, not the
  ones by bike). The row is then held no tighter than twice its sampling error, which can be as wide as the gap that you want to close: read `give or take` in
  `--look`, and tell the user. `widen: false` on the target keeps the written tolerance.
- `check` warns where the sampling error is 25% of the target or more. **Tell the user about those rows and let them choose**: keep them, leave a row
  out with `no` in a `use` column, or take small groups together.
- A target that no probabilities give (a Python summary, a `min` or `max`, trips by the mode of their tour) needs `link: TARGET` on the entry of
  `parameters:` that moves it (`link: {target: TARGET, direction: down}` when a higher coefficient lowers it). Each pass then reruns the models and counts it,
  with drawing noise, so keep its tolerance above that noise. Name columns under the summary's `reads:`, not whole tables, or a pass runs too far.

**What may move**

- `parameters:` names the coefficient cells: `rows: {model: "name[index/alt]"}` patterns with `*` and `a|b`, or `{re: "..."}`, with `group:`, `move:`, `bounds:`
  and `keep_sign:`. `method: log_ratio` needs a `link:` on each; `newton`, the default, does not.
- Leave time and cost as they were estimated. Set `move:` and `bounds:` for a coefficient that is no constant: the default range, 5 either way, is made for
  constants. A nest's scale `mu[NEST]` keeps its valid range by itself.
- `run: {through: MODEL}` says where a pass stops; left out, it stops after the last model that a target needs.
- What each kind of model can be calibrated to is in `reference/calibration-targets.md`.

**Run it**

1. `choicegraph check . --calibration NAME` writes every cell that may move to `calibrations/NAME/parameters.csv`.
2. `choicegraph calibrate NAME`, on a few households first with `--sample 10%`. Write counts for the whole population: a sample's are held to its share.
3. Read `runs/NAME/calibration/report.html`. `could_be_off` in `shifts.csv` names shifts that the targets barely hold: **tell the user of these, even when
   every target is met**. Add a target that tells them apart, or leave one out.
4. Stopped, or out of passes, it goes on with `choicegraph calibrate NAME --resume` (`--passes N` counts the ones done too), also after a target changed.
5. Another way is a try, `calibrations/NAME/tries/TRY.yaml`, with the keys that differ. Run it as `NAME.TRY`; `choicegraph calibrate NAME --compare` lists them all.
6. The result is the scenario `NAME`. `choicegraph calibrate NAME --accept` writes it to the project's own coefficients CSV, or, for a parent's or an
   extension's, to `coefficients/<model>.csv`, named under `coefficients:` in project.yaml.

**Traffic counts** are a target too, in a project with a road assignment: `counts: FILE.csv` in place of `summary:`, with `link_id`, `count` (vehicles in the
whole period), optional `period`, `error` (`5%`) and your own columns, and `by: [line, period]` to add rows up. It needs `link: {target: TARGET, where:
{period: AM}, direction: down}` on the constants that move it (each pass runs the loop whole). Move a few constants, never the trip matrix. Keep some counts
back in a second target with `objective: false`, and **tell the user if the gap there shrank too** (`reference/calibration-counts.md`).

In a project with a demand and supply loop, any other target's pass holds the road and transit times fixed. Run the loop first and lay its newest skims over
the project's (`skims: [skims.omx, ../runs/NAME/state/skims/iter_NN]`, a path from the folder of the skims), then calibrate with `run: {flow: NAME}`, a flow
without the loop, and run the loop with the scenario.

## An estimation

`choicegraph estimate NAME` finds the coefficients that make what a survey's people chose most likely:
plain and nested logit, with nest scales, size weights and destinations, and also tour scheduling, `cdap`, joint tour
participation, trip destination, vehicle type and vehicle allocation. Read "What it cannot do yet" in `reference/estimation.md` first,
and for tours "Tours in rounds" and for vehicles "Vehicles" in `reference/estimation-models.md`.

1. The survey is a small project of its own that `extends:` yours. Its `inputs:` name the survey's tables, with the
   observed choices as columns, and the columns that an earlier model would have chosen (a work zone, a tour's start).
2. `estimations/NAME/estimation.yaml` names `survey:` and `models:`, fitted in that order (modes before the destinations
   that read their logsum), and `parameters:` for the coefficients to fit unless a model has a `<spec>.parameters.yaml`
   beside it, as an imported one does.
3. `choicegraph check . --estimation NAME` loads no data and says what the survey lacks. Do what it says.
4. `choicegraph estimate NAME`, then read `runs/NAME/estimation/report.md`: what was fitted, what was held and why, and the choosers left out. Tell the user all three.
5. Try the new values as the scenario `NAME_estimated` (`choicegraph run . --scenario NAME_estimated`). `choicegraph estimate NAME --accept` makes them the project's own, and leaves their errors for a study: only when the user asks.
6. To try another term, nest or attribute, `choicegraph estimate NAME --new SPEC` copies the model to `estimations/NAME/specifications/SPEC/`. Edit it there, fit it with `--specification SPEC`, and read `--compare SPEC`: log-likelihood, BIC and a test beside the project's model. Look at the signs too.
   Only when the user asks: `--specification SPEC --accept` puts it in place of the project's model and lists what to fit, calibrate and run again, or `--keep-as SCENARIO` makes it a scenario (compare a policy only with a run of the same model).

## Validating the base

`choicegraph validate` compares the saved base run with data that no calibration or estimation used (`validation/validation.yaml`,
with limits that the user sets: never pick them yourself). It runs no model; the app does all of it too (Run tab, Validate it). Check the file with `choicegraph check . --validation`; data that was used is shown apart and not counted (`reference/validation.md`).

## Tell the user

Say what was fitted to what, which targets are met and which not, every warning, what you found published with its link, and that the result waits in a
scenario until they accept it. Give shares and totals, never a row of the survey. An AI chat (`choicegraph mcp`) goes through the same five steps, reads the validation, and
sees no row of a survey unless the user shares it (`ai_chat: {share_surveys: [survey]}` in `project.yaml`, theirs to decide; the open survey of the Brisbane example is shared as it comes): suggest it,
without that, when an AI may not read the survey.
