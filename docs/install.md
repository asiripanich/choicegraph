# Install

choicegraph needs Python 3.11 or newer (it is tested on 3.11 to 3.14). It depends on Polars, NumPy, Numba, PyArrow,
PyYAML, h5py and Rich, and it doesn't use pandas.

```console
$ pip install choicegraph
$ choicegraph --help
```

Use a virtual environment (`python -m venv .venv`) or [uv](https://docs.astral.sh/uv/)
(`uv pip install choicegraph`).

## Road assignment

The assignment steps of the [MTC loop example](mtc-loop.md) use AequilibraE, an extra:

```console
$ pip install "choicegraph[aequilibrae]"
```

AequilibraE has no macOS wheels, so on a Mac it is compiled while installing: first run
`brew install libomp` ([details](extensions/aequilibrae.md)).

## Make a project

```console
$ choicegraph new myregion --from mtc        # or sandag, or mwcog
```

This makes a folder with a copy of the starter's files, specs and coefficients included,
to edit; its `inputs/README.md` says which data files to bring. [Quickstart](quickstart.md)
walks through the whole run.

## Compiled kernels

The first call of a Numba kernel compiles it, which takes a few seconds (about 40 s for
the mode choice of a large region). The compiled code is cached on disk for later runs, in
one folder for all of choicegraph's kernels: `~/.cache/choicegraph`, or the folder
`CHOICEGRAPH_CACHE` names. Only you can use the folder: it is made with mode 0700, and
choicegraph refuses one that belongs to another user.

<details>
<summary>More on the cache</summary>

The cache holds the hand-written kernels and the ones choicegraph writes from a spec for a
location model's logsums (choicegraph sets Numba's own `NUMBA_CACHE_DIR` to its `numba`
folder). When the folder cannot be made it tries `choicegraph-<user id>` in the temporary
folder. Every choicegraph version shares the folder: a kernel written from a spec is
named by its own text, so an upgrade that does not change it does not compile it again, and
one not loaded for 30 days is removed. Scenarios running at once on a machine share the
compiled kernels the same way. `choicegraph compile PROJECT` builds a project's kernels
ahead of its runs ([compile](cli.md#compile)), and `choicegraph run` does the same for the
kernels the cache lacks before its steps start; scenarios that start together on a cold
cache compile each kernel once, the others wait for it under a lock on a file beside the
kernel's source.

</details>

## From a clone

To change choicegraph itself, use a clone and [uv](https://docs.astral.sh/uv/), which
installs the locked versions and the development tools. The
[developer guide](develop/index.md) has the commands.

```console
$ git clone https://github.com/asiripanich/choicegraph.git
$ cd choicegraph
$ uv sync                          # add --extra aequilibrae for the loop example
$ uv run choicegraph --help
```

## Building these docs

```console
$ uv sync --group docs
$ uv run sphinx-build -W --keep-going -b html docs docs/_build/html
```

Open `docs/_build/html/index.html` in a browser.
