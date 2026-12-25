# Install

choicegraph runs on Linux, macOS and [Windows](#on-windows), and needs Python 3.11 or newer (it is tested on 3.11 to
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

## On Windows

The `choicegraph` commands of these docs are the same in PowerShell, and a run chooses the same as on Linux with the same
seed.

```{raw} html
:file: _generated/showcase/windows.html
```

In the older Windows PowerShell 5.1, write `curl.exe` where the docs say `curl`. A few lines are for a Unix shell and
do not work in PowerShell: the downloads of the [examples](examples.md) (`B=...`, `(cd ... && ...)`) and a command with a
setting in front of it (`NAME=value choicegraph run`). Use Git Bash for those, which comes with Git for Windows. Four
things differ:

- **Close a run before you run it again.** Windows does not move a file that a program has open. When a notebook or a
  spreadsheet has a file of `runs/base` open, the next run of that name stops before it starts and says so. Close the
  file, or give the new run another `--name`.
- **Keep a project's path short.** Windows takes paths of about 250 characters, and a run of the MTC starter adds about 95 to
  the path of the project. A longer one stops the run with a message. An administrator can turn on
  [long paths](https://learn.microsoft.com/windows/win32/fileio/maximum-file-path-limitation), and then they work.
- **A run holds more memory.** The MTC starter on 5,000 households peaked at 0.78 GB, and at 0.37 GB on Linux; four
  blocks at once took 1.8 GB, and 1.2 GB on Linux. A [memory budget](workers-memory-chunks.md) is worked out from what
  Windows has free, but its estimates were measured on Linux. The largest run tried on Windows has these 5,000 households.
- **At most 60 blocks at once** on Python 3.11 and 3.12: a larger `--workers` is cut to 60 with a note. Newer ones have no
  such limit.

## Make a project

```console
$ choicegraph new myregion --from mtc
```

The other starters are `sandag` and `mwcog`. This makes a project that extends the starter and holds only what you change; its `inputs/README.md` says which data files to bring. [Quickstart](quickstart.md)
walks through the whole run.

## Compiled kernels

The first call of a Numba kernel compiles it, which takes a few seconds (about 40 s for
the mode choice of a large region). The compiled code is cached on disk for later runs, in
one folder for all of choicegraph's kernels: `~/.cache/choicegraph`, or the folder
`CHOICEGRAPH_CACHE` names. Only you can use the folder: it is made with mode 0700, and
choicegraph refuses one that belongs to another user. Windows has no such mode: there the folder is private because it
is in your user folder, so set `CHOICEGRAPH_CACHE` only to a folder that nobody else can write to.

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
$ uv sync
$ uv run choicegraph --help
```

For the loop example, use `uv sync --extra aequilibrae`.

## Building these docs

```console
$ uv sync --group docs
$ uv run sphinx-build -W --keep-going -b html docs docs/_build/html
```

Open `docs/_build/html/index.html` in a browser.
