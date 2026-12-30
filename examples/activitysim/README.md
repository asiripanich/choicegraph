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

The maps of `choicegraph ui` need the shapes of the zones, which ActivitySim's data lack. `zone_maps.py` gets them from the agencies, checks them and cuts them to the
zones of the example. SEMCOG's are of its large zones, and MWCOG and SANDAG have none.

The data are under ActivitySim's licence, and the shapes belong to the agencies that `zone_maps.py` names. No data file is kept in this repository, and each download is checked against its checksum.

The data without `--larger` is a small part of each region, cut out to try the model: the results say nothing about the city.

A folder here with a model's name, such as `arc/`, has two things:

- `model/`, the converted model, to read (below).
- What the docs add to the project, such as a scenario to try. `build.py` copies it over the project.

`docs/capture_activitysim_model.py` makes the output that the docs show.

## Read a model without building it

| | Model |
| --- | --- |
| MTC, San Francisco | [mtc/model](mtc/model) |
| MTC extended | [mtc-extended/model](mtc-extended/model) |
| ARC, Atlanta | [arc/model](arc/model) |
| MWCOG, Washington, DC | [mwcog/model](mwcog/model) |
| PSRC, Seattle | [psrc/model](psrc/model) |
| SEMCOG, Southeast Michigan | [semcog/model](semcog/model) |
| SANDAG, San Diego | [the starter](../../choicegraph/extensions/activitysim/projects/sandag) that ships with choicegraph |

Each `model/` is the project that `build.py` makes, without its data: the specs, the coefficients, the settings and `import_report.md`,
which says what became of each ActivitySim model. Left out are the `*.parameters.yaml` files, which only `estimate` and `calibrate` read, and
MTC extended's `vehicle_type_data.csv`, a table of the vehicles on sale. So build a project to run a model.

Don't edit these files: a command writes them, and a test fails when they are not what the import makes now. After a change to the importer:

```bash
uv run python examples/activitysim/model_files.py
```

The model files are converted from ActivitySim's examples and are under [ActivitySim's licence](LICENSE-ActivitySim.txt).
