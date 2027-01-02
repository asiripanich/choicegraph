# Calibrate, estimate and validate with an AI chat

Connect your project to [an AI chat](ai-chat.md), and explore a [calibration](calibration.md) or an [estimation](estimation.md) together. The AI looks at the observed data with you, suggests, writes and runs. You decide.

```{raw} html
:file: _generated/showcase/video-calibrate-from-a-chat.html
```

![Five steps: choose a model and its targets or a survey, look at what people did beside the model, agree on what may change and how far, try several ways and compare them, and check whether the numbers make sense. The model runs in the fourth step only, and you may look again and try another way](_static/five-steps.svg)

| Step | You could say | The chat |
| --- | --- | --- |
| 1 Choose | *How people go to work is off. Help me calibrate it.* | asks where the targets come from, and which model |
| 2 Look | *Where are we furthest from the survey?* | sets the survey beside your base run, and finds the groups where they differ most |
| 3 Agree | *What could we change, and how far is sensible?* | lists the coefficients and what each is worth in minutes of travel, and looks up what other cities' models and studies have, with a link for each |
| 4 Try | *Try one constant for everybody, and one for each group of cars.* | writes both, runs them on your computer, and sets them beside each other |
| 5 Check | *Would you trust it?* | tells each warning, such as a cost that people seem to like |

For an estimation, the chat can try other terms and nests in the fourth step.

**The AI does the research, and choicegraph gives the facts of your model.** choicegraph ships no list of usual values. It asks the AI to search for models that agencies use, best of your region, and for studies that pool many
others, and to say when it found one source alone. Open the links: an AI can misread a page. If your AI assistant can't search the web, it is asked to say so, and that what it remembers is not checked.

- **Nothing runs before you agree** on the targets, how near is near enough, and what may move.
- **Only you accept a result.** What it finds waits in a scenario. Press **Accept these coefficients** in the app, or use the command that it tells you.
- **It writes beside your files, never over them.** A new calibration, a try or a specification has a name of its own.
- **It can take long**, as a calibration runs the model several times. Ask how far it is, or ask to stop it.
- **To run the model with a specification**, keep it as a scenario first, with the command that the chat tells you. Then the chat can run it.
- **Nothing is deleted.** A try that you don't want stays until you delete its file.
- **Ask to see it.** *"Open the results of the calibration"*, or *"show me the specification rich"*, and [the app](ui.md) goes there. *"Show me by income"* puts a
  chart of the model beside your survey in [Gumbel's note](ai-chat-gumbel.md#more-from-the-ai-inside-the-app): a dot for each gap, hollow where it could be chance.
- **A result that is there is told, not made again.** Say "calibrate it again" for a new one, which takes its place.

(how-near-is-the-model)=
## How near is the model?

Ask it of the [validation](validation.md), which holds your base run against data that nothing was fitted to:

```{raw} html
:file: _generated/showcase/video-gumbel-fits.html
```

![The validation in the app, opened at the measure Cars. Two of its rows are outside the limit. Gumbel, the choicegraph mascot, shows a note of the AI beside them that says where to look first](_static/chat-validation.png)

| You could say | The chat |
| --- | --- |
| *How near is the model to our data?* | says how many measures are inside your limits, and what is outside, by how much and which way |
| *Show me the cars* | opens that measure in the app, and explains its rows |
| *Why could it be off?* | says what it thinks, as its own view |
| *What is still missing?* | says so, and points at the button |

- **You set the limits and press Compare.** The AI asks how near is near enough *before* it tells how near the model is. A limit that is set after the result proves nothing.
- **Inside your limits is not "right".** The model is then near these data, and the chat is told to say no more than that.
- **Data that the model was moved towards** are told apart, as they are [in the app](validation.md#data-that-were-used).

(warnings)=
## When a number makes no sense

choicegraph itself looks at every result, so the chat, Python and the command line warn of the same things:

| Warning | For example |
| --- | --- |
| a wrong sign | a higher cost makes a choice more likely |
| a nest that can't be | its scale is above 1 |
| a very large move | a constant moved by more than an hour of riding is worth |
| a sign that changed | from below 0 to above it |
| little to go on | the survey can't tell it from 0, or it stands at the end of its range |
| a worse fit | one number took the place of several that differ, and says less than they did |

A warning stops nothing. There can be a good reason, and you know your region.

## What the AI sees

Shares and averages of the survey and the model, for groups of 20 people or more, and the coefficients with their errors. [What the AI sees of a survey](ai-chat-sees.md#what-the-ai-sees-of-a-survey)
has the limits.

(records-of-a-survey)=
(records-of-a-survey-if-you-choose)=
**[Records of a survey](ai-chat-sees.md#records-of-a-survey)** stay on your computer, unless you share them.
