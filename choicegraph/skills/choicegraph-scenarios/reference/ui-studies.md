<!-- Copied from docs/ui-studies.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Studies in the app

**A forecast rests on numbers nobody knows exactly, such as the price of fuel. A study says how far off they may be, runs your model many times, and tells you how
far each result can move.** On the Scenarios tab a study is a column whose cells are ranges. You make it, run it and read it in [the app](https://cg.amarin.dev/stable/ui.html), with no file
to write.


| You want | Use |
| --- | --- |
| what happens **if** fuel costs 25 cents | [a scenario](https://cg.amarin.dev/stable/ui-scenarios.html): one number that you choose |
| how far off the forecast may be, **as nobody knows** the price of fuel | a study, on this page: a range, and many runs |

## Make one

![The Scenarios tab with two scenarios and the study fuel_and_time: its cells say -20% to +50% for the price of driving and sd 10% for the transit times, and it makes 20 runs of the project and of dearer_driving](https://cg.amarin.dev/stable/_images/ui-study-sheet.png)

1. **New uncertainty study** asks for a name, and whether it starts empty or as another study is.
2. **Type a range in its column**, in the row of a number. The study is made with its first one. **Change something else** adds a row for any other number.
3. **Say how many runs.** 100 is a good start; 20 or more give a range of 90 in 100 runs.

### The range of a number

| Type | The number is |
| --- | --- |
| `-20% to +50%` | anywhere between, each value as likely |
| `-20% to +50%, likely 0%` | between, most often near the likely one |
| `±10%` | the same as -10% to +10% |
| `sd 10%` | on a bell curve around the project's own value |
| `20 sd 2` | on a bell curve around 20 |
| `low, high` | one of these |
| `as fuel` | moved together with the one that is called fuel |

**A percent is a change from the project's own value**, so it has a sign. `15 to 25` is the value itself.

Write `called fuel` after a range to give it the name that the results use. A grey, striped cell can't vary, as a study draws numbers and no files: make a scenario of it,
and let the study run that too. What does not make sense is refused with the reason, and nothing is written.

### What it runs

**Change**, beside the number of runs, opens the rest:

- **Scenarios** are run with the same draws too. So you see the range of what each one *changes*, which is often much narrower than the range of the forecast.
- **Estimated coefficients**, once you have [accepted an estimation](https://cg.amarin.dev/stable/ui-estimate.html): all its coefficients are drawn together, by how sure the survey makes them.
- **What to keep** of each run: the results, or every table.

## Run it

**Run it** opens the Run tab with the study ticked. It says what the study draws, how many runs that takes, and how many of them are there already. Tick
scenarios or other studies too, and they go one after the other.

![The form of the Run tab with a study ticked: fuel and the transit times vary, and it takes 43 runs](https://cg.amarin.dev/stable/_images/ui-study-form.png)

The project as it is goes first. Then as many runs go side by side as fit your memory and your cores:

![A study that is running: 21 of 43 runs are done, four go side by side, about how long the others take, and the graph shows the steps of one of them](https://cg.amarin.dev/stable/_images/ui-study-going.png)

- **Stop** keeps the runs that are done, and **Carry on** makes the others.
- **More runs?** Type a higher number in the sheet and run it again: it only makes the new ones.
- **Changed the project or a range since?** Old runs and new ones can't be put together, so the form says what changed and offers to make every run again.

## Read it

**See the results**, on the Run tab or under the study's name on the Scenarios tab, opens the study on the [Results tab](https://cg.amarin.dev/stable/ui-results.html):

![The results of a study: how far each input was drawn, and under each result its range over the draws, for the project and for the change of dearer_driving](https://cg.amarin.dev/stable/_images/ui-study-results.png)

Every result has its range, 9 in 10 of the runs. Click a row of a table to see each run as a dot, and
[which number moves it most](https://cg.amarin.dev/stable/ui-results.html#how-sure-the-numbers-are).

## What it writes

Each study is one small file, `studies/NAME.yaml`, the same that [`choicegraph study`](studies.md) reads, and its runs go to `runs/NAME`. The sheet changes only the lines
that you change, and comments stay. A study of a project that yours `extends:` is copied to your own `studies/` at the first change.

## Read next

- [Studies](studies.md): the file, the command, and every result that a study writes.
- [How sure is the forecast?](how-sure.md): the range that chance alone gives, which needs no study.
- [Scenarios side by side](https://cg.amarin.dev/stable/ui-scenarios.html): the other columns of the sheet.
