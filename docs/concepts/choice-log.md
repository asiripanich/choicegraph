# The choice log

Every model writes every choice to one log. There is no separate output table per
model: outputs are views of the log.

**Coming from ActivitySim:** in place of each model writing its own columns and of `trace_hh_id` set before a
run, every choice goes to the log, and `choicegraph explain` gives the reasons behind any choice afterwards.

```{raw} html
:file: ../_generated/showcase/choice-log.html
```

The choices are always kept, and `explain` computes the utilities behind them again from the saved run. Reasons kept as
the run goes are only for the models it can't do that for ([below](#whose-reasons-are-kept)).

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
options. A term that adds nothing to a choice has no row for it. `explain` needs them only for the few models it
[can't compute again](#what-explain-cannot-say).

## Whose reasons are kept

A run keeps no reasons unless it asks for them, and `explain` needs none for most models. They come to about five rows per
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

Some models record no reasons whatever the setting: joint choices (`type: activitysim.joint`, such
as `cdap`) and the activitysim extension's trip scheduling, vehicle allocation and
origin-destination kinds.

## Views

`log.view("tour_mode")` gives one row per tour with its chosen mode and
probability, as if the model had written a column. A model step with `as:` makes
its choice a column of the chooser for the rest of the run; that column is a view
of the log, not a stored copy. The column holds the alternative's name, or a whole
number when the spec names its alternatives by whole numbers (`alternatives: [0, 1, 2]`).

## Explain

`explain` answers "why did they choose this" for any saved run, with nothing set up before the run. What it says depends
on what you ask about:

| you ask about | it says |
|---|---|
| one choice: `--where key=1001` | what was taken, how likely that was, and what spoke for and against it beside its likeliest rival |
| one option: `--where option=WALK` | how many took it, how many the model expected, and what sets them apart from those that could have taken it and did not |
| a household or person: `--where household=332073` | its choices, a line each (one choice gets the full answer) |
| the whole model | every option, with how many took it and how many the model expected |

```{literalinclude} ../mtc_loop_output/explain-tour.txt
:language: console
```

`--detail` gives the numbers behind the sentences, side by side:

```{literalinclude} ../mtc_loop_output/explain-detail.txt
:language: console
```

- **The rows** are the parts of the utility. A model's [`labels:`](../models/spec.md#labels) names them; the MTC starter's
  mode, destination and car ownership models have labels. A part without one goes by its coefficient.
- **For and against** compare the option taken with its likeliest rival, not with an average: a part that is the same for
  both says nothing about the choice, so it is not named.
- **Chance** is the random draw every choice has. The model gives probabilities, so some choosers take
  an option it finds less likely. `explain` says when the draw decided. With `method: eet` it makes the run's own draws again and shows them.

In Python the same is `project.explain("tour_mode_choice", key=1001)`, whose `terms` is the table behind the words:

```python
why = project.explain("tour_mode_choice", option="BIKE", detail=True)
print(why)
why.terms  # label, took, others, difference
```

A filter named after an entity the choosers link to, such as `household=1` (the
link's name) or `households=[1, 2]` (the entity's), keeps the choices of that
household, its persons and their tours, through the links. A filter on an attribute of the chosen option, such as
`chosen_zone_id=13`, is read from the world as it stands.

Above 200,000 choices, the utilities are computed for an even sample of them, and the answer says so.

### What would have changed it

`--what-if` makes the choices again with the random draws they had, and one part of the utility that counts for more or
less. Whatever differs comes from that part, not from chance:

```{literalinclude} ../mtc_loop_output/explain-what-if-tour.txt
:language: console
```

Asked about one option, it says how many would have taken it; about the whole model, how many would have taken another:

```{literalinclude} ../mtc_loop_output/explain-what-if.txt
:language: console
```

`--what-if parking=2` makes one change, and says who switches. Repeat it to change several parts at once.

- **"Counts double"** means that the part adds twice as much to the utility. For a cost, a time or a fare multiplied by a
  coefficient that is the same as twice the cost, time or fare. It is not for a part that bends, such as a logarithm or a
  distance in steps.
- **The parts** are the amounts among the [`labels:`](../models/spec.md#labels): a time, a cost, a count. A yes or no, such as
  owning no car, can't count for more, so it is not listed.
- **Only this model is made again.** Destinations, tours and road times stay as they were. To see the whole effect, run a
  [scenario](../scenarios.md).
- It needs a run with `method: eet` (the default), whose draws belong to a chooser and an option. Choices that
  the saved tables can't make again are left as they were and counted in a note.

In Python: `project.explain("tour_mode_choice", what_if=True)`, or `what_if={"parking": 2}`.

### When the chance is not the run's

`explain` reads the tables as the run ended. It checks the probabilities it computes against those the run logged, and
adds a note when some differ, or when a choice can't be made again:

- **A later step changed a column the model reads.** The note counts the choices this touches. For
  the others the answer is exact. `--detail` names the columns and the steps that wrote them.
- **Shadow prices of the `simulation` method**, which closes zones as they fill up. A run keeps only the prices it ended
  with, so such a model is explained without them.

### What explain cannot say

A few steps choose inside a step of their own and can't be [called on their own](../models/call.md). For them `explain`
gives what was taken, and says why the reasons are missing:

| model | what to do |
|---|---|
| joint tour participation, trip destination, a choice among entities (firms among buildings) | run with `--option save.reasons=all`, or a [household's](#whose-reasons-are-kept) |
| `cdap`, trip scheduling, vehicle allocation, origin-destination choices | these keep no reasons |

It needs the run's tables too, so a run saved with `save: {state: false}` can't be explained. For a model explained from
the reasons a run kept, the terms compare the option taken with the average option.

The engine can show one chooser's terms for every alternative. On a model bound to its choosers
(`compile_model(...).bind(...)`), `bound.explain(584, errors=stream)` adds each alternative's error term and its utility
plus error, which is highest for the alternative chosen. `stream` is the one the choice
drew from: for a project step, `project.streams.step("tour_mode")`, the model's name.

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
