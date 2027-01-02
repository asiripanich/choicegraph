# Let your AI guide you in the app

**Put your AI chat beside [the app](ui.md) and ask about the page that you have open.** The chat knows which page it is, says what it is for, takes you
to another one, moves its map, and points at the button that you need. Whatever changes your project in the app, you press.

```{raw} html
:file: _generated/showcase/video-chat-guide.html
```

![The Scenarios page of the app. A purple ring is around the cell of half_fares for the fare skims, and a note under it says: Your AI chat points here. All fares times this number](_static/chat-points.png)

[Connect the chat](ai-chat-connect.md#connect-it) once, open your project in the app, and ask:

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
| Why did they take a taxi? | explains a choice of [the household on your screen](ai-chat-sees.md#the-household-on-your-screen), if you share it |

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

## Read on

(what-it-can-move-for-you)=
**[Let it move the app](ai-chat-moves.md)**: zoom a map, switch a view or open another household, by asking.

(one-press-takes-you-back)=
**[One press takes you back](ai-chat-moves.md#one-press-takes-you-back)** to what you had before the chat moved the page.

(pages-it-can-open)=
**[Pages it can open](ai-chat-moves.md#pages-it-can-open)**, in every tab.

(what-gumbel-tells-you)=
(more-from-the-ai-inside-the-app)=
**[Gumbel and its notes](ai-chat-gumbel.md)**: what the mascot in the corner tells you, and the tables and charts that your AI
[adds there](ai-chat-gumbel.md#more-from-the-ai-inside-the-app).

(the-household-on-your-screen)=
(what-the-ai-sees-of-a-page)=
**[What the AI sees](ai-chat-sees.md#what-the-ai-sees-of-a-page)** of the page that you have open, and
[the household on your screen](ai-chat-sees.md#the-household-on-your-screen), if you share it.

```{toctree}
:hidden:

Let it move the app <ai-chat-moves>
Gumbel and its notes <ai-chat-gumbel>
```
