# The browser app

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
- **Filter the terms** by any word, a data column or a coefficient's name.
- **Does it fit** is what [`choicegraph lint`](cli.md#lint) says about the step, and the steps it reads from
  and the steps that read it are links.
- A step that reads more than one spec (a location choice's sample spec and its mode choice logsum) has a tab
  for each.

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
one line of the CSV, and comments and every other line stay as they were. An edit that would not read back as
meant, a term that is two terms, or a value that is not a number is refused and nothing is written.

When the project [extends](concepts/packages.md#extending-another-project) a starter, the starter's files are
never written. The first edit copies the one file it needs into the project's own package folder, at the same
place, where the run finds it first: a coefficient edit copies only the CSV, a term edit only the spec. The
model then says **this project's own copy**, and the starter's later changes to that file no longer reach the
project. Undo all takes the copies away again. Undo lasts while the app runs; after a restart, use git or put
the file back by hand.

Moving steps, starting runs and comparing results come next.

## The files stay the truth

The app keeps nothing of its own: every edit is a change to a file you could make by hand. It reads `project.yaml`, the packages and the specs, and reads them again when
one changes, so an edit made by hand or by an agent shows within two seconds. Everything it shows is also on the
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
