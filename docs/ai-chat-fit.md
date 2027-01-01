# Calibrate and estimate from an AI chat

Connect your project to [an AI chat](ai-chat.md), ask for a [calibration](calibration.md) or an [estimation](estimation.md) that your project has, and the chat runs it and tells you what it found:

> **You:** Calibrate `work_modes`. How near do we get?
>
> **The chat:** All 7 target rows are met, 4 were before. The constant of walking moved most, from 0.90 to 0.12. The targets barely hold it, so
> another value could do as well. The new values wait in the scenario `work_modes`. To make them the project's own, press
> **Accept these coefficients** in the app.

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

It sees what a target is of, the shares and totals of the survey and of the model, and the coefficients with their errors. It never sees:

- a row of the survey, or a target by zone or by road. It only hears how many of those are met
- a share that fewer than 20 people of the survey stand behind, or a count under 20
- why one failed, as the message could quote your data. The chat gives you the command that shows it
