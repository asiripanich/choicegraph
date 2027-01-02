# Ask what a change would do

**Ask your AI assistant what a change would do, and it runs your model and shows you the result.** [Connect it](ai-chat-connect.md) once, and it reaches
every project that you have open in choicegraph on your computer.

```{raw} html
:file: _generated/showcase/video-ask-from-an-ai-chat.html
```

![You ask in a chat what happens if transit costs half as much. The command choicegraph mcp checks each change, runs the model and answers with totals and a chart. In your project it adds files to scenarios/ and runs/. All of it is on your computer, and only the text of the answers goes to the AI](_static/chat-flow.svg)

## What you get

> **You:** What if transit cost half as much?
>
> **The chat:** I wrote the scenario `half_fares` (all 15 fare skims times 0.5) and ran it beside your project. Transit goes from 27.0% to
> **30.1%** of trips. Most of that comes from walking, which loses 2.6 points. Vehicle miles fall by **5.9%** (between 2.1% and 9.6%).

And under it, the chart:

![The chart of the scenario half_fares beside base, for 5,000 households. Totals: vehicle miles fall by 5.9%, and tours and trips could be unchanged. What changed most: walk to bus gains 3.2 points of the tours and 3.1 of the trips, walking loses 2.9 and 2.6](_static/chat-chart.png)

A dot is the change, and its line is [its range](how-sure.md#how-to-read-it), which holds the average change of many runs 95 times in 100. A hollow dot could be chance. The numbers are those
of [the app](ui.md), from a real run of the MTC starter. The words are the AI's own, so they differ each time.
It says first [what looks wrong in a run](run-output.md#a-run-that-looks-wrong).

## What to ask

| Ask | What it does |
| --- | --- |
| What can I change in this model? | lists the constants, the skims and the models with their coefficients |
| What if driving cost 50% more a mile? | writes a scenario with one [constant](models/inputs.md#constants) changed, runs it and compares |
| What if buses were 10% faster? | the same with the [skims](scenarios.md) of bus times, for every pair of zones at once |
| What if transit were free from age 65? | names [the group](one-group.md), and writes a scenario with a number for these people alone |
| What if time and cost weighed 20% more when people choose how to travel? | the same with a coefficient, **in the scenario only** |
| Let the young driver term run to age 21 | [proposes the new formula](ai-chat-edit.md) in the app |
| How does that differ by income? | reads another table of the same run |
| How sure is that? | [runs each side several times](ai-chat-gains.md#how-sure-is-it), with other random numbers |
| Who gains from that, and who loses? | says [what a day is worth](ai-chat-gains.md#who-gains-and-the-effect-of-each-change) to each group, in dollars and minutes |
| Which of the changes mattered? | splits the change [between them](ai-chat-gains.md#who-gains-and-the-effect-of-each-change), making the runs that it needs |
| Calibrate to our targets. Estimate from the survey. Is it validated? | [runs what you have set up, and tells how near it is](ai-chat-fit.md) |
| How far is it? Stop it. | follows a long run, or stops one that the chat started |
| Open it in the app | starts [the app](ui.md) on your computer and opens your browser on the results of that run |
| Which roads are full? Which lines gain riders? | shows [a map in the chat](ai-chat-map.md) |
| What am I looking at? Where do I change that? | [guides you in the app](ai-chat-guide.md): explains the page that you have open, goes to another, and points at the button |

**Say which numbers you mean** when you know them. The chat has to tell you each number before and after. Read that first: it shows
whether it understood you.

## Open it in the app

The chat is quick for a question. [The app](ui.md) shows what the chat never gets: maps, single households, every table. Say **"open it in the app"**:

![The app on the results of half_fares beside base: vehicle miles fall by 5.9%, and the runs and the choice models are listed on the left](_static/chat-open-app.png)

- **It opens on what you talk about**: a run beside the one it is read against, a model at its coefficients, the scenarios, or [any other page](ai-chat-moves.md#pages-it-can-open).
- **Leave it open beside the chat**, and the AI is [your guide in it](ai-chat-guide.md). It is told which page you have open, and can take you to another.
- **The AI can move what the app shows**, such as [a map to a place](ai-chat-moves.md#what-it-can-move-for-you). Whatever changes the project, you press.

## What it can't do

- **It never changes your project by itself.** Every change, a coefficient's too, goes into a new file of `scenarios/`. An edit of a utility [waits for you](ai-chat-edit.md). It can add a group of people to `segments.yaml`, which changes no result by itself.
- **It never overwrites or deletes** a scenario or a finished run, and it stops only the runs that it started.
- **It can't accept [a calibration or an estimation](ai-chat-fit.md).**
- **It can't change what belongs to one zone, road or person**, such as a parking price.

## Check what it says

An AI can be wrong. The numbers in choicegraph's answers are from your runs, but the AI picks which change stands for your question and writes the
sentences. Open the file in `scenarios/`, and the run in [the app](ui.md), before you use a result.

[Agent skills](agent-skills.md) are the other way to work with an AI. They teach an agent such as Claude Code to **build and edit** a project's files.
This page is for asking questions of a project that already runs.

## Read on

(roads-and-lines-on-a-map)=
(straight-to-a-map)=
**[Roads and lines on a map](ai-chat-map.md)**: which roads are full, and which lines gain riders, in the chat or [in the app](ai-chat-map.md#straight-to-a-map).

(how-sure-is-it)=
**[How sure is it?](ai-chat-gains.md#how-sure-is-it)** The chat runs the model several times, and gives each change a range.

(who-gains-and-which-change-did-what)=
(who-gains-and-the-effect-of-each-change)=
**[Who gains, and the effect of each change](ai-chat-gains.md#who-gains-and-the-effect-of-each-change)**: what a day is worth to each group, and which change did it.

(connect-it)=
(several-projects)=
(where-the-chart-shows)=
**[Connect your AI assistant](ai-chat-connect.md)**: the steps, [several projects](ai-chat-connect.md#several-projects), and
[which assistants show the chart](ai-chat-connect.md#where-the-chart-shows).

(what-the-ai-sees)=
(when-the-chat-says-no)=
**[What the AI sees](ai-chat-sees.md)**: totals, and [when the chat says no](ai-chat-sees.md#when-the-chat-says-no).

```{toctree}
:hidden:

Roads and lines on a map <ai-chat-map>
How sure, and who gains <ai-chat-gains>
```
