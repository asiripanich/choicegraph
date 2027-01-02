# Gumbel and its notes

**Gumbel, the choicegraph mascot, shows in a corner of the app what your AI is doing, and holds the notes that it adds to its answers.** It comes with the
[AI chat](ai-chat-guide.md): there is nothing to turn on.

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

## More from the AI inside the app

Keep your eyes on the app while you talk with your AI. Its answer is a sentence or two, and what you need to see for it, such as a table or the parts
behind a number, stands in a corner of the page that you have open, beside Gumbel, the choicegraph mascot.

```{raw} html
:file: _generated/showcase/video-ai-note.html
```

Ask for it in your own words:

| Ask | The note |
| --- | --- |
| Why did they go to Albion? Show the parts of the utility | has a bar for each part of the chosen option, beside the likeliest other one, where you [share the household](ai-chat-sees.md#the-household-on-your-screen) |
| What does the fare change do? Show the chart in the app | has the chart of the results, with the range that chance leaves |
| Compare the cost of the modes in a table | has the table |

- **You see who it is from.** The last line says what the AI wrote, whether the numbers of a chart are the AI's, or choicegraph's own.
- **Too much for a corner?** Press the two arrows to open it large. The arrow down beside them saves a table or a chart as a picture.
- **It makes room.** Scroll, go to another page or press Esc, and it folds into Gumbel. Press Gumbel to read it again.
- **Missed one?** The arrows at its foot go back to the notes before it. They are kept until you load the page again.
