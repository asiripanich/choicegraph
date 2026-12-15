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

The first call of a Numba kernel compiles it, which takes a few seconds. The
compiled code is cached on disk for later runs. The kernels choicegraph writes from a
spec, for a location model's logsums, are kept in `~/.cache/choicegraph/kernels`; set
`CHOICEGRAPH_CACHE` to keep them elsewhere.

## Building these docs

```console
$ uv sync --group docs
$ uv run sphinx-build -W --keep-going -b html docs docs/_build/html
```

Open `docs/_build/html/index.html` in a browser.
