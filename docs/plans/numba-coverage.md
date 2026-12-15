# Plan: wider Numba coverage for the model steps

Status: plan, 2026-12-15. Nothing here is built yet except the measurement scripts in
`benchmarks/kernels/`. Each step below is one pull request that a thread can pick up on
its own. Delete a step from this file when its pull request merges, and delete the file
when the last one does.

Decided by Em on 2026-12-15: reasons are not logged unless a run asks for them (step A0),
and the kernel for models over an alternatives table (B2) is built before the one for
mode choice (B1). [Order](#order) has the sequence.

## The short version

- Today only two things run in Numba in an ActivitySim project: the mode choice logsums
  of the five tour destination models, and the random picks of large models. Everything
  else is NumPy and Polars.
- Measured on today's main, compiled code is missing where it matters most in three
  places: the trip mode logsums inside trip destination and tour scheduling, the
  utilities of models whose alternatives come from a table (scheduling, tour frequency,
  vehicle type, the sample model of trip destination), and mode choice itself.
- Small fixes that add no new kernel (steps A1 and A2) make a run 27% quicker with
  every choice unchanged. They were spiked and measured; see
  [What the first two steps give](#what-the-first-two-steps-give).
- The new kernels (steps B1 to B3) all replace one function, `BoundModel._accumulate`,
  which works out the utilities. Sampling, probabilities, picks, error terms, shadow
  prices and reasons stay in the code that exists and is tested. That keeps each step
  small and makes "same choices as before" the acceptance check for all of them.
- A kernel gives utilities, not the value of each term, so it runs for the choosers whose
  reasons nobody keeps. Reasons become something a run asks for (step A0), which makes
  that every chooser of an ordinary run.
- Plain choices with a handful of named alternatives (auto ownership, CDAP, the
  frequency models without an alternatives table, participation) stay in NumPy. Each
  takes under a second for 50,000 households, and a kernel would cost more to compile
  than it saves.

```mermaid
flowchart LR
    spec[Model spec<br/>YAML] --> plan[Plan<br/>logsum_plan.py]
    plan -->|named alternatives<br/>one logsum per pair| LK[Logsum kernel<br/>exists]
    plan -->|alternatives from a table<br/>utilities per chooser and row| TK[Template kernel<br/>steps B2, B3]
    plan -->|named alternatives<br/>utilities per row| RK[Row kernel<br/>step B1]
    LK --> sub[logsum.X in the<br/>model above]
    RK --> acc[BoundModel._accumulate]
    TK --> acc
    sub --> acc
    acc --> tails[Existing engine:<br/>sample, probabilities, pick,<br/>error terms, shadow prices]
    acc -.->|only when a run asks| why[Reasons<br/>NumPy]
```

## What runs in Numba today

Traced on the MTC starter project, main at `d84709c`. Main has moved since (the
prototype API is gone, the expression registry is in); the names below were checked
again on `0f3657b`.

| Group | In Numba | What stops the rest |
| --- | --- | --- |
| School, workplace, non-mandatory, joint and at-work destination | The tour mode logsum of each drawn zone (`logsum_plan`, `logsum_numba`); the sample draws | Their own utilities are NumPy, on the drawn zones only since #193 |
| Trip destination | The sample draws | `trip_mode_out` is planned, then refused when it runs: one row value is a column of Python objects (`... * orig.PRKCST`). `trip_mode_back` goes through `logsum_inputs:`, a path that never asks for a kernel |
| Mandatory and (SANDAG) non-mandatory scheduling | Nothing | Their tour mode logsums go through `logsum_inputs:` too. Their own utilities are terms over the 190 start and end pairs, in NumPy |
| Tour, subtour and trip mode choice | Nothing | The kernel returns a logsum; there is none that returns utilities |
| Models over an alternatives table: non-mandatory tour frequency, vehicle type, the sample models | Nothing | No plan for a spec with `alternatives_from:` |
| Plain choices, CDAP, participation, generation, trip purpose and scheduling, Python steps | Random picks above a million cells | Nothing worth compiling; see [Where NumPy stays](#where-numpy-stays) |
| Tour OD, park and ride, parking, external models | Nothing | The plan has no leg through a third zone and no alternatives table |

`fused.py`, the hand-written destination and mode kernel, was deleted with the rest of
the prototype API (#202). No ActivitySim model could use it.

## Measurements

All on a cloud machine with 4 cores and 16 GB, Python 3.13, one process, Numba on 4
threads, kernels already compiled, `log.reasons=none`, main at `d84709c`. Seconds differ from one machine
to the next, so every comparison below was run on the same machine in one session.

Two data sets, because the 25-zone sample hides what a real zone system costs:

- **Sample area:** prototype_mtc's 25 zones, its 5,000 households copied ten times
  (`benchmarks/activitysim/scripts/inflate_population.py`): 50,000 households.
- **Whole region:** 10,000 households drawn from prototype_mtc_full, 1,454 zones
  (`benchmarks/aequilibrae/region.py`), run through `benchmarks/kernels/region_project.py`.

![Seconds by model step, on main and with steps A1 and A2](numba-coverage-step-times.png)

Where the time goes inside the slow steps (`benchmarks/kernels/profile_steps.py`):

| Step | Seconds on main (median of 3) | What it is spent on |
| --- | --- | --- |
| Trip destination, whole region | 19.0 | About half trip mode logsums in NumPy (both legs), about 30% the sample model scoring 1,454 zones for each trip, the rest its own terms on the 30 drawn zones |
| Mandatory scheduling (work), sample area | 8.6 | About 60% tour mode logsums by period pair in NumPy, the rest its own terms |
| Non-mandatory tour frequency, sample area | 7.0 | About 60% utility terms over 96 alternatives, 20% working out reasons that nobody keeps |
| Trip mode choice, sample area | 3.9 | About 60% utility terms, 20% preparing the trips table in Polars |
| Vehicle type choice, sample area | 4.4 | About 50% utility terms over about 500 vehicle types, 25% building its tables |

The tour destination models are no longer slow: since #193 the sample model scores each
group of like choosers once and the model holds only the drawn zones, so school and
workplace location take about 1 s each for 10,000 households on 1,454 zones.

### What the first two steps give

`benchmarks/kernels/spike_first_steps.py` applies steps A1 and A2 as patches at run
time. Results are in `benchmarks/kernels/results/`.

| Run | Main | With A1 and A2 | Choices that differ |
| --- | --- | --- | --- |
| Sample area, 5,000 households (one run each) | 19.3 s | 14.9 s | 0 of 162,365 |
| Sample area, 50,000 households (median of 3) | 73.1 s | 53.6 s | 0 of 1,629,113 |
| Whole region, 10,000 households (median of 3) | 63.0 s | 46.3 s | 0 of 606,303 |

| Step | Main | With A1 and A2 |
| --- | --- | --- |
| Trip destination, whole region | 19.0 s | 9.8 s |
| Trip destination, sample area 50,000 | 16.3 s | 6.2 s |
| Mandatory scheduling (work), sample area 50,000 | 8.6 s | 3.8 s |
| Non-mandatory tour frequency, sample area 50,000 | 7.0 s | 5.8 s |
| Non-mandatory scheduling, sample area 50,000 | 6.5 s | 4.5 s |

The most memory the process held did not change (1.49 GB on the region, 1.1 GB on the
sample area). A step's seconds move by a tenth or more between runs on this machine, so
small differences in steps the spike does not touch are noise.

### Compile time

A mode choice kernel (21 modes, 9 nests, 150 to 210 skims, about 900 lines of generated
source) takes 37 s to compile on this machine and adds about 0.7 GB to the peak memory of
the run that compiles it. `benchmarks/kernels/compile_profile.py` shows where it goes:
more than half is Numba's own Python passes over the one large function (rebuilding
single-assignment form 23%, lowering 28%, type inference 8%), and LLVM's optimiser is
about a fifth. Running with `NUMBA_OPT=1` did not shorten it (40 s against 38 s). The
source reuses names (`lin`, `fix`, `m`, `sf`, `x0`) hundreds of times, and Numba repairs
each reused name with a pass over every block.

`trip_mode_out` and `trip_mode_back` are the same spec, but the generated source carries
the model's name in its first line, so they would compile twice.

## Rules for every kernel

These hold for the kernel that exists. Keep them in every step.

1. **The NumPy engine is the reference.** A kernel gives the engine's numbers to
   rounding, in the engine's order of work. A model or a value the plan does not cover
   runs in NumPy, and the run says so (step A4). Never change a result to make a kernel
   possible.
2. **Source comes from the spec's structure only.** No data, no coefficient values and
   no model name in the generated source, so one compile serves every scenario,
   every coefficient file and every model that shares the spec.
3. **Coefficients are an input array** (`B[group, k]`), as today. A coefficient change
   never recompiles. `inputs()` keeps its data part (row values, zone values, skims,
   pairs) apart from its coefficient part (`coefs`, `group`), so a caller can keep the
   first and swap the second. A parameter read inside an expression, such as
   `p.size[purpose] * dest.X` inside a log, is worked out by NumPy into a row or zone
   value. The plan lists which slots read which parameters (`plan.param_slots`, added in
   step B1), so a caller refreshes only those. This is agreed with the thread building
   `cg.model(name)`.
4. **No per-term arrays.** A kernel writes utilities or logsums. Per-term values, for
   reasons, `explain`, the design matrix and `rescored`, come from the NumPy engine bound
   on the choosers that need them. A bind says up front whether it will be asked for
   them (see [Phase B](#phase-b-kernels-behind-_accumulate)).
5. **Nothing of size choosers by all zones.** Outputs are one row per chooser or per
   pair, or choosers by the alternatives the model holds.
6. **Skims are read where they are.** The skim store's float32 memory maps go to the
   kernel without a copy, so concurrent scenarios share them. A test asserts no copy.
7. **Same draws.** Random draws stay in `rng.py`, `_pick.py` and `_eet.py`, keyed by
   chooser, so a kernel changes no choice and chunk size still changes nothing.
8. **Below a size, NumPy.** A kernel has a fixed cost per call (threads, arrays). Keep
   a threshold like `KERNEL_MIN_PAIRS` for every kernel and set it by measurement.
9. **One table of functions.** The functions and operators a spec may use are in one
   registry that the NumPy engine and the plan both read: `choicegraph/expressions.py`
   (#208). Each `Op` there has its NumPy form, its Polars form and a `scalar` form that
   writes the source a kernel runs, with `reads_twice` saying which arguments the writer
   must name first. Take every scalar form from it, keep no second list in
   `logsum_plan` or `logsum_numba`, and add a new function there with its case in
   `tests/test_expressions.py`. Text comparisons and `in` on text have no scalar form and
   stay "given" values (step B3).

## Steps

Sizes: S is under about 100 changed lines with tests, M under about 400, L more.
"Parity" below always means: `compare_runs.py` reports 0 choices that differ between
main and the branch, on the sample area with 5,000 households and on the whole region
with 10,000, with `log.reasons=none` (the default once A0 is in); and the repository's
quick tests pass. Speed and memory are read from the same two runs. Record the table
`compare_runs.py` prints in the pull request.

### Order

```mermaid
flowchart LR
    A0[A0 reasons off<br/>by default] --> B2
    A1[A1 three<br/>small fixes] --> A2[A2 logsums for rows<br/>with their own ends]
    A1 --> A6[A6 shorter<br/>compiles]
    A4[A4 say which<br/>engine ran] --> A5[A5 compile before<br/>the scenarios]
    A2 --> B2[B2 kernel for models<br/>over a table]
    A4 --> B2
    B2 --> B3[B3 values the<br/>kernel is given]
    B2 --> B1[B1 kernel for<br/>named alternatives]
    B2 --> A3[A3 reasons for a<br/>sample of choosers]
```

A0, A1 and A4 touch different files and can start together. A2 and A6 follow A1. B2 is
the first kernel: its plan (the first of its two pull requests) adds code and changes
none, so it can be written while A1, A2 and A4 are in review, and its kernel lands after
them. B1 and B3 follow B2 one at a time, because both change `_accumulate` and the
source writer: B3 first if scheduling is the larger step left on the run that matters,
B1 first if mode choice is. A3 and A5 can go at any point after what they need.

### Phase A: reach and visibility, no new kernel

**A0. Reasons are kept only when a run asks.** Size S. No dependency.

- Today a run with no `log: reasons:` keeps every chooser's reasons up to 100,000
  households and a 1% sample above (`core/reasons.py`: `AUTO`, `AUTO_ALL`,
  `resolve_auto`). Working reasons out is NumPy work on every term of every chooser, and
  a run that nobody will `explain` pays for it. Make the default `none` and remove the
  `auto` mode; `all`, a percent, and ids stay as they are, in `project.yaml`, in a
  model's spec and as `--option log.reasons=`.
- `choicegraph explain` on choices with no reasons already says none were kept. Make it
  say how to get them: the `--option log.reasons="{households: [ids]}"` line for the
  households asked about.
- A model run on its own, outside a project (`reasons.keep_mask` returns `None`), keeps
  explaining everyone: that is a person looking at one model.
- Tests that read reasons from a default run set `reasons: all` in their project. Docs:
  `docs/concepts/choice-log.md`, `docs/cli.md`, the module text of `core/reasons.py`,
  the schema description.
- Acceptance: a default run of the MTC project writes no reasons table and its choices
  equal a `log.reasons=all` run's. Sample area with 50,000 households, default settings
  on both sides: all steps at least 10% quicker and the most memory held at least 30%
  lower than on main. (One run each on an earlier commit of main: 101.5 s and 2.42 GB
  with everyone's reasons, 86.7 s and 1.29 GB with none.) No change when
  `log.reasons=none` is given on both sides.

**A1. Three small fixes.** Size S. No dependency.

- `logsum_plan._as_floats` refuses any array whose type is not a number. A column with
  nulls read through `not` or `where` arrives as Python objects that are all numbers.
  Convert an object array with `astype(float)` and refuse only if that fails.
- `BoundModel.contrasts` works every term out again even when `rows` is empty. Return
  `{}` first. With no reasons kept (the default after A0), a model over an alternatives
  table pays for its terms twice today.
- Take the model's name out of `logsum_numba._HEADER`, so two models with one spec share
  a kernel.
- Tests: a row value over a nullable boolean column plans and matches NumPy; the source
  of one spec under two names is identical; `contrasts` with no rows evaluates no term
  (count calls to `_term_values`).
- Acceptance: parity. `trip_mode_out` runs in the kernel on the MTC project. Sample area
  with 50,000 households: non-mandatory tour frequency at least 10% quicker (the spike,
  which has A2 too: 7.0 s to 5.8 s).

**A2. Kernel logsums for rows that carry their own origin and destination.** Size S.
After A1.

- `BoundModel._logsums_in_blocks` scores every block with `sub.bind(...).logsums()`. It
  serves `logsum_inputs:` (trip destination's second leg, scheduling's period pairs) and
  a sub-model that is not scored per destination. Ask the kernel first: each row is the
  pair of itself and its own `od.dest`, so
  `sub.kernel_logsums(ctx, frame, arange(n), *unique(frame[dest], return_inverse=True))`
  needs no change to the plan. Take 2^18 rows a call on the kernel path and keep
  `LOGSUM_ROWS` for NumPy. `spike_first_steps.py` has the dozen lines.
- Tests: a model with `logsum_inputs:` on a tiny fixture gives the NumPy logsums to
  1e-12 with the threshold forced to 1, for a varying origin and for varying periods;
  the fallback still works when the plan refuses.
- Acceptance: parity. With A1, on one machine: whole region, trip destination at least
  1.7 times quicker (spike: 19.0 s to 9.8 s); sample area with 50,000 households,
  mandatory scheduling (work) at least 2 times quicker (8.6 s to 3.8 s) and all steps at
  least 20% quicker (73 s to 54 s). Delete `spike_first_steps.py`.

**A3. Reasons for a sample of choosers, at the sample's cost.** Size M. After B2. Only
if runs that keep a sample's reasons are in use by then; skip it otherwise.

- After A0 a run keeps reasons only when asked, for a percent of households or a list.
  Such a run still works every term out for every chooser: `contrasts` evaluates all
  terms of a model over an alternatives table and then takes the kept rows, and a bind
  that will be asked for reasons does not use a kernel (see Phase B).
- Bind the kept choosers on their own (the sample is keyed by chooser, so they draw the
  same zones) and take reasons from that bind. The bind of everyone then promises no
  term values and runs in the kernel. When more than half the choosers are kept, keep
  today's path.
- Tests: reasons for a 1% sample equal the same rows of an all-choosers run, for a
  plain model, a model over a table, a sampled destination model and a model with
  shadow prices; `_term_values` is not called on the full chooser set.
- Acceptance: parity with `log.reasons=1%` (reasons tables equal too). Sample area with
  50,000 households and `log.reasons=1%`: all steps within 5% of the default run.

**A4. Say which engine ran, and why.** Size M. No dependency.

- A refusal is silent today: the `PRKCST` one went unseen until a probe traced it. Give
  each model step in `steps.csv` and the run log an `engine` column: `kernel`, `numpy`
  or `mixed`, with the pairs or rows each took, and a `kernel_note` with the reason a
  plan was refused (the `NotPlanned` text), from both `plan_logsums` and `inputs`.
- `choicegraph lint PROJECT` lists, without data, every model that has no plan and why.
- A run option `kernels=require` (read like `log.reasons`) makes a refusal an error, for
  tests and benchmarks.
- Tests: a refused model shows its reason in `Progress.frame()`; `require` raises.
- Acceptance: on the MTC project every sub-model logsum reads `kernel`, and after this
  step each later pull request shows its model turning from `numpy` to `kernel`.

**A5. Compile before the scenarios start.** Size M. After A4.

- `choicegraph compile PROJECT` plans and compiles every kernel the project's models
  need, from the specs alone, several at once in separate processes. Scenarios then
  start warm, and a spec edit shows its compile cost once, up front.
- Two processes that need the same kernel should not both compile it: take a lock file
  beside the source in `logsum_numba._load` and wait for the other's result. Today each
  of N scenarios started together on a cold cache would spend the 37 s and the 0.7 GB.
- The cache folder itself is review fix G10's (`choicegraph/_cache.py`): one owner-only
  folder per user, and atomic writes of kernel sources. A generated kernel imports only
  `numpy` and `numba`, and its file name is the hash of its whole source, so it stays
  valid when other choicegraph files change. Keep it that way (no imports from
  choicegraph in generated source), and keep generated kernels in a folder that an edit
  to choicegraph does not empty: otherwise every edit and every upgrade pays the compile
  again for each model.
- Numba's cache is tied to the CPU model. Print one line when a kernel compiles during a
  run (model, seconds), so a cold cache on a new machine is not mistaken for a slow model.
- Tests: two processes asking for one new kernel compile it once (count compiles through
  a counter file); `compile` on the toy project writes the kernels `run` then loads.
- Acceptance: after `choicegraph compile`, a first `run` of the MTC project is within
  10% of a second one.

**A6. Shorter compiles.** Size M. After A1. Can run alongside phase B.

- Write the generated source in single-assignment form: no name assigned twice outside
  the two arms of an `if`. Then measure with `compile_profile.py` and, if it still pays,
  put each alternative's utility in a function of its own so that no function is large.
- This area is easy to guess wrong. Measure each change, keep the ones that pay, and
  record the profile before and after.
- Tests: the existing kernel tests, unchanged (the logsums are bit for bit the same).
- Acceptance: the 21-mode tour mode kernel compiles in under half of today's time on
  the same machine (37.6 s on the cloud machine), its run time is within 3%, and parity.

### Phase B: kernels behind `_accumulate`

`BoundModel._accumulate` returns `fixed` and `avail` and sets `_linear`: three arrays of
choosers by alternatives. Everything after it (utilities, the sample correction, shadow
prices, nests, probabilities, picks, error terms, `_finish`) reads only those. A kernel
that fills the same three arrays changes nothing downstream.

**When a bind uses a kernel.** `CompiledModel.bind` gets a keyword `terms`, true by
default. `terms=False` is the caller's promise that it will not ask this bind for the
value of a term: no `contrasts`, no design matrix, no `rescored` reuse (each raises a
clear error on such a bind). `core/choice.py` passes `terms=False` when no chooser of
the chunk has its reasons kept (`reasons.keep_mask` is all false), which after A0 is
every chunk of an ordinary run. `_accumulate` uses a kernel only on a `terms=False` bind
that has a plan and enough rows. The first kernel step to land (B2) adds the keyword.
A sample model's bind inside `_draw_sample` is always `terms=False`.

**B1. Row kernel: utilities of a model with named alternatives.** Size M. After B2.

- The plan is `plan_logsums`'s, and the pairs are A2's rows. The kernel differs from the
  logsum kernel in its last lines only: instead of the nest sums it writes each
  alternative's `lin`, `fix` and availability to row `q` of three output arrays.
  `logsum_numba._Writer.body` already has them as `lin` and `fix`.
- `_accumulate` asks for it on a `terms=False` bind when the model has a plan, no
  `alternatives_from`, and at least a threshold of rows (start at 4,096; measure). A model without `od:` plans with
  no skims and no zone values.
- Add `plan.param_slots` here (rule 3).
- `BoundModel.rescored` (#195) reuses the term values a NumPy bind keeps. A bind scored by
  the kernel keeps none, so `rescored` on a `terms=False` bind refreshes the row and zone
  values named in `param_slots`, passes the new `B` and runs the kernel again, where today
  it would raise. A test changes one coefficient and one parameter read inside an
  expression, and compares with a fresh bind.
- Tests: the three arrays equal NumPy's to 1e-12 on the fixtures of
  `tests/test_logsum_kernel.py`, with nests, unavailable alternatives, a stranded
  chooser, and a model without skims; choices unchanged under Monte Carlo and `eet`.
- Acceptance: parity, also with `method: eet` in `project.yaml`. Tour, at-work subtour and trip
  mode choice and stop frequency read `kernel`. Sample area with 50,000 households: trip
  mode choice at least 1.5 times quicker (3.9 s; estimate 2.2 s, since table preparation
  stays), stop frequency and tour mode choice quicker. Memory per step within 5%.

**B2. Template kernel: utilities of a model over an alternatives table.** Size L. The
first kernel to build. Two pull requests: the plan with its tests (no dependency), then
the kernel (after A0, A1, A2 and A4).

- **Part 1 is built** (`choicegraph/utility_plan.py`, `tests/test_utility_plan.py`): the
  plan, `utility_data`, `utility_coefficients`, `refresh_parameters` and a reference
  evaluator in the tests. `Leg` is now `(name, frm, to, period, partial)`, an end being
  `alt` or an `od:` key; `plan_logsums` writes the same source as before. Checked on real
  data (MTC 5,000 households and the 1,454-zone region, SANDAG sample): the plan's
  values equal the engine's on every planned model. A sample model is bound on one
  chooser of each group of like choosers, in blocks: on the region that is 827 to 1,153
  choosers by 1,454 zones, 15 blocks for trip destination, so a kernel's threshold is
  about a million cells, not a few choosers. Two zone skims (SANDAG) refuse at the data
  for a model with a leg; a model without one plans. Part 2 starts from there.
- New in the plan (`plan_utilities(spec)` beside `plan_logsums`):
  - one utility and one availability for each chooser and alternative row;
  - `alt.X` and `dest.X` are values per alternative row (today's zone values);
  - a leg has two ends, each the chooser's origin, the alternative, or another zone
    column of the chooser (`od.primary` for `dp.`, `od.via` for the via legs). This
    replaces the four fixed legs of `LEGS`;
  - a model that holds only drawn rows (`BoundModel.drawn`) loops over its own columns
    and reads the alternative through `drawn[i, c]`.
- The kernel loops over choosers, then over the chooser's alternatives, and writes
  `linear`, `fixed` and `avail`. It adds the `terms` keyword described above and runs
  behind `_accumulate` for a spec with `alternatives_from`, so it serves a sample model (bound by `_draw_sample` on one
  chooser of each group) with no other change.
- A sub-expression the kernel cannot read (text compared with a mixed value, a
  timetable feature, `logsum.X`) raises `NotPlanned` in this step. B3 lifts that.
- Tests: the three arrays equal NumPy's on tiny fixtures for each kind of value and
  leg, with all rows and with drawn rows; the sample drawn is identical.
- Acceptance: parity. The sample models, non-mandatory tour frequency and vehicle type
  choice read `kernel`. Whole region: trip destination at least 1.5 times quicker than
  after A2 (9.8 s; estimate 5.5 s). Sample area with 50,000 households: non-mandatory
  tour frequency and vehicle type choice at least 1.5 times quicker than after A1
  (5.8 s and 3.4 s in the spike; estimates 2.5 s and 2 s). Memory per step within 5%.

**B3. Values the kernel is given.** Size M. After B2.

- Instead of refusing, the plan lifts the smallest sub-expression it cannot read into a
  "given" value: NumPy works it out as an array of choosers by alternatives
  (`BoundModel._eval(tree, template=True)`) and the kernel reads `G[k][i, c]`. That
  covers `logsum.X` (already an array, from the logsum kernel), timetable features
  (`tt.fits`), and text compared across chooser and alternative.
- No model over a table then falls back whole because of one term. A4's note lists the
  given values, so a spec author sees which expressions run in NumPy.
- Tests: a spec with one unreadable term equals NumPy and reports the term as given.
- Acceptance: parity. Mandatory, joint, non-mandatory and at-work scheduling and the
  destination models' own utilities read `kernel`. Sample area with 50,000 households:
  the three scheduling steps together at least 1.5 times quicker than after A2 (9.5 s).

The speed figures in B1 to B3 are estimates from profiles, unlike A1 and A2, which were
run. If a step gets less than half its estimate, stop and report the profile rather than
tuning: the estimate was wrong, and the order of the remaining steps may need to change.

### Phase C: only when a measurement asks for it

- **C1. Logsum inside the destination loop.** The template kernel calls the mode logsum
  code for each drawn zone, so no frame of pairs is built and row values are worked out
  once per chooser. Do it if building pair frames is over 10% of trip destination or
  scheduling after B3.
- **C2. Zone accessibility in the template kernel.** It is a sum over zones of one
  expression, 4.6 s for 1,454 zones whatever the households, and grows with zones
  squared. Do it when a project has more than about 3,000 zones.
- **C3. Sub-model logsums with a third zone or an alternatives table** (tour OD, park
  and ride, parking location, the external models). B2's legs cover the reading. No
  example with enough rows exists to measure a gain; do it when the SANDAG project runs
  at size and one of these is among its slow steps.

## Where NumPy stays

- **Plain choices with a few named alternatives and no skims** (auto ownership, free
  parking, CDAP's parts, mandatory, joint and at-work tour frequency, joint tour
  composition and participation, the SANDAG person models). Each takes under 1 s for
  50,000 households. B1 would run them if they pass its threshold; do not lower the
  threshold to catch them unless a full-population run shows one above 2% of the time.
- **Lookups of probabilities** (trip purpose, trip scheduling, the probabilistic
  scheduling model): no utilities to compile.
- **Python steps and table preparation** (escorting, vehicles, trips, `prepare:`
  blocks, summaries, writing matrices). These are Polars work. After phase B they are a
  large share of what is left (writing trip matrices alone is 5 to 7 s on 1,454 zones),
  and they belong to a plan of their own, not to kernels.
- **Fractional runs and `explain`**, which need every probability or every term.

## How to measure

```bash
# data, once: the sample area and a region sample
python benchmarks/activitysim/scripts/inflate_population.py MTC_DATA DATA50K 10
python benchmarks/aequilibrae/region.py CACHE REGION --households 10000
python benchmarks/kernels/region_project.py REGION_PROJECT

# a run that keeps its choice log; run main and the branch on the same machine
choicegraph run choicegraph/extensions/activitysim/projects/mtc --option data_dir=DATA50K \
    --option skim_store=SKIMS --option log.reasons=none --out RUN_BRANCH
choicegraph run REGION_PROJECT --option data_dir=REGION --option skim_store=REGION_SKIMS \
    --option log.reasons=none --out RUN_REGION_BRANCH

python benchmarks/kernels/compare_runs.py RUN_MAIN RUN_BRANCH        # exits 1 if a choice differs
PROFILE_STEPS=trip_destination python benchmarks/kernels/profile_steps.py run REGION_PROJECT ...
python benchmarks/kernels/compile_profile.py ~/.cache/choicegraph/kernels/NAME.py
```

Run each twice and take the second, so that no kernel compiles inside the timed run.
The region sample needs about 7 GB of disk for its skim store and runs in under 2 GB of
memory beside it.

## Decided, and still open

Decided by Em, 2026-12-15:

1. **Reasons are not logged by default**, so that no run pays for them unasked. Step A0
   makes the default `none`; benchmarks run with the default. A kernel that also writes
   reasons is not planned: it would roughly double the generated code and its compile
   time.
2. **B2 before B1.** The whole-region time matters more: trip destination's sample model
   is the largest piece left on 1,454 zones.

Still open, and not for this plan to settle:

- **Threads per scenario.** A kernel uses every core Numba is given. Several scenarios
  on one machine need a thread count each; that belongs to the multiprocessing and
  chunking design, and the kernels only need to keep reading `numba.get_num_threads()`.
