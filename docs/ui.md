# The browser app

Read a model, change it, run the project and compare the results, all in the browser. The app works on the
project's own files, so you can go back and forth between it, an editor and the command line:

```{raw} html
:file: _generated/showcase/ui-flow.html
```

The app is experimental: its screens and what they write may still change.

```console
$ choicegraph ui examples/mtc_small
choicegraph ui: /home/you/choicegraph/examples/mtc_small
open http://127.0.0.1:52817/?token=...
```

`choicegraph ui` opens the project in your browser: every step in run order on the left, and the open step on the
rest of the page.

![choicegraph ui with tour_mode_choice open: a row for each term, a column for each mode, and one term open](ui.png)

## Reading a model

- **One table is the model.** A row is a term of the utility, a column is an option, and a cell is the coefficient:
  blue makes the option more likely, orange less. Click a number to change it.
- **Click a term** to read its whole expression, with what each name in it means. **Find** keeps the rows with a word.
- **A key of the coefficients is a row of buttons** over the table (Work, School, University): the table shows the
  numbers of the one you pick.
- **A nest is one column** until you open it with ▸, and a row that holds one number for every column shows it once.
- **Fits** or **Does not fit** is what [`choicegraph lint`](cli.md#lint) says about the step; click it to see why.
  **Reads 14 steps, read by 7** opens the links to them.

What the columns are depends on the model:

| Model | Columns |
|---|---|
| a choice between a few options (mode, cars owned) | the options |
| a choice of a zone | the groups the coefficients differ by, such as income or purpose |
| a schedule | the hours, in three parts: when it leaves, when it gets back, how long it is away |
| a household's joint day pattern | the options, with a tab each for a person alone, the people together, and the sixth person on |
| a table of shares | the options, after the keys a row is matched by |

![A work tour's schedule: a column for each hour, with the chance the first row of each part gives on its own](ui-hours.png)

### Match by

A table of shares, such as `trip_purpose`, is looked up by keys. The **Match by** strip has one item for each key.
Click one to see what it is, the steps that write it, and to take its value from another column. That writes one line under
`prepare: derived:` of the model, such as `primary_purpose: tour.tour_type`.

![trip_purpose with depart_range_start open in the Match by strip](ui-match.png)

### Nests

**Nests** draws the tree, with each scale in its box to change. A scale of 0 or less, or above its parent's, says so.

![The nests of tour_mode_choice as a tree, a scale in each nest](ui-nests.png)

### The rest of the spec

**Availability**, **Prepared columns** and **Attributes** show those parts of the spec as written, with their lines. They are to
read: change them in the spec, and the page follows. A step that reads another step's spec for its logsums links to
it at the right of the tabs.

A step without a table, such as the trip matrices or your own Python, shows what it **reads** and **writes**, column by
column, with the step that makes each, and its **settings**.

### What a name is

Click a name in an open term, or in one of the tabs:

![Tour mode choice's ivt clicked: its definition for each mode under the term](ui-names.png)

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
its steps, alternatives, codes, coefficients and columns. A name that is not in it shows as words made from the name
(`coef_age_16_plus` as *Age 16 plus*). To name a term of your own, put a comment at the end of its line; that comes first:

```yaml
utilities:
  - p.b_rain[alt] * dest.rain_days   # Rainy days at the destination
```

Nothing in a run reads these words.

## Editing a model

![Four numbers changed in two models: the changed cells are outlined, and the list at the bottom has the old and new value of each with Undo](ui-edit.png)

- **Change a number**: click it, type, and press Enter to go to the one below. Leave it empty for a blank cell.
- **Add a term**, or **Edit**, **Copy** or **Delete** an open one. While you type, the coefficients and columns that fit show under the
  box, and brackets are checked. A term that names a coefficient without a number has **Add it**, which adds its rows at 0.
- A number that several terms or models use says so, because an edit changes them all.

The bar at the bottom counts what the project changes, and so does the badge of each step. **Show changes** lists each one,
the old value and the new, with:

- **Undo** for one change,
- **Revert this model** for all of a step's,
- **Revert all** for every model's,
- **Bring my changes back** (or **Undo the last revert**), if that was not what you meant.

In a project that [extends](concepts/packages.md#extending-another-project) a starter, a change is any difference from the
starter, also one made by hand or before the app started; a revert asks before it takes those. In
a project that owns its files, it is any difference from what the file held before the app first wrote it, for as long as the app runs.

Each edit changes only its own lines: a term is the lines from its `- ` to the next item, a coefficient row is
one line of the CSV, and comments, line ends and every other line stay as they were. An edit that would not read back as
meant, a term that is two terms, or a value that is not a number is refused and nothing is written. An edit shows at once, and lint checks
the project again when you pause.

### Which file an edit goes to

In a project that extends a starter, the starter's files are never written:

```{raw} html
:file: _generated/showcase/ui-writes.html
```

The first edit copies the one file it needs into the project's own package folder, at the same
place, where the run finds it first: a number copies only the CSV, a term only the spec. The foot of the
table then says **this project's own copy**, and the starter's later changes to that file no longer reach the
project. When a revert leaves the copy the same as the starter's file, the copy is taken away.
(`choicegraph copy STEP` makes both copies from the command line.)

## Settings and run order

![school_location with its shadow pricing changed and its menu open; free_parking, moved before the step it needs, has a mark in the run order](ui-steps.png)

- **Settings** are the step's `with:`, and `shadow_pricing` for a step that finds shadow prices. Change a value (written as YAML: `10`, `[1, 2]`),
  empty it to take it out, or **Add a setting**. One the extension fills in says **standard value**. A setting the step does not
  take, or a misspelt one, shows under **Does not fit**, as in `choicegraph lint`.
- **Drag a step** to another place in its package, or use **Move up**, **Move down** and **Take out** in its **⋯** menu.
  The steps the project took out are listed under the run order, each with **Put back**.
  A step that now reads a column before it is written does not fit.

Where it writes, [in a picture](#which-file-an-edit-goes-to):

- A setting of a starter's step goes to `steps:` in project.yaml, as the smallest change that gives the value
  you asked for (the starter's file is not copied). How shadow prices are found always goes there.
- A setting of a step whose `models/<step>.yaml` the project owns is changed in that file: one line of its
  `with:`, and a comment at its end stays. The same goes for a step written out in the project's own package.yaml.
- A move or a take out in a starter's package is one line of `steps:` in project.yaml
  ([changing one step](concepts/packages.md#changing-one-step)): `after:` the step before it, `first_in:` its stage when it is
  first, or `null` to take it out. The starter's `package.yaml` is not copied, so its later changes still reach
  the project. A step moved back to where the starter has it loses its line.
- In a package.yaml the project owns (and whose steps project.yaml does not move), a move or take out edits
  that file in place: the step's name moves in its stage's list. Such moves stay inside a stage.

## Running

![the Run screen while accessibility runs: steps done and running, and what the run prints](ui-run.png)

The **Run** tab starts `choicegraph run` with a name, and a flow, scenario, memory budget and number of workers
when you give them. It shows the command it runs, the same as you would type. A run saves to `runs/NAME` like any
other, and lint's check before it starts is the same, so the button waits until every step fits.

The name offered is a free one (`base`, then `run-2`, or the scenario's), so a run you have is never replaced by
default. Type the name of a saved run to replace it: the button then asks once more, by name. The saved run is kept
beside the new one as `NAME.before` until the new one finishes, and stays when the new one fails.

While it runs, the run order marks each step done, running or stopped, and a table gives each step's seconds,
rows and peak memory, with the memory the run holds now. All of it comes from the run folder's
`progress.jsonl`, which every process of the run writes to, so steps that run in blocks show which blocks are in
them. **Stop it** stops the run as Ctrl-C would, and its run.json says stopped. A run that goes on all the same
is asked again, and ended after 20 seconds. A run goes on if you stop the
app, and the app follows a run that is going when it opens, whether an earlier app or a shell started it. On the
right are the project's saved runs, as `choicegraph list` lists them. A [study](studies.md) made by
`choicegraph study` is listed too; read it with that command, as Results opens single runs.

### A calibration

![the Run screen while a calibration goes on: the steps of pass 1 done, workplace_location of pass 2 running, and what the calibration prints](ui-calibrate.png)

Start a [calibration](calibration.md) from the command line; the app does not start one. The Run screen follows it as it
follows any run, with each step's pass beside its name, and **Stop it** puts the last result back. A finished calibration
is a run and a scenario of its name, to open or compare on the Results screen.

After `choicegraph calibrate NAME --accept`, a model shows its calibrated numbers. In a project that extends a starter they
are rows of `coefficients/<model>.csv`, which `coefficients:` in project.yaml names. The app does not change the numbers of such a model
yet: a line over the table says which file to edit.

## Results

![a saved run: how long it took, what an edit since would recompute, and its summaries](ui-results.png)

The **Results** tab opens a saved run: its summaries as tables, its time per step, and which steps an edit made
since would recompute (what [`choicegraph status`](cli.md) says), each a link to the step. A run of several seeds
(`--seeds`) is listed with a run for each seed. Pick a second run under **Beside it** and press **Compare** to see the two on
the next tab.

## Compare

![a scenario beside its base for poorer households of two counties: the runs and the decisions on the left, what is counted at each level, and the headline figures](ui-compare.png)

The **Compare** tab puts saved runs beside a base, for everyone or for one part of the population. Each run that you
tick on the left gets a colour, which it keeps on every chart. From the fifth run on, the colours come again with
squares in place of dots. A [study](studies.md)'s own run of the project as it is can be the base too.

**Who and what to count** has a box for each level: households, people, tours and trips. A filter keeps the rows
you ask for on its own level and what belongs to them on the levels after it, never what they belong to: a filter on
trips leaves the households whole. **+ Filter** opens the columns of that table: from the inputs, of the areas (the
columns of a zone, such as the county a household lives in), and those that a model made, where each run uses its own. **Show more** also lists the ones a person seldom needs. Tick
values, give a from and a to, or write the expression yourself, as in the `where:` of a summary:

![the filter on the counties that households live in: a tick for each county, with how many households live there](ui-compare-filter.png)

**Save as segment** gives the filters a [name](segments.md). It shows the lines it adds to `segments.yaml`, and writes them when you press
**Save segment**. A named segment also works on the command line: the line under the title prints the same numbers
with `choicegraph compare`, and **Save these tables** writes the tables that the command writes. A study
can show everyone, and the segments that were saved before its runs.

Below stand the headline figures and a panel for each decision, in run order or the biggest change first, and for each
summary of the project. Those with a row for each zone are folded at the end.

![the decisions with the biggest clear changes first, each by its nests: a dot for each run beside a line at zero, with its range over seeds or over the runs of a study](ui-compare-panels.png)

- **Change** draws a dot for each run: how far a share moved, in percentage points, or a count, in percent. With several
  seeds a line shows the range. A filled dot is a change whose range leaves out zero, and a hollow dot could be chance, as
  every change of a single run could. With a 95% range, about 1 change in 20 looks clear by chance.
- **Values** draws the base and each run as bars, and **Table** gives the numbers.
- **Open**, or a click in the list of decisions, shows one decision at full width with all its options and numbers.
- A model with nests shows the nests first. A long list shows the rows that changed most.
- Changes of fewer than 500 rows are faded, in the headline figures too, and a panel says so when a filter does not narrow it.

A [study](studies.md) shows how sure the numbers are. Its line is how far the uncertain inputs move a number, and under the
range stands the input that moves it most. The line says nothing about chance, as all runs of a study have the same households and
the same random draws. A filled dot goes the same way in every draw (in nearly every one, where there are 20 or more), and a
hollow one up in some and down in others.

![tour_mode_choice of a study, open: the range of the project as it is and of free transit for each mode, with the input that moves it most](ui-compare-study.png)

A run of other households or another seed than the base is not shown until you press **Compare anyway**, and then a warning stays.
What no filter reaches (roads, transit, the trips in the matrices, time and memory) is at the foot of the page, for
everyone. The page's address holds all you picked, so a reload and the back button show the same, and so does a
copy of the address while this app runs. Its token is new at each start.

## The files stay the truth

The app keeps nothing of its own: every edit is a change to a file you could make by hand. It reads `project.yaml`, the packages and the specs, and reads them again when
one changes, so an edit made by hand or by an agent shows within a few seconds. A file that does not read, halfway
through an edit by hand, is named with its line, and the page goes on once it reads again. Everything it shows is also on the
command line: `lint`, `graph`, `spec show`, `coefficients`.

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
