<!-- Copied from docs/ui-whole-model.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Explain a whole model

**Press A whole model, at the top of the Explain tab, to see who chose each alternative, why one group chose it more than another, and how the shares would go if only one thing changed.**
This page shows how to read the answers in [the app](ui.md). For one person and their day, see [Explain](ui-results.md#explain).


![The auto ownership model on the Explain tab. At the top, 9.8% of 50,000 households have no car. Below, the share without a car by area type, density, income and more: 27% of those with an income under 20,000 dollars. At the right, bars that go from 9.8% to 27%: income adds 7.1 points, shops by car 3.6, drivers 3.4](https://cg.amarin.dev/stable/_images/ui-whole-model.png)

This run of the [MTC starter](quickstart.md) has 50,000 households of the San Francisco Bay Area, and 9.8% of them have no car. With an income under $20,000 it is 27%. The bars at the right say where the difference comes from.

| You want to know | Look at |
|---|---|
| how many chose each alternative | the cards at the top: pick one |
| which groups chose it more | [Who chose it](#who-chose-it) |
| why a group chose it more, or less | [Why](#why-a-group-chose-it-more) |
| what would change with another income, age or density | [If only one thing changed](#if-only-one-thing-changed) |

## Who chose it

Each block is one thing that the model goes by, such as income or the cars of the household. The dashed line is the share of everyone.

- **Only what the model knows is listed**, and the blocks where the groups differ most come first. Pick another alternative, and others may come.
- **Many alternatives are put together**: zones by how far they are, hours by the time of day, and modes as the nests of the model have them.
- **A group with fewer than 100 people says how many it has**, such as *of 12*. Its share can be chance.

## Why a group chose it more

Click a group. The bars at the right go from the share of everyone to the share of this group, and each part of the utility adds its piece. The numbers are percentage points.

- **Violet adds, orange takes away.** Income adds 7.1 points for the households with a low income. They also live where fewer shops are in reach by car, and have fewer drivers.
- **Click a part to see its coefficients**: the value, what it is multiplied with, and the alternatives whose utility it is in. *−0.37 to 0* means that it differs by alternative or by group.
- **What was available** is what would be left if every part were the same for everybody: some have fewer alternatives to choose from.
- **Everything else** is the small parts together, and what the random draws did.

<details>
<summary>How the parts are worked out</summary>

Start with the average value of each part for each alternative. Then move every household from there to its own values in a straight line, all parts at once, and follow how the probability changes. Each part gets what its own movement adds on
the way. This is the method of Aumann and Shapley: the parts add up exactly, and their order does not matter. It works for nested models too.

</details>

## If only one thing changed

Press the curve beside a heading, such as **Income**.

![The same screen with the curve of income: the share without a car falls from 17% at no income to 7% at 125,000 dollars, and stays there. Rings show what each income group chose: 27% of those under 20,000 dollars, above the curve](https://cg.amarin.dev/stable/_images/ui-whole-model-curve.png)

- **The line** gives everyone the same income, keeps all else as it is, and asks the model again. The share without a car falls from 17% to under 7%, and nothing changes past $125,000, where the model stops counting income.
- **The rings** are what each group chose in the run. The ring of the lowest incomes is far above the line: these households differ in more than income. They have fewer drivers, and fewer shops in reach by car.
- **Pick another thing in the list**, or click a name at the right of the chart to follow another alternative.
- **Only this model is asked again.** Where people live, their trips and the roads stay as they were. For the whole effect, run a [scenario](https://cg.amarin.dev/stable/ui-scenarios.html).

One choice of one person has the same chart, in its [list of choices](ui-results.md#one-choice). Only what is theirs changes there, such as their own age
or their home's income: the others of the home keep theirs. The dot is the person as they are. Where a line stands for several alternatives, such as
**By car**, the dot is the probability of them all.

![The probabilities of one household for each number of cars, if only its income changed. A dot marks its income of 34,000 dollars, where 3 cars have 22%](https://cg.amarin.dev/stable/_images/ui-household-curve.png)

## For one group

**+ Filter** keeps some of the people, tours or trips, such as households with an income under 50,000. Everything on the screen then speaks of these alone. They are the same
[filters](ui-results.md#filters-and-segments) as on the Results tab. The name of an alternative under [What people could choose](ui-results.md#what-people-could-choose) opens this screen with its filters.

The address holds all that you picked, so a reload or a link shows the same answer.

## Large runs

The shares of the cards and the groups count everybody. **Why** asks the model again for at most 20,000 choosers, spread evenly over the run, and the curves for at most 5,000. A first answer takes some seconds, and the next ones less.

## In a terminal

[`choicegraph explain`](explain.md) says in words who chose an alternative and who could have and did not, and what people would do if a cost or a time counted for less:

```bash
choicegraph explain base tour_mode_choice --where option=DRIVEALONEFREE
choicegraph explain base tour_mode_choice --what-if parking=0.5
```
