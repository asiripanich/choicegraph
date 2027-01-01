# API reference

Generated from the docstrings in the code. Most modellers never need the Python
API: projects are YAML and CSV, and the `choicegraph` command runs them. The API
is for tools, notebooks and the Python steps a package declares.

| I want to | Go to |
| --- | --- |
| open a project, run it, reopen a saved run, read the choice log | [Run and read a project](run.md) |
| calibrate or estimate, and read what came out as tables | [Calibrate and estimate](fit.md) |
| compute one model on the tables as they stand | [Compute one model](model.md) |
| write my own Python step | [Write your own step](step.md) |
| write an extension: a kind or a `use:` step | [Write an extension](extend.md) |
| read or write skims | [Skims](skims.md) |
| compile and run a spec from my own code | [Engine](engine.md) |

```{toctree}
:hidden:
:maxdepth: 1

run
fit
model
step
extend
skims
engine
```
