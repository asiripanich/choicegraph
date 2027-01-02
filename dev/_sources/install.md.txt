# Install

choicegraph runs on Linux, macOS and Windows, and needs Python 3.11 or newer (it is tested on 3.11 to
3.14). It depends on Polars, NumPy, Numba, PyYAML,
h5py and Rich, and it doesn't use pandas.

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

## Ask from an AI chat

`choicegraph mcp` lets the Claude desktop app, or another AI assistant on your computer, run your open projects. It is an extra too:

```console
$ pip install "choicegraph[mcp]"
```

[Ask from an AI chat](ai-chat.md) says how to connect a program.

## Make a project

```console
$ choicegraph new myregion --from mtc
```

The other starter is `sandag`. This makes a project with every file of the starter, yours to change; its `inputs/README.md`
says which data files to bring. [Quickstart](quickstart.md) walks through the whole run.

## From a clone

To change choicegraph itself, use a clone and [uv](https://docs.astral.sh/uv/), which
installs the locked versions and the development tools. The
[developer guide](develop/index.md) has the commands.

```console
$ git clone https://github.com/asiripanich/choicegraph.git
$ cd choicegraph
$ uv sync
$ uv run choicegraph --help
```

For the loop example, use `uv sync --extra aequilibrae`.

## Building these docs

```console
$ uv sync --group docs --python 3.13   # or later: the docs need a newer Python than choicegraph
$ uv run sphinx-build -W --keep-going -b html docs docs/_build/html
```

Open `docs/_build/html/index.html` in a browser.
