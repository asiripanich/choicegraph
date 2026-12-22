# The browser app

The app is experimental: its screens and what they write may still change.

```console
$ choicegraph ui examples/mtc_small
choicegraph ui: /home/you/choicegraph/examples/mtc_small
open http://127.0.0.1:52817/?token=...
```

`choicegraph ui` opens the project in your browser: every step in run order on the left, the open model's
utilities and coefficients in the middle, and whether the step fits and what your edits wrote on the right.

![choicegraph ui with auto_ownership open: a coefficient picked in the utilities lights up its row](ui.png)

- **Utilities** are coloured: coefficients, data columns, constants, functions, numbers and text.
- **Click a coefficient**, in a term or in the coefficients list, and its rows and every term that uses it
  light up. A term that names a coefficient with no row, and a row no term uses, say so.
- **Click any other name** to see what it is, under the line you clicked: see [What a name is](#what-a-name-is).
- **Filter the terms** by any word, a data column or a coefficient's name.
- **Does it fit** is what [`choicegraph lint`](cli.md#lint) says about the step, and the steps it reads from
  and the steps that read it are links.
- A step that reads more than one spec (a location choice's sample spec and its mode choice logsum, the members'
  models of a joint pattern) has a tab for each.

## The whole model

The tabs over the utilities show the rest of the spec, as written, with the line of each entry:

| Tab | What it shows |
|---|---|
| **Attributes** | the values the utilities name, for every alternative, a set of them or one |
| **Alternatives** | each alternative, and when it is on offer |
| **Nests** | the tree of nests, each with its scale from the coefficients |
| **Prepared columns** | the columns `prepare:` makes for the choosers |
| **Settings** | everything else: filter, `od:`, keys, sets, sampling, probabilities |

These parts are to read: change them in the spec, and the page follows.

### What a name is

![Tour mode choice's ivt clicked: its definition for each mode under the term](ui-names.png)

| Click | You see |
|---|---|
| an attribute, `ivt` | its definition, one for each alternative that has its own |
| a constant, `c.costPerMile` | its value, and which project gives it |
| a column, `chooser.ptype` | its table, the step that writes it or its formula, what its codes mean |
| level of service, `od.SOV_TIME` | from where to where, and in which period |
| a logsum | what the step gives it, and a link to its spec |

A name inside a definition opens too, and the trail at the top (`ivt / ivot / chooser.value_of_time`) leads back.

## Editing a model

![Term 1 of auto_ownership being edited in a project that extends activitysim/mtc: the coefficient's values sit under the term, and the value edit shows as a copied CSV with one changed line](ui-edit.png)

- **Edit, Copy or Delete a term** with the buttons that show when you point at it, or **Add a term**. While you
  type, the coefficients and data columns that match show as chips, brackets are checked, and the values of the
  coefficients the term names sit under it, so a new term and its coefficient are made in one place.
- **A term that names a coefficient with no row** is underlined red with **Add the row**.
- **Change a value** in the coefficients list, add a column for an alternative, **Add a coefficient**, or
  **Delete** a row.
- **What this writes** shows every change since the app started as the -/+ lines of each file, with
  **Undo the last edit** and **Undo all**.

Each edit changes only its own lines: a term is the lines from its `- ` to the next item, a coefficient row is
one line of the CSV, and comments, line ends and every other line stay as they were. An edit that would not read back as
meant, a term that is two terms, or a value that is not a number is refused and nothing is written.

When the project [extends](concepts/packages.md#extending-another-project) a starter, the starter's files are
never written. The first edit copies the one file it needs into the project's own package folder, at the same
place, where the run finds it first: a coefficient edit copies only the CSV, a term edit only the spec. The
model then says **this project's own copy**, and the starter's later changes to that file no longer reach the
project. Undo all takes the copies away again. (`choicegraph copy STEP` makes both copies from the command line.)

An undo takes back the lines the edit changed, and no others: what you, or an agent, changed in the same file
since stays. When the same lines were changed since, the undo is refused and says which file to look at. Undo
lasts while the app runs; after a restart, use git or put the file back by hand.

## Settings and run order

![school_location in a project that extends activitysim/mtc, moved after workplace_location and its shadow pricing changed: one entry of steps: in project.yaml, a step taken out listed below the run order](ui-steps.png)

- **Settings** are the step's `with:`, and `shadow_pricing` for a step that finds shadow prices. Change a value (written as YAML: `10`, `[1, 2]`, `{method: simulation}`),
  **Take out** a setting, **Add a setting**, or **Put back the starter's** value. Settings the extension fills
  in are shown greyed, with **Set it here**. A setting the step does not take, or a misspelt one, shows under
  **Does it fit** at once, as in `choicegraph lint`.
- **Move up**, **Move down**, or drag a step in the run order to another place in its package. **Take out of the
  run** takes it out; the steps the project took out are listed under the run order, each with **Put back**.
  Lint answers at once: a step that now reads a column before it is written does not fit.

Where it writes:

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
default. Type the name of a saved run to replace it: the button then asks once more, by name.

While it runs, the run order marks each step done, running or stopped, and a table gives each step's seconds,
rows and peak memory, with the memory the run holds now. All of it comes from the run folder's
`progress.jsonl`, which every process of the run writes to, so steps that run in blocks show which blocks are in
them. **Stop it** stops the run as Ctrl-C would, and its run.json says stopped. A run that goes on all the same
is asked again, and ended after 20 seconds. A run goes on if you stop the
app, and the app follows a run that is going when it opens, whether an earlier app or a shell started it. On the
right are the project's saved runs, as `choicegraph runs` lists them.

## Results

![a scenario beside its base run: what moved most, time and memory, and each summary side by side](ui-results.png)

The **Results** tab opens a saved run: its summaries as tables, its time per step, and which steps an edit made
since would recompute (what [`choicegraph status`](cli.md) says), each a link to the step. Pick a second run
**Beside** it to see the two the way `choicegraph compare SCENARIO --base BASE` does: what moved most first, the
time and memory of each run, trips, roads and transit when the runs have them, and every summary side by side. A run of several seeds (`--seeds`)
is listed with a run for each seed; to compare the seeds as a whole, use `choicegraph compare`.
Runs of different household samples or seeds are not compared until you press **Compare them anyway**, and whatever
else the two were told differently is listed above the tables. Nothing is written unless you press **Save these
tables**, which writes `runs/SCENARIO/compare/` as the command does.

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
