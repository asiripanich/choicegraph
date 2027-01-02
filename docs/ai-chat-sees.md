# What the AI sees

**An AI chat gets totals of your model. What is of one household, person or zone stays on your computer.** Two things you can share, if you choose:
[the household on your screen](#the-household-on-your-screen) and [records of a survey](#records-of-a-survey).

The answers go to the company behind your AI assistant, like all that you type there. So choicegraph answers in totals: shares, counts,
averages and money for groups, and the names and values of the settings. A [map](ai-chat-map.md) holds roads and lines with
their names and what they carry. Before an answer leaves your computer, choicegraph checks it:

![You ask in the chat. choicegraph checks on your computer whether 20 or more are behind the answer and no zone or id picks who is in it. If yes, the numbers go to your AI assistant. If no, it says Not shown and why, the AI is asked to tell you, and your app still shows it](_static/chat-not-shown.svg)

## When the chat says no

| You ask for | The chat gets | What you can do |
| --- | --- | --- |
| the household that is open in Explain | that one is open | [share simulated households](#the-household-on-your-screen) |
| another household or person, one zone, or a group picked by an id or a zone | "Not shown", and why | see it in the app |
| a group of fewer than 20 households or persons, or all but fewer than 20 | "Not shown", and why | ask for a larger group |
| a row of a table, or a road or a line, with fewer than 20 behind it in either run | the rest, and that some are not shown | see it in the app |
| a smallest or largest value, or a table that does not say how many are behind each row | "Not shown", and why | see it in the app |
| who gains, on a map | no map | see it in the app |
| a row of [a survey](#what-the-ai-sees-of-a-survey) | nothing of it, unless you [share the survey](#records-of-a-survey) | share it, or use Python or the app |
| why a run failed | the step that it failed at | read `runs/NAME/run.log` |
| a folder of your computer | the name of the file alone | |

**Say "open it in the app"** to see what the chat does not: [the app](ai-chat.md#open-it-in-the-app) runs on your computer and has none of these limits.
Where your AI assistant shows charts and maps, they say so themselves. Elsewhere it is the AI that tells you: choicegraph asks it to, and
can't make it.

<details>
<summary>What else goes along, and what the limits don't do</summary>

**What goes along.** The AI also reads what you wrote or named in your project: the descriptions of constants, scenarios, segments and summaries, the comments
beside constants, the notes of the change log, the words of coefficients and steps, the labels and codes of your input columns, the formulas of segments, and the names
of places on a map. Ask your organisation first if any of this is confidential. The AI also hears the name of each project that you have open.

**What the limits don't do.** They keep answers to totals. They are **not a guarantee of privacy**:

- Two groups that differ by a few people can be taken from each other, and a row that is not shown can sometimes be worked out from the others and the total.
- One number that your own Python summary works out is sent as it is, as choicegraph can't know what is behind it.
- Where a row of your data stands for several households or persons (a weight), the 20 counts those that it stands for.

If nobody may learn anything of one record from totals, don't connect an AI chat to that project.

</details>

## What the AI sees of a page

What the AI reads goes to the company behind it, as in any chat. When you ask [about the page that you have open](ai-chat-guide.md), that is:

| It reads | It doesn't |
| --- | --- |
| the name of the page and its tab | what you typed, or a picture of the screen |
| the model, run, scenario or table that is picked | a zone, a road or a household that is picked |
| a filter by age, income and the like | a filter by a zone or an id |
| the name of a place that you ask for, a tab or a button that it pressed, a row that it pointed at | the other names on the page or on your map, except a few that are like the one you asked for |
| the name of [what you clicked or point at](ai-chat-guide.md#say-this-and-it-knows), such as a row and its column | the same on a map, or in a household that you don't share |
| what choicegraph found wrong there | the numbers on the page. For those it asks, with the [usual limits](#when-the-chat-says-no) |
| [what happened in the project](ai-chat-guide.md#it-knows-what-you-did-meanwhile) since it last asked | who did it |
| whether something is not saved yet | the address of the app, which would open it |

## What the AI sees of a survey

Shares and averages of the survey and the model, for groups that the project has a column for, and the coefficients with their errors. These stay on your computer:

- the rows of the survey, unless you [share them](#records-of-a-survey)
- any group picked by a zone, a road or an id
- what fewer than 20 people of the survey did. The next smallest share goes with it where the others would give it away
- in the same way, the model's share where fewer than 20 of the saved run are behind it. In a calibration's targets and results, a share is told when 20 or more people of the survey are behind it
- the rows of a validation that are single zones, roads or count sites. The app shows them
- why one failed, as the message could quote your data. The chat tells you the command that shows it

When something is left out, the chat is told why, so that it can tell you. Everything else on this page holds here too.

## The household on your screen

The chat is told that one household is open in [Explain](ui-results.md#explain), and **never which one or what it did**. Households that a model made up are often not
confidential. Where yours may be told of, turn on **Share simulated households** on [Project › Connect to AI](ui-project.md#connect-to-ai), which writes:

```yaml
# project.yaml
ai_chat:
  share_simulated: true    # false when left out
```

It counts at once, in every AI program that you connect. Then ask *"Why did this person walk to work?"* with the household on your screen.

| | Without `share_simulated` | With it |
| --- | --- | --- |
| The household on your screen | that one is open | its people, trips, places and choices, with what each alternative was worth |
| Every other household | nothing | nothing, until you open it |
| Records of a survey | nothing | nothing: they have [a switch of their own](#records-of-a-survey) |

<details>
<summary>Who can turn it on, and when not to</summary>

**Who can turn it on?** You, in the app or in `project.yaml`. The tools of the chat can't write that file, a scenario can't hold the switch, and a project that
[extends](concepts/changing-a-project.md#extending-another-project) this one doesn't get it. An AI that may edit your files, such as a coding assistant, can read your runs without it too.

**Is it a survey?** Leave the switch out where the households are people who answered one. It doesn't count in a project that a calibration, an
estimation or a validation uses as its survey. choicegraph can't know of any other.

</details>

## Records of a survey

```{raw} html
:file: _generated/showcase/video-chat-survey-records.html
```

Before an estimation, the AI can look for miscoded values or days that can't be. For that it needs records, not only shares. Pick the
survey on [Project › Connect to AI](ui-project.md#connect-to-ai), which writes its name (that of its folder) in the project:

```yaml
# project.yaml
ai_chat:
  share_surveys: [survey]    # none when left out
```

It counts at once, in every AI program that you connect.

| | Off, as it comes | With `share_surveys` |
| --- | --- | --- |
| Records of that survey | never | at most 50 for a question, picked at random |
| Its shares and averages | of 20 people or more | of any group; the model's side still of 20 or more |
| Simulated households | nothing changes | nothing changes: they have [a switch of their own](#the-household-on-your-screen) |

- A record has only columns that your models read, **never an id or a zone**.
- The chat can't turn it on: its tools don't write `project.yaml`, and a scenario can't hold it. Each answer says how many records went.
- **Records go to the company behind your AI assistant.** Read your survey's agreement first, as it may forbid that.
- The Brisbane example has it on: its survey is open data of the Queensland Government (CC BY 4.0). Put a table of your own in place of
  one of its tables, and it is off.
- An agent that works in your folder, such as Claude Code, can read your survey files itself, with or without this.

## A coding agent sees more

An agent that works in your folder, such as Claude Code with the [agent skills](agent-skills.md), can open every file of the project. None of the limits on this
page hold for it.
