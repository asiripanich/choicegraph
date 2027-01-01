<!-- Copied from docs/one-group.md by scripts/update_skills.py. Edit that page, not this copy. -->

# For one group of people

**A scenario can change something for some people alone: free transit from age 65, or cheaper driving for poorer households. Everybody else goes on as before.**


![A fare of $2.50 in the skims. Ana, aged 70, reads it times 0 and pays nothing. Ben, aged 40, reads it as it is. Below, the share of trips by transit: people aged 65 or over go from 6.5% to 10.2%, and everybody else stays at 8.4%](https://cg.amarin.dev/stable/_images/one-group.svg)

## Write it

Name the group in `segments.yaml`, as any [segment](segments.md), and say under `groups:` of a [scenario](scenarios.md) what changes for these people:

```yaml
# segments.yaml
over_65:
  persons: age >= 65
low_income:
  households: income < 30000
```

```yaml
# scenarios/free_over_65.yaml
description: transit is free for people aged 65 or over
groups:
  over_65:
    skims: {times: {"*_FAR": 0}}
```

Run it and compare it as any other scenario. With the segment, you see the change for the group alone:

```console
$ choicegraph run . --scenario free_over_65
$ choicegraph compare free_over_65
$ choicegraph compare free_over_65 --segment over_65
```

## In the app


On the [Scenarios tab](https://cg.amarin.dev/stable/ui-scenarios.html), a skim that is read times a number and a constant have a line **For everybody**. Click it and pick a group: it gets a row of its own, and you type its
number there. The list has the groups of `segments.yaml` that a scenario can use. For the others it says why not.

![The Scenarios tab. Under the row of the fares for everybody, 1.2 in fair_fares, are a row for over_65 with 0 and one for low_income with 0.5, with the line: who is also in over_65 has the number of over_65](https://cg.amarin.dev/stable/_images/ui-scenarios-group.png)

The row also says who has the number of another group, and which steps of the run go on with everybody's.

Once the scenario has run, the [Results tab](https://cg.amarin.dev/stable/ui-results.html) names the group. **See these people** counts them alone:

![The Results tab: under Who and what to count, the line free_over_65 changes something for over_65 alone, with the link See these people](https://cg.amarin.dev/stable/_images/ui-results-group.png)

## What can change

| Under the group | What it does | Example |
| --- | --- | --- |
| `skims: {times: }` | these people read some skims [times a number](scenarios.md#scale-skims): fares, tolls, waits or travel times | `{"*_FAR": 0.5}` |
| `constants:` | a constant of `constants.yaml` has another value for them. One of a table can't | `{costPerMile: 9}` |

It works for every model that reads the skim or the constant for a person, their tours or their trips, the logsums too, with no change to a spec.
What people think of cost and time is a matter of the model, not of a scenario: give a coefficient [a value for each group](https://cg.amarin.dev/stable/models/spec.html) there.

- **A group is people or whole households**, by what is known before the run, such as age, income or where they live. A segment of trips, or one that reads what a model
  chooses, is refused.
- **The number of a group replaces everybody's.** With `"*_FAR": 1.2` for all and `"*_FAR": 0.5` for the group, the group pays half of the project's fares, not 0.6.
- **Two groups can overlap.** Who is in both has the number of the one that stands first in the file.
- **A joint tour** goes by the person who makes it in the tables, one of its members, so all pay as that person does.
- **A model of a zone or of a whole household** can't know one person's number and reads everybody's, as `accessibility` does with travel times. `choicegraph check` names the
  steps where that is so. A group of whole households reaches the models of households too.
- **`choicegraph config . --scenario NAME`** lists each number of a group with the file that gives it.

A scenario that [starts from another](future-years.md) has its groups too. One with groups can't [become the project](new-base.md).

## Who gains, and what each change did


The scenario `fair_fares` makes transit 20% dearer for everybody, free from age 65 and half price for households under $30,000 a year. [Who gains](who-gains.md) has a line for each group, and one for
everybody else:

![Who gains from fair_fares: people aged 65 or over gain $0.53 a day, those in households with low incomes $0.33, and everybody else loses $0.11](https://cg.amarin.dev/stable/_images/ui-gains-group.png)

[Effect of each change](https://cg.amarin.dev/stable/what-did-what.html) takes the number of each group as a change of its own:

![Transit trips in steps: 39,419 in the base, 2,000 fewer as it is dearer for all, 1,641 more as it is free from 65, 2,425 more at half price for low incomes, 41,485 with all three](https://cg.amarin.dev/stable/_images/ui-parts-group.png)

In a terminal, these are `choicegraph compare fair_fares --benefits` and `--parts`.

## Ask for it in a chat

Connect your project to an [AI chat](https://cg.amarin.dev/stable/ai-chat.html), and ask *"what if transit were free from age 65?"* The chat names the group, writes the scenario and runs it. It adds the group to `segments.yaml` when
the project has none that fits.

## Who changes, and who does not

Each person draws [the same random numbers](scenarios.md#why-a-change-is-the-scenario-s) in both runs, so whoever the scenario does not reach makes the same choices. In the run of the
picture, with 50,000 households of the Bay Area:

| People | How many | Whose day changed |
| --- | ---: | ---: |
| aged 65 or over | 14,848 | 1,143 |
| younger, in a home with somebody of that age | 11,820 | 13 |
| everybody else | 105,119 | **0** |

The 13 share a home with somebody whose day changed, and the models of a household plan some of a day together.

A group costs no copy of the skims, so a run takes about as much memory and time as without one: here 2.1 to 2.3 GB for the models, and 42 seconds, both with the group and without.
