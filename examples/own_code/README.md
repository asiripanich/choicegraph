# MTC with code of the project's own: a Python step and an extension kind

## What it shows

Two ways a project adds its own code to a run. The project is the MTC starter (`choicegraph/extensions/activitysim/projects/mtc`);
the models, specs and coefficients are the starter's. This project holds only the files below.

1. **A project step, in plain Python.** `cars_per_worker` runs after all of ActivitySim's models and adds a column to the
   households; `car_sufficiency` and `av_ownership` are summaries (counts) over the households. It changes no choice.
2. **A model kind, from a small pip package.** `av.target_share` makes a choice come out at a share you set. The example uses it for
   **autonomous vehicle (AV) ownership**, a model of SANDAG ABM3 that ActivitySim 1.6.0 does not have: a logit
   between `owns_av` and `does_not_own_av` whose constant (`coef_av_target_share`) ABM3 moves, by running the model again
   and again, until 10% of the households own one. The kind computes the utilities once, solves for the constant that makes
   the *expected* share 10%, and then chooses once with the run's own draws. Nothing after it reads the choice in MTC, so it changes no other choice.

## What to look at

| File | What to look at |
|---|---|
| `project.yaml` | `run: [activitysim.accessibility, mysteps.av, activitysim.long_term, activitysim, mysteps, activitysim.outputs]`. A package missing from `run:` does not run, and `mysteps.av` and `mysteps` (its other stage) are both named |
| `packages/mysteps/package.yaml` | the names of the two steps, each in a stage of its own |
| `packages/mysteps/models/cars_per_worker.yaml` | the Python step: `python: steps.cars_per_worker` with the columns it `reads:` and `writes:` |
| `packages/mysteps/models/av_ownership.yaml`, `.csv` | the model step: at the top `kind: av.target_share` and `with: {target, constant, tolerance}`, then the spec ABM3 gives (low and high income, a static constant, the constant to move). `coef_av_target_share` starts at 0 and the kind moves it |
| `packages/mysteps/steps.py` | the three functions: `cars_per_worker` (the step), `car_sufficiency` and `av_ownership` (the summaries); all plain Polars |
| `packages/mysteps/models/summaries.yaml` | the summaries, each naming the function and the columns it reads |
| `cg_av/` | the extension, a pip package of its own: `pyproject.toml` with the entry point `av = "cg_av"`, and `cg_av/__init__.py` with `KINDS = {"target_share": Kind(...)}` |

The links run one way. In the steps' files, `python: steps.cars_per_worker` is the function in `steps.py`, and
`kind: av.target_share` is the kind `target_share` of the installed extension that the entry point `av` names.

Why `mysteps.av` comes before `activitysim.long_term`: households meet in this kind (its share is of all of them), so a run in
blocks runs it in the shared phase, on every household together, with everything before it.
The location choices with shadow prices are there already; placed after auto ownership, the kind would pull auto
ownership and free parking into the shared phase too.

`docs/models/write-your-own-step.md` and `docs/develop/extensions.md` go deeper.

## How to run it

The kind comes from the `cg-av` package. In this repository `uv sync` installs it as a development dependency; in another
environment, `pip install -e examples/own_code/cg_av`.

From the repository root, get ActivitySim's example data (4.7 MB) into a folder:

```
mkdir -p /tmp/asim_data && cd /tmp/asim_data
B=https://raw.githubusercontent.com/ActivitySim/activitysim/v1.6.0/activitysim/examples/prototype_mtc/data
curl -fsSLO $B/land_use.csv
curl -fsSLO $B/households.csv
curl -fsSLO $B/persons.csv
curl -fsSLO $B/skims.omx
cd -
```

`cd -` goes back to the repository root. Then:

```
uv run choicegraph check examples/own_code
uv run choicegraph run examples/own_code --inputs-dir /tmp/asim_data --sample 500 --out runs/own
```

`check` needs no data: it checks the project, prints the run order and says which files a run lacks. The first run builds a float32 skim store from `skims.omx`, beside it in `/tmp/asim_data/skims/`, and takes about a minute on 4 cores.
Add `--blocks 2` to run the households in two blocks: the choices, the summaries and the final tables come out the same.

## Expected output

From a run on a 4-core cloud machine on 29 December 2026: 500 households, seed 0 (the starter's), with the skim store built.
The console has a row for each step. These are the lines of the two steps of its own, and the last ones:

```
run order: activitysim.accessibility → mysteps.av → activitysim: long_term .. trips → mysteps.cars → activitysim.outputs
...
mysteps, 2 steps
    time      step                  seconds       rows    memory      peak  engine  chunks
      av_ownership: coef_av_target_share 0.0000 -> 1.6820; expected share 0.1000, chosen 0.1100 (target 0.1000)
    07:23:03    1  av_ownership         0.0        500   0.18 GB   0.18 GB  numpy
...
mysteps, 2 steps
    time      step                  seconds       rows    memory      peak  engine  chunks
    07:23:08    2  cars_per_worker      0.0              0.26 GB   0.26 GB
...
done in 6.4 s: 16,175 choice rows, 0.27 GB peak
slowest: workplace_location 0.7 s, trip_destination 0.6 s, mandatory_tour_scheduling_school 0.3 s
saved the world and the choice log and 9 tables, with steps.csv, to runs/own
```

The line above the step's row is the kind's: the constant moved from 0 to 1.6820, so that the probabilities of owning an AV
add up to 10.00% of the households. The 500 households then choose, and 55 of them own one, 11.0%: the share drawn is the share
expected, give or take the noise of drawing (about 1.3 points at 500 households). The choices are the starter's 15,675 rows and
the 500 of `av_ownership`.

`runs/own/outputs/mysteps/summaries/av_ownership.csv` counts the owners, and `car_sufficiency.csv` the cars:

| owns_av | households | share |
|---|---|---|
| false | 445 | 0.89 |
| true | 55 | 0.11 |

| group | households |
|---|---|
| no car | 339 |
| fewer cars than workers | 35 |
| enough cars | 126 |

`runs/own/outputs/activitysim/final_households.parquet` has the extra columns `cars_per_worker` and `av_ownership`. Run the starter on the same
households and seed, and the final persons (806), tours (971), trips (2,301) and joint tour participants (40) are identical:
neither step changes a choice. The same holds in 2 blocks, and the 55 owners are the same households.
