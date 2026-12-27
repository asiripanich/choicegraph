<!-- Copied from docs/ui.md by scripts/update_skills.py. Edit that page, not this copy. -->

# The browser app

Read a model, change it, run the project, compare the results and follow one household through its day, all in the browser.
The app works on the project's own files, so you can go back and forth between it, an editor and the command line:


**[Try it in this browser](https://cg.amarin.dev/stable/demo.html)**, without installing anything: a demo with prepared results. Or
**[run a model in your browser](https://cg.amarin.dev/stable/in-your-browser.html)**: the app itself, inside a page.

The app is experimental: its screens and what they write may still change.

```console
$ choicegraph ui examples/mtc_small
choicegraph ui: /home/you/choicegraph/examples/mtc_small
open http://127.0.0.1:52817/?token=...
```

`choicegraph ui` opens the project in your browser: every step in run order on the left, and the open step on the
rest of the page.

![choicegraph ui with tour_mode_choice open: a row for each term, a column for each mode, and one term open](https://cg.amarin.dev/stable/_images/ui.png)

## Reading a model


- **One table is the model.** A row is a term of the utility, a column is an option, and a cell is the coefficient:
  blue makes the option more likely, orange less. Click a number to change it.
- **The colour is what the term does**, not the sign of the number: a coefficient that the term takes away, or that
  multiplies a cost, has the colour of its effect. It gets stronger up to the number at the end of the scale above
  the table, and stays the same beyond it. A pale cell multiplies an amount, such as minutes or dollars, so its size
  does not say how much it matters. A number that makes nothing more or less likely, such as a divisor, has no colour.
- **Click a term** to read its whole expression, with what each name in it means. **Find** keeps the rows with a word.
- **A key of the coefficients is a row of buttons** over the table (Work, School, University): the table shows the
  numbers of the one you pick.
- **A nest is one column** until you open it with ▸, and a row that holds one number for every column shows it once.
  Where the term is 0 for some options, the row says which ones its number is for. **1 of 5** under a number says that
  only one option of the closed nest has one.
- **Fits** or **Does not fit** is what [`choicegraph lint`](https://cg.amarin.dev/stable/cli.html#lint) says about the step; click it to see why. A step
  that only takes a logsum from a spec with a problem says **Reads a step that does not fit**, with a link to where to mend it.
  **Reads 14 steps, read by 7** opens the links to them.
- **2 problems found**, at the top right of every screen, lists each problem of the project once, with a link to its step.
- **The address is where you are**: the step and its tab, the Run screen, the runs you compare, or a household's choice. Back, Forward, a reload
  and a bookmark work. A step you come back to has the tab, the open term and the Find you left it with.

What the columns are depends on the model:

| Model | Columns |
|---|---|
| a choice between a few options (mode, cars owned) | the options |
| a choice of a zone | the groups the coefficients differ by, such as income or purpose |
| a schedule | the hours, in three parts: when it leaves, when it gets back, how long it is away |
| a household's joint day pattern | the options, with a tab each for a person alone, the people together, and the sixth person on |
| a table of shares | the options, after the keys a row is matched by |

![A work tour's schedule: a column for each hour, with the chance that the terms for everyone give on their own](https://cg.amarin.dev/stable/_images/ui-hours.png)

In a schedule, a term such as *for each hour before 9* has one number, and each hour is coloured by what the term adds
there: point at an hour for the sum. The bars show how likely each hour would be if only the terms that hold for everyone counted.
They leave out the terms of some travellers only, those that multiply an amount, such as a number of trips, and those that
no single hour decides, such as travel time. Where the hours of a term differ by a key, such as the tour type, the table and the
bars are those of the value you pick, and the terms that are always 0 for it stand at the end.

### Match by

A table of shares, such as `trip_purpose`, is looked up by keys. The **Match by** strip has one item for each key.
Click one to see what it is, the steps that write it, and to take its value from another column. That writes one line under
`prepare: derived:` of the model, such as `primary_purpose: tour.tour_type`.

![trip_purpose with depart_range_start open in the Match by strip](https://cg.amarin.dev/stable/_images/ui-match.png)

### Nests

**Nests** draws the tree, with each scale in its box to change. A scale of 0 or less, or above its parent's, says so.
A nest makes no difference when its scale equals its parent's, or 1 for a nest that is in no other.

![The nests of tour_mode_choice as a tree, a scale in each nest](https://cg.amarin.dev/stable/_images/ui-nests.png)

### The rest of the spec

**Availability**, **Prepared columns** and **Attributes** show those parts of the spec as written, with their lines. They are to
read: change them in the spec, and the page follows. A step that reads another step's spec for its logsums links to
it at the right of the tabs.

A step without a table, such as the trip matrices or your own Python, shows what it **reads** and **writes**, column by
column, with the step that makes each, and its **settings**.

### What a name is

Click a name in an open term, or in one of the tabs:

![Tour mode choice's ivt clicked: its definition for each mode under the term](https://cg.amarin.dev/stable/_images/ui-names.png)

| Click | You see |
|---|---|
| an attribute, `ivt` | its definition, one for each alternative that has its own |
| a constant, `c.costPerMile` | its value, and which project gives it |
| a column, `chooser.ptype` | its table, the step that writes it or its formula, what its codes mean |
| level of service, `od.SOV_TIME` | from where to where, and in which period |
| a logsum | what the step gives it, and a link to its spec |

A name inside a definition opens too, and the trail at the top (`ivt / ivot / chooser.value_of_time`) leads back.

### Plain names

*Lives alone* and *Each tour chooses how to travel* come from `words.yaml` in the extension's folder: plain words for
its steps, alternatives, codes, coefficients and columns. What a code means may differ by region, so a project's own words come
first: the `codes:` of a column in `entities.yaml`, then a `words.yaml` in a package folder of the project, then the
one of the starter it extends, and the extension's last. A name that is in none of them shows as words made from the name
(`coef_age_16_plus` as *Age 16 plus*). To name a term of your own, put a comment at the end of its line; that comes first:

```yaml
utilities:
  - p.b_rain[alt] * dest.rain_days   # Rainy days at the destination
```

The extension's words name no unit of distance, as skims may be in miles or kilometres; those of the MTC and SANDAG starters
say miles. Say yours in `packages/activitysim/words.yaml` of the project, and the panels of the Compare tab name it too:

```yaml
data:
  od.DIST: Kilometres to the zone
```

Nothing in a run reads these words.

## The graph


![the Graph tab with tour_mode_choice picked: 16 steps that feed it in blue, 7 that it feeds in orange, and a wire from each](https://cg.amarin.dev/stable/_images/ui-graph.png)

The **Graph** tab shows the whole model on one page: every step by name, a card for each stage, read down the columns in the order
they run. The colour before a step is the table that it writes.

- **Click a step**: what feeds it turns blue, what it feeds turns orange, and the panel names the columns that pass between them.
  **Open the step** goes to its page to edit it. The way back is **Show in the graph** in the step's **⋯** menu.
- **All the way** adds the steps that are linked through others: everything a change to this step can reach.
- **Click a table** above the drawing: blue steps write it, orange ones only read it.
- **!** marks a step that does not fit.

The drawing follows your files as the other screens do, and the address keeps what is picked.
[`choicegraph graph -o page.html`](https://cg.amarin.dev/stable/cli.html#the-interactive-page) saves the same drawing as a page to send to someone.

## Editing a model


![Four numbers changed in two models: the changed cells are outlined, and the list at the bottom has the old and new value of each with Undo](https://cg.amarin.dev/stable/_images/ui-edit.png)

- **Change a number**: click it, type, and press Enter to go to the one below. Leave it empty for a blank cell, or press
  Esc to leave it as it was. You can type over a number that is still being saved: the last one you entered is kept, and Esc drops only
  what you typed since. When the file got another number while you typed, yours is not written and the app says so.
- **Add a term**, or **Edit**, **Copy** or **Delete** an open one. While you type, the coefficients and columns that fit show under the box,
  and brackets are checked. A comment after the term, such as `# Big household`, becomes its name. A term that names a coefficient without a
  number has **Add it**: **Save** then writes its rows too, at 0 for each option, and **Cancel** writes nothing. The app asks before a click
  elsewhere, also in the **⋯** menu, loses a term you are writing.
- A number that several terms or models use says so, because an edit changes them all.

The bar at the bottom counts what the project changes, and so does the badge of each step. **Show changes** lists each one,
the old value and the new, with:

- **Undo** for one change,
- **Revert this model** for all of a step's,
- **Revert all** for every model's,
- **Bring my changes back** (or **Undo the last revert**), if that was not what you meant.

In a project that [extends](packages.md#extending-another-project) a starter, a change is any difference from the
starter, also one made by hand or before the app started. In
a project that owns its files, it is any difference from what the file held before the app first wrote it, for as long as the app runs.
That is so too for a step that `steps:` in project.yaml adds, with `use:`, `python:` or `model:` or by its place alone (`{after: cdap}`): that the step is there is no change, and a setting,
a move or a take out of it that you make in the app is one. So is a move that changes only the order of the lines of `steps:`,
as of two steps that both go `after: free_parking`: it is listed at the step that was moved, whoever moved the others. In a
project that owns its files, a line of `steps:` moved by hand is listed too while a move made in the app is, and goes back to where it stood. Of the steps that a
package.yaml of the project's own lists, the list has their order as one change under **Run order**, each step taken out there too, and what
a step written out there says, such as a setting, under that step. **Undo** or **Revert the order** changes only which steps run and where: a step
that runs keeps its settings, and a step you added by hand stays. A step taken out is written in
package.yaml again as it was before you changed it in the app; **Put back** keeps what you set in it. When you put a step in another stage by
hand on or beside the lines that the app moved, or anywhere in a list by stage once the app has written it, the stages and the order are listed as one change, and go back together. The order of the terms does not change the utility, so a
term deleted and typed again elsewhere is no change. **Revert this model** and **Revert all** put what the list leaves out back as well:
the term where it stood, with the comment that names it, and what you had changed in a step before you took it out. **Revert this model**
leaves the lines of other steps in project.yaml as they are.

A revert asks before it takes back what was changed by hand or before the app started. **Revert only what changed since** leaves those, and a
number that was changed before and again since goes back to what it was when the app started. A step taken out that had changed settings
before goes back with them or without. What you had already put back as the starter has it is in no list, and stays so. A revert does what it says or nothing:
one it cannot do exactly, or that would leave a project that does not load, is refused with the reason.

Each edit changes only its own lines: a term is the lines from its `- ` to the next item, a coefficient row is
one line of the CSV, and line ends and every other line, comments too, stay as they were. An edit that would not read back as
meant, a term that is two terms, a value that is not a number, or a change the project would not load with is refused with the
reason, and nothing is written. So is a change of a file that is read only. An edit shows at once, and lint checks
the project again when you pause.

### Which file an edit goes to

In a project with models of its own, as [`choicegraph new`](https://cg.amarin.dev/stable/cli.html#new) makes it, an edit changes the number, the term or the
setting in the file where it stands. In a project that [extends](packages.md#extending-another-project) a starter, the
starter's files are never written:


The first edit copies the one file it needs into the project's own package folder, at the same
place, where the run finds it first: a number copies only the CSV, a term only the spec. The foot of the
table then says **this project's own copy**, and the starter's later changes to that file no longer reach the
project. When a revert leaves the copy the same as the starter's file, the copy is taken away.
(`choicegraph copy STEP` makes both copies from the command line.)

## Settings and run order


![school_location with its shadow pricing changed and its menu open; free_parking, moved before the step it needs, has a mark in the run order](https://cg.amarin.dev/stable/_images/ui-steps.png)

- **Settings** are the step's `with:`, and `shadow_pricing` for a step that finds shadow prices. Change a value (written as YAML: `10`, `[1, 2]`),
  empty it to take it out, or **Add a setting**. As with a number, you can type over one that is still being saved. One the extension fills in says **standard value**. A setting the step does not
  take, or a misspelt one, shows under **Does not fit**, as in `choicegraph lint`.
- **Drag a step** to another place in its package, or use **Move up**, **Move down** and **Take out** in its **⋯** menu.
  A line shows where it lands, and the steps it cannot go beside fade.
  The steps the project took out are listed under the run order, each with **Put back**. A step that you took out since the app
  started comes back with the settings and the place that `steps:` in project.yaml gave it, or at the starter's place when
  that place was beside a step that is out of the run too. In a package the project owns
  these are the steps taken out since the app started, those of the starter it is a copy of, and models of your own that its list does not name.
  A step that `steps:` in project.yaml adds comes back with **Undo**, where it was.
  A step that now reads a column before it is written does not fit.

Where it writes, [in a picture](#which-file-an-edit-goes-to):

- A setting of a starter's step goes to `steps:` in project.yaml, as the smallest change that gives the value
  you asked for (the starter's file is not copied). How shadow prices are found always goes there.
- A setting of a step whose `models/<step>.yaml` the project owns is changed in that file: the lines of its
  `with:` that differ, and the comments beside them stay. The same goes for a step written out in the project's own package.yaml.
- A move or a take out in a starter's package is one line of `steps:` in project.yaml
  ([changing one step](packages.md#changing-one-step)): `after:` the step before it, `first_in:` its stage when it is
  first, or `null` to take it out. The starter's `package.yaml` is not copied, so its later changes still reach
  the project. A step moved back to where the starter has it loses its line. A line that has to apply after the others goes below them.
  A move that would need the line of another step is refused, and says which step to move instead.
- In a package.yaml the project owns (and whose steps project.yaml does not move), a move or take out edits
  that file in place: the step's name moves in its stage's list. Such moves stay inside a stage.

In both files a step's comments are those on its lines and those right above it. They go where the step's lines go: along with a move, out when
the lines go, and back with **Put back**, **Undo** and **Bring my changes back**. The app remembers those of a line that went, for as long as it runs: a step that you
move past the starter's place, where it needs no line, has them again on its next line. A comment that a blank line sets apart stays where it is, as does one right above a `- stage:` line.

## The limits of a loop


![The loop demand_supply open: its head in the run order says at most 6 passes, or under 1%, and its page has a box for each of the two limits](https://cg.amarin.dev/stable/_images/ui-loop.png)

A [demand and supply loop](loops.md) has its own page. Click the loop in the run order to open it. The loop ends at the first of
its two limits, and each has a box on that page. Type a number and press Enter. You can type over one that is still being saved.

| box | in project.yaml | what it does |
|---|---|---|
| **At most … passes** | `max_iterations: 10` | the loop never runs more passes than this |
| **Once demand moves under … %** | `until: {demand_change: 0.01}` | it ends sooner, when a pass moves less demand than this; `1` is `0.01` |

Leave the second box empty to run every pass: the file then says `until: {}`, and a comment on that line stays. A change is listed
with the others, under **Loop** and its name, with **Undo** and **Revert this loop**.

Only the number changes where it stands in `run:`. A project that runs the loop of one it
[extends](packages.md#extending-another-project) has no `run:` of its own, and a project's `run:` replaces its parent's whole. So the
first change copies the parent's `run:` into your project.yaml, and later changes to the parent's run order no longer reach it. Undo the
change, or type the parent's numbers again, while the app that copied it still runs, and the copy goes. The app edits no other part of a loop: its steps and new loops are written in
project.yaml.

## Running


![the Run screen while non_mandatory_tour_frequency runs: steps done and running, and what the run prints](https://cg.amarin.dev/stable/_images/ui-run.png)

The **Run** tab starts `choicegraph run` with a name, and a flow, scenario, memory budget and number of workers
when you give them. It shows the command it runs, the same as you would type. A run saves to `runs/NAME` like any
other, and lint's check before it starts is the same, so the button waits until every step fits. In a project with
several flows, the form starts at the one the app shows (`--flow`), and the run order and the check on this screen follow
the flow you choose.

The name offered is a free one (`base`, then `run-2`, or the scenario's), so a run you have is never replaced by
default. Type the name of a saved run to replace it: the button then asks once more, by name. The saved run is kept
beside the new one as `NAME.before` until the new one finishes, and stays when the new one fails.

### Before a run

A run needs its data on this machine, and some steps a Python package. When one is not there, the Run tab says so before you
start, with the command that brings it:

![the Run screen of a new project: its data files are missing, with the command that downloads them and a Copy button, and Start the run is greyed out](https://cg.amarin.dev/stable/_images/ui-to-get.png)

Copy the command and run it in a terminal. The note goes away by itself when the files are there, and the button works again.
The command for the files is the project's own, under [`fetch:`](inputs.md#say-where-the-files-come-from) in `project.yaml`.

### While it runs

While it runs, the run order marks each step done, running or stopped, and a table gives each step's seconds,
rows and peak memory, with the memory the run holds now. All of it comes from the run folder's
`progress.jsonl`, which every process of the run writes to, so steps that run in blocks show which blocks are in
them; the peak of such a step is that of its processes added up, as in `steps.csv`. **Stop** at the top of the run stops
it as Ctrl-C would, and its run.json says stopped. A run that goes on all the same
is asked again, and ended after 20 seconds. A run goes on if you stop the
app, and the app follows a run that is going when it opens, whether an earlier app or a shell started it. Of a run of
several seeds it shows the seed that started last, and **Stop** stops them all.

A finished run has **See the results**. One that failed says why in a red box at its top, with a link to the step it
failed in. On the right are the project's saved runs, as `choicegraph list` lists them; click one to see its results.
A [study](studies.md) made by `choicegraph study` is listed too; it opens on the [Compare](#compare) tab, as Results opens single runs.

### A calibration


**Calibrate it**, beside **Run the model**, starts a [calibration](calibration.md). You write its file and its targets first
([how to](calibration.md#1-write-the-calibration)); the app lists what it finds in `calibrations/`. The targets in these pictures are made up.

![the calibrations of a project, one picked, and what it will do: move 31 numbers of tour_mode_choice, run 31 of 45 steps, compare 27 target rows, again until every row is met](https://cg.amarin.dev/stable/_images/ui-calibrate-plan.png)

**Before it starts**, pick one to see what it will do, in three boxes: the numbers it may **move**, the steps it then **runs** again
(marked in the run order), and the target rows it **compares** with. Open a line under them for each target with its sample, how far
each number may move, and the warnings about targets that rest on few observations. When something in the file is wrong, it says what, and the
button waits. For a quick try, type a number of households.
Targets [from a survey](calibration.md#targets-from-a-survey) show as they were worked out last. They are worked out as you pick the calibration when there are none yet, or when their summary has other columns since.

![a calibration while it runs: a bar for each pass, with 16, 24 and 25 of 27 target rows met, and pass 4 running](https://cg.amarin.dev/stable/_images/ui-calibrate.png)

**While it runs**, each pass has a bar with how many target rows it met. The pass that it keeps at the end is marked. **See the report**
opens [its report](#the-report-of-a-calibration) once it is done. Your project does not change until you accept the result, with the command that the report shows.

![a stopped calibration: its two passes, the last result put back, and a button that carries on from pass 2](https://cg.amarin.dev/stable/_images/ui-calibrate-stopped.png)

**When it stopped**, by **Stop** or a failure, the last result is back as it was, and the passes are kept: **Carry on from pass 2** goes on
from there ([`--resume`](calibration.md#carry-on-a-calibration-that-stopped)). One that used up its passes can have more in the same way.
If its targets changed since, the box says so, and it starts over from the best numbers so far. The app offers this for a calibration
saved under its own name; for one with another name, use the command line.

A finished calibration is a run and a scenario of its name, so the Compare tab puts it beside other runs. **Calibrate again**, on its results, comes back here.
A calibration started from a shell shows here too.

After `choicegraph calibrate NAME --accept`, a model shows its calibrated numbers. In a project that extends a starter they
are rows of `coefficients/<model>.csv`, which `coefficients:` in project.yaml names. The app does not change the numbers of such a model
yet, nor of one that `coefficients:` gives values itself: a line over the table says which file to edit.

## Results

![a saved run: how long it took, what an edit since would recompute, and its summaries](https://cg.amarin.dev/stable/_images/ui-results.png)

The **Results** tab opens a saved run, `base` until you click another in the list: its summaries as tables, its time per
step, and which steps an edit made since would recompute (what [`choicegraph status`](https://cg.amarin.dev/stable/cli.html) says), each a link to the
step. A run that failed or was stopped opens too, with the message and the steps it got through. One that is still going
has the steps so far, and its summaries once it has ended. A run of several seeds (`--seeds`) is listed with a run for each seed.
**Compare with** on an open run puts it beside others on the next tab: a scenario beside the project as it is, and
any other run as the base.

### The report of a calibration


![the report of a calibration: 24 of 27 target rows met, 16 before, the three that are still off, the command that keeps the new numbers, and every row before and after beside its target](https://cg.amarin.dev/stable/_images/ui-calibration.png)

A run that [`choicegraph calibrate`](calibration.md) made opens on its report, and the list of runs says how many target rows each
one met. The targets in these pictures are made up.

- **The answer first**: how many rows are met, the rows still off, by how much, and why the calibration ended.
- **What to do next**: a calibration does not change your project. The box says where the new numbers are, with a link that
  compares them with the base, and the command that makes them the project's own.
- **Before and after**: a line for each target row, from where it was (hollow) to where it is (filled). The green band is the
  tolerance. In a target of more than 12 rows, those that were met all along are folded.
- **How sure each target is**: **sample** is how many observations the row itself has, such as the 7 tours by taxi of the 2,124 in a survey;
  hold the mouse over it for the whole. Yellow marks a
  target that [few observations](calibration.md#how-sure-is-a-target) make unsure, and a frame one that rests on far too few.

Click a row to see which changes moved it, by about how much, and what its sample did to its tolerance. When nothing that the calibration may change moves a row that is
still off, it says so:

![one row opened: from 3.1% to 0.9% against a target of 1.2%, a target that rests on 2 of 190 observations, which makes the tolerance wider, and the shifts that moved it, each with a bar](https://cg.amarin.dev/stable/_images/ui-calibration-row.png)

**What it changed** lists each shift, a number added to a group of coefficients. Click one for its coefficients before and after,
with a link to the model. **could be off** says [how far the shift could go](calibration.md#does-anything-hold-this-shift) before the targets showed it. A shift that
hardly any target holds, or that rests on few observations, is named under the table:

![the shifts of the calibration as bars, one opened to its two coefficients, before and after](https://cg.amarin.dev/stable/_images/ui-calibration-changed.png)

Below are the targets that were only reported, the watched summaries, and the passes. **Summaries and steps** has the rest of the run,
as for any other.

## Compare


![a scenario beside its base for poorer households of two counties: the runs and the decisions on the left, what is counted at each level, and the headline figures](https://cg.amarin.dev/stable/_images/ui-compare.png)

The **Compare** tab puts saved runs beside a base, for everyone or for one part of the population. Each run that you
tick on the left gets a colour, which it keeps on every chart. From the fifth run on, the colours come again with
squares in place of dots. A [study](studies.md)'s own run of the project as it is can be the base too.

**Who and what to count** has a box for each level: households, people, tours and trips. A filter keeps the rows
you ask for on its own level and what belongs to them on the levels after it, never what they belong to: a filter on
trips leaves the households whole. **+ Filter** opens the columns of that table: from the inputs, of the areas (the
columns of a zone, such as the county a household lives in), and those that a model made, where each run uses its own. **Show more** also lists the ones a person seldom needs. Tick
values, give a from and a to, or write the expression yourself, as in the `where:` of a summary:

![the filter on the counties that households live in: a tick for each county, with how many households live there](https://cg.amarin.dev/stable/_images/ui-compare-filter.png)

**Save as segment** gives the filters a [name](segments.md). It shows the lines it adds to `segments.yaml`, and writes them when you press
**Save segment**. A named segment also works on the command line: the line under the title prints the same numbers
with `choicegraph compare`, and **Save these tables** writes the tables that the command writes. A study
can show everyone, and the segments that were saved before its runs.

Below stand the headline figures and a panel for each decision, in run order or the biggest change first, and for each
summary of the project. Those with a row for each zone are folded at the end.

![the decisions with the biggest clear changes first, each by its nests: a dot for each run beside a line at zero, with its range over seeds or over the runs of a study](https://cg.amarin.dev/stable/_images/ui-compare-panels.png)

- **Change** draws a dot for each run: how far a share moved, in percentage points, or a count, in percent. With several
  seeds a line shows the range. A filled dot is a change whose range leaves out zero, and a hollow dot could be chance, as
  every change of a single run could. With a 95% range, about 1 change in 20 looks clear by chance.
- **Values** draws the base and each run as bars, with a dark line for the range of the value, and **Table** gives the numbers.
- **Open**, or a click in the list of decisions, shows one decision at full width with all its options and numbers.
- A model with nests shows the nests first. A long list shows the rows that changed most.
- Changes of fewer than 500 rows are faded, in the headline figures too, and a panel says so when a filter does not narrow it.

### How sure the numbers are


Tick a [study](studies.md), or several. **What is uncertain** says what each one takes as unsure, and how far its runs went from the
project's own value. Read it before the ranges: a study that varies less has narrower ranges, and is no surer for it.

![two studies side by side: one varies the cost of driving, the fares and the weight of travel time, the other only the cost of driving](https://cg.amarin.dev/stable/_images/ui-compare-uncertain.png)

In the panels, the line of a study is how far the uncertain inputs move a number, and under the
range stands the input that moves it most. The line says nothing about chance, as all runs of a study have the same households and
the same random draws. A filled dot goes the same way in every draw (in nearly every one, where there are 20 or more), and a
hollow one up in some and down in others.

![tour_mode_choice, open, with two studies: the range of the project as it is and of free transit in each, and the input that moves each mode most](https://cg.amarin.dev/stable/_images/ui-compare-study.png)

Click a row of an open decision to see **every run** behind it, a dot for each draw of a study or each seed. The shade is the range,
and the upright line the number in the table. **What moves it** has a bar for each input of a study: how far the
result goes when that input goes from low to high, and its share of the ups and downs. In a scenario both are of its change, and under
**Values** of its value.

![the transit row, open: a dot for each draw of two studies, with and without free transit, and bars for the inputs that move it](https://cg.amarin.dev/stable/_images/ui-compare-runs.png)

A run of other households or another seed than the base is not shown until you press **Compare anyway**, and then a warning stays.
What no filter reaches (roads, transit, the trips in the matrices, time and memory) is at the foot of the page, for
everyone. A run that is made again under its name shows its new numbers here a few seconds after it has finished.
The page's address holds all you picked, so a reload and the back button show the same, and so does a
copy of the address while this app runs. Its token is new at each start.

### What people could choose


Few people take the bus. Is there none for them, or do they prefer something else? The switch **What they could choose**, at the top of
the Compare tab, puts the two side by side. The light bar is how many an option was **available** to, by the rules of the model, and the
dark bar on it is how many **chose** it.

![tour_mode_choice by the kind of person: for each mode, a light bar for the tours it was available to and a dark one for those that chose it, for everyone and for each group](https://cg.amarin.dev/stable/_images/ui-could.png)

- **A short light bar** means that the option was not there for most of them. Look at its `availability:` in the model, or at the times
  and distances it reads.
- **A long light bar with a short dark one** means that they could, and chose something else. Look at the coefficients.
- **Chosen when available**, the last column, is the share of those with the option who took it.

**Count an option when it** has a stricter way to look. An option can be available and still so slow or dear that next to nobody would
take it. **Had a 5% chance or more** counts only the options that the model itself gave a real chance:

![the same tours, with only the options counted that had a 5% chance or more: the light bars of cycling and transit are much shorter](https://cg.amarin.dev/stable/_images/ui-could-likely.png)

**Group by** splits the choosers by any column of their own table, or of their person or household. It starts with the column whose groups differ
most in what they could choose. Many numbers, such as ages, fall into five groups of about the same size. The filters of **Who
and what to count** work here too. With several runs ticked, buttons above the table pick the run.

Pick another decision on the left. A decision with nests shows the nests first, and one that picks hours shows the hour it
starts. Choices of a zone are grey, as every zone has its own answer there: follow them for one household on the [Households](#households) tab.
A decision with more than 64 options says so instead of a table.

A run keeps what was chosen, not what else there was. So the app works the options out again from the run's own tables, skims and
coefficients. That takes a few seconds for each decision. In a run of more than 100,000 households it reads 100,000 of them, evenly picked, and says so.
If a later step changed what a choice had read, such as the hours a person has left, a line under the table counts the choices that
no longer fit. A fractional run, and one saved without its tables, can't be shown here.

## Households

![The day of a household of four: a map with a line for each trip, a timeline with a row for each person, and a panel that says what each of them does at 7:27 and which choices of the day were the least likely](https://cg.amarin.dev/stable/_images/ui-household.png)

The **Households** tab follows one household of a saved run through its day, and says why each of its people goes where they go. Look
at a few before you trust the totals of a run, when you look for a fault in a model, or when you explain a result to someone who is
no modeller. All these people are simulated.


There is nothing to switch on: the tab reads the tables of the run and its [choice log](https://cg.amarin.dev/stable/concepts/choice-log.html).
[The demo](https://cg.amarin.dev/stable/demo.html) has nine households to click through. The family in these pictures lives in The Gap, a suburb in the west of
Brisbane. It is from an earlier run of [our example](https://cg.amarin.dev/stable/brisbane.html), so yours has other people.

- **The map** has a line for each trip in the colour of the person who makes it, and a label at each place for what they do there.
- **The timeline** has a row for each person. A dark block is a trip and a pale one a stay, and an upright line joins those who
  go out together. **Play the day** moves everybody through it, and you can drag the time yourself.
- **The panel** says what each person does at that time, which choices of the day were the least likely, and what the household
  chose together.
- **Click a person** to see their day alone, and a place or a trip to see why it was chosen.

**The minutes and the lines are only drawn.** A run knows the zones of each trip and the hour in which it begins, and nothing
finer. The page puts the trips of a person one after the other inside their hours, by how long each one takes. The
lines are straight, as the run does not say which streets a trip takes.

**2 cars out, owns 1.** The last row counts the household's cars that are away from home, in orange where there are more than it owns.
Here the man drives to work, and the woman takes a car too. That is how such models work, and no mistake of the page: each person
chooses how to travel without asking who else has the car. The row counts only the trips that take a car of the household for
certain, as when someone drives alone or a family goes out together by car. A person who shares a car on a trip of their own may ride
with a friend.

### One person

![The boy's day: his way to school on the map, a row each for when, where and how, and his 11 choices in the order they were made](https://cg.amarin.dev/stable/_images/ui-household-person.png)

The timeline of one person has a row each for **when**, **where** and **how**. The panel lists all the choices of this person in the
order in which the run made them, each with its chance.

An orange diamond marks a choice in the least likely 1% of its kind. This boy has one: he goes to school in Bundamba, 24 km from home.
Is something wrong with the model? Click the choice to find out.

### One choice

![Where the boy goes to school: the map with the chance of every zone, dark around his home, and the school far outside of it; the panel with the zone he took and the likeliest others](https://cg.amarin.dev/stable/_images/ui-household-choice.png)

- **The box at the top** says how likely the choice was. Of 2,121 zones 784 were likelier than Bundamba, and its chance was less than
  0.01%. A run does not weigh every zone for each choice: it [samples some](https://cg.amarin.dev/stable/models/spec.html#sampling-alternatives), here 31, and
  chooses among these. There the chance was 0.88%, still lower than for 99.2% of all choices of a school in this run.
- **What was available** lists the likeliest zones, and on the map a darker zone has a higher chance. The buttons over the map show
  every zone, the sampled zones, or what the others who live in the same zone chose; point at one to read which it is. Click a zone, on the map or in the list, to
  set it beside the one that was taken.

![Why Bundamba and not South Brisbane: a bar for each part of the utility and one for the random draw, then what would have changed the choice, and small maps of what the chance is made of, with distance on the large map](https://cg.amarin.dev/stable/_images/ui-household-why.png)

- **Why this and not** another one: each bar is a part of the utility, and how far it speaks for one side. Distance speaks for South
  Brisbane, and the random draw for Bundamba. The draw stands for all that the model does not know about the boy, and without it South
  Brisbane would have been ahead. So this is no fault of the model, which speaks against such a long way: the boy had a rare draw. The
  sample correction makes up for zones that the run looks at more often than others.
- **What would have changed it** says how much more or less one part must count for another choice. If distance counted 10% more, the
  boy would go to school in Taringa.
- **What the chance is made of** has a small map for each part, and at the end the chance that they give together. Click one
  to see it on the large map, as distance is here.

Every other choice opens in the same way. For one of **when** there is a table of hours, with the hour to leave down the side and
the hour to come back across. For one of **how**, or of how many cars to own, there is a bar for each option, and small maps show what the
model knows of the place of home, such as how much there is in reach by car. Where a later step of the run changed what was
chosen, as when a parent leaves at another hour to take a child to school, the panel says what it became.

### Find a household

![The list of households, the least likely choices first: each row has the people, the place they live in, the choice it is listed for with its chance, the trips and the cars](https://cg.amarin.dev/stable/_images/ui-household-find.png)

**Find a household** takes a number, or a part of the name of the place they live in, and Enter opens the first one it finds. The
arrows at the top left step through the list, which has three orders:

- **Least likely**: the household with the least likely choice of each kind, then the one with the second of each, and so on.
- **Most trips**, and **Number**.

**Rare means rare for its kind.** A chance of 3% is a high one for a zone out of two thousand, and a low one for one car or two. So a choice
is set beside all others that the same model made in the run. One choice in 100 is always among the least likely 1%, so a
single one says little. When many of one kind look odd in the same way, look at that model.

### Keys

Tab goes to everything that you can click, with a way past the timeline to the panel, and to these:

| On | Keys |
| --- | --- |
| the time | left and right arrow for five minutes, Page Up and Page Down for an hour, Home and End for the ends of the day |
| the map | the arrows move it, `+` and `-` zoom, and `0` goes back to the whole day |
| a list of what was available | the arrows, Page Up and Page Down for ten rows, Home and End, and Enter to set a row beside what was taken |
| the table of hours | the arrows |

### What a project can tell the page

The page needs none of these, and says more with them:

| Where | What it says | Without it |
| --- | --- | --- |
| `map:` in `project.yaml` | the [shapes of the zones](inputs.md#the-shapes-of-the-zones) | each zone is a dot, at its `x` and `y` or `lon` and `lat` in the zones table. With neither there is no map, and the page says what to add |
| a column of text among the `attrs:` of the zones table | the name of each place; the first such column counts | *zone 614* |
| `asks:` in a [`words.yaml`](#plain-names) | what a step decides, such as *Where to go to school* | the [plain name](#plain-names) of the step |
| `labels:` in a model | the [parts of its utility](https://cg.amarin.dev/stable/models/spec.html#labels), for the bars and the small maps | a part for each coefficient, with its plain name |
| `minutes`, a derived column of the trips | how long each trip takes | every trip is drawn ten minutes long |
| `uses_car`, a derived column of the trips | whether a trip takes a car of the household for certain | no row for the cars |
| `clock`, a derived column of the trips | the hour at which a period begins, where the periods are not hours | no times and no timeline: the trips are a list |

The steps of ActivitySim have their words already. For a step of your own, say what it decides in `packages/activitysim/words.yaml`:

```yaml
asks:
  bike_parking: Where to leave the bike
```

The three columns stand in `packages/activitysim/entities.yaml`, and no model reads them:

```yaml
entities:
  trips:
    key: trip_id
    derived:
      # by car in the middle of the day
      minutes: skim('SOV_TIME', 'MD', origin, destination)
      uses_car: trip_mode in ['DRIVEALONEFREE', 'DRIVEALONEPAY']
      # half hours, the first of them at 3 in the morning
      clock: 3 + (depart - 1) / 2
```

The MTC starter has `minutes` and `uses_car`, the SANDAG starter has `uses_car` and `clock`, and a project that extends one has them too.

A change of `map:` or `asks:` shows at once, also for the runs that you have. The others are read from the run's own copy of the
project, so run it again after you change one.

### What a run must have

The tab lists the runs that kept their tables, as every run does without `save: {state: false}`. It needs the [skims](inputs.md) as well to say
why, and shows the day without them. A run with `--mode fractional` has no single day to show. With `method: monte_carlo`, as in the MTC and
SANDAG starters, a run draws one random number for each choice and not one for each option: then there is no bar for
the random draw, and nothing on what would have changed the choice. The demo has `method: eet`, and shows both.

## The files stay the truth

The app keeps nothing of its own: every edit is a change to a file you could make by hand. It reads `project.yaml`, the packages and the specs, and reads them again when
one changes, so an edit made by hand or by an agent shows within a few seconds. A file that does not read, halfway
through an edit by hand, is named with its line, and the page goes on once it reads again. When the app itself stops, the
page says so and its numbers can only be read, until you start it again and open the new address. All it shows, but for the
maps and the day of a household, is also on the command line: `lint`, `graph`, `spec show`, `coefficients`, `run`, `status`, `compare` and `explain`.

## Safety

The server listens on 127.0.0.1 only, and every request carries the token in the address it prints, so other
pages in your browser and other people on your network cannot reach it. To use it on another machine, run it
there and forward the port over SSH:

```console
$ ssh -L 8765:127.0.0.1:8765 big-machine choicegraph ui project --port 8765 --no-open
```

then open the address it prints on your own machine.

| option | does |
|---|---|
| `--port N` | the port (default: a free one) |
| `--no-open` | print the address, but do not open a browser |
| `--flow NAME` | show another flow of `run:` (default: the first) |
