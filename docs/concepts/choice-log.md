# The choice log

Every model writes every choice to one log. There is no separate output table per
model: outputs are views of the log.

**Coming from ActivitySim:** in place of each model writing its own columns and of `trace_hh_id` set before a
run, every choice goes to the log, and `choicegraph explain` gives the reasons behind any choice afterwards.

```{raw} html
:file: ../_generated/showcase/video-choice-log.html
```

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
| `margin` | how far ahead of the runner-up the choice came, kept only [when asked for](#how-big-it-is); empty otherwise |

`prob`, `logsum` and `margin` are kept with seven digits. The choice is drawn before that, from all sixteen, so no choice
depends on it.

A second table, the **reasons**, holds for each chosen option and utility term the
term's value at the chosen option minus its probability-weighted mean over all
options. A term that adds nothing to a choice has no row for it. `explain` needs them only for the few models it
[can't compute again](../explain.md#what-explain-cannot-say).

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

## Ask why

`choicegraph explain` reads the log and says why choosers chose what they chose: [Explain a choice](../explain.md).

## What else the log holds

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
runs/base/state/log/choices/iteration=0/model=tour_mode/part.parquet     # one file for each model
runs/base/state/log/reasons/iteration=0/model=tour_mode/part.parquet
runs/base/state/log/read/iteration=0/model=work_schedule/part.parquet    # what a later step changed
runs/base/state/log/windows/iteration=0/model=travel.escort/part.parquet # time windows a Python step wrote
runs/base/state/log/models.json, skims.parquet
runs/base/state/log/demand.parquet, shadow_rounds.parquet
runs/base/outputs/loop.parquet
```

`read` and `windows` are there for [models that choose in rounds](../models/call.md#models-that-choose-in-rounds), so that
`explain` can go through their rounds again. `read` has the columns of its tours that such a model reads and that a later step writes again, such as
the tours' numbers after more tours are made. `windows` has the time windows that a step wrote with `step.timetable`. In 100,000
households of the Brisbane example they take 0.7 MB beside 26 MB of choices. A run with no such step has neither.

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

A run [in blocks](../workers-memory-chunks.md) ends with the same files: while it goes, each block writes its own, and they
are put together when the last block is done.

## How big it is

A run of the whole Bay Area with `method: eet`, 2.9 million households, makes 174 million choices. Their log takes 1.34 GB on the disk; in
0.2.0 it took 3.26 GB, a third of it `margin`.

![The choice log of that run by what it holds: 3.26 GB in 0.2.0, 1.34 GB now, without the margin and with half the bytes for probabilities and logsums](../_static/log-size.svg)

`margin` is left out because it takes the most room and is seldom asked for. It is the chosen option's utility plus its random error, less the
runner-up's, so it says how close a call each choice was (`inf` when the chooser had one option). Only `method: eet` has it: a
choice drawn against probabilities has no runner-up, and its log is 39% smaller than in 0.2.0. To keep it, ask before the run:

```yaml
save:
  margin: true          # or, for one run: choicegraph run --option save.margin=true
```

`explain` works without it. The one difference is in [`--what-if`](../explain.md#what-would-have-changed-it), for a model that reads
what a later step changed: without the margins it can make fewer of those choices again, and its note says how many it left as they were.

A run that will be neither explained nor carried on from can [drop its log when it ends](packages.md#what-a-run-keeps), with
`save: {state: false}`.

## Planned

:::{note}
Designed, not built yet:

- Models that run in rounds (scheduling, trip destination) record each round under
  its own name.
:::
