# ActivitySim's models

ActivitySim's own examples for six regions of the United States, each ready to run here after two commands:

```bash
uv sync
uv run python examples/activitysim/build.py arc WORK          # downloads it from its source, and makes WORK/arc
uv run choicegraph run WORK/arc --sample 2000                 # 10 s on 4 cores; the first run also compiles, about a minute
```

`WORK` is a folder of your choosing. In place of `arc` (Atlanta), name `mtc` or `mtc-extended` (San Francisco), `mwcog` (Washington, DC),
`psrc` (Seattle), `semcog` (Southeast Michigan) or `sandag` (San Diego).
[ActivitySim's models](../../docs/activitysim-models.md) shows them side by side.

| Models | Where they come from | Download, once |
| --- | --- | --- |
| all but `sandag` | the examples in ActivitySim 1.6.0's source package on PyPI, turned into projects by `choicegraph import activitysim` | 55 MB for the six |
| `sandag` | the starter that ships with choicegraph, with the data of [sandag-abm3-example](https://github.com/ActivitySim/sandag-abm3-example) | 330 MB |

`build.py NAME WORK --larger` makes `WORK/NAME-larger` with the data of more of the region, for runs of 100,000 households and more. It is for all
but `sandag`: 77 MB for `mtc`, 9.1 GB for `mwcog`. `larger.yaml` lists the files, which come from ActivitySim's own resources.

The files are under ActivitySim's licence, and none is kept in this repository. Each one is checked against its checksum.

The data without `--larger` is a small part of each region, cut out to try the model: the results say nothing about the city.

A folder here with a model's name, such as `arc/`, holds what the docs add to that project: a scenario to try. `build.py` copies it over the
project. `docs/capture_activitysim_model.py` makes the output that the docs show.
