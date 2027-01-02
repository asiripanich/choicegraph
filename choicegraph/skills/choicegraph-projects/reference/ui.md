<!-- Copied from docs/ui.md by scripts/update_skills.py. Edit that page, not this copy. -->

# The app

**`choicegraph ui` opens a project in your browser, where you read its models, change them, run it and compare the results.**

**Coming from ActivitySim:** a model looks like its spec CSV, but each cell shows the coefficient's value and not its name.

**[Try it in your browser](https://cg.amarin.dev/stable/in-your-browser.html)**, with nothing to install.


## Open it

```console
$ choicegraph ui examples/mtc/loop
choicegraph ui: /home/you/choicegraph/examples/mtc/loop
open http://127.0.0.1:52817/?token=...
```

In a folder without a project, it opens on [a page that opens or makes one](ui-start.md).

![choicegraph ui with tour_mode_choice open: a row for each term, a column for each mode, and one term open](https://cg.amarin.dev/stable/_images/ui.png)

| Tab | What it is for |
|---|---|
| **Project** | [the settings that hold for every run](ui-project.md): your data files, the constants, how it runs, what a run keeps, this computer, and the files themselves |
| **Models** | [read](#reading-a-model) and [change](#editing-a-model) a model, its [settings and the run order](#settings-and-run-order) |
| **Scenarios** | [every scenario side by side](https://cg.amarin.dev/stable/ui-scenarios.html): what each changes, in a sheet that you type in, your [studies](https://cg.amarin.dev/stable/ui-studies.html), and [finding a value](https://cg.amarin.dev/stable/find-a-value.html) |
| **Run** | the whole model as [a graph](ui-run.md#the-graph): [start runs or a calibration](ui-run.md), [fit a model to a survey](https://cg.amarin.dev/stable/ui-estimate.html), and see the time of each step on it |
| **Results** | [one saved run, or several side by side](ui-results.md#results), [where they differ](ui-map.md), [what people could choose](ui-results.md#what-people-could-choose), [summaries of your own](https://cg.amarin.dev/stable/ui-summaries.html), and the [report of a calibration](ui-results.md#the-report-of-a-calibration) |
| **Explain** | [the day of one household](ui-results.md#explain), and [a whole model](ui-whole-model.md): why people chose what they did |

**Not sure what to press?** Click [**? Help**](https://cg.amarin.dev/stable/ui-help.html), or press `?`. Dark at night? [Pick a look](https://cg.amarin.dev/stable/ui-look.html). A chart too small? [Open it large, or save it](ui-pictures.md).

On other pages:


**Set up and run**: [project settings](ui-project.md), [scenarios side by side](https://cg.amarin.dev/stable/ui-scenarios.html), [studies](https://cg.amarin.dev/stable/ui-studies.html), [a run or a calibration](ui-run.md), [an estimation](https://cg.amarin.dev/stable/ui-estimate.html).


<span id="compare"></span><span id="what-people-could-choose"></span>**Read the results**: [runs and households](ui-results.md), [where a scenario changes something, on a map](ui-map.md), [who gains, in dollars](https://cg.amarin.dev/stable/who-gains.html),
[what the roads and the transit lines carry](ui-roads.md), [your own summaries and groups](https://cg.amarin.dev/stable/ui-summaries.html).

## Reading a model


Pick a step on the left. One table is its model:

- **A row** is a term of the utility, **a column** is an alternative, and **a cell** is the coefficient. Blue makes the alternative more likely, orange less.
- **The colour is what the term does**, not the sign of the coefficient. It gets stronger up to the end of the scale below the table. A pale cell
  multiplies an amount, such as minutes or dollars, so its size does not say how much it matters. A coefficient that makes nothing more or
  less likely, such as a divisor, has no colour.
- **The formula is under the name of its term.** Each name in it is a pill in plain words, with a colour for whose data it is. The switch
  beside **Term** shows the **Names** of the files instead, or the **YAML**.
- **A dotted name** is worked out by the model. Point at it, or tap it, for its formula. **Find** keeps the rows with a word.
- **The violet button over the table** is the segment that you see, such as Purpose: Work. Its row has the others.
- **A nest is one column** until you open it with ▸. **1 of 5** under a coefficient says that only one alternative of the closed nest has one.
  A row with one coefficient for every column shows it once, and says so when it is only for some.
- **No problems** or **2 problems** is what [`choicegraph check`](https://cg.amarin.dev/stable/cli.html#check) says about the step. Click it to see why. **No problems found** or **3 problems found**, at the top
  right, is about the whole project. A phone shows it only when there are problems. **Reads a step with a problem** links to the spec to mend.
- **Reads 14 steps, read by 7** links to them.
- **The address is where you are**, so Back, a reload and a bookmark work.

The columns depend on the model:

| Model | Columns |
|---|---|
| a choice between a few alternatives (mode, cars owned) | the alternatives |
| a choice of a zone | the groups the coefficients differ by, such as income or purpose |
| a schedule | the hours or [half hours](ui-results.md#what-a-project-can-tell-the-page), in three parts: when it leaves, when it gets back, how long it is away |
| a household's joint day pattern | the alternatives, with a tab each for a person alone, the people together, and the sixth person on |
| a table of shares | the alternatives, after the keys a row is matched by |

A step without a table, such as the trip matrices or your own Python, shows the columns it **reads** and **writes**, and its **settings**.

### Schedules

![A work tour's schedule: a column for each hour, with the probability that the terms for everyone give on their own](https://cg.amarin.dev/stable/_images/ui-hours.png)

A term such as *for each hour before 9* has one coefficient, and each hour is coloured by what the term adds there. Point at an hour for the sum.
The bars show how likely each hour would be from the terms that hold for everyone alone. Where the hours of a term differ by a key, such as the tour
type, you see those of the value you pick.

### Match by

A table of shares, such as `trip_purpose`, is looked up by keys. The **Match by** strip has one item for each. Click one to see what it is and
which steps write it, or to take its value from another column. That writes one line under `prepare: derived:` of the model, such as
`primary_purpose: tour.tour_type`.

![trip_purpose with depart_range_start open in the Match by strip](https://cg.amarin.dev/stable/_images/ui-match.png)

### Nests

**Nests** draws the tree, with the scale of each nest in its box. A scale of 0 or less, or above its parent's, says so.
A nest makes no difference when its scale equals its parent's, or 1 for a nest that is in no other. Alternatives [move between nests](ui-model.md#alternatives-and-nests) here.

![The nests of tour_mode_choice as a tree, a scale in each nest](https://cg.amarin.dev/stable/_images/ui-nests.png)

### The rest of the spec

**Availability** says when each alternative can be chosen, **Prepared columns** and **Attributes** list the values made for the terms, and **Alternatives**
the alternatives and their groups. [All can be changed](ui-model.md) where they stand. A step that takes its logsums from another step's spec links to it at the right of the tabs.

### What a name is

Click a name under an open term, or in a formula of the tabs. A name inside its definition opens too, and the trail at the top leads back.

![Tour mode choice's ivt clicked: its definition for each mode under the term](https://cg.amarin.dev/stable/_images/ui-names.png)

| Click | You see |
|---|---|
| an attribute, `ivt` | its definition, one for each alternative that has its own |
| a constant, `c.costPerMile` | its value, and which project gives it |
| a column, `chooser.ptype` | its table, the step that writes it or its formula, what its codes mean |
| level of service, `od.SOV_TIME` | from where to where, and in which period |
| a logsum | what the step gives it, and a link to its spec |

### Plain names

*Lives alone* and *Each tour chooses how to travel* are plain words for names in the files. The name that you give a term is a comment in its line:

```yaml
utilities:
  - p.b_rain[alt] * dest.rain_days   # Rainy days at the destination
```

The others come from a `words.yaml` in the extension's folder. A name without words is shown as words made from it: `coef_age_16_plus` as *Age 16
plus*. Nothing in a run reads these words.

<details>
<summary>Change these words, what may be typed for a table, or the unit of distance</summary>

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

`pills:` has the word or two that a name shows in inside a formula, and `whose:` what one row of a table is called there, a short form that may be typed for it, and
its picture (`house`, `person`, `route`, `arrow`, `car`, `pin`, `pins`, `clock` or `table`):

```yaml
pills:
  num_workers: workers            # a column by its name, or households.num_workers for that table alone
  od.DIST: kilometres to the zone
whose:
  households: {word: household, short: hh, icon: house}
```

</details>

## On a phone

The list at the left folds into a bar: **Steps** on Models, **Runs and choice models** on Results. Tap it to open the list.

![Three phone screens: a model, its steps opened, and Results](https://cg.amarin.dev/stable/_images/ui-phone.png)

## Editing a model


- **Change a coefficient**: click it, type, and press Enter to go to the one below. Empty makes a blank cell, and Esc leaves it as it was.
- **Change many**: [drag over them](ui-model.md#change-many-coefficients-at-once) to multiply, fill or paste.
- **Change a formula**: click it and [type](ui-model.md#write-a-formula), with a list of what fits. **Add a term** is under the table.
- **Move, copy or switch off a term**: [click its name](ui-model.md#move-copy-and-switch-off-terms), or drag it.
- **Rules, attributes, alternatives and nests** have [their own page](ui-model.md).
- A coefficient that several terms or models use says so, because an edit changes them all.

An edit is saved at once, and `check` checks the project again when you pause. An edit that the project would not load with, that does not read
back as meant, or that is of a read-only file is refused with the reason, and nothing is written.

### Undo and revert

![Four coefficients changed in two models: the changed cells are outlined, and the list at the bottom has the old and new value of each with Undo](https://cg.amarin.dev/stable/_images/ui-edit.png)

The bar at the bottom counts what the project changes. **Show changes** lists each one, the old value and the new:

| Button | Takes back |
|---|---|
| **Undo**, in the bar | your last edit of this page, whole. **Redo** makes it again |
| **Undo**, beside a change | that one |
| **Revert this model** | all changes of a step |
| **Revert all** | every change |
| **Bring my changes back**, or **Undo the last revert** | the revert itself |

In a project that [extends](changing-a-project.md#extending-another-project) a starter, a change is any difference from the starter, also one made by
hand. In a project that owns its files, it is any difference from what the file held before the app first wrote it, for as long as the app runs.

<details>
<summary>What a revert takes back, and what it leaves</summary>

- **Changes from before the app started, or made by hand**: a revert asks first. **Revert only what changed since** keeps them.
- **The order of the terms** does not change the utility, so it is no change. **Undo** takes a move back, and so does **Revert all**.
- **The order of the steps** in a package.yaml of your own is one change, under **Run order**. **Revert the order** changes only which steps run and
  where: their settings, and the steps you added by hand, stay.
- **A step that you added** by hand under `steps:` in project.yaml is no change. What you then change of it in the app is one.
- **A step moved by hand** in the lists of a project that owns its files is listed while a move made in the app is, and goes back too.
- **Comments** on a step's lines, and right above them, go and come back with the step.
- A revert that cannot be done exactly, or that would leave a project that does not load, is refused with the reason.

</details>

## Settings and run order

![school_location with its shadow pricing changed and its menu open; free_parking, moved before the step it needs, has a mark in the run order](https://cg.amarin.dev/stable/_images/ui-steps.png)

- **Settings** has a row for each thing the step can be told, with what it does and where its value comes from ([Settings of a step](ui-model.md#settings-of-a-step)).
- **Move a step**: drag it to another place in its package, or use **Move up** and **Move down** in its **⋯** menu. The steps it cannot go beside
  fade. A step that then reads a column before it is written has a problem.
- **Move whole stages, or change a loop**: press **Arrange** ([The order of the run](ui-model.md#the-order-of-the-run)). **Add a step** [puts in one more](ui-model.md#add-a-step).
- **Take out**, in the same menu, takes a step out of the run. It is then listed under the run order, with **Put back**, which also brings its
  settings back. A step that `steps:` in project.yaml adds comes back with **Undo**.

**Put back** is there after a restart too. A step that was never in your run, or that you took out by hand, is under **Add a step**.

## Which file an edit goes to


A starter's files are never written. Each edit changes only its own lines, and every other line and comment stays.

| You change | In a file of your own | Of a starter that you extend |
|---|---|---|
| a coefficient | its row of the CSV | a row of its own in `coefficients/<model>.csv`, which `coefficients:` in project.yaml names |
| a blank cell | its row of the CSV | a copy of the CSV in your package folder |
| a term, a formula, or **Match by** | the lines of the spec | a copy of the spec in your package folder |
| an alternative or a nest | the lines of the spec, and its column or its `mu` row in the CSV | copies of both in your package folder |
| a setting of the model, such as its sample | the lines of the spec | a copy of the spec in your package folder |
| a setting of the step | `models/<step>.yaml`, or the step's entry in `package.yaml` | the smallest change under `steps:` in project.yaml |
| how shadow prices are found | `steps:` in project.yaml | `steps:` in project.yaml |
| the place of a step | the list in `package.yaml`, inside its stage | one line of `steps:` in project.yaml: `after:`, `first_in:`, or `null` to take it out |
| [the order of the run](ui-model.md#the-order-of-the-run), its loops and their [limits](ui-run.md#the-limits-of-a-loop), a flow | `run:` in project.yaml | a copy of `run:` in your project.yaml |
| [a constant](ui-project.md#constants-and-options) | its line in constants.yaml | a line in your constants.yaml |
| [how it runs, or what a run keeps](ui-project.md) | its key in project.yaml | its key in your project.yaml |
| [this computer only](ui-project.md#this-computer-only) | local.yaml, which Git leaves out | the same |

- **The CSV in `coefficients/`** has only the coefficients you changed, in rows such as `coef_drivers_2,1,5.2`. The starter's later changes to all others still
  reach your project.
- **A coefficient that project.yaml gives already**, as after [`choicegraph calibrate NAME --accept`](https://cg.amarin.dev/stable/calibration.html#5-keep-it), changes where it stands. The
  foot of the table names each file.
- **A copy** is made by the first edit, and the starter's later changes to that file do not reach it. It goes away when a revert leaves it the same as
  the starter's.
  [`choicegraph copy STEP`](https://cg.amarin.dev/stable/cli.html#copy) copies both files of a step from the command line.
- **A line under `steps:`** copies nothing, so the starter's later changes still arrive
  ([changing one step](changing-a-project.md#changing-one-step)). A step moved back to the starter's place loses its line. A move that would need
  the line of another step is refused, and says which step to move instead.
- **When `steps:` in project.yaml already moves steps** of a package of your own, the app writes further moves there too.

## The files stay the truth

Every edit is a change to a file that you could make by hand, and one made by hand or by an agent shows in the app within a few seconds. A file that does not read is named with its line, and can be mended on [Settings files](ui-project.md#settings-files).

When the app stops, start it again and open the new address. Everything is also on the
[command line](https://cg.amarin.dev/stable/cli.html), but for the maps, the day of a household and what people could choose.

## Safety

The app sends nothing of your model to the internet; an AI assistant that you connect sends [what it reads](https://cg.amarin.dev/stable/ai-chat.html#what-the-ai-sees). A map asks openfreemap.org for the place that it shows, unless you pick **None** under [**Base map**](https://cg.amarin.dev/stable/ui-base-map.html#what-is-sent).

The server listens on 127.0.0.1 only, and every request carries the token in the address it prints, so other pages in your browser and other people on
your network cannot reach it. To use it on another machine, run it there and forward the port over SSH:

```console
$ ssh -L 8765:127.0.0.1:8765 big-machine choicegraph ui project --port 8765 --no-open
```

<details>
<summary>Options of the command</summary>

| Option | Does |
|---|---|
| `--port N` | the port (default: a free one) |
| `--no-open` | print the address, but do not open a browser |
| `--mcp` | let AI assistants on this computer use the project while the app runs, and open the page [that connects one](https://cg.amarin.dev/stable/ai-chat.html#connect-it) |
| `--flow NAME` | show another flow of `run:` (default: the first) |

</details>

