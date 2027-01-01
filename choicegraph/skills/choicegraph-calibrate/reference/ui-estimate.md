<!-- Copied from docs/ui-estimate.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Estimate in the app

> **Experimental**, as [estimation](estimation.md) itself.

**When a survey says what people really chose, an estimation fits your model's coefficients to it.** On the Run tab, **Estimate it** sets one up, runs it, shows what it
found, and makes the new coefficients your model's own. No file to write, but for the survey.


| You have | Use |
| --- | --- |
| a survey: who chose what, one row for each choice | an estimation, on this page |
| totals: how many should drive, or work in each county | [a calibration](https://cg.amarin.dev/stable/ui-run.html#a-calibration) |

**No survey at hand?** [Brisbane in the no-install version](https://cg.amarin.dev/stable/in-your-browser.html#two-examples) has one, and two estimations to press **Start the fit** on.

You need [a project of the survey](estimation.md#1-make-a-project-of-the-survey) beside yours: a folder with the survey's tables and a short `project.yaml` that
`extends:` your project. The app finds it.

**Look at the violet box first.** At the top of each page it has the five steps, where you are, and **the one button to press next**. It stays in sight as you scroll. **Show me
where** takes you to a box that is still empty.


## Set one up

**+ New estimation** opens a page of two parts. Nothing is written until you press **Make the estimation**, in the violet box.

![a new estimation: the survey travel_survey is picked, which has tours, and the model tour mode, with the column of the survey that says what people chose](https://cg.amarin.dev/stable/_images/ui-estimate-new.png)

**1. The survey.** The list has the survey projects beside yours, with the tables that each one has.

**2. The models to fit.** Add one or more:

- **What people chose** is the column of the survey that holds it. The page says so when the survey lacks the usual one.
- **Counts for** is the weight of each row, when the survey has one.
- **Zones to compare**, for a model of where people go, takes [a sample of zones](estimation-models.md#a-sample-of-zones) in place of them all, which is quicker.

Several models are fitted in the order of the page. **Earlier** and **Later** move one: a model that reads the logsum of another comes after it.

## Say which coefficients are fitted

At first, that is every coefficient that the survey can tell. The page of an estimation that is made has a third part, **Which coefficients are fitted**, with a table for each
model:

![the set-up of an estimation: ready, it fits up to 23 coefficients of tour mode. The survey, the model, and the table of its coefficients, with a row for each, a column for each mode, and the constant of the ferry, which stays](https://cg.amarin.dev/stable/_images/ui-estimate.png)


- **A row is a coefficient**, in words, with the name that the files have for it beside it.
- **A column is a segment or an alternative**, such as each kind of school or each mode, where a coefficient differs by it.
- **A tick means that the row is fitted.** Take the tick away and it keeps the value it has now, whatever the survey says. A base alternative belongs here, and so does a coefficient
  that you took from a study elsewhere.
- **In a row of several coefficients, press one** to keep that one alone. It turns grey, and the tick of the row becomes a dash.

The box at the top of a table ticks all of it. Long tables have **Find a coefficient**.

**A name like `size_shops` and no words?** Nobody has written any yet. Say them in [a `words.yaml`](https://cg.amarin.dev/stable/ui.html#plain-names): `terms:` names a coefficient, and `codes:` the
values of a segment.

**A model that came from ActivitySim** has coefficients without a tick from the start: the coefficients with `constrain` T in ActivitySim's file.

![the table of the tour mode model, 17 of 24 coefficients fitted: the coefficients of the bus and two more have no tick, as its parameters file holds them, and the constant of the ferry, which this estimation holds](https://cg.amarin.dev/stable/_images/ui-estimate-held.png)

That list is in the `.parameters.yaml` beside the model, so a tick for one of these counts in every estimation of it. To fit other coefficients in this estimation alone,
press **Change it for this one**: it then starts from a copy of the list, and nothing that was held is lost.

**Limits, and coefficients that are fitted as one** opens the same choice as the file has it. **They are fitted** says how many separate coefficients a set has: each by itself, one for all
together, or one for each alternative. Under **More settings**, a coefficient can keep its sign, or stay within limits.

The box at the top says whether it is ready to start, and what is wrong if not. Each edit is written at once, and comments in the file stay.

## Try other terms

**Specifications**, beside **Set-up**, has copies of the model with other terms or nests. Each is fitted to the same survey, to see which one explains best what people
chose, and one of them can become your project's model: [Compare specifications](compare-specifications.md).

## Read what it found

**Start the fit** takes seconds for a small model, and a minute or so for one with hundreds of coefficients. The result then opens:

![the result of an estimation: 19 of 23 coefficients fitted, two bars for how well the choices are explained before and after, the share of each mode in the survey and in the model before and after, and each coefficient with a band](https://cg.amarin.dev/stable/_images/ui-estimate-result.png)

- **The two bars** show how well the model explains what these people chose, before and after. A longer bar is better.
- **What people chose** has a grey bar for the survey, a ring for your model as it was, and a green dot for the fitted one. The dot should be near the end of
  its bar.
- **The coefficients** have a band each: where the coefficient could be, given who was asked. A ring outside its band, as for *B cost* here, means that the survey asks for
  the change. **Could be 0** marks a coefficient that this survey can't tell from nothing.
- **What stayed as it was** has the coefficients that were not fitted, [with the reason](estimation.md#what-is-held).

## Accept it

Your project does not change until you press **Accept these coefficients**. To see first what they do, **Run with them**, in the violet box, opens the Run tab with them as a
[scenario](https://cg.amarin.dev/stable/scenarios.html), to [compare](https://cg.amarin.dev/stable/ui-results.html#compare) with your last run.

Accepted coefficients are in the changes list of the Models tab, each with **Undo**. The errors of the fit are kept too, so that
[a study](https://cg.amarin.dev/stable/studies.html#coefficients-that-you-estimated) can say how sure a forecast is.

Each button does what a command does: `choicegraph estimate NAME` fits, and `choicegraph estimate NAME --accept` accepts. The files are in
`estimations/NAME/`, and [you can write them by hand](estimation.md#2-name-the-models).
