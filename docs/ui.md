# The browser app

**`choicegraph ui` opens a project in your browser, where you read its models, change them, run it and compare the results.**
This page shows how to find your way, change a model, and what the app writes to your files.

**Coming from ActivitySim:** a model looks like its spec CSV, a row for each term and a column for each option, but each cell shows the
coefficient's value and not its name.

**[Try it in your browser](in-your-browser.md)**, without installing anything: the app itself, inside a page. The app is experimental: its screens and what they write may still change.

```{raw} html
:file: _generated/showcase/ui-flow.html
```

## Open it

```console
$ choicegraph ui examples/mtc_small
choicegraph ui: /home/you/choicegraph/examples/mtc_small
open http://127.0.0.1:52817/?token=...
```

![choicegraph ui with tour_mode_choice open: a row for each term, a column for each mode, and one term open](ui.png)

| Tab | What it is for |
|---|---|
| **Models** | [read](#reading-a-model) and [change](#editing-a-model) a model, its [settings and the run order](#settings-and-run-order) |
| **Run** | the whole model as [a graph](ui-run.md#the-graph): [start a run or a calibration](ui-run.md), and see the time of each step on it |
| **Results** | [one saved run, or several side by side](ui-results.md#results), [what people could choose](ui-results.md#what-people-could-choose), and the [report of a calibration](ui-results.md#the-report-of-a-calibration) |
| **Households** | [the day of one household](ui-results.md#households), and why its people chose what they did |

On other pages:

(running)=
(before-a-run)=
(while-it-runs)=
(a-calibration)=
(the-limits-of-a-loop)=

**[Run and calibrate in the app](ui-run.md)**: start and follow a run, a scenario or a calibration, see what feeds each step, and set the limits of a loop.

(results)=
(the-report-of-a-calibration)=
(how-sure-the-numbers-are)=
(what-people-could-choose)=
(households)=
(one-person)=
(one-choice)=
(find-a-household)=
(keys)=
(what-a-project-can-tell-the-page)=
(what-a-run-must-have)=

<span id="compare"></span>**[Results and households](ui-results.md)**: read a saved run, put runs side by side, and follow one household.

## Reading a model

```{raw} html
:file: _generated/showcase/video-app-read.html
```

Pick a step on the left. One table is its model:

- **A row** is a term of the utility, **a column** is an option, and **a cell** is the coefficient. Blue makes the option more likely, orange less.
- **The colour is what the term does**, not the sign of the number. It gets stronger up to the end of the scale above the table. A pale cell
  multiplies an amount, such as minutes or dollars, so its size does not say how much it matters. A number that makes nothing more or
  less likely, such as a divisor, has no colour.
- **Click a term** to read its whole expression. **Find** keeps the rows with a word.
- **Buttons over the table** (Work, School, University) are the values of a coefficient key: pick the one to see.
- **A nest is one column** until you open it with ▸. **1 of 5** under a number says that only one option of the closed nest has one.
  A row with one number for every column shows it once, and says so when it is only for some.
- **Fits** or **Does not fit** is what [`choicegraph lint`](cli.md#lint) says about the step. Click it to see why. **2 problems found**, at the top
  right, lists all problems of the project. **Reads a step that does not fit** links to the spec to mend.
- **Reads 14 steps, read by 7** links to them.
- **The address is where you are**, so Back, a reload and a bookmark work.

The columns depend on the model:

| Model | Columns |
|---|---|
| a choice between a few options (mode, cars owned) | the options |
| a choice of a zone | the groups the coefficients differ by, such as income or purpose |
| a schedule | the hours, in three parts: when it leaves, when it gets back, how long it is away |
| a household's joint day pattern | the options, with a tab each for a person alone, the people together, and the sixth person on |
| a table of shares | the options, after the keys a row is matched by |

A step without a table, such as the trip matrices or your own Python, shows the columns it **reads** and **writes**, and its **settings**.

### Schedules

![A work tour's schedule: a column for each hour, with the chance that the terms for everyone give on their own](ui-hours.png)

A term such as *for each hour before 9* has one number, and each hour is coloured by what the term adds there. Point at an hour for the sum.
The bars show how likely each hour would be from the terms that hold for everyone. They leave out the terms of some travellers only, those that
multiply an amount, and those that no single hour decides, such as travel time. Where the hours of a term differ by a key, such as the tour
type, you see those of the value you pick.

### Match by

A table of shares, such as `trip_purpose`, is looked up by keys. The **Match by** strip has one item for each. Click one to see what it is and
which steps write it, or to take its value from another column. That writes one line under `prepare: derived:` of the model, such as
`primary_purpose: tour.tour_type`.

![trip_purpose with depart_range_start open in the Match by strip](ui-match.png)

### Nests

**Nests** draws the tree, with the scale of each nest in its box. A scale of 0 or less, or above its parent's, says so.
A nest makes no difference when its scale equals its parent's, or 1 for a nest that is in no other. [Change the nests](#options-and-nests) here too.

![The nests of tour_mode_choice as a tree, a scale in each nest](ui-nests.png)

### The rest of the spec

| Tab | What it lists |
|---|---|
| **Availability** | when each option can be chosen, and who makes the choice |
| **Prepared columns** | the columns made for the choosers before the step runs |
| **Attributes** | the values that the terms name, for every option or for some |
| **Alternatives** | the options, and the groups of them that formulas name |

[Every formula can be changed](#formulas) where it stands. A step that takes its logsums from another step's spec links to it at the right of the tabs.

### What a name is

Click a name in an open term, or in one of the tabs. A name inside its definition opens too, and the trail at the top leads back.

![Tour mode choice's ivt clicked: its definition for each mode under the term](ui-names.png)

| Click | You see |
|---|---|
| an attribute, `ivt` | its definition, one for each alternative that has its own |
| a constant, `c.costPerMile` | its value, and which project gives it |
| a column, `chooser.ptype` | its table, the step that writes it or its formula, what its codes mean |
| level of service, `od.SOV_TIME` | from where to where, and in which period |
| a logsum | what the step gives it, and a link to its spec |

### Plain names

*Lives alone* and *Each tour chooses how to travel* are plain words for names in the files. To name a term of your own, put a comment at the end of
its line:

```yaml
utilities:
  - p.b_rain[alt] * dest.rain_days   # Rainy days at the destination
```

The others come from a `words.yaml` in the extension's folder. A name without words is shown as words made from it: `coef_age_16_plus` as *Age 16
plus*. Nothing in a run reads these words.

<details>
<summary>Change these words, or the unit of distance</summary>

The first of these that has the name counts:

1. `codes:` of a column in `entities.yaml`, for what a code means,
2. `words.yaml` in a package folder of the project,
3. `words.yaml` of the starter it extends,
4. `words.yaml` of the extension.

The words of the MTC and SANDAG starters say miles, and the extension's name no unit. Say yours in `packages/activitysim/words.yaml`, and
the Results tab names it too:

```yaml
data:
  od.DIST: Kilometres to the zone
```

</details>

## On a phone

The list at the left folds into a bar: **Steps** on Models, **Runs and decisions** on Results. Tap it to open the list.

![Three phone screens: a model, its steps opened, and Results](_static/ui-phone.png)

## Editing a model

```{raw} html
:file: _generated/showcase/video-app-edit.html
```

- **Change a number**: click it, type, and press Enter to go to the one below. Empty makes a blank cell, and Esc leaves it as it was.
- **Add a term**, or **Edit**, **Copy** or **Delete** an open one. The coefficients and columns that fit show as you type. A comment after
  the term, such as `# Big household`, becomes its name.
- **Add it** gives a coefficient that has no number yet its rows, at 0 for each option. **Save** writes them with the term, and **Cancel** writes nothing.
- A number that several terms or models use says so, because an edit changes them all.

An edit is saved at once, and lint checks the project again when you pause. An edit that the project would not load with, that does not read
back as meant, or that is of a read-only file is refused with the reason, and nothing is written. So is a number that changed in the file while you typed.

### Formulas

![The rule of WALK open in its editor on the Availability tab, with the names that fit what is typed](ui-formula.png)

**Edit**, beside a formula on **Availability**, **Prepared columns** or **Attributes**, opens the editor that terms have. The columns, level of service,
constants and functions that fit show as you type.

- **Add a rule**, **Add an attribute** or **Add a column** at the top of the tab. Say which options it holds for: one, a group of them, or every option.
- **Limit who makes this choice** keeps the step to the choosers that a formula is true for.
- **Delete** is in the editor. A formula that another one still names stays, and the message says which.

### Options and nests

![The nests of two and of three or more in a car, picked on the Nests tab, with the bar that moves them or puts them in a new nest](ui-nests-edit.png)

- **Move an option**: drag it onto a nest, or click it and pick one under **Move to**. A nest moves the same way, with all that is in it.
- **Make a nest**: click the options it is to hold, type a name and press **Make a nest of them**. It starts at the scale of the nest around it, which
  changes no choice, so you see what your own number does.
- **Take out the nest** leaves its options in the nest around it.
- **Add an option**, on **Alternatives**: give it a name, and an option to **start from**. The new one then has the same coefficients, rules, attributes and
  nest, and you change what differs. **Take out** removes an option from all of them.

### Undo and revert

![Four numbers changed in two models: the changed cells are outlined, and the list at the bottom has the old and new value of each with Undo](ui-edit.png)

The bar at the bottom counts what the project changes. **Show changes** lists each one, the old value and the new:

| Button | Takes back |
|---|---|
| **Undo** | one change |
| **Revert this model** | all changes of a step |
| **Revert all** | every change |
| **Bring my changes back**, or **Undo the last revert** | the revert itself |

In a project that [extends](concepts/changing-a-project.md#extending-another-project) a starter, a change is any difference from the starter, also one made by
hand. In a project that owns its files, it is any difference from what the file held before the app first wrote it, for as long as the app runs.

<details>
<summary>What a revert takes back, and what it leaves</summary>

- **Changes from before the app started, or made by hand**: a revert asks first. **Revert only what changed since** keeps them.
- **The order of the terms** does not change the utility, so it is no change.
- **The order of the steps** in a package.yaml of your own is one change, under **Run order**. **Revert the order** changes only which steps run and
  where: their settings, and the steps you added by hand, stay.
- **A step that you added** by hand under `steps:` in project.yaml is no change. What you then change of it in the app is one.
- **A step moved by hand** in the lists of a project that owns its files is listed while a move made in the app is, and goes back too.
- **Comments** on a step's lines, and right above them, go and come back with the step.
- A revert that cannot be done exactly, or that would leave a project that does not load, is refused with the reason.

</details>

## Settings and run order

```{raw} html
:file: _generated/showcase/video-app-steps.html
```

![school_location with its shadow pricing changed and its menu open; free_parking, moved before the step it needs, has a mark in the run order](ui-steps.png)

- **Settings** are the step's `with:`, and `shadow_pricing` for a step that finds shadow prices. Change a value (written as YAML: `10`, `[1, 2]`),
  empty it to take it out, or **Add a setting**. One that the extension fills in says **standard value**. A misspelt setting, or one the step does
  not take, shows under **Does not fit**.
- **Move a step**: drag it to another place in its package, or use **Move up** and **Move down** in its **⋯** menu. The steps it cannot go beside
  fade. A step that then reads a column before it is written does not fit.
- **Take out**, in the same menu, takes a step out of the run. It is then listed under the run order, with **Put back**, which also brings its
  settings back. A step that `steps:` in project.yaml adds comes back with **Undo**.

In a package of your own, the list of steps to put back also has the starter's steps that you left out, and your own models that `package.yaml` does not name.

## Which file an edit goes to

```{raw} html
:file: _generated/showcase/ui-writes.html
```

A starter's files are never written. Each edit changes only its own lines, and every other line and comment stays.

| You change | In a file of your own | Of a starter that you extend |
|---|---|---|
| a number | its row of the CSV | a row of its own in `coefficients/<model>.csv`, which `coefficients:` in project.yaml names |
| a blank cell | its row of the CSV | a copy of the CSV in your package folder |
| a term, a formula, or **Match by** | the lines of the spec | a copy of the spec in your package folder |
| an option or a nest | the lines of the spec, and its column or its `mu` row in the CSV | copies of both in your package folder |
| a setting | `with:` in `models/<step>.yaml`, or in the step's entry in `package.yaml` | the smallest change under `steps:` in project.yaml |
| how shadow prices are found | `steps:` in project.yaml | `steps:` in project.yaml |
| the place of a step | the list in `package.yaml`, inside its stage | one line of `steps:` in project.yaml: `after:`, `first_in:`, or `null` to take it out |
| [the limits of a loop](ui-run.md#the-limits-of-a-loop) | `run:` in project.yaml | a copy of `run:` in your project.yaml |

- **The CSV in `coefficients/`** has only the numbers you changed, in rows such as `coef_drivers_2,1,5.2`. The starter's later changes to all others still
  reach your project.
- **A number that project.yaml gives already**, as after [`choicegraph calibrate NAME --accept`](calibration.md#5-keep-it), changes where it stands. The
  foot of the table names each file.
- **A copy** is made by the first edit, and the starter's later changes to that file do not reach it. It goes away when a revert leaves it the same as
  the starter's.
  [`choicegraph copy STEP`](cli.md#copy) copies both files of a step from the command line.
- **A line under `steps:`** copies nothing, so the starter's later changes still arrive
  ([changing one step](concepts/changing-a-project.md#changing-one-step)). A step moved back to the starter's place loses its line. A move that would need
  the line of another step is refused, and says which step to move instead.
- **When `steps:` in project.yaml already moves steps** of a package of your own, the app writes further moves there too.

A run that is made again under its name shows what its households do now a few seconds after it has finished.

## The files stay the truth

The app keeps nothing of its own: every edit is a change to a file that you could make by hand. An edit made by hand or by an agent shows in the app
within a few seconds. A file that does not read is named with its line, and the page goes on once it reads again.

When the app stops, the page says so and its numbers can only be read. Start it again and open the new address. All it shows is also on the
[command line](cli.md), but for the maps, the day of a household and what people could choose.

## Safety

Nothing goes to the internet, unless you turn on [Streets](models/inputs.md#streets-under-the-map) on a map.

The server listens on 127.0.0.1 only, and every request carries the token in the address it prints, so other pages in your browser and other people on
your network cannot reach it. To use it on another machine, run it there and forward the port over SSH:

```console
$ ssh -L 8765:127.0.0.1:8765 big-machine choicegraph ui project --port 8765 --no-open
```

Then open the address it prints on your own machine.

| Option | Does |
|---|---|
| `--port N` | the port (default: a free one) |
| `--no-open` | print the address, but do not open a browser |
| `--flow NAME` | show another flow of `run:` (default: the first) |

```{toctree}
:hidden:

ui-run
ui-results
```
