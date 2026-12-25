# The choice log

Every model writes every choice to one log. There is no separate output table per
model: outputs are views of the log.

**Coming from ActivitySim:** in place of each model writing its own columns and of `trace_hh_id` set before a
run, every choice goes to the log, and `choicegraph explain` gives the reasons behind any choice afterwards.

```{raw} html
:file: ../_generated/showcase/choice-log.html
```

The choices are always kept. The reasons, which `explain` reads, are kept only for the
choosers you ask for ([below](#whose-reasons-are-kept)).

## What it holds

One row per choice in a micro run, or one row per chooser and option in a
fractional run:

| column | meaning |
|---|---|
| `run` | the run's id |
| `model` | the model that made the choice |
| `chooser` | the entity that chose (households, persons, tours, trips) |
| `key` | the chooser's key |
| `option` | the option chosen (micro) or the option this row is for (fractional) |
| `prob` | probability of that option |
| `logsum` | the chooser's logsum over all options |
| `weight` | the chooser's weight |
| `margin` | with `method: eet`, the chosen option's utility plus error less the runner-up's (`inf` when the chooser had one option); empty for a choice drawn another way |

A second table, the **reasons**, holds for each chosen option and utility term the
term's value at the chosen option minus its probability-weighted mean over all
options. A term that adds nothing to a choice has no row for it. That is what `explain`
reads, and it counts a missing term as zero.

## Whose reasons are kept

A run keeps no reasons unless it asks for them, and `explain` then
[works them out from the saved run](#reasons-of-a-run-that-kept-none). They come to about five rows per
choice, so a run with 20 million trips would keep about 600 million, and working them
out costs time and memory. `save: reasons:` in `project.yaml` chooses whose reasons are
kept; choices and probabilities are logged for everyone either way.

```yaml
save:
  reasons: all                         # every chooser
  # reasons: 1%                        # a fixed sample of households
  # reasons: {households: [1001, 1002]} # these households
  # reasons: none                      # no reasons (the default)
```

A sample or a list of households keeps every chooser linked to those households:
their persons, the persons' tours, and so on through the links the packages declare,
in every model. The sample is keyed by household alone, not by the project's
`seed`, so the same households are explained in every run and scenario and two runs
can be compared household by household. A chooser with no link to households is
sampled on its own key; a list of households keeps none of them.

A model's spec can set its own `reasons:` with the same values, which wins for that
model. `choicegraph run --option save.reasons=all` sets it for one run, over both
(`=1%`, `=none`, or `="{households: [1001]}"` work too).

When reasons cover only some of the choices asked about, `explain` says so: "(from
the 33 of 163 choices whose reasons were kept)".

Some models record no reasons whatever the setting: joint choices (`type: activitysim.joint`, such
as `cdap`) and the activitysim extension's trip scheduling, vehicle allocation and
origin-destination kinds. `explain` says "(cdap does not record reasons)" for them.

## Reasons of a run that kept none

A saved run has its tables, its coefficients and every choice, so `explain` computes the utilities of the choosers
asked about again and gives the same reasons, with no rerun:

```console
$ choicegraph explain dearer/seed_1 tour_mode_choice --where key=26599317
tour_id 26599317 chose BIKE (p 0.0664); top reasons: ...
note: reasons worked out now, from the run's saved tables
note: tour_mode_choice has its utilities computed on the tables as the run ended, and steps after it wrote what it reads: tours.destination (written by activitysim.atwork_subtour_destination); ...
```

The second note matters when it appears: a later step wrote a column that the model reads, so for some choosers the
reasons may not be the ones the model had. For the others they are the same as those a run keeps. Some choices can't be
worked out this way, and `explain` says so and names the option to rerun with, such as
`--option save.reasons="{households: [1001]}"`:

- steps that can't be [called on their own](../models/call.md): joint tour participation and trip destination (and `cdap`,
  which records no reasons in a rerun either);
- a run made with `save: {state: false}`, which keeps [its results only](packages.md#what-a-run-keeps).

Above 2,000 choices, the mean is over an even sample of them. In Python it is `project.explain("tour_mode_choice", option="BIKE")`.

## Views

`log.view("tour_mode")` gives one row per tour with its chosen mode and
probability, as if the model had written a column. A model step with `as:` makes
its choice a column of the chooser for the rest of the run; that column is a view
of the log, not a stored copy. The column holds the alternative's name, or a whole
number when the spec names its alternatives by whole numbers (`alternatives: [0, 1, 2]`).

## Explain

`explain` answers "why did these choosers choose this":

```python
project.log.where(model="workplace_location", chosen_zone_id=13).explain()
# 58 persons chose zone_id 13; top reasons: ...
```

A filter on an attribute of the chosen option, such as `chosen_zone_id`, is read from
the world as it stands. The same works from the command line, here on the
[MTC starter project](../extensions/activitysim/index.md):

```console
$ choicegraph explain runs/base workplace_location --where chosen_zone_id=13
58 persons chose zone_id 13; top reasons: log(1 + p.size_RETEMPN[chooser.income_segment] * dest.RET... +0.065, sample_correction -0.065
```

A filter named after an entity the choosers link to, such as `household=1` (the
link's name) or `households=[1, 2]` (the entity's), keeps the choices of that
household, its persons and their tours, through the links.
When a query covers ten choices or fewer, `explain` lists each one with the option it
chose and its probability, and for one choice it says so in the first line:

```{literalinclude} ../mtc_loop_output/explain-household.txt
:language: console
```

For a single tour the line reads, for example:

```console
$ choicegraph explain runs/base tour_mode_choice --where key=480412317
tour_id 480412317 chose DRIVEALONEFREE (p 0.703, ahead by 1.73); top reasons: ...
```

A choice made with error terms (`method: eet`, the default) also says how far ahead of the
runner-up it came: `ahead by 1.73` above. A small margin
marks a chooser who a small change to the utilities would move. The engine can show the
error terms themselves. On a model bound to its choosers (`compile_model(...).bind(...)`),
`bound.explain(584, errors=stream)` adds each alternative's error term and its utility
plus error, which is highest for the alternative chosen. `stream` is the one the choice
drew from: for a project step, `project.streams.step("tour_mode")`, the model's name.

Reasons of 1 or more print with one decimal and smaller ones with two significant
digits. Each is named after its coefficient, apart from:

| reason | what it is |
|---|---|
| an expression, such as `log(1 + p.size * dest.jobs)` | the part of the utility without a coefficient in front, such as a zone size; `explain` prints the start of a long one |
| `terms without a coefficient` | the same, when the alternatives have different ones |
| `sample_correction` | in a model with `sample:`, the correction for how often a zone was drawn |
| `shadow_price` | the shadow price of the chosen zone |

`shares()` gives weighted shares by option, so micro and fractional runs give the
same table.

`log.skims` says which skims each model read in each run: the
store folder and its digest, and any skim version a step wrote
with its digest and iteration (see [the skims catalog](../skims.md)). It
is saved next to the choices as `skims.parquet`.

A [demand and supply loop](../models/loops.md) adds two tables: `log.loops`, one
row per iteration with its demand change, total trips, largest skim change and
the numbers its steps reported, and `log.demand`, the final averaged
origin-destination matrices the last assignment loaded. They are saved as
`loop.parquet` (in the run's `outputs/`, where you read whether the loop settled) and `demand.parquet` (in `state/log/`, with the choices). A run with no loop writes neither. The choices kept are the last iteration's.

A model with [shadow prices](../models/shadow-pricing.md) adds `log.shadow_rounds`, one
row per round of each model's shadow pricing: `model`, `method`, the loop `iteration` it
ran in (0 outside a loop), `round`, `zones_off` (segment and zone pairs further from their
target than the tolerance), `worst_gap` (the largest gap, as the method measures it) and
`converged`. It is saved as `shadow_rounds.parquet` in `state/log/`, so you can see whether
the prices settled or ran out of rounds.

## On disk

`choicegraph run` writes each model step's choices and reasons to Parquet as soon as
the step logs them, and keeps none of them in memory, so a run holds one step's
choices at a time however long it runs. They go into the run's folder (`runs/NAME`, or `--out`), or to a
folder that is deleted when the run ends with `--no-save`:

```text
runs/base/state/log/choices/iteration=0/model=tour_mode/part.parquet
runs/base/state/log/reasons/iteration=0/model=tour_mode/part.parquet
runs/base/state/log/models.json, skims.parquet
runs/base/state/log/demand.parquet, shadow_rounds.parquet
runs/base/outputs/loop.parquet
```

`iteration` is the skim version the step read: 0 for the skims from the
catalog, 1, 2, ... for versions a demand-supply loop wrote. When a model runs again,
its new choices replace the earlier ones, so only the final
iteration is kept; `ChoiceLog(keep_iterations=True)` keeps each iteration's choices
beside the final one.

`where(model=...)`, `view()` and `explain` read only the partitions they
need, so explaining one model of a long run reads that model
alone. A saved run, opened with `choicegraph.load`, reads the same way. In Python,
`project.log.stream_to(folder)` streams a run the same way; without it the log stays
in memory until `save`.

## Planned

:::{note}
Designed, not built yet:

- Models that run in rounds (scheduling, trip destination) record each round under
  its own name.
:::
