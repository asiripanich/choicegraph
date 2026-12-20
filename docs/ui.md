# The browser app

```console
$ choicegraph ui examples/mtc_small
choicegraph ui: /home/you/choicegraph/examples/mtc_small
open http://127.0.0.1:52817/?token=...
```

`choicegraph ui` opens the project in your browser: every step in run order on the left, the open model's
utilities and coefficients in the middle, and whether the step fits on the right.

![choicegraph ui with auto_ownership open: a coefficient picked in the utilities lights up its row](ui.png)

- **Utilities** are coloured: coefficients, data columns, constants, functions, numbers and text.
- **Click a coefficient**, in a term or in the coefficients list, and its rows and every term that uses it
  light up. A term that names a coefficient with no row, and a row no term uses, say so.
- **Filter the terms** by any word, a data column or a coefficient's name.
- **Does it fit** is what [`choicegraph lint`](cli.md#lint) says about the step, and the steps it reads from
  and the steps that read it are links.
- A step that reads more than one spec (a location choice's sample spec and its mode choice logsum) has a tab
  for each.

This version only reads. Editing terms and coefficients, moving steps, starting runs and comparing results come
next, each change shown as the lines it writes to the files.

## The files stay the truth

The app keeps nothing of its own. It reads `project.yaml`, the packages and the specs, and reads them again when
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
