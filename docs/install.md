# Install

choicegraph needs Python 3.11 or newer. It depends on Polars, NumPy, Numba,
PyArrow and PyYAML, and it doesn't use pandas.

## From the repository

choicegraph is installed from a clone of the repository during the alpha:

[uv](https://docs.astral.sh/uv/) manages the environment, from the locked versions
in `uv.lock`:

```console
$ git clone https://github.com/asiripanich/choicegraph.git
$ cd choicegraph
$ uv sync
```

Add the `omx` extra to read and write OMX skim files:

```console
$ uv sync --extra omx
```

The environment has the `choicegraph` command; `uv run` runs it from there.

```console
$ uv run choicegraph --help
```

## For development

`uv sync` also installs the development tools (the `dev` group in `pyproject.toml`).

```console
$ uv run pytest                    # quick suite, a few seconds
$ uv run pytest --runslow          # also the Numba kernel tests
```

Change dependencies with `uv add` and `uv remove`, or edit `pyproject.toml` and run
`uv lock`, and commit `uv.lock` with the change.

The first call of a Numba kernel compiles it, which takes a few seconds (about 40 s for
the mode choice of a large region). The compiled code is cached on disk for later runs, in
one folder for all of choicegraph's kernels, the hand-written ones and the ones it writes
from a spec for a location model's logsums: `~/.cache/choicegraph`, or the folder
`CHOICEGRAPH_CACHE` names (choicegraph sets Numba's own `NUMBA_CACHE_DIR` to its `numba`
folder). Only you can use the folder: it is made with mode 0700, and choicegraph refuses
one that belongs to another user, so nobody else can put code there for it to load; when
the folder cannot be made it tries `choicegraph-<user id>` in the temporary folder.
Every choicegraph version shares the folder: a kernel written from a spec is named by
its own text, so an upgrade that does not change it does not compile it again, and one
not loaded for 30 days is removed. Scenarios running at once on a machine share the
compiled kernels the same way. `choicegraph compile PROJECT` builds a project's kernels
ahead of its runs ([compile](cli.md#compile)), and `choicegraph run` does the same for the kernels the cache lacks before its steps start; scenarios that start together on a cold
cache compile each kernel once, the others wait for it under a lock on a file beside the
kernel's source.

## Building these docs

```console
$ uv sync --group docs
$ uv run sphinx-build -W --keep-going -b html docs docs/_build/html
```

Open `docs/_build/html/index.html` in a browser.
