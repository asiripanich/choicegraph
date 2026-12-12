# ActivitySim's prototype_mtc example, ported to choicegraph

This folder runs ActivitySim 1.6.0's small MTC example (25 zones, 5,000 households, 8,212
persons) with choicegraph, all 25 model steps from school location to trip mode choice.
The goal is that the key outputs are comparable with ActivitySim's, not that every output
column is reproduced.

A full run takes about 30 s on one core. ActivitySim takes about 92 s for the same run.

## Quick start

```bash
pip install activitysim==1.6.0      # only to fetch the example data and make reference runs
pip install openmatrix pandas       # reading ActivitySim's OMX skims once, and the step-level checks
./fetch_activitysim.sh              # configs + data into activitysim/prototype_mtc/

export PYTHONPATH=$PWD:$PWD/../..   # this folder (asim_mtc) and the choicegraph package
python -m asim_mtc.chain run 1 runs/quick --households 200   # about 10 s, for development
python -m asim_mtc.chain run 1 runs/stm1                     # the full example, about 30 s
```

`--households N` runs the whole chain on a fixed sample of N households (the same sample
for every seed). Use it while changing a step. Run the full example only when you need
the final numbers.

The specs in `specs/` are generated from ActivitySim's configs and are committed, so a
run needs only ActivitySim's data, not ActivitySim itself. To regenerate them:

```bash
python -m asim_mtc.chain build      # about 3 s
```

## Checking against ActivitySim

There are two levels of check.

- **Step level.** Each step's model is run on ActivitySim's own choosers, read from
  ActivitySim's checkpoints, and the summed probabilities are compared with ActivitySim's
  simulated counts (z = (observed - expected) / sd, pooled over 10 runs). Where
  ActivitySim writes a deterministic value (utilities in a trace, logsums), that is
  compared directly. Needs the reference runs from `./run_activitysim.sh steps`
  (about 25 runs of up to 95 s each), then:

  ```bash
  python -m asim_mtc.chain check              # every step, writes results/check_<step>.csv
  python -m asim_mtc.chain check tour_mode    # one step
  ```

- **Chain level.** Key outputs of whole runs (ours and ActivitySim's, 10 each) are
  compared against the spread between ActivitySim's own runs. Reference runs come from
  `./run_activitysim.sh chain`. ActivitySim's streams for seeds 0, 1, 2 ... are strongly
  correlated (seed s for person p replays seed 0 for person p + s), so those runs use seeds
  k x 390451572 instead.

  ```bash
  python -m asim_mtc.parity --seeds 10 --parallel 3   # runs ours, compares, writes results/*_parity.csv
  ```

  The results, including fractional (segment) mode, are in [PARITY.md](PARITY.md).

Tests: `tests/test_activitysim_mtc_example.py` in the repository root. By default it only
compiles a few specs (under a second). `--runslow` compiles every spec (about 5 s).
`--runbenchmark` needs the example data and checks that rebuilding the specs gives the
committed ones and that the chain runs on 200 households (about 15 s in all).
`tests/test_activitysim_mtc_parity.py` checks the comparison rules in well under a second;
with `--runslow --runbenchmark` it also runs the chain parity on 3 seeds.

## Layout

| path | what |
|---|---|
| `asim_mtc/importer.py` | ActivitySim spec CSV + coefficients to choicegraph format-2 YAML, preprocessors to `derived:` |
| `asim_mtc/inputs.py` | skims (cached as choicegraph's store), land use with accessibility, households and persons annotated as ActivitySim does |
| `asim_mtc/models/<step>.py` | one module per ActivitySim step: `build()` writes the spec, `run(state, env)` simulates, `check()` compares with ActivitySim |
| `asim_mtc/chain.py` | runs the steps in ActivitySim's order |
| `specs/` | the generated specs (YAML + coefficient CSV) |
| `fetch_activitysim.sh`, `run_activitysim.sh` | ActivitySim's data and reference runs (into `activitysim/`, not committed) |

## What was ported directly and what was not

Every utility row in ActivitySim's spec files is imported, none dropped. A row whose
coefficient is -999 becomes availability. What is not imported is the Python around the
specs: preprocessors that group by other tables, row creation (tours from frequency
choices, trips from stop counts), and the sequential logic of scheduling and trips.

| step | spec | hand-written or simplified |
|---|---|---|
| school, workplace location | imported (sample and simulate specs) | full 25-zone choice set instead of ActivitySim's sample of 30 (at 25 zones the two give the same distribution); shadow pricing is off in the example, so its terms are 0; annotate preprocessors are glue |
| auto ownership, free parking | imported | none |
| CDAP | member terms imported; interaction terms generated row by row into a `type: joint` spec | which 5 members enter the joint choice (cdap_rank, with a random backfill) is glue |
| mandatory, non-mandatory, at-work tour frequency | imported; per-person-type coefficient files merged into one template | tour rows are glue; the non-mandatory extension table is an MNL of log-probabilities |
| joint tour frequency, composition | imported | household counts by person type x activity and time-window overlaps are glue |
| joint tour participation | member spec imported; `type: joint` with a constraint | ActivitySim's "redraw until valid" loop is replaced by the exact logit over valid combinations (same distribution, one draw per tour) |
| tour destinations (joint, non-mandatory, at-work) | imported | full choice set, as for location |
| tour scheduling (all four) | imported, including the timetable terms (`tt.*`) | rounds by tour number with the previous tour's start and end are a Python driver |
| tour mode, at-work subtour mode | imported with preprocessors | none |
| stop frequency, trip purpose | imported; probability tables as indexed parameters | trip rows are glue |
| trip destination | imported, both mode-choice logsums as sub-models | ActivitySim's zone sampling is reproduced in glue, because at 25 zones the full-set logit gives shorter trips (under a mile: 73.6 % vs 69.3 %); failed trips and retries are glue |
| trip scheduling | ActivitySim's probability table as an MNL of log-probabilities | leg order, retries and FAILFIX are glue |
| trip mode | imported | none |

Size: the generated YAML specs are 9,011 lines, against 9,434 lines of ActivitySim CSV
configs (specs, coefficients and probability tables). The step modules in
`asim_mtc/models/` are 4,600 lines of Python, of which about 1,200 are the step-level
checks; ActivitySim's own step code for the same models is library code that is not
counted.

## What CDAP and scheduling showed about the framework

**CDAP** (and joint tour participation) is a choice by a group whose alternatives are
combinations of member alternatives. Plain choice models could not express it, so
`choicegraph.joint` adds a `type: joint` model: a member model, generated combinations,
interaction terms as data rows, a cap on modelled members with an overflow model, and an
optional constraint over the combination. Utilities match ActivitySim's traces to 2e-7.
Still missing from the spec: aggregates over related rows (for example "count persons of
type 4 at home" for joint tour frequency), a proportions model type (CDAP's members beyond
five), and member selection with a random tie-break.

**Scheduling** needs state that earlier choices change: a person's free time windows.
`choicegraph.timetable` holds ActivitySim's windows per person, joint tour or parent tour,
and specs read them as the `tt` namespace (`tt.fits` for availability, `tt.adjacent_before`
and others as terms); every feature equals ActivitySim's on a 40-person fixture. What the
spec still cannot say is that choices are made in rounds, each seeing the previous one. The
proposed next step is a `sequence:` block (rounds, timetable owner, carried columns). Trip
destination and trip scheduling need the same thing: each stop depends on the one before.

## Fractional (segment-weighted) mode

Steps whose inputs are fixed rows fit fractional mode directly: auto ownership, tour and
trip mode, destinations. Expected shares are weight x probability over segments of
choosers that share the model's categorical inputs.

They do not fit where a choice changes the state of later choices in the same household
or day: CDAP (the utility depends on the exact household members; households would have
to branch over up to 243 patterns), scheduling (the time windows are the result of earlier
draws, 190 alternatives per tour), and the sequential trip steps. Those stay
micro-simulation; fractional steps can use their outputs.
