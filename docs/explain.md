# Explain a choice

`choicegraph explain` says why choosers chose what they chose. It works on any saved run, with nothing set up before the
run.

**Coming from ActivitySim:** it takes the place of `trace_hh_id` and its trace files. You ask after the run, about anyone.

```{raw} html
:file: _generated/showcase/explain-questions.html
```

```{raw} html
:file: _generated/showcase/video-explain.html
```

The examples ask about one household of the [Bay Area run](mtc-loop.md). One of its tours took a local bus (`WALK_LOC`),
though the model gave that only a 2.4% chance.

## Why did this one choose that?

```{raw} html
:file: mtc_loop_output/explain-tour.html
```

Each colour means one thing, in every answer and in the pictures on this page:

- <span class="cg-t-taken">the option taken</span>
- <span class="cg-t-other">another option</span>
- <span class="cg-t-more">speaks for it, or more of it</span>
- <span class="cg-t-less">speaks against it, or less of it</span>
- <span class="cg-t-chance">the random draw</span>

**For it and against it** compare the option taken with its likeliest rival. A part that is the same for both says nothing
about the choice, so it is not named:

```{raw} html
:file: _generated/showcase/explain-for-against.html
```

**Chance** is the random draw that every option gets. The model gives chances, not certainties, so some choosers take an
option it finds unlikely. Here the bus drew high, just enough to pass the car:

```{raw} html
:file: _generated/showcase/explain-draw.html
```

## What are the numbers?

`--detail` puts them side by side. The parts add up to the utility, and the draw is the one the run made (with
`method: eet`, the default):

```{raw} html
:file: mtc_loop_output/explain-detail.html
```

The names of the parts come from the model's [`labels:`](models/spec.md#labels). The MTC starter's mode, destination and car
ownership models have them. A part without a label goes by its coefficient.

## Who chooses this, and who doesn't?

Ask about an option, and `explain` compares those that took it with those that could have and did not:

```{raw} html
:file: mtc_loop_output/explain-option.html
```

## What would have changed it?

`--what-if` makes the choice again with the same random draws, and lets one part of the utility count for more or less.
What differs then comes from that part, not from chance:

```{raw} html
:file: mtc_loop_output/explain-what-if-tour.html
```

Waiting is the closest call. The bus was barely ahead, so with a little more waiting the car wins:

```{raw} html
:file: _generated/showcase/explain-what-if.html
```

`--what-if parking=2` makes one change for everyone, and says who switches:

```{raw} html
:file: _generated/showcase/explain-switch.html
```

<details>
<summary>The answers behind it, for the whole model and for one option</summary>

```{raw} html
:file: mtc_loop_output/explain-parking.html
```

With no change named, it tries each part by itself:

```{raw} html
:file: mtc_loop_output/explain-what-if.html
```

</details>

<details>
<summary>How to read "counts double"</summary>

- **The part adds twice as much to the utility.** For a cost, a time or a fare multiplied by a coefficient, that is the same
  as twice the cost, time or fare. It is not for a part that bends, such as a logarithm or a distance in steps.
- **The parts are amounts:** a time, a cost, a count. A yes or no, such as owning no car, can't count for more, so it is not
  listed.
- **Only this model is made again.** Destinations, tours and road times stay as they were. To see the whole effect, run a
  [scenario](scenarios.md).
- **It needs `method: eet`** (the default), whose draws belong to a chooser and an option. Choices that the saved
  tables can't make again are left as they were and counted in a note.
- Repeat `--what-if` to change several parts at once: `--what-if parking=2 --what-if fare=0`.

</details>

## What to ask about

| you ask about | it says |
|---|---|
| `--where key=480413001` | why this choice was made |
| `--where household=332073` | the choices of a household or person, a line each |
| `--where option=WALK` | who takes this option and who doesn't |
| nothing | every option, with how many took it and how many the model expected |

<details>
<summary>A household, and the whole model</summary>

```{raw} html
:file: mtc_loop_output/explain-household.html
```

```{raw} html
:file: mtc_loop_output/explain-model.html
```

</details>

<details>
<summary>More filters</summary>

A filter named after an entity the choosers link to, such as `household=1` (the
link's name) or `households=[1, 2]` (the entity's), keeps the choices of that
household, its persons and their tours, through the links. A filter on an attribute of the chosen option, such as
`chosen_zone_id=13`, is read from the world as it stands.

Above 200,000 choices, the utilities are computed for an even sample of them, and the answer says so.

</details>

## In Python

```python
why = project.explain("tour_mode_choice", key=480413001)  # or option="WALK"
print(why)  # with detail=True, what_if=True or what_if={"parking": 2}, those answers
why.terms  # the table behind the words
```

## Colour

Answers have colours on a terminal, and none in a file or a pipe. Set `NO_COLOR=1` to turn them off, or `FORCE_COLOR=1` to
keep them in a pipe. The words and the signs say the same without them.

## When the chance is not the run's

`explain` reads the tables as the run ended. It checks the probabilities it computes against those the run logged, and
adds a note when some differ, or when a choice can't be made again:

- **A later step changed a column the model reads.** The note counts the choices this touches. For
  the others the answer is exact. `--detail` names the columns and the steps that wrote them.
  Joint tour frequency and composition are such models: they read the hours that a household's people have free together, and the
  tours made after them take some of those.
- **Tour start and end times are exact**, though later steps change what these models read: the run
  [keeps it](concepts/choice-log.md#on-disk). This needs a run made with choicegraph 0.3 or later.
- **Shadow prices of the `simulation` method**, which closes zones as they fill up. A run keeps only the prices it ended
  with, so such a model is explained without them.

## What explain cannot say

A few steps choose inside a step of their own and can't be [called on their own](models/call.md). For them `explain`
gives what was taken, and says why the reasons are missing:

| model | what to do |
|---|---|
| joint tour participation, trip destination, a choice among entities (firms among buildings) | run with `--option save.reasons=all`, or a [household's](concepts/choice-log.md#whose-reasons-are-kept) |
| `cdap`, trip scheduling, vehicle allocation, origin-destination choices | these keep no reasons |

It needs the run's tables too, so a run saved with `save: {state: false}` can't be explained. For a model explained from
the reasons a run kept, the terms compare the option taken with the average option.

<details>
<summary>One chooser in the engine, without a project</summary>

The engine can show one chooser's terms for every alternative. On a model bound to its choosers
(`compile_model(...).bind(...)`), `bound.explain(584, errors=stream)` adds each alternative's error term and its utility
plus error, which is highest for the alternative chosen. `stream` is the one the choice
drew from: for a project step, `project.streams.step("tour_mode")`, the model's name.

</details>
