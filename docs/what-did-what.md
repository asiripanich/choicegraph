# Effect of each change

**A scenario often changes several things at once: driving costs more, transit is free, and it is faster too. choicegraph says how much of the result each change did.**

```{raw} html
:file: _generated/showcase/video-what-did-what.html
```

![Car trips of the Bay Area as steps: 349,576 in the base, then 11,378 fewer by dearer driving, 18,101 fewer by free transit and 2,938 fewer by faster transit, to 317,159 with all three](ui-parts.png)

Free transit takes away 18,101 car trips here, more than half of the 32,417 that go. Dearer driving does most of the rest.

## Ask for it

It works for any project, with nothing to set up. In the app:

1. Open **Results** and tick the scenario beside its base.
2. Click a choice model or a summary at the left, then **Effect of each change**, which is there when the scenario changes two things or more, then **Find out**. The page says how many runs that takes, and shows how far they are.
3. Pick what to count at the right: a mode, a total, or any other result. A click on another choice model at the left does it too.

In a terminal, one command makes the runs that are missing, and prints every summary with a column for each change:

```console
$ choicegraph compare free_and_fast --parts
```

A project of the MTC starter with 50,000 households prints:

```{literalinclude} compare_output/parts.txt
:language: console
:class: cg-wide
:start-at: effect of each change
:end-before: tour_mode_choice (share)
```

The runs are kept in `runs/NAME-parts/`, and the next question needs no new ones. Edit the scenario, and only the runs that the edit touches are made again.

In an [AI chat](ai-chat-gains.md#who-gains-and-the-effect-of-each-change), ask *"which of the changes did it?"* The chat makes the runs and draws the shares.

## Why it takes more runs

Two changes can help each other. A free bus takes more people out of their car when driving is dear as well. So a change does one thing alone and another beside the
others, and one run of the scenario can't say how much is whose. choicegraph runs the scenario with some of its changes and without the others:

![Eight runs: the project as it is, one with each change alone, one with each pair of them, and one with all three, each with its number of car trips](_static/what-did-what.svg)

| Changes | Runs, with the base and the scenario itself |
| ---: | ---: |
| 2 | 4 |
| 3 | 8 |
| 4 | 10 |
| 5 | 12 |
| 6 | 14 |

These runs are small on disk, and several go at once. Six changes are the most: with more, [put some together](#name-the-changes-or-put-some-together).

## What a share is

**The share of a change is what it does on average, whichever order the changes come in.** The shares add up to the whole result.

| Car trips | Alone | As the last one | Its share |
| --- | ---: | ---: | ---: |
| Dearer driving | −10,584 | −12,179 | **−11,378** |
| Free transit | −16,895 | −19,313 | **−18,101** |
| Faster transit | −2,320 | −3,562 | **−2,938** |
| Added up | −29,799 | −35,054 | **−32,417** |

Run one at a time, the three take away 29,799 car trips. Together they take away 32,417. The other 2,618 come from the changes helping each other, and the shares divide
them. The page says this in a sentence under the steps, and **Each change alone, and as the last one** opens the table.

It is a fair way to divide what several changes do together, and not the only one. When you report a share, say that it is an average over the orders.

<details>
<summary>How it is worked out</summary>

- **Two or three changes.** Every combination is run. The share is the mean over all orders in which the changes could come, which is known as the Shapley value.
- **Four changes or more.** Every combination would take 16 runs for four changes and 64 for six. choicegraph runs each change alone, and all of them without each one. The share is the
  mean of the two: what a change does alone, and what it adds as the last one. Shares worked out in this way may not add up to the whole, and what is left is a step of its own, **Together**.
- **The base of a loop.** When the project has a road loop or shadow prices, a scenario starts from what the base run ended on. The project as it is is then run once more from there, and the
  changes are counted from that run.

</details>

## Could it be chance?

Every share has [the range that chance leaves it](how-sure.md#chance-shown-by-itself), here ±488 trips for free transit. A pale step could be chance, and the headline says when nothing is sure.
All these runs have the same households and the same random numbers, so a small share can be clear.

## For one part of the population

Pick a [saved segment](segments.md) at the top of the page, or add `--segment low_income`. The runs keep their numbers for everyone and for each segment that you had saved when
they were made. For a new segment, save it and make the runs again: the page has a button for it, and the command has `--again`.

(name-the-changes-or-put-some-together)=
## Name the changes, or put some together

Each line of the scenario's file is one change, called by what it changes. Give it a better name at the foot of the page. Changes with the same name count as one:

![A list of the three changes of the scenario, each with a box for its name](ui-parts-names.png)

The names are kept under `parts:` in the scenario's file, and you can write them there too:

```yaml
constants:
  costPerMile: 27.435
skims:
  times: {"*_FAR": 0, "*_TOTIVT|*_KEYIVT": 0.8}
parts:
  dearer driving: costPerMile
  better transit: ["*_FAR", "*_TOTIVT|*_KEYIVT"]
```

A line that no part names stays a change of its own. `parts:` changes nothing in a run. To put several together makes other runs, where a new name alone makes none.

## Good to know

- **It needs a scenario.** Two runs of different projects can't be taken apart.
- **The scenario starts from the project.** One that [starts from another scenario](future-years.md), as a policy in 2050 does, can't be taken apart, and its page has no **Effect of each change**.
- **[Terms of its own](other-terms.md) are one change**, `specs`, whatever the folder holds.
- **What changes [for one group of people](one-group.md) is a change of its own**, such as `*_FAR for over_65`.
- **It is about this scenario.** Free transit may do more or less beside other changes, or in another town.
- **It doesn't say how sure the model is.** For the doubt about coefficients and inputs, and which of them matters most, make a [study](studies.md).
