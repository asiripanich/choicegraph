<!-- Generated from the parser in choicegraph/cli.py by scripts/update_skills.py. Do not edit. -->

# choicegraph commands

Each command with its options, as `choicegraph COMMAND --help` prints them.

## choicegraph

```text
usage: choicegraph [-h] [--version]
                   {graph,ui,mcp,check,estimate,config,list,prune,compare,compare
                   activitysim,calibrate,new,copy,promote,import,trace,fetch,status,validate,compile,run,tune,benchmark,study,find,explain,coefficients,spec,tables,schema,skills}
                   ...

Declare, check, draw, run and explain choice models.

positional arguments:
  {graph,ui,mcp,check,estimate,config,list,prune,compare,compare activitysim,calibrate,new,copy,promote,import,trace,fetch,status,validate,compile,run,tune,benchmark,study,find,explain,coefficients,spec,tables,schema,skills}
    graph               draw the model system: entities, links, models, inputs and run order
    ui                  open the project in the app, in your browser: the run order, each model's
                        utilities and coefficients
    mcp                 let an AI assistant on this computer, such as the Claude desktop app, read
                        a project's totals, write scenarios and run them (Model Context Protocol;
                        needs choicegraph[mcp])
    check               check declarations, models, links and measures; --data checks the input
                        tables and skims too
    estimate            experimental: fit a model's coefficients to what a survey's people chose
    config              print what project.yaml resolves to, each value with the file it came from
                        (no run)
    list                list the project's saved runs: name, status, time, memory, households,
                        disk
    prune               free the disk that the runs take: lists what can go, and deletes only what
                        you ask for
    compare             scenarios' runs beside their base run: summaries, trips, roads, time and
                        memory
    compare activitysim
                        whether each model of a project chooses what ActivitySim chose, from its
                        output folder
    calibrate           move coefficients until summaries meet their targets: calibrate NAME reads
                        calibrations/NAME/calibration.yaml
    new                 make a project folder with every file of a starter, yours to edit
                        (--extends: only your changes)
    copy                copy one step's files (its spec, coefficients) from the project's parent
                        into it, to edit them
    promote             make a scenario the project, and keep what the project is now as a
                        scenario: every one keeps its numbers
    import              turn another tool's configs into a project: import activitysim CONFIGS OUT
    trace               where a column comes from and which steps use it: trace tours.cars
    fetch               download the data files that the project lacks, from the addresses in its
                        project.yaml
    status              which steps of a saved run an edit made stale; no data is loaded
    validate            compare the saved base run with data that no calibration or estimation
                        used, and write a report
    compile             build the kernels the project's models need, so that runs start warm; no
                        data is loaded
    run                 run the project in its run order
    tune                find how many blocks of households are best run at once on this machine,
                        and save it as max_workers: in local.yaml
    benchmark           time the project on this computer: how long a run takes and how much
                        memory it needs (tune, not this, finds and saves how many blocks to run at
                        once)
    study               run the project many times with uncertain numbers drawn, and say how far
                        its results can move and why
    find                find the value of one number at which a result is what you want, by
                        running the model
    explain             why choosers chose what they chose, from a saved run
    coefficients        print a spec's coefficients: by key and alternative for p.name[..., alt]
    spec                show how a model spec reads: spec show SPEC prints its terms and
                        attributes
    tables              describe every table, as a page or as Markdown: its columns, units,
                        ranges, codes and links
    schema              write JSON Schemas so editors check and complete the project's YAML
    skills              install or list the agent skills this version ships, for the agents that
                        write specs and projects

options:
  -h, --help            show this help message and exit
  --version             show program's version number and exit
```

### choicegraph graph

```text
usage: choicegraph graph [-h] [-o OUT] [--format {mermaid,dot,json,svg,html}]
                         [--packages PACKAGES] [--flow FLOW] [--io]
                         [project]

positional arguments:
  project               project folder (default: the project this folder is in)

options:
  -h, --help            show this help message and exit
  -o OUT, --out OUT     file to write; the format follows the extension (.html .svg .dot .json
                        .mmd .md). Without it, Mermaid goes to stdout
  --format {mermaid,dot,json,svg,html}
  --packages PACKAGES   comma-separated subset of packages
  --flow FLOW           the flow of run: to draw, by name (default: the first one in project.yaml)
  --io                  in .svg, also draw a line from each step to the entities it chooses,
                        chooses from and writes
```

### choicegraph ui

```text
usage: choicegraph ui [-h] [--port PORT] [--no-open] [--flow FLOW] [project]

positional arguments:
  project      project folder (default: the project this folder is in; where there is none, a page
               to open or make one)

options:
  -h, --help   show this help message and exit
  --port PORT  the port on 127.0.0.1 (default: a free one)
  --no-open    print the address but do not open a browser
  --flow FLOW  the flow of run: to show, by name (default: the first one in project.yaml)
```

### choicegraph mcp

```text
usage: choicegraph mcp [-h] [--flow FLOW] [--name NAME] [--share-survey NAME] [project]

Let an AI assistant on this computer use a project: it reads totals, writes new scenarios and runs
them. The program starts this command by itself; type it in a terminal to read how to connect one.

positional arguments:
  project              project folder (default: the project this folder is in)

options:
  -h, --help           show this help message and exit
  --flow FLOW          the flow of run: to use, by name (default: the first one in project.yaml)
  --name NAME          what you call the project in the chat, such as brisbane, when you connect
                       several; the AI sees it
  --share-survey NAME  let the AI see records of this survey, not only its shares (give it once
                       for each survey). They go to the company behind the AI assistant, which the
                       survey's agreement may forbid
```

### choicegraph check

```text
usage: choicegraph check [-h] [--packages PACKAGES] [--flow FLOW] [--scenario NAME|FILE]
                         [--calibration NAME] [--option OPTION] [--data] [--sample N|PERCENT|IDS]
                         [--inputs-dir FOLDER] [--skims-dir FOLDER] [--blocks] [-v]
                         [--estimation NAME] [--validation]
                         [project]

positional arguments:
  project               project folder (default: the project this folder is in)

options:
  -h, --help            show this help message and exit
  --packages PACKAGES   comma-separated subset of packages
  --flow FLOW           the flow of run: to check, by name (default: the first one in
                        project.yaml)
  --scenario NAME|FILE  check the project with scenarios/NAME.yaml, or the scenario file FILE
                        (.yaml), applied, and the coefficient rows it changes
  --calibration NAME    also check calibrations/NAME/calibration.yaml and say what it would do:
                        its shifts, where a pass starts and stops, and the models each target is
                        worked out from. Writes calibrations/NAME/parameters.csv, every cell that
                        may move with its file, value, bounds, group and the targets it is linked
                        to
  --option OPTION       one of the project's own options, name=value (repeatable)
  --data                also load the data and check it: every table against entities.yaml, and
                        the skims that steps read. Every household, whatever sample: says, unless
                        --sample is given. No model runs, but loading runs the project's python:
                        and data: functions
  --sample N|PERCENT|IDS
                        the households to use: a number or a share of them at random (1000, 10%),
                        ids ('[12, 15]'), a CSV or parquet file of ids, or all (over sample: in
                        project.yaml and local.yaml)
  --inputs-dir FOLDER   the folder of the input files (default: inputs/ in the project;
                        inputs_dir: in local.yaml keeps another)
  --skims-dir FOLDER    the folder of the skim stores (default: the inputs folder; skims_dir: in
                        local.yaml keeps another)
  --blocks              also show the phase each step would run in under `run --blocks`: where the
                        blocks start, which steps are put off, and what a run in blocks cannot do
  -v, --verbose         also list the files the project replaces and adds, what the kernels are
                        given from NumPy, and what the inputs must hold
  --estimation NAME     check estimations/NAME/estimation.yaml and its survey project instead:
                        that each model can be computed alone, that the survey's files hold what
                        was observed, and which coefficients would be fitted
  --validation          check validation/validation.yaml instead, from the files alone: its keys,
                        its CSVs, the summaries and traffic counts it names. `choicegraph
                        validate` compares a saved run with it
```

### choicegraph estimate

```text
usage: choicegraph estimate [-h]
                            [--bundle-only | --accept | --keep-as SCENARIO | --new SPECIFICATION | --compare [SPECIFICATION ...]]
                            [--specification SPECIFICATION] [--model MODEL] [--look [COLUMN]]
                            [--coefficients]
                            name [project]

positional arguments:
  name                  the estimation: estimations/NAME/estimation.yaml
  project               project folder (default: the project this folder is in)

options:
  -h, --help            show this help message and exit
  --bundle-only         write what each model computes from the survey to runs/NAME/estimation/
                        and stop, with nothing fitted
  --accept              run nothing: make the values of the last fit the project's own, each where
                        the value it replaces stands: in the project's CSV, or under coefficients:
                        in project.yaml
  --keep-as SCENARIO    run nothing: make the fitted --specification a scenario of the project,
                        whose own model stays as it is
  --new SPECIFICATION   run nothing: make a specification, another way to write a model, in
                        estimations/NAME/specifications/. It starts as the project's model is now,
                        or as the --specification that is named
  --compare [SPECIFICATION ...]
                        run nothing: list the specifications with what each fit found, and say
                        which of two fits better: the project's own model and the one named, or
                        the two named
  --specification SPECIFICATION
                        fit this one of estimations/NAME/specifications/ and not the project's own
                        model. With --accept it takes the place of the project's model, which is
                        kept as a specification
  --model MODEL         with --new: a model of the estimation to write another way; give it again
                        for more (default: the first)
  --look [COLUMN]       run nothing: by which columns the saved base run is furthest from the
                        survey; with a column, what its groups chose in the survey and in the run
                        (distance is one)
  --coefficients        run nothing: the coefficients of the models, what each is of and worth in
                        minutes of travel
```

### choicegraph config

```text
usage: choicegraph config [-h] [--option OPTION] [--sample N|PERCENT|IDS] [--inputs-dir FOLDER]
                          [--skims-dir FOLDER] [--scenario NAME|FILE]
                          [project]

positional arguments:
  project               project folder (default: the project this folder is in)

options:
  -h, --help            show this help message and exit
  --option OPTION       option, name=value, as a run would be given it (repeatable)
  --sample N|PERCENT|IDS
                        the households to use: a number or a share of them at random (1000, 10%),
                        ids ('[12, 15]'), a CSV or parquet file of ids, or all (over sample: in
                        project.yaml and local.yaml)
  --inputs-dir FOLDER   the folder of the input files (default: inputs/ in the project;
                        inputs_dir: in local.yaml keeps another)
  --skims-dir FOLDER    the folder of the skim stores (default: the inputs folder; skims_dir: in
                        local.yaml keeps another)
  --scenario NAME|FILE  show the project with scenarios/NAME.yaml, or the scenario file FILE
                        (.yaml), applied, as its run would see it
```

### choicegraph list

```text
usage: choicegraph list [-h] [project]

positional arguments:
  project     the project folder (default: the one this folder is in)

options:
  -h, --help  show this help message and exit
```

### choicegraph prune

```text
usage: choicegraph prune [-h] [--failed] [--checkpoints] [--detail] [--run NAME] [--yes] [project]

With none of --failed, --checkpoints, --detail and --run it lists what can go and deletes nothing.
It never touches inputs, skims or models, nor a run that is going.

positional arguments:
  project        the project folder (default: the one this folder is in)

options:
  -h, --help     show this help message and exit
  --failed       delete the runs that failed or were stopped
  --checkpoints  delete the checkpoints of runs; of a run that others start from, only with --run
  --detail       delete the tables and choices of finished runs; their results stay, but Explain
                 and new filters do not
  --run NAME     this run: alone, all of it; with --failed, --checkpoints or --detail, that of it.
                 Can be given again
  --yes          delete without asking first
```

### choicegraph compare

```text
usage: choicegraph compare [-h] [--base RUN] [--segment NAME] [--models] [--anyway] [--benefits]
                           [--by TABLE.COLUMN] [--parts] [--again] [--at-once N]
                           [--memory GB|PERCENT] [--cores N]
                           run[,run...] [project]

positional arguments:
  run[,run...]         the scenario's run: its folder or its name, such as dearer_driving; several
                       are printed in one table, a column each, beside a column of the run that
                       they are compared with
  project              the project folder (default: the one this folder is in)

options:
  -h, --help           show this help message and exit
  --base RUN           the run to compare it with, or all of several (default: each one with the
                       run that run --base gave, else with that of the scenario that it starts
                       from, else with that of its flow without a scenario, base)
  --segment NAME       compare a part of the population: a segment of the project's segments.yaml,
                       such as low_income; the tables have every model's choices too, and go to
                       runs/NAME/compare/SEGMENT
  --models             of one run, what every model chose too, as for several: the shares of its
                       alternatives, or of its bins of distance and time
  --anyway             compare runs of different households or seeds too; much of the change is
                       then the sample or the random draws
  --benefits           who gains and who loses, in money and minutes a day: for everyone and for
                       each group of --by. The runs need method: eet, and the project a model that
                       says what a dollar is worth (benefits: in its spec)
  --by TABLE.COLUMN    with --benefits, what the groups are of, such as persons.age, or groups for
                       those that the scenario changes something for alone (default: these where
                       it has some, else the income of the households)
  --parts              of one scenario that changes several things: how much of its change each of
                       them did. This runs the scenario with some of its changes and without the
                       others, as often as it takes to tell them apart (4 runs of 2 changes, 8 of
                       3, 2 more for each one after that; the scenario and its base run are two of
                       them), and keeps the runs in runs/NAME-parts for the next time. `parts:` in
                       the scenario's file names the changes, and puts together those that belong
                       together
  --again              with --parts, make its runs again, also those that are there
  --at-once N          with --parts, how many runs go at the same time
  --memory GB|PERCENT  with --parts, the memory that its runs may use together
  --cores N            with --parts, the processor cores that its runs may use together
```

### choicegraph compare activitysim

```text
usage: choicegraph compare activitysim [-h] [--model NAME] [--base-seed N] [-o FOLDER]
                                       [--inputs-dir FOLDER] [--skims-dir FOLDER]
                                       output [project]

Run each model of the project from the tables of a finished ActivitySim 1.6 run, as they stood
just before ActivitySim ran that model, with the random numbers ActivitySim drew, and list every
choice and column that differs. The exit code: 0 nothing is left to look into, as all that was
compared is the same but for rounding and known faults of ActivitySim's own (the report says what
was not compared), 1 something is: a difference, a choice that others had to make, a model that
the project lacks or that could not run, a step of its own that changes ActivitySim's columns or
what a compared model reads, or steps in another order, 2 the two cannot be compared (the message
says why).

positional arguments:
  output                the output folder of the ActivitySim run, which holds
                        pipeline.parquetpipeline/
  project               a project with the run's input files (default: the one this folder is in)

options:
  -h, --help            show this help message and exit
  --model NAME          only this model, by either side's name (repeatable), with the utilities of
                        its first differing choices
  --base-seed N         rng_base_seed of the ActivitySim run, when its settings.yaml has one
                        (default: 0, as ActivitySim's)
  -o FOLDER, --out FOLDER
                        where the files of differences go (default: compare-activitysim/ here)
  --inputs-dir FOLDER   the folder of the input files (default: inputs/ in the project;
                        inputs_dir: in local.yaml keeps another)
  --skims-dir FOLDER    the folder of the skim stores (default: the inputs folder; skims_dir: in
                        local.yaml keeps another)
```

### choicegraph calibrate

```text
usage: choicegraph calibrate [-h] [--option OPTION] [--sample N|PERCENT|IDS] [--inputs-dir FOLDER]
                             [--skims-dir FOLDER] [--passes N] [--resume] [--name NAME] [--accept]
                             [--look [COLUMN]] [--moves] [--compare [TRY ...]] [--cores N]
                             NAME [project]

positional arguments:
  NAME                  a folder of calibrations/, which holds calibration.yaml
  project               project folder (default: the project this folder is in)

options:
  -h, --help            show this help message and exit
  --option OPTION       one of the project's own options, name=value (repeatable)
  --sample N|PERCENT|IDS
                        the households to use: a number or a share of them at random (1000, 10%),
                        ids ('[12, 15]'), a CSV or parquet file of ids, or all (over sample: in
                        project.yaml and local.yaml)
  --inputs-dir FOLDER   the folder of the input files (default: inputs/ in the project;
                        inputs_dir: in local.yaml keeps another)
  --skims-dir FOLDER    the folder of the skim stores (default: the inputs folder; skims_dir: in
                        local.yaml keeps another)
  --passes N            runs from the checkpoint at most (default: the file's)
  --resume              carry on from the last pass of this calibration, when it was stopped,
                        failed or used up its passes; --passes counts the ones done too, and the
                        run's options (--sample) are the ones it had
  --name NAME           the run's name: saved to runs/NAME (default: the calibration's name). With
                        --look, the saved run to look at
  --accept              run nothing: make the coefficients the calibration found the project's
                        own, cell by cell, and take its scenario away
  --look [COLUMN]       run nothing: the targets beside the saved base run (beside its own run,
                        for a try that has one) and, where the calibration has a survey, by which
                        columns the model is furthest from it; with a column, what its groups
                        chose in the survey and in the run (distance is one)
  --moves               run nothing: what may move and how far, and what that is worth in minutes
                        of travel
  --compare [TRY ...]   run nothing: list the tries of the calibration with what each found, and
                        two that are named row by row (a try is calibrations/NAME/tries/TRY.yaml,
                        and is run as NAME.TRY)
  --cores N             the cores the run may use in all: every thread pool (Numba, BLAS, OpenMP,
                        Polars) and every process (--workers, blocks at once, the shared phase,
                        kernel compiling) is held to N; --cores 1 is one process on one thread, on
                        macOS too. --workers above N is cut to N, and each of W workers gets N//W
                        threads. The command starts itself again once with the pools sized, a
                        second or two. Default: cores: in local.yaml, else every core
```

### choicegraph new

```text
usage: choicegraph new [-h] [--from STARTER | --extends STARTER] [--scenario NAME] [--alone]
                       [--with-inputs]
                       name

positional arguments:
  name               the new project's folder

options:
  -h, --help         show this help message and exit
  --from STARTER     copy every file of this starter (mtc, sandag), example (brisbane, arc, ...)
                     or project folder (default mtc)
  --extends STARTER  hold only what you change: the rest is read from this starter or project
                     folder, with its later fixes
  --scenario NAME    with --from: the project as this scenario of it is, with the scenarios that
                     start from that one
  --alone            with --scenario: without those scenarios
  --with-inputs      with --scenario: copy the input files too (by default the new project reads
                     them where they are)
```

### choicegraph copy

```text
usage: choicegraph copy [-h] [--project PROJECT] STEP [STEP ...]

positional arguments:
  STEP               a step's name, such as tour_mode_choice

options:
  -h, --help         show this help message and exit
  --project PROJECT  the project folder (default: the one this folder is in)
```

### choicegraph promote

```text
usage: choicegraph promote [-h] [--project PROJECT] [--keep-as NAME] [--others {keep,follow}] NAME

Make a scenario the project. The project as it is now becomes a scenario, of the name that --keep-
as gives, and the scenarios that start from the project start from that one. So every scenario
keeps its numbers, and the saved runs go along under their new names: none has to run again. To
make the kept one the project is the way back.

positional arguments:
  NAME                  a scenario of the project, such as 2050

options:
  -h, --help            show this help message and exit
  --project PROJECT     the project folder (default: the one this folder is in)
  --keep-as NAME        what the project of now is called as a scenario from then on, such as
                        today (default: the description: in project.yaml, where that is a name)
  --others {keep,follow}
                        the other scenarios that start from the project: keep their numbers, and
                        start from the one that is kept (default), or follow: go on from the
                        project, with its new numbers, and need a new run
```

### choicegraph import

```text
usage: choicegraph import [-h] {activitysim} ...

positional arguments:
  {activitysim}
    activitysim  an ActivitySim configs folder into a project folder, and import_report.md of what
                 is left

options:
  -h, --help     show this help message and exit
```

#### choicegraph import activitysim

```text
usage: choicegraph import activitysim [-h] [--configs-dir DIR] [--name NAME] configs out

positional arguments:
  configs            the configs folder (the first of activitysim run's -c flags)
  out                the new project folder

options:
  -h, --help         show this help message and exit
  --configs-dir DIR  more configs folders, as activitysim run's later -c flags: a file is taken
                     from the first folder that has it
  --name NAME        the project's name (default: the configs folder's example)
```

### choicegraph trace

```text
usage: choicegraph trace [-h] [--packages PACKAGES] [--json] column [project]

positional arguments:
  column               table.column, such as tours.tour_mode
  project              project folder (default: the project this folder is in)

options:
  -h, --help           show this help message and exit
  --packages PACKAGES  comma-separated subset of packages
  --json               print the steps as JSON
```

### choicegraph fetch

```text
usage: choicegraph fetch [-h] [--only NAME] [--all] [--run] [--again] [--file ARCHIVE]
                         [--option OPTION] [--inputs-dir FOLDER] [--skims-dir FOLDER]
                         [project]

positional arguments:
  project              project folder (default: the project this folder is in)

options:
  -h, --help           show this help message and exit
  --only NAME          one entry of fetch:, by its name, also when no run needs its files
  --all                every entry of fetch: whose files are not there, needed or not
  --run                run the commands under fetch: too: they are the project's own code, so
                       trust who wrote it
  --again              bring files that are there too, and write over them
  --file ARCHIVE       take the archive from this file and download nothing (with --only NAME)
  --option OPTION      one of the project's own options, name=value (repeatable)
  --inputs-dir FOLDER  the folder of the input files (default: inputs/ in the project; inputs_dir:
                       in local.yaml keeps another)
  --skims-dir FOLDER   the folder of the skim stores (default: the inputs folder; skims_dir: in
                       local.yaml keeps another)
```

### choicegraph status

```text
usage: choicegraph status [-h] [--flow FLOW] [--scenario NAME|FILE] [--json] [run] [project]

positional arguments:
  run                   a saved run: its folder or its name (default base)
  project               the project folder (default: the one the run was made from)

options:
  -h, --help            show this help message and exit
  --flow FLOW           the flow of run: to compare the run with, by name (default: the flow the
                        run ran)
  --scenario NAME|FILE  the scenario to compare the run with (default: the scenario the run ran,
                        if any)
  --json                print the stale steps as JSON
```

### choicegraph validate

```text
usage: choicegraph validate [-h] [project]

Compare the saved base run with the data of validation/validation.yaml: shares and totals of a
survey or a census, and traffic counts. No model runs and no coefficient moves. It writes
report.html, measures.csv and rows.csv into the run's validation/ folder. Data that a calibration
or an estimation used is shown apart and not counted. Only a base run is validated, never a
scenario's. `check` finds mistakes in files and `compare activitysim` compares choices with
ActivitySim's; `validate` compares with the real world.

positional arguments:
  project     project folder (default: the project this folder is in)

options:
  -h, --help  show this help message and exit
```

### choicegraph compile

```text
usage: choicegraph compile [-h] [--packages PACKAGES] [--flow FLOW] [--option OPTION]
                           [--sample N|PERCENT|IDS] [--inputs-dir FOLDER] [--skims-dir FOLDER]
                           [--processes PROCESSES] [--list] [--cores N]
                           [project]

positional arguments:
  project               project folder (default: the project this folder is in)

options:
  -h, --help            show this help message and exit
  --packages PACKAGES   comma-separated subset of packages
  --flow FLOW           the flow of run: to compile for, by name (default: the first one in
                        project.yaml)
  --option OPTION       one of the project's own options, name=value (repeatable)
  --sample N|PERCENT|IDS
                        the households to use: a number or a share of them at random (1000, 10%),
                        ids ('[12, 15]'), a CSV or parquet file of ids, or all (over sample: in
                        project.yaml and local.yaml)
  --inputs-dir FOLDER   the folder of the input files (default: inputs/ in the project;
                        inputs_dir: in local.yaml keeps another)
  --skims-dir FOLDER    the folder of the skim stores (default: the inputs folder; skims_dir: in
                        local.yaml keeps another)
  --processes PROCESSES
                        kernels to compile at once, in separate processes (default 4 or fewer)
  --list                say which kernels there are and compile none
  --cores N             the cores the run may use in all: every thread pool (Numba, BLAS, OpenMP,
                        Polars) and every process (--workers, blocks at once, the shared phase,
                        kernel compiling) is held to N; --cores 1 is one process on one thread, on
                        macOS too. --workers above N is cut to N, and each of W workers gets N//W
                        threads. The command starts itself again once with the pools sized, a
                        second or two. Default: cores: in local.yaml, else every core
```

### choicegraph run

```text
usage: choicegraph run [-h] [--packages PACKAGES] [--flow FLOW] [--scenario NAME|FILE] [--seed K]
                       [--seeds N] [--cold] [--base RUN] [--mode {micro,fractional}]
                       [--sample N|PERCENT|IDS] [--inputs-dir FOLDER] [--skims-dir FOLDER]
                       [--option OPTION] [--name NAME] [--out OUT] [--no-save] [--until STEP]
                       [--checkpoint STEPS] [--checkpoint-keep {all,latest}] [--resume-after STEP]
                       [--from FOLDER] [--workers N] [--blocks B] [--memory GB|PERCENT]
                       [--at-once N] [--cores N] [--heartbeat SECONDS] [-q] [--verbose]
                       [--no-compile]
                       [project]

positional arguments:
  project               the project folder (default: the project this folder is in; left out with
                        --from, which knows it)

options:
  -h, --help            show this help message and exit
  --packages PACKAGES   comma-separated subset of packages
  --flow FLOW           the flow of run: to run, by name (default: the first one in project.yaml;
                        the run is then named after the flow unless --name is given, when it is
                        not the default flow)
  --scenario NAME|FILE  run the project with scenarios/NAME.yaml applied, or with the scenario
                        file FILE, a path that ends in .yaml: the constants, coefficients, inputs,
                        skims and options it changes. The run is saved to runs/NAME (the file's
                        name without .yaml) unless --name is given, and keeps the base's seed.
                        Several, a,b, run side by side
  --seed K              the seed of the random draws, instead of project.yaml's seed:
  --seeds N             run the project, or each scenario of --scenario, N times, with the seed
                        and the ones after it, each saved to runs/NAME/seed_K. Run the base and a
                        scenario with the same --seeds, and compare gives the range of each change
  --cold                run every step of a scenario, its loop from the project's skims and its
                        shadow prices afresh, as the base run did, instead of taking the steps
                        before its change, the final road times and the prices from the base run
  --base RUN            the run that a scenario takes the steps before its change from, and starts
                        from the final road times and shadow prices of: a run's name or its folder
                        (default: the run of the scenario that it starts from, else the run of its
                        flow without a scenario, base). compare then puts the run beside that one
  --mode {micro,fractional}
                        default micro
  --sample N|PERCENT|IDS
                        the households to use: a number or a share of them at random (1000, 10%),
                        ids ('[12, 15]'), a CSV or parquet file of ids, or all (over sample: in
                        project.yaml and local.yaml)
  --inputs-dir FOLDER   the folder of the input files (default: inputs/ in the project;
                        inputs_dir: in local.yaml keeps another)
  --skims-dir FOLDER    the folder of the skim stores (default: the inputs folder; skims_dir: in
                        local.yaml keeps another)
  --option OPTION       one of the project's own options, name=value (repeatable)
  --name NAME           the run's name: it is saved to PROJECT/runs/NAME (default base). A rerun
                        under the same name replaces that run; another name keeps both
  --out OUT             save the run to exactly this folder, instead of PROJECT/runs/NAME
  --no-save             keep nothing: the run's files go to a temporary folder that is removed
                        when it ends
  --until STEP          stop before this step and save a checkpoint to the run's folder, to carry
                        on from with --from
  --checkpoint STEPS    save a checkpoint to the run's state/checkpoints/ folder after these steps
                        as the run goes: all, stages (the last step of each stage), none or step
                        names a,b (default: checkpoints: under save: in project.yaml, else stages
                        for a run that scenarios start from)
  --checkpoint-keep {all,latest}
                        latest leaves only the newest checkpoint folder, for tight disks
  --resume-after STEP   with --from a run's folder: carry on from the checkpoint made after this
                        step (default: the latest before the first step that `choicegraph status`
                        calls stale)
  --from FOLDER         carry on from a checkpoint (made with --until or --checkpoint: the folder
                        of the run or of one checkpoint), through the rest of the run; --name (or
                        --out) then gets the finished run and the checkpoint is left as it was
  --workers N           run N blocks of households at the same time (a number; 1: one after
                        another; auto: as many as the cores, up to 8 or half of them, in blocks
                        however small the run). The shared phase (steps where households meet)
                        runs on N processes too when shadow prices are the only place they meet,
                        else on one. The choices are the same as in one piece. Default: as many as
                        the cores (up to 8, or half of them) and the memory allow, and one piece
                        for a run so small that blocks would save little time
  --blocks B            the number of blocks of households, instead of the one --memory (or
                        --workers) picks; the peak memory is set by the size of a block. Rarely
                        needed
  --memory GB|PERCENT   the memory the run may use, in GB (16 or 16GB) or as a percent of the
                        machine's memory (80%), of its own (the skims, which every process shares,
                        are not counted). choicegraph picks how many blocks of households to run,
                        and how many at once, to stay under it. Default: local.yaml's memory:,
                        else the memory available at start less 10% of the machine's. --workers
                        and --blocks override
  --at-once N           with --seeds or several scenarios: how many runs go at the same time.
                        Default: as many as the memory (--memory) and the cores allow, else one
                        after another
  --cores N             the cores the run may use in all: every thread pool (Numba, BLAS, OpenMP,
                        Polars) and every process (--workers, blocks at once, the shared phase,
                        kernel compiling) is held to N; --cores 1 is one process on one thread, on
                        macOS too. --workers above N is cut to N, and each of W workers gets N//W
                        threads. The command starts itself again once with the pools sized, a
                        second or two. Default: cores: in local.yaml, else every core
  --heartbeat SECONDS   the seconds between the lines a run in blocks says how far it is (0:
                        none). Default: heartbeat: in local.yaml, else 120
  -q, --quiet           print no row per step
  --verbose             print what otherwise only goes to the run's run.log: a line for every step
                        of every block, what the project replaces of the extensions, and the plan
                        of the phases
  --no-compile          do not compile the kernels the cache lacks before the run starts (they
                        compile when a step first needs them; for tests and quick small runs).
                        `choicegraph compile` does it without a run
```

### choicegraph tune

```text
usage: choicegraph tune [-h] [--packages PACKAGES] [--flow FLOW] [--option OPTION]
                        [--sample N|PERCENT|IDS] [--inputs-dir FOLDER] [--skims-dir FOLDER]
                        [--memory GB] [--cores N] [--dry-run]
                        [project]

positional arguments:
  project               project folder (default: the project this folder is in)

options:
  -h, --help            show this help message and exit
  --packages PACKAGES   comma-separated subset of packages
  --flow FLOW           the flow of run: to time, by name (default: the first one in project.yaml)
  --option OPTION       one of the project's own options, name=value (repeatable)
  --sample N|PERCENT|IDS
                        the households to use: a number or a share of them at random (1000, 10%),
                        ids ('[12, 15]'), a CSV or parquet file of ids, or all (over sample: in
                        project.yaml and local.yaml)
  --inputs-dir FOLDER   the folder of the input files (default: inputs/ in the project;
                        inputs_dir: in local.yaml keeps another)
  --skims-dir FOLDER    the folder of the skim stores (default: the inputs folder; skims_dir: in
                        local.yaml keeps another)
  --memory GB           the memory a run may use, as for run (16, 16GB or 80%)
  --cores N             the cores the run may use in all: every thread pool (Numba, BLAS, OpenMP,
                        Polars) and every process (--workers, blocks at once, the shared phase,
                        kernel compiling) is held to N; --cores 1 is one process on one thread, on
                        macOS too. --workers above N is cut to N, and each of W workers gets N//W
                        threads. The command starts itself again once with the pools sized, a
                        second or two. Default: cores: in local.yaml, else every core
  --dry-run             time and say, and save nothing
```

### choicegraph benchmark

```text
usage: choicegraph benchmark [-h] [--runs N] [-o FOLDER] [--anyway] [--packages PACKAGES]
                             [--flow FLOW] [--scenario NAME|FILE] [--seed K]
                             [--sample N|PERCENT|IDS] [--inputs-dir FOLDER] [--skims-dir FOLDER]
                             [--option OPTION] [--memory GB] [--cores N] [--workers N]
                             [--blocks B] [--no-compile]
                             [project]

positional arguments:
  project               project folder (default: the project this folder is in)

options:
  -h, --help            show this help message and exit
  --runs N              timed runs; the middle one counts (default 3)
  -o FOLDER, --out FOLDER
                        where benchmark.json and each run's output go (default:
                        PROJECT/benchmarks/DATE-TIME). With a folder of an earlier benchmark of
                        the same flags, the runs that are done are kept
  --anyway              time the runs although the computer is on battery or busy; benchmark.json
                        says so
  --packages PACKAGES   comma-separated subset of packages
  --flow FLOW           the flow of run: to time, by name (default: the first one in project.yaml)
  --scenario NAME|FILE  time the project with this scenario, as for run
  --seed K              the seed of the random draws, instead of project.yaml's seed:
  --sample N|PERCENT|IDS
                        the households to use: a number or a share of them at random (1000, 10%),
                        ids ('[12, 15]'), a CSV or parquet file of ids, or all (over sample: in
                        project.yaml and local.yaml)
  --inputs-dir FOLDER   the folder of the input files (default: inputs/ in the project;
                        inputs_dir: in local.yaml keeps another)
  --skims-dir FOLDER    the folder of the skim stores (default: the inputs folder; skims_dir: in
                        local.yaml keeps another)
  --option OPTION       one of the project's own options, name=value (repeatable)
  --memory GB           the memory a run may use, as for run (16, 16GB or 80%)
  --cores N             the cores the run may use in all: every thread pool (Numba, BLAS, OpenMP,
                        Polars) and every process (--workers, blocks at once, the shared phase,
                        kernel compiling) is held to N; --cores 1 is one process on one thread, on
                        macOS too. --workers above N is cut to N, and each of W workers gets N//W
                        threads. The command starts itself again once with the pools sized, a
                        second or two. Default: cores: in local.yaml, else every core
  --workers N           blocks of households run at the same time, as for run
  --blocks B            the number of blocks of households, as for run
  --no-compile          time runs that do not compile their kernels, as for run
```

### choicegraph study

```text
usage: choicegraph study [-h] [--runs N] [--plan] [--again] [--flow FLOW] [--sample N|PERCENT|IDS]
                         [--inputs-dir FOLDER] [--skims-dir FOLDER] [--option OPTION]
                         [--at-once N] [--memory GB|PERCENT] [--cores N]
                         [NAME] [project]

Run studies/NAME.yaml: the project as it is, then again with each draw of the numbers the file
says are uncertain, and the same for its scenarios. Prints the range of the main results and the
input that moves each most; every result is in runs/NAME/ (report.html, ranges/, effects.csv).
Stopped, or given more --runs, the same command carries on from the runs that are there.

positional arguments:
  NAME                  the study: studies/NAME.yaml (left out: list them)
  project               the project folder (default: the project this folder is in)

options:
  -h, --help            show this help message and exit
  --runs N              how many draws to make, instead of the file's runs:
  --plan                check the study and say what varies, by how much and how many runs that
                        takes; run nothing
  --again               make every run again, also those that are there: needed once the project
                        or the ranges have changed. Leave it out to carry on a study that stopped
  --flow FLOW           the flow of run: to run, by name (default: the first one in project.yaml)
  --sample N|PERCENT|IDS
                        the households to use: a number or a share of them at random (1000, 10%),
                        ids ('[12, 15]'), a CSV or parquet file of ids, or all (over sample: in
                        project.yaml and local.yaml)
  --inputs-dir FOLDER   the folder of the input files (default: inputs/ in the project;
                        inputs_dir: in local.yaml keeps another)
  --skims-dir FOLDER    the folder of the skim stores (default: the inputs folder; skims_dir: in
                        local.yaml keeps another)
  --option OPTION       one of the project's own options, name=value (repeatable)
  --at-once N           how many runs go at the same time. Default: as many as the memory
                        (--memory) and the cores allow
  --memory GB|PERCENT   the memory all the runs may use together, as for choicegraph run. Default:
                        local.yaml's memory:, else the memory available
  --cores N             the cores the run may use in all: every thread pool (Numba, BLAS, OpenMP,
                        Polars) and every process (--workers, blocks at once, the shared phase,
                        kernel compiling) is held to N; --cores 1 is one process on one thread, on
                        macOS too. --workers above N is cut to N, and each of W workers gets N//W
                        threads. The command starts itself again once with the pools sized, a
                        second or two. Default: cores: in local.yaml, else every core
```

### choicegraph find

```text
usage: choicegraph find [-h] --between LOW HIGH --until TABLE[ROWS] --is GOAL [--value COLUMN]
                        [--within NEAR] [--runs N] [--keep SCENARIO] [--base RUN] [--name NAME]
                        [--again] [--flow FLOW] [--at-once N] [--memory GB|PERCENT] [--cores N]
                        NUMBER [project]

Find the value of one number of the project, such as a toll or a cost per mile, at which a result
is what you want: `choicegraph find costPerMile --between 18 73 --until 'trip_mode_choice[DRIVE*]'
--is -5%%`. Three values run at the same time, then one after another, each nearer, until the
result is near enough. The answer comes with the range that chance alone gives it. The runs are in
runs/NAME/; stopped, the same command carries on from them, and another goal for the same number
uses them again.

positional arguments:
  NUMBER               what to change: a constant (costPerMile), one number of a table of
                       constants (fare_factor[bus]), or skims by name (*_FAR), which are read
                       times the number
  project              the project folder (default: the project this folder is in)

options:
  -h, --help           show this help message and exit
  --between LOW HIGH   the lowest and the highest value to try, or changes from the project's own
                       as +10%
  --until TABLE[ROWS]  the result to watch: a table of the Results screen (a model's or a
                       summary's), and in brackets its rows, added up: * is any text, a|b either,
                       a/b one for each column that names the rows, and a nest is all its
                       alternatives
  --is GOAL            what the result is to be: a change from the base (-5%, +2000), or the value
                       itself (330000; 12% of a share)
  --value COLUMN       what to watch of the table: count (the default), share, mean ...
  --within NEAR        how near is near enough, as 0.1% or 500. Default: a hundredth of the way to
                       the goal
  --runs N             the most runs to make (default 10)
  --keep SCENARIO      write the answer as scenarios/SCENARIO.yaml
  --base RUN           the saved run to start from (default: the project's own, runs/base)
  --name NAME          the folder in runs/ for the runs (default: find- and the number's name)
  --again              make every run again, also those that are there
  --flow FLOW          the flow of run: to run, by name (default: the first one in project.yaml)
  --at-once N          how many runs go at the same time. Default: as many as the memory
                       (--memory) and the cores allow
  --memory GB|PERCENT  the memory all the runs may use together, as for choicegraph run. Default:
                       local.yaml's memory:, else the memory available
  --cores N            the cores the run may use in all: every thread pool (Numba, BLAS, OpenMP,
                       Polars) and every process (--workers, blocks at once, the shared phase,
                       kernel compiling) is held to N; --cores 1 is one process on one thread, on
                       macOS too. --workers above N is cut to N, and each of W workers gets N//W
                       threads. The command starts itself again once with the pools sized, a
                       second or two. Default: cores: in local.yaml, else every core
```

### choicegraph explain

```text
usage: choicegraph explain [-h] [--pass K] [--where WHERE] [--top TOP] [--detail]
                           [--what-if [PART=TIMES]] [--shares] [--analytic] [--by BY]
                           run model

positional arguments:
  run                   a saved run: its folder, or its name in this project's runs/
  model

options:
  -h, --help            show this help message and exit
  --pass K              explain pass K of the loop, not the last one (of a run made with save:
                        {passes: ...})
  --where WHERE         filter, e.g. chosen_zone=412 or option=bus (repeatable)
  --top TOP             how many reasons to name for and against (default 3)
  --detail              a table of every term, side by side with the best rivals
  --what-if [PART=TIMES]
                        what would have changed the choices, with the same random draws: every
                        part of the utility by itself, or one that counts so many times as much,
                        e.g. --what-if parking=2 (repeatable)
  --shares              print shares by option instead
  --analytic            with --shares: the shares the model's probabilities give, against the
                        logged choices and their z
  --by BY               with --analytic: a chooser column to group by (repeatable)
```

### choicegraph coefficients

```text
usage: choicegraph coefficients [-h] spec [names ...]

positional arguments:
  spec        a model's spec file; its coefficients: CSV is read
  names       parameters to show (default: all)

options:
  -h, --help  show this help message and exit
```

### choicegraph spec

```text
usage: choicegraph spec [-h] {show} ...

positional arguments:
  {show}
    show      print the terms by alternative, then the attribute grid

options:
  -h, --help  show this help message and exit
```

#### choicegraph spec show

```text
usage: choicegraph spec show [-h] [--width WIDTH] spec

positional arguments:
  spec           a model's spec file

options:
  -h, --help     show this help message and exit
  --width WIDTH  characters of an expression to print (default 40)
```

### choicegraph tables

```text
usage: choicegraph tables [-h] [--packages PACKAGES] [-o OUT] [project]

positional arguments:
  project              project folder (default: the project this folder is in)

options:
  -h, --help           show this help message and exit
  --packages PACKAGES  comma-separated subset of packages
  -o OUT, --out OUT    file to write: .html for a page, else Markdown; without it, the Markdown
                       goes to stdout
```

### choicegraph schema

```text
usage: choicegraph schema [-h] [--out OUT] [--vscode] [project]

positional arguments:
  project     project folder (default: the project this folder is in)

options:
  -h, --help  show this help message and exit
  --out OUT   folder for the schemas (default: PROJECT/.choicegraph/schemas)
  --vscode    also set yaml.schemas in PROJECT/.vscode/settings.json
```

### choicegraph skills

```text
usage: choicegraph skills [-h] {install,list} ...

positional arguments:
  {install,list}
    install       copy the skills into the project's .claude/skills (or --user, --dir), stamped
                  with this version
    list          list the skills this version ships, and whether the target holds them at this
                  version

options:
  -h, --help      show this help message and exit
```

#### choicegraph skills install

```text
usage: choicegraph skills install [-h] [--user] [--dir DIR] [project]

positional arguments:
  project     the project folder to put the skills in (default: the one this folder is in)

options:
  -h, --help  show this help message and exit
  --user      the user's ~/.claude/skills instead of a project
  --dir DIR   any folder to put the skills in
```

#### choicegraph skills list

```text
usage: choicegraph skills list [-h] [--user] [--dir DIR] [project]

positional arguments:
  project     the project folder to put the skills in (default: the one this folder is in)

options:
  -h, --help  show this help message and exit
  --user      the user's ~/.claude/skills instead of a project
  --dir DIR   any folder to put the skills in
```
