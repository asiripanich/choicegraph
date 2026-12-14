# Parity of the first MTC port with ActivitySim

A record of a port that has been retired. It was replaced by the starter project in
`choicegraph/extensions/activitysim/projects/mtc`, whose own comparison is in
`mtc_full_parity.json` and its README. This file is kept for the fractional
(segment-weighted) comparison, which has not been repeated there. The code, specs and
commands named below are in git history at commit `4e7a8d1`, in `examples/activitysim_mtc`.

Run on 2026-12-12 with ActivitySim 1.6.0.

**Headline.** In micro simulation, 168 of 169 key metrics of whole runs match ActivitySim
within its own run-to-run spread or a small tolerance. The one that differs is the share of
children-only joint tours: 5.7 % against 7.7 %, about 6 tours against 8 per run. In
fractional (segment-weighted) mode, 90 of 90 metrics of the steps where it applies match.
A full run takes 29 s against ActivitySim's 92 s, each alone on one core.

## How the comparison works

**Chain level.** 10 runs of ours (seeds 1 to 10) against 10 independent ActivitySim runs.
For each metric we compare the two means. A metric passes when the difference is not
significant (|z| < 3, with z from the two sets of run means) or when it is inside a
tolerance that sits well inside what a calibration would accept:

- shares: 1.0 percentage point
- rates and means (tours per person, distances, durations): 2 % of ActivitySim's value

With 169 metrics, one |z| of about 3 is expected by chance. For shares under 0.1 %
ActivitySim's spread can be almost zero (the same one or two trips in every run), and z is
then very large but meaningless; those pass on tolerance and are not counted below.

ActivitySim's random streams for seeds 0, 1, 2 ... are strongly correlated: the stream
for person p in seed s is the stream for person p + s in seed 0, and consecutive persons
are members of the same household. Ten runs with consecutive seeds therefore understate
the spread (we saw pooled z of 3 to 4.5 on location choice from this alone). The chain-level
runs use seeds k x 390451572.

**Step level.** Each step's model runs on ActivitySim's own choosers, read from its
checkpoints, and the summed probabilities are compared with ActivitySim's simulated counts,
pooled over seeds 0 to 9. Where ActivitySim writes a deterministic value (utilities in a
trace, logsums), it is compared directly.

## Key metrics, micro simulation (10 runs each)

| metric | choicegraph | ActivitySim | ActivitySim sd | z |
|---|---|---|---|---|
| households with 0 cars | 63.3 % | 63.1 % | 0.5 | 0.67 |
| full-time workers going to work (CDAP M) | 83.0 % | 82.6 % | 0.7 | 1.25 |
| mean home-work distance (miles) | 0.962 | 0.963 | 0.007 | -0.47 |
| mean home-school distance (miles) | 0.750 | 0.741 | 0.007 | 2.43 |
| tours per person | 1.190 | 1.186 | 0.008 | 1.01 |
| work tours per person | 0.429 | 0.428 | 0.002 | 0.64 |
| mean mandatory tour duration (hours) | 8.56 | 8.61 | 0.03 | -3.04 (within 2 %) |
| tours by walk | 45.9 % | 46.1 % | 0.8 | -0.76 |
| tours driving alone | 3.6 % | 3.6 % | 0.1 | 0.82 |
| trips per tour | 2.396 | 2.397 | 0.010 | -0.26 |
| mean trip distance (miles) | 0.885 | 0.886 | 0.003 | -1.12 |
| trips by walk | 65.8 % | 65.9 % | 0.6 | -0.48 |
| children-only joint tours | 5.7 % | 7.7 % | 1.1 | -3.04 (differs) |

By section (all 169 metrics are in `results/chain_parity.csv`):

| section | metrics | pass | largest \|z\| |
|---|---|---|---|
| auto ownership | 5 | 5 | 0.77 |
| daily pattern (CDAP), by person type | 27 | 27 | 2.82 |
| work and school location | 6 | 6 | 2.43 |
| tour generation (tours per person by type, joint tours) | 20 | 19 | 3.04 |
| tour destination (mean distance by category) | 4 | 4 | 1.03 |
| tour time of day (start period, duration) | 9 | 9 | 3.04 |
| tour mode (all, and by category) | 65 | 65 | 4.38 |
| stops and trips (stops, trip purpose) | 13 | 13 | 1.20 |
| trip destination and timing | 7 | 7 | 1.85 |
| trip mode | 13 | 13 | 1.04 |

Notes on the largest values:

- **Children-only joint tours** (z -3.04). The composition model passes its step-level
  check (every purpose x composition cell |z| <= 1.59), and the number of households with
  two or more active children is the same in both (155 against 154 per run). We have not
  found the cause. With about 6 such tours against 8 per run, the gap is two tours.
- **Shared ride for two, all tours** (2.89 % against 3.07 %, z -4.4) and **mandatory tour
  duration** (8.56 against 8.61 hours, z -3.0) are significant but small: 0.2 points and
  0.5 %. Part-time workers' mandatory tours account for most of the duration gap
  (8.07 against 8.23 hours).

## Fractional (segment-weighted) mode

An STM applies choice fractions to population segments rather than drawing one choice per
person. Here, for the steps where that fits, choosers are grouped into segments that share
the model's categorical inputs (zones, car ownership, household size, income segment, age
band); other numeric inputs are averaged and each segment is weighted by its count. The
model's probabilities times the weights give expected shares. Each step is run three ways
on the same inputs, so the error from grouping is separate from simulation noise:
segments, every chooser with weight 1 (sample enumeration), and the micro draws.

| step | choosers | segments | largest grouping error | largest micro noise |
|---|---|---|---|---|
| auto ownership | 5,000 households | 1,182 | 0.12 points | 0.61 points |
| tour mode (coarse segments) | 9,018 tours | 8,662 | 0.33 points | 0.94 points |
| trip mode (coarse segments) | 23,155 trips | 21,860 | 0.06 points | 0.33 points |
| non-mandatory tour destination | 4,451 tours | 316 | 0.07 points per zone; mean distance 0.922 against 0.919 miles | 0.64 points |

Against ActivitySim's 10 runs, all 90 fractional metrics pass: auto ownership 5 of 5, tour
mode by category 63 of 63, trip mode 21 of 21, mean non-mandatory tour distance 1 of 1
(0.923 against 0.923 miles). The large z values in `results/fractional_parity.csv` are on
modes with shares under 0.03 % where ActivitySim's share is the same in every run.

What we learned:

- **Averaging age or income inside a segment biases mode shares.** With segments keyed only
  on origin, destination and cars, mandatory tour mode was off by 1.7 points (taxi and
  ride-hail for one, and walk). Adding an age band, income segment and household size as
  keys brought it to 0.33 points. Segments need every input that enters the utility
  non-linearly, which is most of them.
- **At 25 zones, tour and trip segments barely compress** (8,662 segments for 9,018 tours):
  origin x destination x period already splits them. On a real zone system the ratio would be
  better for households and worse for trips.
- **Where fractional mode does not fit.** CDAP needs whole households (a 5-person household
  has 243 joint patterns). Scheduling depends on time windows left by earlier draws (190
  alternatives per tour, each round changes the windows). Trip destination and scheduling
  are sequential within a tour. Tour and trip generation would need weights per branch.
  These stay micro-simulation; fractional steps can use their output.

## Step level

Each step's model on ActivitySim's own choosers, seeds 0 to 9 pooled (`results/check_<step>.csv`,
summary in `results/step_parity.csv`). "Largest |z|" is over cells where either side counts at
least 5; a cell with 0 expected and 1 or 2 observed gives a large z that means nothing.

| step | cells | largest \|z\| | cells \|z\| > 3 | also matched exactly |
|---|---|---|---|---|
| work location | 178 | 4.47 | 9 | mode logsums 3.2e-7, DC logsums 9.2e-8 |
| school location | 111 | 3.16 | 4 | |
| free parking | 4 | 0.22 | 0 | |
| daily pattern (CDAP) | 86 | 3.64 | 2 | utilities in the trace, 2.3e-7 |
| mandatory tour frequency | 21 | 2.14 | 0 | |
| mandatory tour scheduling | 228 | 3.14 | 1 | |
| joint tour frequency | 26 | 2.19 | 0 | |
| joint tour composition | 21 | 1.59 | 0 | |
| joint tour participation | 47 | 1.87 | 0 | |
| joint tour destination | 93 | 2.01 | 0 | |
| joint tour scheduling | 342 | 2.64 | 0 | |
| non-mandatory tour frequency | 530 | 3.29 | 2 | |
| non-mandatory tour destination | 96 | 1.53 | 0 | |
| non-mandatory tour scheduling | 399 | 3.28 | 1 | |
| tour mode | 122 | 2.91 | 0 | logsums 5.6e-7 |
| at-work subtour frequency | 30 | 1.61 | 0 | |
| at-work subtour destination | 78 | 2.04 | 0 | |
| at-work subtour scheduling | 226 | 2.77 | 0 | |
| at-work subtour mode | 44 | 2.13 | 0 | |
| stop frequency | 173 | 2.58 | 0 | |
| trip purpose | 73 | 2.11 | 0 | |
| trip destination, ActivitySim's sampling reproduced | 60 | 1.94 | 0 | utilities and logsums 1e-12 |
| trip destination, full choice set | 60 | 147.9 | 38 | |
| trip scheduling (whole procedure, 20 repeats per seed) | 53 | 3.43 | 2 | 198,669 fixed departs identical |
| trip mode | 206 | 2.91 | 0 | logsums 6.2e-7 |

Two rows need a word:

- **Work and school location** show more large z than chance. The step-level runs use seeds
  0 to 9, which are correlated (see above); ActivitySim's own runs alone give a pooled sum
  of z squared of 73 over 25 zones against 20 to 36 per seed. Seed 0 alone, given
  ActivitySim's actual sample, is 26.7 over 25 zones. The chain-level check, on independent
  seeds, has work and school distance at z -0.47 and 2.43.
- **Trip destination** with the full 25-zone set is a different model from ActivitySim's:
  it draws a sample of zones from a simpler model (no logsums) and adds a correction, and at
  this zone size that shifts choices (under a mile 73.6 % against 69.3 %). With that sampling
  reproduced (the default for runs), it passes. The location models also sample in
  ActivitySim, but there the full set and the sampled expectation differ by at most 0.6 of a
  seed's sd per zone, so they use the full set.

Trip scheduling's conditional rows (`cond`, depart hour given ActivitySim's neighbouring
departs) are left out of the table: conditioning on ActivitySim's own draws makes them a
selected sample, so they are kept only as a diagnostic. The whole-procedure rows are the check.

## Run times

| | choicegraph | ActivitySim 1.6.0 |
|---|---|---|
| full run, 5,000 households, alone on one core | 29 s | 92 s |
| the same with 3 runs at once (10 seeds) | 30 to 32 s | 95 to 103 s |
| 200-household sample (`--households 200`) | 10 s | |
| fractional steps (all four) | under 2 s | |

The slowest of our steps are trip destination (about 6 s, with ActivitySim's sampling
reproduced), trip scheduling (5.5 s) and stop frequency (1.2 s).
