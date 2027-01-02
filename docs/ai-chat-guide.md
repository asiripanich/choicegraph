# A guide beside the app

**Put your AI chat beside [the app](ui.md) and ask about the page that you have open.** The chat knows which page it is, says what it is for, takes you
to another one, moves its map, and points at the button that you need. Whatever changes your project in the app, you press.

```{raw} html
:file: _generated/showcase/video-chat-guide.html
```

![The Scenarios page of the app. A purple ring is around the cell of half_fares for the fare skims, and a note under it says: Your AI chat points here. All fares times this number](_static/chat-points.png)

[Connect the chat](ai-chat.md#connect-it) once, open your project in the app, and ask:

| Ask | The chat |
| --- | --- |
| What am I looking at? | says what the page is, what is picked on it, and what you can do there |
| Where do I change the cost of driving? | takes the app to that page, and puts a ring around the cell |
| Open the nests of tour mode choice | takes the app there |
| How do half fares change travel for low incomes? | opens the results for that group, and puts rings around the rows that it speaks of |
| Zoom to Brisbane CBD | moves the map that is open |
| Open the table view | switches the page |
| Show me another household | opens one at random in [Explain](ui-results.md#explain) |
| What do I do next? | says what choicegraph found wrong on the page, and offers one next step |
| Why did they take a taxi? | explains a choice of [the household on your screen](#the-household-on-your-screen), if you share it |

## How it works

![You ask in the AI chat. It asks choicegraph which page the app shows, and choicegraph answers with the page, what is picked and the Help of that page. The chat can send the app to another page, or have it put a ring around one thing. It can also zoom a map and switch a view. Whatever changes the project you press yourself](_static/chat-guide.svg)

- **It looks only when you ask.** The app tells choicegraph on your computer which page it shows. The AI gets that with its next question, and not before.
- **It moves the page that you have open.** Press Back in the browser to return. Where you have typed something that is not saved, the page stays, and the chat says so.
- **No page open, or the app is behind another window?** Then the chat opens the page in a new tab, in front.

## The page shows what it says

```{raw} html
:file: _generated/showcase/video-page-shows.html
```

- **The right people, run and table.** Ask about one [segment](segments.md) and the results open for that segment, with its name over them. When the open page is of other people, another run or
  another table, choicegraph tells the AI so, and it opens the right one first.
- **It points at up to four things at once.** In a table the ring is around the whole row, with its numbers.
- **A ring goes away** when you click anywhere or press Esc. The note in it is the AI's own words.

![The results of half_fares for the segment low_income. Purple rings are around the rows Walk, Walk to heavy rail and Walk to bus, and a note says: Bus and rail gain what walking loses. A label above the chart says: Only low_income](_static/chat-rows.png)

## Say "this", and it knows

```{raw} html
:file: _generated/showcase/video-say-this.html
```

Click a row, a term or a cell, or only rest the pointer on it, and ask: why does this one go down? What is this? The AI hears its name, as the page writes it, with its
column and its table.

- **What you clicked is marked in amber** while you talk with an AI. Click it again, or press Esc, to take the mark away.
- **Resting for half a second is enough.** What the pointer left counts for ten seconds more.
- **Only names are told.** Nothing that you type is read, and the numbers the AI asks for as ever. On a map it hears only that you point at something.

## It knows what you did meanwhile

```{raw} html
:file: _generated/showcase/video-since-you-asked.html
```

You and the AI work on one project at the same time. You change a number in the app, a run ends, and then you ask: and now? Each answer of
choicegraph begins with what the AI has missed since it last asked, so you don't tell it.

| It hears | For example |
| --- | --- |
| the settings that you changed, in the app or in a file | `b_cost: from -0.35 to -0.5` |
| a run that you started, and any that ended, failed or was deleted | `The run base, which the person started, finished` |
| what became of an edit that it proposed | you saved, tried or discarded it |
| which of your runs are out of date by now | `base, half_fares` |

- **Old results are marked as old.** When the AI reads the results of a run from before your change, the answer says so, and what changed.
- **Each thing is told once**, without names of people. For the whole story it reads the [change log](#what-changed-and-when).
- **It hears when it asks.** Nothing is sent to the AI on its own, and it can't hear what you changed in a cell and did not save.

## What it can move for you

```{raw} html
:file: _generated/showcase/video-chat-moves-app.html
```

**In the app the AI changes only what is shown.** It can't type a number, start or stop a run, delete or save there. For those it points at the button.

| Say | What moves |
| --- | --- |
| Zoom to Brisbane CBD. Zoom out. Show it all | the map that is open, on any page |
| Make this map larger. Close it | a map or a chart, [opened large](ui-results.md) and closed again |
| Show it as a table. Show the transit lines. The whole day | the tabs and views of the page |
| Show me another household. The next one | the household in Explain |
| Why did they go to work at Main Beach? | opens that choice, with what adds to the utility of each alternative |
| Go back | what the app showed before the chat moved it |

<details>
<summary>Names of places, and saying why</summary>

- **Places go by the names that your map has**: your zones, the suburbs and towns written on it, and roads with a name. *CBD*, *downtown* and *city centre* find the centre of a place.
- **Two places of one name?** The chat asks which. A name that the map doesn't have, it says so.
- **To say why, the chat needs the household shared.** [Without that](#the-household-on-your-screen) the app opens the choice, and you read it there.

</details>

### One press takes you back

```{raw} html
:file: _generated/showcase/video-go-back.html
```

When the chat moves the page, a small **Back** stands beside the mascot and says what moved. Press it, or say *go back*, and you have what you had before.

- **All the moves of one answer are one step**: however many pages and views it went through, one press returns to where you were.
- **It stays until your next click or key.** After that, saying *go back* goes to the page before.
- **Only what the app shows goes back.** Nothing of your project changes, as the chat changed none of it.

## What changed, and when

```{raw} html
:file: _generated/showcase/video-chat-change-log.html
```

Ask about the [change log](ui-project.md#change-log) of your project:

| Ask | The chat |
| --- | --- |
| What changed in mode choice this week? | lists the changes of the last 7 days, with the value before and after |
| What was the cost constant before? | finds the last changes of it |
| Show me | opens the page Change log on just those |

It only reads. To go back to earlier settings, you press **Go back** on that page.

**The AI gets** the time, the setting, both values, a note of the change, and how it was made, such as *in the app* or *by hand*. **It doesn't get** the names of people: where
several work on a project, it reads *person 1* and *person 2*. The lines of your files stay on your computer too. The page in the app shows who it was.

## Where the answer is

**Talk, and keep your eyes on the app.** With voice in your AI assistant it is like a call: you ask, it moves the app and says what you see.

| | In the chat, or spoken | In the app |
| --- | --- | --- |
| A page of the app is open | the answer, in a sentence or two | what you need to see: the map, the table, the chart |
| No page is open | everything | nothing, until you ask for it |

Say *"in the chat"* or *"in the app"* to have it the other way.

## More from the AI inside the app

Keep your eyes on the app while you talk with your AI. Its answer is a sentence or two, and what you need to see for it, such as a table or the parts
behind a number, stands in a corner of the page that you have open, beside Gumbel, the choicegraph mascot.

```{raw} html
:file: _generated/showcase/video-ai-note.html
```

Ask for it in your own words:

| Ask | The note |
| --- | --- |
| Why did they go to Albion? Show the parts of the utility | has a bar for each part of the chosen option, beside the likeliest other one, where you [share the household](#the-household-on-your-screen) |
| What does the fare change do? Show the chart in the app | has the chart of the results, with the range that chance leaves |
| Compare the cost of the modes in a table | has the table |

- **You see who it is from.** The last line says what the AI wrote, whether the numbers of a chart are the AI's, or choicegraph's own.
- **Too much for a corner?** Press the two arrows to open it large. The arrow down beside them saves a table or a chart as a picture.
- **It makes room.** Scroll, go to another page or press Esc, and it folds into Gumbel. Press Gumbel to read it again.
- **Missed one?** The arrows at its foot go back to the notes before it. They are kept until you load the page again.

## What Gumbel tells you

```{raw} html
:file: _generated/showcase/video-gumbel.html
```

Gumbel comes as soon as an AI works in your project, and goes some minutes after it has stopped. Without an AI you never see it. One look at the
corner says what is going on, so you need not look at the chat:

![Gumbel ten times, a tile with two eyes, a hill and a curve. It rests; reads your project; thinks, with the hill moved to the right; looks where the AI points; watches a run as dots fall on the hill; is glad that the run is done; has a second hill for a clear change; has a wide, flat hill for what could be chance; looks down, with a sunken hill, for a run that failed; and lifts the end of its curve as it waits for your Save](_static/chat-gumbel.png)

```{raw} html
:file: _generated/showcase/video-gumbel-says.html
```

**While your AI waits, a line beside Gumbel says what for**, in choicegraph's own words:

- **A run:** its name, how many of its runs are done, and about how long it still takes. **Stop** ends it. You see a time left only once a run of the same size has ended, as
  choicegraph takes it from there; before that, the time so far.
- **The end of a run**, with a button that opens its results, or says why it failed.
- **What the AI looks up, or that it estimates**, when that takes longer than a second.
- **That you have something to save first**, before the AI can open another page.

More about the mascot:

- **The hill is a real Gumbel distribution**, the one that the random draws of a logit model come from. It is narrow for a sure result, and wide for one that could be chance.
- **Point at it** to read in words what it does.
- **It steps aside** from what you can press. To send it away until the next note, click it and press **Hide Gumbel**.
- **Prefer less motion?** It stands still when your computer is set to reduce motion, and still changes with what is going on.

## Pages it can open

Every tab of the app, by what you call it. You don't need the exact name. The chat says so when your project has no such page, and why.

<details>
<summary>Each tab, with examples</summary>

| Tab | For example |
| --- | --- |
| Project | the constants, the skims, the columns of a table, the disk space |
| Models | a model at its coefficients, availability, nests or settings, the run order, a new step |
| Scenarios | all of them side by side, or [goal seek](find-a-value.md) |
| Run | run, calibrate, estimate or validate, the page that sets each up, and an estimation at its specifications or its result |
| Results | a run or one of its tables, as values or as a table, its [maps](ai-chat.md#straight-to-a-map), the alternatives, shadow pricing, a validation or one of its measures, a calibration, who gains, the effect of each change |
| Explain | a whole model, or the household whose number you give |

</details>

(the-household-on-your-screen)=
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
| Records of a survey | nothing | nothing: they have [a switch of their own](ai-chat-fit.md#records-of-a-survey) |

<details>
<summary>Who can turn it on, and when not to</summary>

**Who can turn it on?** You, in the app or in `project.yaml`. The tools of the chat can't write that file, a scenario can't hold the switch, and a project that
[extends](concepts/changing-a-project.md#extending-another-project) this one doesn't get it. An AI that may edit your files, such as a coding assistant, can read your runs without it too.

**Is it a survey?** Leave the switch out where the households are people who answered one. It doesn't count in a project that a calibration, an
estimation or a validation uses as its survey. choicegraph can't know of any other.

</details>

## What the AI sees of a page

What the AI reads goes to the company behind it, as [in any chat](ai-chat.md#what-the-ai-sees). Of the open page that is:

| It reads | It doesn't |
| --- | --- |
| the name of the page and its tab | what you typed, or a picture of the screen |
| the model, run, scenario or table that is picked | a zone, a road or a household that is picked |
| a filter by age, income and the like | a filter by a zone or an id |
| the name of a place that you ask for, a tab or a button that it pressed, a row that it pointed at | the other names on the page or on your map, except a few that are like the one you asked for |
| the name of [what you clicked or point at](#say-this-and-it-knows), such as a row and its column | the same on a map, or in a household that you don't share |
| what choicegraph found wrong there | the numbers on the page. For those it asks, with the [usual limits](ai-chat.md#when-the-chat-says-no) |
| [what happened in the project](#it-knows-what-you-did-meanwhile) since it last asked | who did it |
| whether something is not saved yet | the address of the app, which would open it |
