# Micro and fractional runs

The same specs run two ways.

```{raw} html
:file: ../_generated/showcase/micro-fractional.html
```

## Micro simulation

Each chooser is one row, and each chooser draws one option. Random numbers come from keyed streams: a draw depends
on the seed, the step, the chooser's key and an index, not on the order rows are
processed. So a chooser whose options didn't change makes the same choice in every
scenario, and differences between scenarios are the policy, not noise.

## Fractional runs

Each chooser row is a weighted segment, such as a group of similar households.
Instead of drawing one option, the row receives the probability of every option.
A later model can split each row into one row per option (weight times
probability), take an expected value, or sum weight times probability by zone into
matrices.

```console
$ choicegraph run tests/data/city --packages travel --mode fractional --option segment_size=50
```

The log then holds one row per chooser and option, and `shares()` gives the same
kind of table as a micro run.

## Choosing between them

| | micro | fractional |
|---|---|---|
| chooser rows | individuals | weighted segments |
| outcome per row | one option | a probability per option |
| models that change what later choices see (scheduling, group choices, a step with `as:` or `link:`) | yes | no |
| random noise between scenarios | removed by keyed draws | none |

Scheduling and group choices, such as daily activity patterns, change what the next choice sees. So does a step with
`as:` or `link:`, which gives each row the one option it chose. They all run as micro simulation. `--mode fractional` is refused before the run starts when it would reach such
a step, with the step's name and the reason:

```console
$ choicegraph run my_project --mode fractional
choicegraph run: --mode fractional does not fit these steps, so nothing was run:
  - activitysim.trip_destination runs in micro mode only: each stop starts where the one before ended
  - activitysim.trip_mode_choice runs in micro mode only: as: trip_mode is a column, with one choice for each row
```

## How a micro choice is drawn

```{raw} html
:file: ../_generated/showcase/choice-draws.html
```

By default (`method: eet` in `project.yaml`) each chooser has its own random error for each
alternative, kept the same in every run with the same seed, and takes the alternative whose utility
plus error is highest. When a scenario makes the bus better, the only choosers who move are those
who move to the bus. `method: monte_carlo` draws one number against the probabilities, as ActivitySim does: the shares are the
same, but a change to one alternative also moves some choosers between alternatives that did
not change, which shows up as noise between scenarios and slows a demand and supply loop.

<details>
<summary>Which choices use error terms</summary>

Every micro choice a model step makes from utilities: mode, frequency and location models,
sampled and shadow priced ones, models that run in rounds, trip destinations, choices among
entities, joint models such as CDAP, and the ActivitySim kinds for vehicle allocation, joint
tour participation, origin and destination pairs and the hours of a leg's stops. A choice drawn
from a table of probabilities (trip scheduling, the extra tours of a tour frequency) and a
python step that runs a model itself still take one draw against the probabilities. The
[project settings](packages.md#how-choices-are-drawn) have the detail, and the choice log can keep
[how far ahead of the runner-up](choice-log.md#how-big-it-is) each choice came.

</details>
