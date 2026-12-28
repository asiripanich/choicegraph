# Ask from an AI chat

**Ask your AI program what a change would do, and it runs your model and shows you the result.** `choicegraph mcp` connects a project on
your computer to the Claude desktop app, Claude Code, an editor or any other program that speaks the
[Model Context Protocol](https://modelcontextprotocol.io). There is no key to get and no website to sign in to.

```{raw} html
:file: _generated/showcase/video-ask-from-an-ai-chat.html
```

![You ask in a chat what happens if transit costs half as much. The command choicegraph mcp checks each change, runs the model and answers with totals and a chart. In your project it only adds files to scenarios/ and runs/. All of it is on your computer, and only the text of the answers goes to the AI](_static/chat-flow.svg)

## What you get

> **You:** What if transit cost half as much?
>
> **The chat:** I wrote the scenario `half_fares` (all 15 fare skims times 0.5) and ran it beside your project. Transit goes from 27.0% to
> **30.1%** of trips. Most of that comes from walking, which loses 2.6 points. Vehicle miles fall by **5.9%** (between 2.1% and 9.6%).

And under it, the chart:

![The chart of the scenario half_fares beside base, for 5,000 households. Totals: vehicle miles fall by 5.9%, and tours and trips could be unchanged. What changed most: walk to bus gains 3.2 points of the tours and 3.1 of the trips, walking loses 2.9 and 2.6](_static/chat-chart.png)

A dot is the change, and its line is the range where the change lies 95 times in 100. A hollow dot could be chance. The numbers are those
of the [browser app](ui.md), from a real run of the MTC starter. The words are the AI's own, so they differ each time.

## Connect it

Install choicegraph with what the protocol needs, then start the command once by hand, in a terminal:

```console
$ pip install "choicegraph[mcp]"
$ choicegraph mcp myregion
```

It prints what to paste into your program, with the paths of your computer filled in:

| Your program | What to do |
| --- | --- |
| Claude desktop app | Settings > Developer > Edit Config, paste the block, then quit the app and open it again |
| Claude Code | type the `claude mcp add` line that it printed |
| Another one, such as an editor | add a local (stdio) server with the command that it printed |

From then on the program starts the command by itself. Your project needs its [inputs](models/inputs.md) in place, as for any run.

## What to ask

| Ask | What it does |
| --- | --- |
| What can I change in this model? | lists the constants, the skims and the models with their coefficients |
| What if driving cost 50% more a mile? | writes a scenario with one [constant](models/inputs.md#constants) changed, runs it and compares |
| What if buses were 10% faster? | the same with the [skims](scenarios.md) of bus times, for every pair of zones at once |
| What if time and cost weighed 20% more when people choose how to travel? | the same with a coefficient, **in the scenario only** |
| How does that differ by income? | reads another table of the same run |
| How far is it? Stop it. | follows a long run, or stops one that the chat started |

**Say which numbers you mean** when you know them. The chat has to tell you each number before and after, so read that line first: it shows
whether it understood you.

## Where the chart shows

The chart needs a program that supports [MCP Apps](https://github.com/modelcontextprotocol/ext-apps), a newer part of the protocol.

| | What you see |
| --- | --- |
| A program with MCP Apps, such as VS Code with GitHub Copilot, Cursor or Goose | choicegraph's own chart, in the chat |
| The Claude desktop app | the same chart. Some versions leave it out of an ordinary chat ([a report](https://github.com/anthropics/claude-ai-mcp/issues/1243)) |
| A terminal, such as Claude Code, and every other program | the same numbers as text |

Which programs support it changes often, and choicegraph's chart has not been tried in each of them. Where there is no chart, ask the AI to draw one: choicegraph's answer tells
it how, with a dot and a range for each change, so it means the same everywhere.

## What it can't do

- **It never changes your project.** Every change, a coefficient's too, goes into a new file of `scenarios/`. To make one the project's own,
  use the [browser app](ui.md) or edit the file.
- **It never overwrites or deletes** a scenario or a finished run, and it stops only the runs that it started.
- **It can't change what belongs to one zone, road or person**, such as a parking price, or a model's formulas.

## What the AI sees

The answers go to the company behind your AI program, like all that you type there. They hold totals, shares, and the names and
values of the settings. They never hold:

- a household, a person or a zone, or a table by zone
- a count under 20
- the project's name or a path on your computer. When a run fails, the chat only learns at which step, as the message could quote your data

It does send the descriptions that you wrote for constants, scenarios and segments. Ask your organisation first if those are confidential.

## Check what it says

An AI can be wrong. The numbers in choicegraph's answers are from your runs, but the AI picks which change stands for your question and writes the
sentences. Open the file in `scenarios/`, and the run in the [browser app](ui.md), before you use a result.

[Agent skills](agent-skills.md) are the other way to work with an AI. They teach an agent such as Claude Code to **build and edit** a project's files.
This page is for asking questions of a project that already runs. You can have both.
