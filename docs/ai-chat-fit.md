# Calibrate and estimate from an AI chat

Connect your project to [an AI chat](ai-chat.md), ask for a [calibration](calibration.md) or an [estimation](estimation.md) that your project has, and the chat runs it and tells you what it found:

```{raw} html
:file: _generated/showcase/video-calibrate-from-a-chat.html
```

> **You:** Calibrate how people go to work. How near do we get?
>
> **The chat:** 24 of 27 target rows are met, up from 16. People with a car each still share a ride with one other too often: 18.2%, and the
> target is 16.8%. Be careful with shared rides of households without a car: that value rests on few people of the survey.
> The new values wait in a scenario. To make them the project's own, press **Accept these coefficients** in the app.

The numbers are of a real calibration of the MTC starter, with 5,000 households and made-up targets. The words are the AI's own.

![You set up targets or a survey in the app. You ask the chat to calibrate or estimate. It runs here, on your computer, and the new coefficients wait in a scenario. You look at them, and you alone accept them into the project](_static/chat-fits.svg)

| You ask | The chat tells |
| --- | --- |
| Calibrate to the targets | which target rows are met, each coefficient before and after, and which of them the targets barely hold |
| Estimate mode choice from the survey | each coefficient with its standard error, the log-likelihood, and the shares observed and fitted |
| Does the richer specification fit better? | the same for [another way to write the model](compare-specifications.md) |
| What else would these values change? | the [results](ai-chat.md#what-you-get) of the scenario that holds them |

- **A result that is there is told, not made again.** Say "calibrate it again" for a new one, which takes its place.
- **You set it up, and you accept it.** The chat starts what the project has, and neither writes targets nor changes the project.
- **It can take long**, as a calibration runs the model several times. Ask how far it is, or ask to stop it.

## What the AI sees

What a target is of, the shares and totals of the survey and of the model, and the coefficients with their errors. These stay on your computer:

- the rows of the survey
- a target by zone, by road, or by another id. The chat only hears how many of its rows are met
- a share that fewer than 20 people of the survey stand behind, if your targets [say how many were asked](calibration-targets.md#how-sure-is-a-target). The next
  smallest share goes with it where the others would give it away
- why one failed, as the message could quote your data. The chat tells you the command that shows it

Everything else of an [AI chat](ai-chat.md#what-the-ai-sees) is the same here.
