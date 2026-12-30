<!-- Copied from docs/ui-whole-model.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Explain a whole model

**Press A whole model, at the top of the Explain tab, to ask why so many people choose one alternative and so few another, and what it would take to change that.**
This page shows how to read the answers in [the browser app](ui.md). For one person and their day, see [Explain](ui-results.md#explain).


![The Explain tab on the model of how to get there. At the left, 326 tours drive alone and 3,025 could have and did not, and parking sets them apart most. At the right, parking counts half: 281 of the 9,475 tours would choose another alternative, and 150 more would drive alone](https://cg.amarin.dev/stable/_images/ui-whole-model.png)

Few tours drive alone in this run of the [MTC starter](quickstart.md): 326 of 9,475. The card at the left says why, and the one at the right what would change it.

| You want to know | Look at |
|---|---|
| who chooses an alternative, and who could and does not | [Who chose it, and who did not](#who-chose-it-and-who-did-not) |
| what people would do if a cost or a time counted for less | [What if](#what-if) |
| whether this holds for one group of people | [Filters](#for-one-group) |

## Who chose it, and who did not

Pick a model at the top and an **Alternative** in the card. It sets those who chose the alternative beside those who could have and did not.

- **Expected** is the sum of the probabilities. When it is close to the number who chose the alternative, the random draws had little effect on the total.
- **What sets them apart** lists the parts of the utility that differ most between the two, the largest first. Here parking counts 8 times as much against driving
  alone for those who did something else.
- **The random draw decided** counts those for whom the model's favourite was another alternative.

Two other places lead here: **Who else chose this, and who did not** beside a choice of one person, and the name of an alternative under
[What people could choose](ui-results.md#what-people-could-choose) on the Results tab.

## What if

Pick a part of the utility, such as parking, a fare or the time on the way, and drag the slider from **nothing** to **3 times**. The bars say how many more or fewer would
choose each alternative. With parking at half, 150 more tours drive alone, and 144 fewer walk.

- **The choices are made again with the same random draws**, so every difference comes from the part that you changed.
- **Only this model is made again.** Destinations, trips and road times stay as they were. For the whole effect, run a [scenario](https://cg.amarin.dev/stable/ui-scenarios.html).
- **The parts are listed by how many choices they can move**, the most first.
- **It needs a run with explicit error terms.** The MTC and SANDAG starters draw as ActivitySim does. Choose **Explicit error terms** under **How a choice is made** on the
  [Project tab](ui-project.md), and run again. The card at the left works for every run.

[What are the numbers?](explain.md#what-would-have-changed-it) says how to read *counts double*, and which parts can.

## For one group

**+ Filter** keeps some of the people, tours or trips, such as households with an income under 50,000. Both cards then speak of these alone. They are the same
[filters](ui-results.md#filters-and-segments) as on the Results tab, and a link from there brings its filters along.

The address holds all that you picked, so a reload or a link shows the same answer.

## Large runs

A run of more than 100,000 households is answered from an even sample of 100,000 of them, and the numbers stand for everyone. They then say *about*.

## In a terminal

[`choicegraph explain`](explain.md) gives the same answers in words:

```bash
choicegraph explain base tour_mode_choice --where option=DRIVEALONEFREE
choicegraph explain base tour_mode_choice --what-if parking=0.5
```
