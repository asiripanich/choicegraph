<!-- Copied from docs/models/inputs.md by scripts/update_skills.py. Edit that page, not this copy. -->

# Inputs and constants

**`inputs:` in `project.yaml` says which file fills which table, and `constants.yaml` holds the numbers the
specs read by name.** A run checks every input table before the first model runs.

**Coming from ActivitySim:** `inputs:` does the job of `input_table_list`, and `constants.yaml` the job of each
model YAML's `CONSTANTS:`. Each scenario has its own file under `scenarios/` ([below](#scenarios)), and
options are passed with `choicegraph run --option name=value`.

## Inputs

`inputs:` in `project.yaml` says which file fills which table. Each entry names a table
that `entities.yaml` declares. The table's key and its links come from `entities.yaml`, so
an entry says only where the rows are and how the file differs from the table:

```yaml
inputs:
  zones:      {file: land_use, rename: {TAZ: zone_id}}
  households: {file: households, rename: {HHID: household_id, TAZ: home_zone}}   # home_zone is a link: this column fills it
  persons:    {file: persons, rename: {PERID: person_id}}
```

The files are in the project's `inputs/` folder. Data that lies elsewhere stays there: name its folder once, in
[local.yaml](https://cg.amarin.dev/stable/cli.html#local-yaml) (`inputs_dir: ~/data/mtc`) or for one run (`--inputs-dir ~/data/mtc`).

Most entries need only `file` and `rename`. All the keys:

| Key | What it does |
| --- | --- |
| `file` | The table's file, in the inputs folder. Without `.parquet` or `.csv`, the Parquet file when there is one, else the CSV |
| `rename` | `{name in the file: name in the table}` |
| `links` | `{link: column}`: the column holding the target's key. The default is the column named like the link, or like it with `_id` (`household_id` fills `household`). A null stops the run, unless entities.yaml says `missing: ok` at the link |
| `comment`, `number_rows` | For a CSV: lines that start with this are comments; a file with no key column gets its row numbers from 0 |
| `python`, `args` | One function for one table ([below](#adapters)) |

Tables load in the order written, so list the tables that others link to first. A table
that links to the households, or to a table with `python:`, keeps only the rows that point to a kept
row, and so do the tables that link to it: a [sample](#run-on-a-sample) of households takes along its
persons, and their tours. Where a row links to several households or persons, as a lift does to its driver and its rider,
it is in the sample only when all of them are. The `persons` always come with their household: another link of a person
that leads out of the sample, such as `parents`, is unset, and so is a link from a table to itself, such as a person's
`friend`. A model that reads through such a link leaves out the persons who have none (`filter: 1 - isnull(parents)`). A person
who points to a row that a `python:` function left out goes with it, and one whom a `data:` function makes stops the run. A row
that points to one the file never had, as a person whose household is missing, stops the run too. A column the file has and
the table doesn't declare is left out. A declared column the file lacks starts empty (the columns models choose).

Skims are not inputs here: `skims:` in `project.yaml` names the run's store
(see [the skims catalog](https://cg.amarin.dev/stable/skims.html)).

### Say where the files come from


Data files are not kept with a project. `fetch:` in `project.yaml` says where they come from, so that whoever opens the project next
gets the same ones. Put them in one `.tar.gz` or `.zip`, and give its address and its checksum:

```yaml
fetch:
  the survey:                                  # what it brings, in your words
    files: [households, persons, skims.omx]    # as inputs: and skims: name them
    from: https://example.org/survey-1.tar.gz
    sha256: 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08
```

![project.yaml names an address and a checksum. The file is downloaded, by choicegraph fetch or by Get it in the app, and its checksum compared. The same: the files go to inputs/ and a run can start. Another: it stops, and no file is changed](https://cg.amarin.dev/stable/_images/fetch.svg)

[`choicegraph fetch`](https://cg.amarin.dev/stable/cli.html#fetch) downloads what is missing, and so does **Get it** in [the app](ui-run.md#when-the-button-is-grey).

- **Everybody gets the same files.** A file with another checksum is refused. To print the checksum of yours: `shasum -a 256 FILE`, or `certutil -hashfile FILE SHA256` on Windows.
- **New data gets a new address and a new checksum.** Whoever has the files of the old ones is told so by `choicegraph check`.
- **The files go to the inputs folder.** `to: "{here}/data"` names another one; `{here}` is the folder of this `project.yaml`.
- **The address may be of one file** that is no archive, such as `https://example.org/skims.omx`.

<details>
<summary>With a command of your own</summary>

Where the files have to be made, or come from several places, give a command in place of the address:

```yaml
fetch:
  the example's data:                          # what the command brings, in your words
    files: [land_use, households, persons, skims.omx]   # as inputs: and skims: name them
    command: curl -fsSL --create-dirs --output-dir {inputs} --remote-name-all "https://example.org/{land_use.csv,...}"
```

While one of the files is not there, `choicegraph check`, a run and the app name it with this
command. The app runs it when you press **Get it**, and `choicegraph fetch` shows it and runs it only with
[`--run`](https://cg.amarin.dev/stable/cli.html#fetch), as it is code of the project's own.

In the command, `{inputs}` is the folder that the run reads its inputs from, `{here}` the folder of this `project.yaml`
and `{python}` the Python that choicegraph runs on. They are filled in as whole paths, so the command works from any folder.
Every other brace stays as you wrote it. A project that extends another keeps its commands, also for the files that it reads from the
other's `inputs/`, and `NAME: null` takes one out.

</details>

### Over another project's inputs

A [scenario](https://cg.amarin.dev/stable/scenarios.html), and a project that [extends](changing-a-project.md#extending-another-project) another, write
only what differs from the entry below. The keys they do not name stay:

```yaml
inputs:
  land_use: land_use_2030                  # another file; its rename:, links: and python: stay
  persons: {args: {above: 21}}             # one argument of the adapter
  households: {python: null}               # null takes a key out: no adapter here
  links: null                              # or the whole entry
```

A `null` that takes nothing out is refused.

The other file may have other column names. A `rename:` for a column that it does not have is left out when the file has the
table's own name for it, or when another `rename:` gives it. Otherwise `check` says so, with the closest column of the file or
all of them.
`choicegraph config PROJECT` shows each entry as the run reads it, and which file gave which part.

The page [Input tables](ui-project.md#input-tables) of the app writes the entry.

### What the models need from inputs

The graph knows what every step reads and writes, so a column (or link) that some step reads
before any step writes it must come from an input. Three places say which:

- `choicegraph tables PROJECT` marks each of them in its table, with the step that reads it first,
  next to its type, unit and codes from `entities.yaml`.
- `choicegraph check PROJECT` reads the header of each `inputs:` file that is there (no rows are
  loaded) and names every needed column the file lacks once renamed, or a table with no entry,
  with a close name when there is one:

  ```text
  project.yaml: inputs.households: households.parquet has no 'HHT', which mandatory_tour_frequency reads; did you mean 'HHTX'? Rename it under rename:
  ```

- A run checks the loaded tables before any model runs and stops with one report when a needed
  column is missing or no row holds a value in it:

  ```text
  input checks found 1 problem:
    persons.work_zone: no row has a value; work_from_home reads it
  ```

A table whose rows a step makes (tours, trips) needs nothing from inputs. A model kind that writes
a column the spec does not name must say so with its `writes()`, or the column would be reported as
missing. These checks run for projects that use `inputs:`; a project whose `data:` function loads
the data is not asked.

### Adapters

An input that needs real work to read, such as a population synthesiser's output in an
unusual shape, names a Python function, `file.py:function` from the project folder:

```yaml
inputs:
  persons:
    file: synthpop.csv
    python: adapters.py:read_synthpop
    args: {above: "{limit}"}          # keyword arguments; {option} is filled in
```

```python
def read_synthpop(world, table, above):
    return table.filter(table["age"] > above)
```

The function gets the table as read and renamed, and returns the table to
use, which is checked like any other. A function that reads files of its own takes an argument named `inputs_dir`, `skims_dir`
or `project`, and gets that folder. With no `file:`, `table` is `None` and the function
makes the table. The project's [`data:`](packages.md#projects) function, if it
has one, runs after `inputs:`. It may add rows for every household of a file: those of a household that
the run's `sample:`, or a process of `--workers`, does not hold are left out, as the rows of a file are.

<details>
<summary>A <code>data:</code> function with <code>--workers</code></summary>

Its tables may hold a part of the households, so work out a mean over all of them in the `python:` function of their file, which always
gets the whole table.

A row that it makes for some households only, such as the lodger of a household, takes its key from the row it is for, above
every key of the file: `10**9 + household_id`. With `world.new_keys`, which counts on from the file's last key, two processes
of `--workers` that each number the lodgers of their own households would give one key twice, and the run stops.

</details>

Some inputs are random draws, such as ActivitySim's value of time, drawn per
household around its income group's median. A column says so where it is declared, in `entities.yaml`:

```yaml
households:
  key: household_id
  attrs:
    vot_draw: {type: float, draw: {normal: vot}}   # or {uniform: name}, a number between 0 and 1
```

Each draw depends only on the project's `seed`, the name (`vot`) and the household's id. An adapter draws the same way
with `world.draw(name, keys)`, uniform numbers, one per key.
Changing the seed changes them, and dropping or adding rows changes no one else's
draw.

### Run on a sample

`sample:` at the top of `project.yaml` says how many households a run uses, and `--sample` says it for one run:

| `sample:` or `--sample` | the households a run uses |
| --- | --- |
| left out, or `all` | every one |
| `5000` | 5,000 at random |
| `10%` | a random tenth |
| `"[12, 15]"` | these two |
| `mine.csv` | the ids that the file lists, in a column named like the households' key (blank rows left out) |

The draw depends on the project's `seed` and each household's id, so runs with one
seed use the same households, whatever the file's order, and a bigger sample holds every
household of a smaller one. `od_matrices` divides trips by the sampled share, so an
assignment gets everyone's demand, but not with [`expand: false`](loops.md#od_matrices) and not for households picked by id.

<details>
<summary>In a project whose <code>data:</code> function makes the households</summary>

A function with an argument named `sample` gets the setting (a list of ids for a file) and draws by itself
(`world.sample("households", hh, sample)`, which saves loading the others). For any other the households are drawn once it has run.

</details>

### The shapes of the zones

`map:` in `project.yaml` names a file with the shapes of the zones, for the map of a household's day in [the app](ui.md):

![The day of one person on two maps, from home to work, to a shop and home. On the left each zone is a dot. On the right the zones
have their shapes, with a river between them and an island](https://cg.amarin.dev/stable/_images/zone-shapes.svg)

```yaml
map:
  zones: inputs/zones.shp          # a file with one shape for each zone
  id: TAZ                          # the property, or column, that holds the zone's number
  credit: "Zones: MTC"             # whose shapes they are, for the corner of the map
```


Name the file you have. Choicegraph reads four kinds itself, with nothing more to install, such as GDAL:

![Four files, a GeoJSON file, a shapefile, a GeoPackage and a GeoParquet file, each give the same map of the zones](https://cg.amarin.dev/stable/_images/zone-files.svg)

| Kind | File | Good to know |
| --- | --- | --- |
| GeoJSON | `.geojson`, `.json` | in degrees; one in metres or feet shows without a scale |
| Shapefile | `.shp` | keep `.dbf`, with the zones' numbers, and `.prj`, with the coordinate system, beside it; unpack a `.zip` first |
| GeoPackage | `.gpkg` | `layer: NAME` under `map:` says which layer has the zones, when the file has several |
| GeoParquet | `.parquet`, `.geoparquet` | shapes as WKB, which GeoPandas and GDAL write unless told otherwise |

For any other kind, `choicegraph check` and the app say which ones they read. GeoPandas writes any of the four, and QGIS the first three.

<details>
<summary>When only larger zones have shapes</summary>

Models with [small zones inside large ones](https://cg.amarin.dev/stable/two-zone.html) often have no file of the small ones. Name the file of the
large ones, and under `of:` the column of the zones table that says which one each zone is in:

```yaml
map:
  zones: inputs/large_zones.shp
  id: TAZ                          # the number of a large zone in this file
  of: TAZ                          # the column of the zones table with the large zone of each zone
```

The map then draws the large zones, and says so in its corner. A colour is of all the zones in one together, and a trip goes to the middle of the large zone. The column
has to be among those of the zones in [`entities.yaml`](https://cg.amarin.dev/stable/concepts/entities.html), as a run keeps no other.

![Where people of the Southeast Michigan example work, by large zone: the corner of the map says that shapes and colours are of a whole TAZ](https://cg.amarin.dev/stable/_images/in-your-browser-michigan.png)

</details>

- **Any coordinate system will do**: degrees, or a flat map in metres or feet, such as UTM or State Plane. The file says which, and the map has the
  right scale. When it does not, as a shapefile without its `.prj`, the zones still show: with their scale if they are in degrees, without one if
  not. `check` says so.
- **The file may be large.** The app leaves out the points that one would not see, the same ones on both sides of a border.
- **No run reads it.** Add it at any time: the runs that you have show the shapes too, and none becomes stale.
- **Nothing stops without it.** The zones are dots then, and `choicegraph check` says which file is missing, with the command under
  [`fetch:`](#say-where-the-files-come-from) that brings it.

A zone's dot, and one that has no shape in the file, stands where the zones table says: in its columns `x` and `y`, or `lon` and `lat`.

### The places of the roads

For the [map of the roads and the transit lines](ui-roads.md), name a CSV or Parquet file of its nodes:

```yaml
map:
  nodes: inputs/nodes.csv          # node, lon, lat
```

`node` is the number that your links use. Its place is in `lon` and `lat`, in degrees, or in `x` and `y`, in the coordinates of the
zones' own file. No run reads it either.

<details>
<summary>Where the path starts, and when <code>id:</code> can be left out</summary>

The path starts at the project folder. `id:` can be left out when the property has the name of the zones table's key, or when the number is the
shape's own `id` in a GeoJSON file (not where these only count the shapes from 0, as `to_json` of GeoPandas writes them). A project that extends another writes only the keys that change, and shows the shapes of the other while it
has no file of its own at that path. The [MTC starter](quickstart.md) has a `map:` for MTC's zones.

</details>

### A map under the zones

**Base map**, in the layers button of every map of the app, lays a map of the place under the zones: a quiet one, light or dark, OpenStreetMap, or one from an
address of your own ([A map under the results](https://cg.amarin.dev/stable/ui-base-map.html)). For that the app needs to know where on the earth the zones are. A file in degrees, or in the
coordinates of web maps, says it by itself. For other flat maps, such as UTM or State Plane, install pyproj beside choicegraph: `pip install pyproj`.

## Input checks

A run, and [`check --data`](https://cg.amarin.dev/stable/cli.html#check-the-data), check the loaded tables, before any model runs, against
[what `entities.yaml` says each column holds](https://cg.amarin.dev/stable/concepts/entities.html#what-a-column-holds).
One report lists every problem:

```console
input checks found 3 problems:
  persons.age: 2 rows above 120, e.g. person_id 4, 88
  persons.ptype: 1 row with a value that is not one of its codes (9), e.g. person_id 17
  persons.household: 1 row points to households that don't exist (70001), e.g. person_id 5
```

It covers types, ranges, codes, missing and infinite values and `checks:` formulas. Links need no
declaration: each row must have a value for each of its links, unless the link says [`missing: ok`](https://cg.amarin.dev/stable/concepts/entities.html), and it must
lead to a row that exists. An error stops the run. Problems
found only by `level: warn` checks are printed, and the run goes on.

The checks don't change the data. They cover the tables that `inputs:` fills, not the rows and columns that models make later.

## Constants

`constants.yaml`, at the project root beside `project.yaml`, holds named numbers and lists that aren't estimated
([in the app](ui-project.md#constants-and-options)). A spec or a formula reads one as `c.name`:

```yaml
costPerMile: 18.29                                                   # cents per mile
Taxi_waitTime_mean: {1: 5.5, 2: 9.5, 3: 13.3, 4: 17.3, 5: 26.5}      # by area type
fare_factor: {WALK_LOC: 1.0, WALK_HVY: 1.0}                          # by alternative
nonmotorized: [WALK, BIKE]                                           # a list: is it one of these?
```

A value is a number, a table of numbers keyed by a code (a whole number or a word), or a
[list](#lists). There is no single text and no nesting, so a purpose name stays in the spec; a note is a
YAML comment. A table is read with an index, as a parameter is:

```yaml
utilities:
  - p.b_cost * od.DIST * c.costPerMile / 100       # one number
  - p.b_wait * c.Taxi_waitTime_mean[chooser.area]  # a table, by the data
  - p.b_fare * c.fare_factor[alt] * od.FARE        # a table, by the alternative
```

Where `c.name` can be read: spec utilities, attributes, availability, filters, the `supply:` of
`shadow_pricing:` and `prepare:` formulas, and the derived columns and `checks:` of `entities.yaml`. A table needs
a value for each key the data or the alternatives take; one with no value is an error that names the key.

### Lists


A list names some codes, read with `in` or `not in`.

```yaml
# constants.yaml
nonmotorized: [WALK, BIKE]
family_households: [1, 2, 3]
```

```yaml
# in a spec or a formula
- p.b_active * (trip.mode in c.nonmotorized)
```

```
family: HHT in c.family_households        # a derived column, in entities.yaml
```

<details>
<summary>What a list holds, and where it can be read and changed</summary>

A list holds numbers or words, not both, and none twice. YAML reads `NO` and `ON` as false and true, so quote
such a word. A list is read nowhere else: `c.nonmotorized * 2` is an error. For a value for each code or option,
use a table.

A scenario gives a list whole, as `constants: {nonmotorized: [WALK, BIKE, SCOOTER]}`. A study, `find` and a
group of a scenario change numbers only. A list is written into the compiled kernel, as a list in the formula is,
so a model with a new list compiles its kernels once more.

</details>

A constant is not an estimate. Calibration changes coefficients, never a constant, and `p.` is the
name of a number to calibrate. A number is read at run time from the same array as the coefficients, so a
model with a new value does not compile its kernels again.

A project that [extends](changing-a-project.md#extending-another-project) another uses every `constants.yaml` of the chain, and for a name
given twice the nearest project wins; of a table, for a key. A project that holds only `costPerMile: 25` is a variant of
its parent. A new key is added to the table, with a note from `choicegraph check` when it looks misspelt.

`choicegraph config` lists every constant with the file it came from, and a saved run keeps the resolved
`constants.yaml` in its `config/`. A Python step reads one as `step.declarations.constants.values["costPerMile"]`. `choicegraph check` reports a `c.name` that doesn't exist, with the
nearest name, and a constant nothing reads. `choicegraph status` marks stale the steps that read
a constant whose value changed, also in the formula of a derived column, and what depends on them. In Python,
`m.with_constants({"costPerMile": 25})` gives the same call with another value, and works out
again only what reads it.

## Scenarios

A scenario is `scenarios/<name>.yaml`: only what differs from the base.

```yaml
# scenarios/free_bus.yaml
description: Bus fares removed
constants:
  fare_factor: {bus: 0.0}   # a table may give only the keys it changes
# also: coefficients (a CSV of the changed rows), inputs (another file, or the keys that change), skims, options
```

```console
$ choicegraph run . --scenario free_bus
```

writes `runs/free_bus/` with the base's seed. Because random draws are keyed to each chooser, a
chooser whose options didn't change makes the same choice in every scenario. A scenario key that
names no constant, model or coefficient is an error, because it would change nothing, and so is a
key that would change the seed, the steps or the household sample. [Scenarios](https://cg.amarin.dev/stable/scenarios.html)
has the whole page.
