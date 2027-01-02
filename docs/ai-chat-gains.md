# How sure is it, and who gains?

**An average hides two things: how much of a change is chance, and who it is good for.** [Ask your AI chat](ai-chat.md) about both.

## How sure is it?

Ask **"How sure is that?"** The chat then runs the model several times as it is and as often with your change, each time with other random
numbers, and works the range out from how much the runs differ. Five of each is a good number.

![You ask how sure that is. The chat makes 5 runs of the model as it is in base_seeds and 5 with the change in half_fares_seeds, run in pairs with the same random numbers, and gives a range for each change. The range is of chance alone: not of errors in the coefficients, the inputs or the model](_static/chat-seeds.svg)

- **It takes that many times as long.** The runs are saved to `runs/base_seeds` and `runs/half_fares_seeds`, and those that you have stay.
- **The range is of chance alone.** Errors in the coefficients, the inputs or the model are not in it. A [study](how-sure.md#coefficients-and-inputs-when-you-ask) varies the first two.

<details>
<summary>One run or several seeds</summary>

| | One run of each side | Several seeds |
| --- | --- | --- |
| The [range](how-sure.md) comes from | the households of the run | how much the runs differ |
| Numbers with no range | a few, such as a largest value or what your own Python works out | none, with 3 seeds or more |
| It takes | one run of each side | 3 to 20 runs of each side |

The runs of the model as it is are made once, for every scenario that is run with as many seeds. Counts, and the map of roads and lines, are
then the mean of the runs. [The effect of each change](#who-gains-and-the-effect-of-each-change) needs a run with one seed.

</details>

## Who gains, and the effect of each change

Two more questions that have an answer of their own. Here transit costs half as much and driving a tenth more a mile, for 50,000 households of
the whole Bay Area:

```{raw} html
:file: _generated/showcase/video-chat-who-gains.html
```

![You ask who gains, and the chat calls who_gains: it asks the model about each person's trips again. You ask which change did it, and the chat calls what_did_what: it runs each change by itself too, then splits the total between them](_static/chat-two-questions.svg)

**"Who gains from that?"** On average a household ends about where it was: it loses a cent a day, which may be chance, and gains 1.2 minutes.
The average hides people. Those with the lowest incomes gain 26 cents a day, and those with the highest lose 19:

![The chart of who gains: on average a household loses $0.01 a day, which may be chance, and gains 1.2 minutes. Under $20,000 a year it gains $0.26, which is 1.2% of a day's income. From $20,000 it gains $0.12, and above $40,000 it loses: $0.04, $0.17 and, from $110,000, $0.19](_static/chat-gains.png)

**"Which of the two changes did it?"** The dearer driving and the cheaper transit each take about half of the fall in vehicle miles. The new tours that drive to commuter rail are mostly the fares' doing:

![The chart of the effect of each change. Vehicle miles fall by 97,505 in all, 49,299 of them by the dearer driving and 48,206 by the half fares. Tours that drive to commuter rail rise by 192, of which the fares did 176](_static/chat-parts.png)

<details>
<summary>What each takes and needs</summary>

| | Who gains | Effect of each change |
| --- | --- | --- |
| It takes | a run of the scenario and of what it is beside | a scenario that changes [two things or more](what-did-what.md) |
| What it costs | under a minute for 50,000 households, and no new run | more runs: 4 runs in all for two changes, 8 for three. The chat starts them |
| It needs | `method: eet` and a [model that says what a dollar is worth](who-gains.md#what-a-run-needs) | nothing more |
| Ask for more | by age, cars or another column, or a segment | one table in full, or a segment |

</details>

The numbers are those of [Who gains](who-gains.md) and [Effect of each change](what-did-what.md), which say how they are worked out and what they leave out. A group under 20 is [not shown](ai-chat-sees.md#when-the-chat-says-no), and the chat gets no map of who gains.
