# Explain a choice

`choicegraph explain` says why choosers chose what they chose. It works on any saved run, with nothing set up before the
run. The Explain tab of the app shows [a whole model](ui-whole-model.md) or [one person](ui-results.md#explain) this way too.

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

The names of the parts come from the model's [`labels:`](models/spec.md#labels). The MTC starter's models of mode, destination, car
ownership, the day, joint tour participation, vehicle type and vehicle allocation have them. A part without a label goes by its coefficient.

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
- **[Choices that hang together](#choices-that-hang-together)** are each made again with the others as they were: a person's day with the
  days of the rest of the household, a tour's hours with those of the person's other tours, a workplace with the shadow prices of the run.
  When a part changes for everyone, a run gives other numbers, and the answer says so.
- **It needs a run with `method: eet`**, whose draws belong to a chooser and an option. That is what a project has when it says
  nothing. The MTC and SANDAG starters say `method: monte_carlo`: take that line out of `project.yaml` and run again. Choices that the saved
  tables can't make again are left as they were and counted in a note.
- Repeat `--what-if` to change several parts at once: `--what-if parking=2 --what-if fare=0`.

</details>

## When a later step changed the choice

A run may put something else in the place of what a model chose. This boy's own trip took the school bus, and then a parent drove him. The answer
begins with what the run ended with and the step that did it. The reasons below are those of the first choice:

```{raw} html
:file: explain_output/explain-changed.html
```

About many choices, a note says how many a later step changed. They are counted as the model made them, as the choice log has them.

## Choices that hang together

```{raw} html
:file: _generated/showcase/video-explain-more.html
```

Some choices are part of a larger one. `explain` works out the larger one, and says what it adds. A household's people choose
their day together, for example. This 16-year-old, alone, would have gone to school. But in this model, people of
one household like to stay at home together, and that makes `H` win:

```{raw} html
:file: _generated/showcase/explain-household.html
```

`the rest of the household` is what the others can get from their own days when this person takes `H`, `M` or `N`. Only the
differences count:

```{raw} html
:file: explain_output/explain-day.html
```

| model | what a choice hangs on | what `explain` does |
|---|---|---|
| daily activity pattern (`cdap`) | the days of the others in the household | shows them as one part, `the rest of the household` |
| joint tour participation | the party must fit the tour: an adults' tour needs two adults | explains everyone who could have gone, with the draw that settled the party |
| stops (`trip_destination`) | the stop before it | puts each trip back where it was when its stop was chosen |
| trip scheduling | the hours of the trips around it | shows only the hours they left open |
| vehicle allocation | how many people are in the vehicle | has one model for each number: `vehicle_allocation_1`, `_2`, `_3_5` |

<details>
<summary>An hour, a party and a vehicle</summary>

A trip's hour is drawn from a table of shares. The first trip out and the last trip back have no choice, as they leave when the
tour starts and ends:

```{raw} html
:file: explain_output/explain-hour.html
```

```{raw} html
:file: explain_output/explain-party.html
```

```{raw} html
:file: explain_output/explain-vehicle.html
```

A party that does not fit its tour is drawn again, and so are the trips of half a tour when one of them finds no hour. The chances are those of
one draw. So the number who took an option may differ from the number the model expected, and the answer says so.

These answers are from a run of the MTC starter with 5,000 households and `method: eet`.

</details>

## What to ask about

| you ask about | it says |
|---|---|
| `--where key=480413001` | why this choice was made |
| `--where household=332073` | the choices of a household or person, a line each |
| `--where option=WALK` | who takes this option and who doesn't |
| nothing | the ten options taken most, with how many took each and how many the model expected |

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
  the others the answer is exact. `--detail` names the columns and the steps that wrote them. One such
  choice, in the app or by itself on the command line, is shown with the probability that the run used
  and nothing else: the other options and the reasons would not be the run's.
- **Tour hours that later models give don't count as a change:** they are
  [left out again](concepts/choice-log.md#on-disk). Hours that a later Python step moves do, as Brisbane's
  `school_run_cars` does for children who share a car.
- **Shadow prices of the `simulation` method**, which closes zones as they fill up. A run keeps only the prices it ended
  with, so such a model is explained without them. A choice that this gives another probability is shown with the
  run's alone, as above.

## What explain cannot say

Three kinds of step can't be [called on their own](models/call.md) yet. For them `explain` gives what was taken, and says why the
reasons are missing:

| model | what to do |
|---|---|
| a choice among entities (travellers among airports) | run with `--option save.reasons=all`, or a [household's](concepts/choice-log.md#whose-reasons-are-kept) |
| origin-destination choices, the hours of a leg's trips (`leg_departures`) | these keep no reasons |

A stop that found no place is chosen again with its whole leg, under a name such as `trip_purpose.retry1`. `explain` answers for the last
choice of the leg, and has no answer for the retries.

It needs the run's tables too, so a run saved with `save: {state: false}` can't be explained. For a model explained from
the reasons a run kept, the terms compare the option taken with the average option.

<details>
<summary>One chooser in the engine, without a project</summary>

The engine can show one chooser's terms for every alternative. On a model bound to its choosers
(`compile_model(...).bind(...)`), `bound.explain(584, errors=stream)` adds each alternative's error term and its utility
plus error, which is highest for the alternative chosen. `stream` is the one the choice
drew from: for a project step, `project.streams.step("tour_mode")`, the model's name.

</details>
