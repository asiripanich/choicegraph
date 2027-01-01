<!-- Copied from docs/other-terms.md by scripts/update_skills.py. Edit that page, not this copy. -->

# With terms of its own

**A scenario can bring its own copy of a model: another term, another nest, another attribute. The run reads that copy in place of the project's, and everything else stays the project's.**


![The project has a spec for each model. The folder scenarios/car_nest has its own tour_mode_choice. A run of the scenario reads that one, and the project's others](https://cg.amarin.dev/stable/_images/other-terms.svg)

Use it to see what another specification does to the results before you put it into the project, or to keep two of them side by side.

A model that you fitted to a survey in another way is written here by the app: [Compare specifications](https://cg.amarin.dev/stable/compare-specifications.html#two-ways-to-write-it).

## Write it

1. Make a folder beside the scenario's file, laid out as the project's `packages/`. Copy the model's spec into it, and its CSV of coefficients:

   ```text
   scenarios/
     car_nest.yaml
     car_nest/
       activitysim/models/tour_mode_choice.yaml
       activitysim/models/tour_mode_choice.csv
   ```

2. Change the terms in the copy, as in [any spec](https://cg.amarin.dev/stable/models/spec.html). Here the ways by car go into a nest:

   ```yaml
   # scenarios/car_nest/activitysim/models/tour_mode_choice.yaml, the lines that differ
   type: nested_logit
   nests:
     by_car: car
   ```

   ```csv
   # .../tour_mode_choice.csv: one row more, the scale of the nest
   mu,by_car,0.71
   ```

3. Name the folder in the scenario:

   ```yaml
   # scenarios/car_nest.yaml
   description: The ways by car are in a nest
   specs: car_nest
   ```

Then check it, run it and compare it as any other scenario. `check` checks the copied model as it checks the project's own, and `config` lists each file that the scenario brings:

```console
$ choicegraph check . --scenario car_nest
$ choicegraph run . --scenario car_nest
$ choicegraph compare car_nest
```

## What it may hold

| In the folder | What happens |
| --- | --- |
| a spec (`.yaml`) | it stands for the project's file of the same path, for every step, logsum and sample that reads that file |
| a CSV of coefficients | it is read **as it is**: the rows that `coefficients:` in `project.yaml` changes, those of a calibration too, were for the project's CSV and don't go over this one. `check` says so |
| a spec without its CSV | it reads the project's coefficients, with the rows that the project changes |
| another file that one of these specs names | it is read from there |

- **The steps stay the project's.** A spec there keeps the settings of its step, such as `writes:` or `chunk_mb:`, and `package.yaml`, `entities.yaml`, `summaries.yaml` and Python are refused.
  Other steps are [a project that extends this one](scenarios.md#scenario-or-a-project-of-its-own).
- **`coefficients:` of the same scenario go over the copy**, and so do those of a scenario that starts from it.
- **The run keeps the folder** in its `config/`, so you can edit the scenario and still read the old run. `choicegraph status` says when an edit made the run stale.
- **The [Scenarios tab](https://cg.amarin.dev/stable/ui-scenarios.html)** of the app says under the scenario's name which models it brings.
- **It can't [become the project](new-base.md) by itself.** Copy its files into the project's `packages/`, in place of the ones there.

## Compare a policy on one model

Another model changes the results by itself. So compare a policy only with a run of **the same model**, or the change has both in it. Start the policy from the scenario that brings the model:

```yaml
# scenarios/faster_transit_car_nest.yaml
extends: car_nest
skims: {times: {TRANSIT_RIDE: 0.8, TRANSIT_WAIT: 0.8}}
```

`choicegraph compare faster_transit_car_nest` then puts it beside the run of `car_nest`, not beside the project's. This is what goes wrong without it, for faster transit in the
[Brisbane example](https://cg.amarin.dev/stable/brisbane.html), whose own model has this nest by now. Here it is a scenario of a project without one, both fitted to the same survey (50,000 households):

| Trips by transit | Before | With faster transit | Change |
| --- | ---: | ---: | ---: |
| both with the project's model | 15,977 | 19,525 | **+22.2%** |
| both with the model of `car_nest` | 15,536 | 18,993 | **+22.3%** |
| the project's model before, that of `car_nest` after | 15,977 | 18,993 | +18.9%, wrong |

Fit the models that read the changed one's logsum again too, and calibrate again, before you trust its totals ([estimation](https://cg.amarin.dev/stable/estimation.html), [calibration](https://cg.amarin.dev/stable/calibration.html)).
