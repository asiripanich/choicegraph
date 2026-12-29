<!-- Copied from docs/ui-estimate.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Estimate in the app

> **Experimental**, as [estimation](estimation.md) itself.

**When a survey says what people really chose, an estimation fits your model's numbers to it.** On the Run tab, **Estimate it** sets one up, runs it, shows what it
found, and makes the new numbers your model's own. No file to write, but for the survey.


| You have | Use |
| --- | --- |
| a survey: who chose what, one row for each choice | an estimation, on this page |
| totals: how many should drive, or work in each county | [a calibration](ui-run.md#a-calibration) |

**No survey at hand?** [Brisbane in your browser](https://cg.amarin.dev/stable/in-your-browser.html#two-examples) has one, and two estimations to press **Start the fit** on.

You need [a project of the survey](estimation.md#1-make-a-project-of-the-survey) beside yours: a folder with the survey's tables and a short `project.yaml` that
`extends:` your project. The app finds it.

## Set one up

**+ New estimation** opens a page of two parts. Nothing is written until you press **Make the estimation**.

![a new estimation: the survey travel_survey is picked, which has tours, and the model tour mode, with the column of the survey that says what people chose](https://cg.amarin.dev/stable/_images/ui-estimate-new.png)

**1. The survey.** The list has the survey projects beside yours, with the tables that each one has.

**2. The models to fit.** Add one or more:

- **What people chose** is the column of the survey that holds it. The page says so when the survey lacks the usual one.
- **Counts for** is the weight of each row, when the survey has one.
- **Zones to compare**, for a model of where people go, takes [a sample of zones](estimation-models.md#a-sample-of-zones) in place of them all, which is quicker.

Several models are fitted in the order of the page. **Earlier** and **Later** move one: a model that reads the logsum of another comes after it.

## Say which numbers are fitted

At first, that is every number that the survey can tell. The page of an estimation that is made has two more parts to say less:

![the set-up of an estimation: ready, it fits up to 23 numbers of tour mode. The survey, the model, every coefficient fitted by itself, and the constant of the ferry, which stays](https://cg.amarin.dev/stable/_images/ui-estimate.png)

**3. Which numbers are fitted.** Pick a coefficient, and **Which of them** opens its rows to click. **They are fitted** says how many separate numbers there are:
each by itself, one for all together, or one for each option. Under **More settings**, a number can keep its sign, or stay within limits.

**4. Which numbers stay.** These keep their value whatever the survey says, such as one that you took from a study elsewhere. **Take out** lets one go.

**A model that came from ActivitySim** has its list already: the coefficients with `constrain` T in ActivitySim's file stay here too. **Fit it** beside one lets the
survey move it after all.

![which numbers stay of the tour mode model: five that its parameters file holds, each with its value and a button Fit it, and one more that this estimation holds](https://cg.amarin.dev/stable/_images/ui-estimate-held.png)

That list is in the `.parameters.yaml` beside the model, so it counts in every estimation of it. To fit other numbers in this estimation alone, press **Change it for
this one**: the page then starts from a copy of the list, and nothing that was held is lost.

The box at the top says whether it is ready to start, and what is wrong if not. Each edit is written at once, and comments in the file stay.

## Try other terms

**Specifications**, beside **Set-up**, has copies of the model with other terms or nests. Each is fitted to the same survey, to see which one explains best what people
chose, and one of them can become your project's model: [Compare specifications](compare-specifications.md).

## Read what it found

**Start the fit** takes seconds for a small model, and a minute or so for one with hundreds of numbers. The result then opens:

![the result of an estimation: 19 of 23 numbers fitted, two bars for how well the choices are explained before and after, the share of each mode in the survey and in the model before and after, and each number with a band](https://cg.amarin.dev/stable/_images/ui-estimate-result.png)

- **The two bars** show how well the model explains what these people chose, before and after. A longer bar is better.
- **What people chose** has a grey bar for the survey, a ring for your model as it was, and a green dot for the fitted one. The dot should be near the end of
  its bar.
- **The numbers** have a band each: where the number could be, given who was asked. A ring outside its band, as for *B cost* here, means that the survey asks for
  the change. **Could be 0** marks a number that this survey can't tell from nothing.
- **What stayed as it was** has the numbers that were not fitted, [with the reason](estimation.md#what-is-held).

## Accept it

Your project does not change until you press **Accept these numbers**. To see first what they do, **Run it to see what they do** opens the Run tab with them as a
[scenario](scenarios.md), to [compare](ui-results.md#compare) with your last run.

Accepted numbers are in the changes list of the Models tab, each with **Undo**. The errors of the fit are kept too, so that
[a study](studies.md#coefficients-that-you-estimated) can say how sure a forecast is.

Each button does what a command does: `choicegraph estimate NAME` fits, and `choicegraph estimate NAME --accept` accepts. The files are in
`estimations/NAME/`, and [you can write them by hand](estimation.md#2-name-the-models).
