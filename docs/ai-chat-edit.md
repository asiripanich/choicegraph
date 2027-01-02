# Change a utility from an AI chat

**Say in words how a model should change, and your AI chat writes the formula. You read it in [the app](ui.md), and you save it.** The AI can't save it.

```{raw} html
:file: _generated/showcase/video-edit-utility-from-chat.html
```

![The Utility tab of tour_mode_choice with a card over the table: your AI assistant proposes 2 changes, nothing is saved yet. Term 1 is shown now and new, with 19 crossed out and 21 in its place. A new term has the coefficient age65 walk, which is -0.5 for walking in a box that can be changed. Under them: Save to the project, Try in a new scenario, and Discard](_static/chat-edit.png)

[Connect the chat](ai-chat-connect.md#connect-it) to your project, and ask:

| Ask | What it proposes |
| --- | --- |
| Let the young driver term run to age 21 | a term with a new formula |
| Make people aged 65 or over less likely to walk | a new term, with a new coefficient and a value to start at |
| Switch off the term of two-person households | a term that no longer counts, and can come back |

## You decide

![You ask in the AI chat. choicegraph checks the formula on a copy of your project. A wrong name goes back to the AI with the nearest right one. A right formula goes to a card in the app, where you save it, try it in a new scenario or discard it](_static/chat-edit-flow.svg)

| Press | What happens |
| --- | --- |
| **Save to the project** | the model's own files change, as if you had typed it |
| **Try in a new scenario** | the project stays as it is, and a scenario has the change, ready to [run beside it](scenarios.md) |
| **Discard** | nothing is saved |

The app opens by itself on the right page if it is closed.

- **A yes in the chat is not enough.** Only the buttons of the card save.
- **Ask for more**, and it joins the same card. You save all of it at once.
- **The value of a new coefficient is the AI's guess.** Change it in the card, and [estimate](estimation.md) or [calibrate](calibration.md) it later.
- **The card names the other models that change too**: those that use the same terms, or the logsum of them.
- **To take it back**, press **Undo all of it**, or go back later in the [change log](ui-project.md#change-log). Its line says that an AI chat proposed the edit, which assistant it was, and what you asked.

## Read it before you save

choicegraph checks that every name in the formula exists and that the project still loads. It warns when a term is the same for every alternative, as
it then changes no choice. **It can't check that the formula means what you asked.** Read the new line, and run the scenario first when you are not sure.

## What it can't change

- **The values of coefficients that are there.** They go into [a scenario](ai-chat.md#what-to-ask), or you type them in the app.
- **Alternatives, nests and availability**, or taking a term out for good. Use [the app](ui-model.md).
