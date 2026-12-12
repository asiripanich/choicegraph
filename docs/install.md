# Install

choicegraph needs Python 3.11 or newer. It depends on Polars, NumPy, Numba,
PyArrow and PyYAML, and it doesn't use pandas.

## From the repository

choicegraph is installed from a clone of the repository during the alpha:

```console
$ git clone https://github.com/asiripanich/choicegraph.git
$ cd choicegraph
$ python -m pip install -e .
```

Add the `omx` extra to read and write OMX skim files:

```console
$ python -m pip install -e ".[omx]"
```

The install adds the `choicegraph` command. `python -m choicegraph` does the same
without the command on your path.

```console
$ choicegraph --help
```

## For development

```console
$ python -m pip install -e ".[test]"
$ python -m pytest                 # quick suite, a few seconds
$ python -m pytest --runslow       # also the Numba kernel tests
```

The first call of a Numba kernel compiles it, which takes a few seconds. The
compiled code is cached on disk for later runs.

## Building these docs

```console
$ python -m pip install -e ".[docs]"
$ python -m sphinx -W --keep-going -b html docs docs/_build/html
```

Open `docs/_build/html/index.html` in a browser.
