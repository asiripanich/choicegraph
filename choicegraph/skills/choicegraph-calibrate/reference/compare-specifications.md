<!-- Copied from docs/compare-specifications.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Compare specifications

> **Experimental**, as [estimation](estimation.md) itself.

**Write a model in several ways, fit each to the same survey, see which one explains best what people chose, and make it your project's model.** Such a way is a
*specification*: a copy of the model with other terms, nests or attributes. Your project stays as it is until you write one to it.


![Three steps. Copies of the project's tour mode model with other terms are each fitted to the same survey. They are compared by how well each explains the same choices. The one that is picked is written to the project: in its place, or as a scenario beside it](https://cg.amarin.dev/stable/_images/compare-specifications.svg)

You need [an estimation](estimation.md) that is set up. The pictures are of the [Brisbane example](https://cg.amarin.dev/stable/brisbane-estimates.html): how 23,375 households travelled, 58,690 tours. They show
how it came to [its nest of the ways by car](https://cg.amarin.dev/stable/brisbane-estimates.html#the-ways-by-car-are-in-a-nest): the project's model in them has none, and `car_nest` is the one that was written to the project.

## In the app

Open the estimation from **Estimate it** on the Run tab. **Specifications** is between **Set-up** and **Result**.

**1. Make one.** **+ Another specification** asks for a name, and what it is a copy of: the project's model, or another specification.

**2. Change its terms.** The page is the [model's own](https://cg.amarin.dev/stable/ui-model.html), with the same buttons and the same way to type a formula. What you change there is changed in the copy alone.

![the terms of the specification car_nest, on a page like that of the model, with a bar that says that these are the terms of the specification and the project's own stay](https://cg.amarin.dev/stable/_images/ui-specification-terms.png)

**3. Fit it.** The project's own model needs a fit too, to compare with: **Fit it again** at the top of the page is for that one.

**4. Compare.** The list has the best one for its size at the top. Click one to see it beside the project's model, or pick another under **beside**:

![the list of five specifications beside the project's model with how well each fits, and car_nest beside the project's model: better, what differs in the terms, and the coefficients of both](https://cg.amarin.dev/stable/_images/ui-specifications.png)

**5. Try it in a run.** The whole model runs once with it, and **See what its run changes** compares that run with the project's. Nothing is written to the project.

**6. Write it to the project**, in one of [two ways](#two-ways-to-write-it).

## In the terminal

```console
$ choicegraph estimate modes --new car_nest                          # a copy of the project's model: edit its files
$ choicegraph estimate modes --specification car_nest                # fit it
$ choicegraph estimate modes --compare                               # list them all
$ choicegraph estimate modes --compare car_nest                      # beside the project's model
$ choicegraph estimate modes --compare car_nest car_nest_one_minute  # two of them
```

`--new NAME --specification OTHER` starts from another one, and `--model` names which models of the estimation to copy. A specification is a folder in the
estimation's, laid out as `packages/`, with only the files that differ:

```text
estimations/modes/
  estimation.yaml
  specifications/car_nest/
    specification.yaml                          # not needed: description: The ways by car in a nest
    activitysim/models/tour_mode_choice.yaml    # the terms, nests and attributes
    activitysim/models/tour_mode_choice.csv     # the coefficients: where the fit starts
```

[Which coefficients are fitted](estimation.md#3-say-which-coefficients-to-fit) is what the estimation says. A coefficient that only the specification has is fitted too, by itself.
To fit others, `specification.yaml` takes `parameters:` and `fixed:` too, written as in `estimation.yaml` and read in place of them.

## Read the comparison

```console
$ choicegraph estimate modes --compare car_nest
                       fitted  log-likelihood        BIC
  the project's model     303       -68,608.0  140,600.1
  car_nest                304       -68,516.3  140,427.6
  car_nest_one_minute     303       -68,517.1  140,418.2
  log_minutes             303       -68,656.9  140,697.8
  one_minute              302       -68,608.7  140,590.5
  transit_nest            304       -68,608.0  140,611.1

tour_mode_choice and atwork_subtour_mode_choice: car_nest fits better than the project's model (chance alone makes as large a difference in less than 0.1% of surveys)
trip_mode_choice: the two say the same of every choice

  the 15 that differ most, of 217 (standard error)   the project's model              car_nest
  mu[by_car]                                                           -        0.7145 (0.023)
  asc[work/SHARED2]                                         -2.5 (0.055)         -1.791 (0.07)
  asc[work/SHARED3]                                        -3.861 (0.09)         -2.786 (0.11)
  ...
```

| It shows | Read it as |
| --- | --- |
| **log-likelihood** | how likely the model makes what people chose. Nearer 0 is better, and another term never makes it worse |
| **BIC**, *fit for its size* in the app | twice the log-likelihood, with a charge for each fitted coefficient. Lower is better, by itself or beside another |
| **the test** | whether chance could make the difference. It counts when that happens in fewer than 5% of surveys |

The test depends on the two:

| The two | Test |
| --- | --- |
| one is the other with some terms left out, or some coefficients made one | likelihood ratio. When the larger one wins nothing, it says *adds nothing*, or *as good, and simpler* for the smaller one |
| any other two, or a survey with weights | Vuong's test, which takes the choices of a household together |

Which one it is comes from what the two compute, not from the names in their files.

- **Only fits to the same choices of the same people are compared.** A term with a column that is empty for some people leaves them out, and that makes it another survey. The page then says so.
- **A better fit is not always a better model.** Look at the signs too. A coefficient that went to the other side of 0 is marked.
- **"The two say the same of every choice"** is what you get when the new coefficient could not be fitted. The list of numbers says why, such as *too few choices tell*.

## Two ways to write it

| | Replace the project's model | Keep it as a scenario |
| --- | --- | --- |
| What it does | the terms and the fitted values go into the project's files | they go into a [scenario with terms of its own](https://cg.amarin.dev/stable/other-terms.html) |
| Your other scenarios | all have the new model | stay on the old one |
| The old model | stays in the list as `before_NAME`, to compare or put back | is still the project's |
| Use it for | the model that you go on with | a second opinion beside the project's |
| Terminal | `--specification NAME --accept` | `--specification NAME --keep-as SCENARIO` |

![Write car_nest to the project: replace the project's model or keep it as a scenario, which files are written, and what to fit and run again after it](https://cg.amarin.dev/stable/_images/ui-specification-write.png)

The app shows every file that is written before you say yes. **Undo** takes all of it back.

> **Compare a policy only with a run of the same model.** Another model changes the results by itself. If you keep one as a scenario, start the policy
> [from that scenario](https://cg.amarin.dev/stable/other-terms.html#compare-a-policy-on-one-model) too, or the change that you see has both in it.

**After the project's model is replaced**, some things were fitted or moved for the old one. The app and the command list them, and start nothing:

- models that read its logsum, such as a choice of destination: fit those again;
- [calibrations](calibration.md) that move its coefficients: calibrate again, also in a project that extends this one and keeps the calibrated values;
- scenarios that change a coefficient which the new model doesn't have;
- saved runs: they are of the old model.

## When not to trust the result

**1. One version is only just better.** The likelihood ratio test takes every trip as a new clue. But ten trips of one family are not ten separate
clues: a family with one car and small children may drive on all ten for one and the same reason. So the test is a little too sure of itself.

*What to do:* trust a clear win, such as `car_nest` above, where chance alone does as much in less than 0.1% of surveys. When it says 1% to 5%, look
at the BIC too, and keep the simpler version if the BIC is no lower. Vuong's test takes a family's trips together and has no such fault.

**2. A nest that does nothing.** A nest says that its options are close to each other: who can't take the bus takes the train. Its *scale* says how
close, from 0 to 1, and **1 means no closer than to any other option**, which is no nest at all. In the list above `transit_nest` ended at 1. It
explains the choices exactly as well as the project's model does, with one more coefficient.

*What to do:* leave the nest out. And when two versions differ by one nest alone, halve the chance that the likelihood ratio test prints: 8% is
really 4%. The scale can't go above 1, which makes the test too strict here.

**3. Two versions were fitted to different people.** Say that you add income to a model, and a quarter of the people did not tell theirs. The fit
can't use them, so it leaves them out. In a made-up survey of 2,633 trips:

| | trips it was fitted to | log-likelihood |
| --- | ---: | ---: |
| without income | 2,633 | -2,633.8 |
| with income | 1,984 | -1,967.4 |

The second number is nearer 0 because there are fewer trips to explain, not because income explains them. So the app says *Can't be compared*. It
can't fit the first version again to the people that both can use.

*What to do:* **keep everybody, which is better.** Give an empty income the number 0 in the term, and those people a coefficient of their own:

```yaml
utilities:
  - p.b_income[alt] * where(isnull(chooser.income), 0, chooser.income)
  - p.b_no_income[alt] * isnull(chooser.income)
```

A run needs this too, as it stops at a person whose income is empty. *Or leave the same people out of both*: empty their answer in the survey's
table (the column that `observed:` names) and fit both again. The model then speaks only for those who told their income.
