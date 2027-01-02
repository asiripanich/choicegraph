# Ask from an AI chat

**Ask your AI assistant what a change would do, and it runs your model and shows you the result.** Connect it once, and it reaches every project
that you have open in choicegraph on your computer. It works with the Claude desktop app, Claude Code, an editor or any other AI assistant that speaks the
[Model Context Protocol](https://modelcontextprotocol.io). There is no key to get and no website to sign in to.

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

## Roads and lines on a map

Ask about traffic or riders, and the map comes into the chat: *Which roads are full in the morning? Which lines gain riders?*

```{raw} html
:file: _generated/showcase/video-chat-map.html
```

![The map in the chat: how the ridership of the Bay Area's lines changes in the morning peak if every fare is halved. Most lines are blue, and the widest are BART's through San Francisco and Oakland. A few thin ones are orange, which is fewer. Above the map: Roads or Transit, Riders or Change, and the time of day](_static/chat-map.png)

| Do this | To |
| --- | --- |
| Zoom with the wheel or two fingers, and drag | look closer |
| Click a road | read what it carries, and its volume / capacity |
| Click a transit line | see which lines run there, then pick one to follow it |
| Press **Roads**, **Change** or a time of day | see another map, without a new question |
| Press the layers button and pick a **Base map** | lay the map of OpenStreetMap under it in place of the [quiet map](ui-base-map.md), which is there at first, or none |
| Press **Larger** | fill the window |
| Press **Open in the app** | go to the same place in [the app](ui-roads.md), with who uses it and where they live |

- **A wider line carries more**, and a darker one is fuller. For a change, blue is more and orange is less.
- **It shows up to 6,000 roads or pieces of lines**, those that carry or change the most. The app has them all.
- **Your runs must put their trips on roads or lines**, and the project must say where the nodes are. [Roads and transit](ui-roads.md) says how.

(how-sure-is-it)=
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
then the mean of the runs. [The effect of each change](#who-gains-and-which-change-did-what) needs a run with one seed.

</details>

(who-gains-and-which-change-did-what)=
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

The numbers are those of [Who gains](who-gains.md) and [Effect of each change](what-did-what.md), which say how they are worked out and what they leave out. A group under 20 is [not shown](#what-the-ai-sees), and the chat gets no map of who gains.

## Connect it

```{raw} html
:file: _generated/showcase/video-connect-to-ai.html
```

You do this once, for all your projects. Install one more package, and start the app:

```console
$ pip install "choicegraph[mcp]"
$ choicegraph ui --mcp myregion
```

It opens on **Project › Connect to AI**, which ticks each step once it is done:

![The page Connect to AI: three numbered steps for the Claude desktop app. The first, Claude is connected to choicegraph, is ticked](ui-connect-to-ai.png)

| You use | What you do, once | It works |
| --- | --- | --- |
| The Claude desktop app | press **Connect**, then quit Claude and open it again | with every project that is open in choicegraph |
| Another assistant, such as Claude Code or an editor | add the address on the page as an MCP server by URL | the same, while the switch on the page is on |

Your project needs its [inputs](models/inputs.md) in place, as for any run.

<details>
<summary>What Connect writes, and who can reach the address</summary>

- **Connect** adds one entry to the settings file of the Claude desktop app. Your other entries stay, and a copy of the file is kept beside it. Entries that connect one project each go, as the AI would see every tool twice. **Disconnect** takes the entry out.
- **The address** is the same each time, and for all projects. Only programs on this computer can reach it, and only with the key in it, so keep it to yourself. **Make a new address** ends the old one.
- **It stops with the app.** With several apps open, another one that has the switch on takes over. If another program has the port, choicegraph says so and doesn't move by itself.
- Without `--mcp`, a switch on the page does the same.

</details>

<details>
<summary>By hand, or for one project alone</summary>

Type `choicegraph mcp` in a terminal. It prints what to paste, with the paths of your computer filled in. With a folder, it connects that
project alone, and the AI can use it while the app is closed:

```console
$ choicegraph mcp myregion
```

</details>

## Several projects

Open each in choicegraph. There is nothing more to connect, and nothing to start again:

![One chat and one connection, which reaches every project that is open. You ask what happens in brisbane if transit costs half as much, and the connection asks brisbane alone. Every answer starts with the name of its project](_static/chat-projects.svg)

| You ask | The AI |
| --- | --- |
| In brisbane, what if transit cost half as much? | runs that project only |
| What am I looking at? | answers for the project that you looked at last |
| Try the same in both | runs one after the other, and compares the changes |
| What if transit cost half as much? | asks which project you mean, as it writes and runs something |

<details>
<summary>What it reaches, and names</summary>

- **It reaches what is open, and only that.** A project that you open later is there at once. Once you stop choicegraph, the AI can't reach its projects any more.
- **Every answer and every chart has the name of its project**, the one that the app shows.
- **What the AI may read beyond totals** is a setting of [each project](ai-chat-guide.md#the-household-on-your-screen).
- **Runs share the memory of your computer**, so the AI is told to run one project at a time.

</details>

## What to ask

| Ask | What it does |
| --- | --- |
| What can I change in this model? | lists the constants, the skims and the models with their coefficients |
| What if driving cost 50% more a mile? | writes a scenario with one [constant](models/inputs.md#constants) changed, runs it and compares |
| What if buses were 10% faster? | the same with the [skims](scenarios.md) of bus times, for every pair of zones at once |
| What if transit were free from age 65? | names [the group](one-group.md), and writes a scenario with a number for these people alone |
| What if time and cost weighed 20% more when people choose how to travel? | the same with a coefficient, **in the scenario only** |
| How does that differ by income? | reads another table of the same run |
| How sure is that? | [runs each side several times](#how-sure-is-it), with other random numbers |
| Who gains from that, and who loses? | says [what a day is worth](#who-gains-and-which-change-did-what) to each group, in dollars and minutes |
| Which of the changes mattered? | splits the change [between them](#who-gains-and-which-change-did-what), making the runs that it needs |
| Calibrate to our targets. Estimate from the survey. | runs [what you have set up](ai-chat-fit.md), and tells how well it fits |
| How far is it? Stop it. | follows a long run, or stops one that the chat started |
| Open it in the app | starts [the app](ui.md) on your computer and opens your browser on the results of that run |
| Which roads are full? Which lines gain riders? | shows [a map in the chat](#roads-and-lines-on-a-map) |
| What am I looking at? Where do I change that? | [guides you in the app](ai-chat-guide.md): explains the page that you have open, goes to another, and points at the button |

**Say which numbers you mean** when you know them. The chat has to tell you each number before and after. Read that first: it shows
whether it understood you.

## Open it in the app

The chat is quick for a question. [The app](ui.md) shows what the chat never gets: maps, single households, every table. Say **"open it in the app"**:

![The app on the results of half_fares beside base: vehicle miles fall by 5.9%, and the runs and the choice models are listed on the left](_static/chat-open-app.png)

- **It opens on what you talk about**: a run beside the one it is read against, a model at its coefficients, the scenarios, or [any other page](ai-chat-guide.md#pages-it-can-open).
- **One app per project.** If `choicegraph ui` already runs on the project, the chat opens that one. An app that the chat started ends when you quit your AI assistant.
- **Leave it open beside the chat**, and the AI is [your guide in it](ai-chat-guide.md). It is told which page you have open, and can take you to another.
- **The AI can't press or type anything in the app.** It is yours, and it can change the project itself.

### Straight to a map

Ask for a road, a transit line or a place in the app, and it opens on the map of just that.

<details>
<summary>What to ask, and where the app then opens</summary>

| You ask | The app opens on |
| --- | --- |
| Open the roads of the morning peak | the [map of the roads](ui-roads.md) at that time |
| Show me I-80 east in the app | the same map, close to that road, with what it carries |
| Show me in the app where more people take transit | the [map of the areas](ui-map.md) where they live |

- **Say a road or a line as you know it**, or by its number. Of several that fit, the map goes to the one that carries most, and the chat names the others.
- **The chat says so when there is no map**. [Roads and transit](ui-roads.md) says what a project needs for one.
- **The AI only learns which map it opened**, and none of its numbers.

</details>

## Where the chart shows

The chart needs an AI assistant that supports [MCP Apps](https://github.com/modelcontextprotocol/ext-apps), a newer part of the protocol.
Others get the same numbers as text.

<details>
<summary>Which assistants show it</summary>

| | What you see |
| --- | --- |
| An AI assistant with MCP Apps, such as VS Code with GitHub Copilot, Cursor or Goose | choicegraph's own chart and map, in the chat |
| The Claude desktop app | the same chart. If it is missing, update the app: some older versions [left it out](https://github.com/anthropics/claude-ai-mcp/issues/1243) of an ordinary chat |
| A terminal, such as Claude Code, and every other assistant | the same numbers as text |

Which AI assistants support it changes often, and choicegraph's chart has not been tried in each of them. Where there is no chart, ask the AI to draw one: choicegraph's answer tells
it how, with a dot and a range for each change, so it means the same everywhere. In place of a map, it can open the app.

</details>

## What it can't do

- **It never changes your project.** Every change, a coefficient's too, goes into a new file of `scenarios/`. To make one the project's own,
  use [the app](ui.md) or edit the file. It can add a group of people to `segments.yaml`, which changes no result by itself.
- **It never overwrites or deletes** a scenario or a finished run, and it stops only the runs that it started.
- **It can't open the app on another computer.**
- **It can't accept [a calibration or an estimation](ai-chat-fit.md).**
- **It can't change what belongs to one zone, road or person**, such as a parking price, or a model's formulas.

(what-the-ai-sees)=
## What the AI sees

The answers go to the company behind your AI assistant, like all that you type there. So choicegraph answers in totals: shares, counts,
averages and money for groups, and the names and values of the settings. A [map](#roads-and-lines-on-a-map) holds roads and lines with
their names and what they carry. Before an answer leaves your computer, choicegraph checks it:

![You ask in the chat. choicegraph checks on your computer whether 20 or more are behind the answer and no zone or id picks who is in it. If yes, the numbers go to your AI assistant. If no, it says Not shown and why, the AI is asked to tell you, and your app still shows it](_static/chat-not-shown.svg)

### When the chat says no

| You ask for | The chat gets | What you can do |
| --- | --- | --- |
| the household that is open in Explain | that one is open | [share simulated households](ai-chat-guide.md#the-household-on-your-screen) |
| another household or person, one zone, or a group picked by an id or a zone | "Not shown", and why | see it in the app |
| a group of fewer than 20 households or persons, or all but fewer than 20 | "Not shown", and why | ask for a larger group |
| a row of a table, or a road or a line, with fewer than 20 behind it in either run | the rest, and that some are not shown | see it in the app |
| a smallest or largest value, or a table that does not say how many are behind each row | "Not shown", and why | see it in the app |
| who gains, on a map | no map | see it in the app |
| a row of [a survey](ai-chat-fit.md#what-the-ai-sees) | nothing of it, unless you [share the survey](ai-chat-fit.md#records-of-a-survey) | share it, or use Python or the app |
| why a run failed | the step that it failed at | read `runs/NAME/run.log` |
| a folder of your computer | the name of the file alone | |

**Say "open it in the app"** to see what the chat does not: [the app](#open-it-in-the-app) runs on your computer and has none of these limits.
Where your AI assistant shows charts and maps, they say so themselves. Elsewhere it is the AI that tells you: choicegraph asks it to, and
can't make it.

<details>
<summary>What else goes along, and what the limits don't do</summary>

**What goes along.** The AI also reads what you wrote or named in your project: the descriptions of constants, scenarios, segments and summaries, the comments
beside constants, the words of coefficients and steps, the labels and codes of your input columns, the formulas of segments, and the names
of places on a map. Ask your organisation first if any of this is confidential. The AI also hears the name of each project that you have open.

**What the limits don't do.** They keep answers to totals. They are **not a guarantee of privacy**:

- Two groups that differ by a few people can be taken from each other, and a row that is not shown can sometimes be worked out from the others and the total.
- One number that your own Python summary works out is sent as it is, as choicegraph can't know what is behind it.
- Where a row of your data stands for several households or persons (a weight), the 20 counts those that it stands for.

If nobody may learn anything of one record from totals, don't connect an AI chat to that project.

</details>

## Check what it says

An AI can be wrong. The numbers in choicegraph's answers are from your runs, but the AI picks which change stands for your question and writes the
sentences. Open the file in `scenarios/`, and the run in [the app](ui.md), before you use a result.

[Agent skills](agent-skills.md) are the other way to work with an AI. They teach an agent such as Claude Code to **build and edit** a project's files.
This page is for asking questions of a project that already runs.
