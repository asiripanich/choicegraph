# ActivitySim's models

**ActivitySim's own examples for six regions of the United States run here, each after two commands and no edit.** Try the one that is most like
your region, or see how another agency solved what you are about to model.

```{raw} html
:file: _generated/showcase/asim-models.html
```

```{include} _generated/showcase/asim-models.md
```

The seconds are for a run of 2,000 households on 4 cores of a cloud machine, in less than 1 GB of memory. The first run of a model also compiles its
kernels, which takes about a minute.

**Without installing anything:** [five of them run in the no-install version](in-your-browser.md#activitysims-examples), with some of their homes.

## Get one and run it

From a clone of the repository, with the `NAME` of the table and a folder of your choosing for `WORK`:

```console
$ uv sync
$ uv run python examples/activitysim/build.py NAME WORK
$ uv run choicegraph run WORK/NAME --sample 2000
```

`build.py` downloads the model and its data from the source: 55 MB for all but SANDAG's, which is 330 MB. It then makes a project in
`WORK/NAME`, whose files are yours to read and change:

- **SANDAG's** ships with choicegraph as a [starter](cli.md#new), so nothing is converted.
- **The others** go through [`choicegraph import activitysim`](import-activitysim.md), as your own configs would. `import_report.md` in the project
  says what became of each ActivitySim model.

Leave `--sample 2000` out to run every household. `choicegraph ui WORK/NAME` opens the project in [the app](ui.md).

## Read a model without building it

The converted specs, coefficients and settings are in the repository, without any data, so you can read a model on GitHub:
[MTC](https://github.com/asiripanich/choicegraph/tree/main/examples/activitysim/mtc/model),
[MTC extended](https://github.com/asiripanich/choicegraph/tree/main/examples/activitysim/mtc-extended/model),
[ARC](https://github.com/asiripanich/choicegraph/tree/main/examples/activitysim/arc/model),
[MWCOG](https://github.com/asiripanich/choicegraph/tree/main/examples/activitysim/mwcog/model),
[PSRC](https://github.com/asiripanich/choicegraph/tree/main/examples/activitysim/psrc/model),
[SEMCOG](https://github.com/asiripanich/choicegraph/tree/main/examples/activitysim/semcog/model) and
[SANDAG](https://github.com/asiripanich/choicegraph/tree/main/choicegraph/extensions/activitysim/projects/sandag).

```text
examples/activitysim/arc/model/
├── project.yaml                 what runs, and the input files
├── constants.yaml               the numbers that the specs name
├── import_report.md             what became of each ActivitySim model
└── packages/activitysim/
    ├── package.yaml             the steps, in order
    ├── entities.yaml            the columns of households, persons, tours and trips
    └── models/
        ├── auto_ownership.yaml  a model: its terms and alternatives
        └── auto_ownership.csv   its coefficients
```

To run a model, build it as above: that also gets the data. The files are under
[ActivitySim's licence](https://github.com/asiripanich/choicegraph/blob/main/examples/activitysim/LICENSE-ActivitySim.txt).

## With 100,000 households

ActivitySim also publishes larger data for all of these models. `--larger` gets it for six of them, and makes a project of its own,
`WORK/NAME-larger`:

```console
$ uv run python examples/activitysim/build.py NAME WORK --larger
$ uv run choicegraph run WORK/NAME-larger --sample 100000
```

```{raw} html
:file: _generated/showcase/asim-models-larger.html
```

```{include} _generated/showcase/asim-models-larger.md
```

- **Every household is one of the data's own**, drawn from it. None is repeated to reach the number.
- **The first run** also compiles the kernels and writes the skims in choicegraph's own form. That adds up to some minutes, and the times here are of the run after it.
- **The memory** is what the run's processes hold themselves. The skims stay on the disk, and the processes share what they read of them.
- **SANDAG's** larger data, the whole region, is a download of 30 GB, so it is not in this example.
- **Each run** split its households into 4 blocks, one for each core, as `choicegraph run` does by itself.

## Which one to look at

| You want to see | Look at |
| --- | --- |
| the plain chain, from where people work to how each trip is made | [MTC](activitysim-models/mtc.md) |
| a type for each vehicle, and who takes the children to school | [MTC extended](activitysim-models/mtc-extended.md), [SANDAG](activitysim-models/sandag.md) |
| a day in half hours | [ARC](activitysim-models/arc.md), [MWCOG](activitysim-models/mwcog.md), [SEMCOG](activitysim-models/semcog.md), [SANDAG](activitysim-models/sandag.md) |
| working from home and transit passes | [MWCOG](activitysim-models/mwcog.md), [SEMCOG](activitysim-models/semcog.md), [SANDAG](activitysim-models/sandag.md) |
| [small zones within large ones](two-zone.md) | [PSRC](activitysim-models/psrc.md), [SEMCOG](activitysim-models/semcog.md), [SANDAG](activitysim-models/sandag.md) |
| travel out of the region, and self-driving cars | [SANDAG](activitysim-models/sandag.md) |

## Where the maps come from

ActivitySim's data give each zone a number and no place. `build.py` gets the shapes from the agency that drew them, and checks them against
the sizes that the zones table has.

| Model | Shapes from | Zones here |
| --- | --- | --- |
| MTC, MTC extended | [Metropolitan Transportation Commission](https://github.com/BayAreaMetro/travel-model-one) | 25 |
| ARC | [Atlanta Regional Commission](https://www.arcgis.com/home/item.html?id=19ff581cec8340bebc12f6ebb23c98d1), under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), cut to these zones | 36 |
| MWCOG | [District of Columbia](https://www.arcgis.com/home/item.html?id=c07b6b2053ed4ba8b939b581e3288a4d), the zones of the Metropolitan Washington Council of Governments, under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), cut to these zones | 53 |
| PSRC | [U.S. Census Bureau](https://www2.census.gov/geo/tiger/TIGER2010/TABBLOCK/2010/): its small zones are the census blocks of 2010 | 487 |
| SEMCOG | [U.S. Census Bureau](https://www2.census.gov/geo/tiger/TIGER2010/TAZ/2010/), which has the agency's traffic analysis zones of 2010 | 51 large ones, for 184 small |

Nobody publishes the shapes of the small zones that people choose among in SEMCOG's model. So its maps [draw the large zones](models/inputs.md#the-shapes-of-the-zones), and say so. SANDAG's model has no map yet.

## What the numbers are, and are not

- **The data is a small part of each region**, cut out by ActivitySim to try the model: the middle of San Francisco, or the zones around the National Mall in Washington. That
  is why so many walk in the figure, and it says nothing about a whole city.
- **The choices are ActivitySim's**, but for faults of ActivitySim's own: [what was compared](import-check.md#what-is-left-in-activitysims-examples).
- **SEMCOG's four university models are left out.** Its import report names them.
- To see a whole region run, with roads and transit, go to [the Bay Area](bay-area.md).
