"""A project and its run: what its files declare, the tables, the steps, and what a run leaves.

Each folder is a layer. Its modules import from the folders above it in this list, from `reporting/`, and from the
library of choice models that is the package's own folder; tests/test_layout.py checks that.

    tables/      what is worked out from tables alone: formulas, named numbers, summaries, trip matrices
    packages/    what a package of a project declares: tables, links, steps, extensions, the run order
    world/       what a run holds: its tables, its skims and its choice log
    choices/     running a choice model on rows of choosers
    steps/       the types of step a package lists, reading a package's files into them, and what a step is given
    settings/    what the project's own files set: project.yaml, local.yaml, scenarios, studies, calibrations
    check/        the model system as a graph: its problems, its drawings and its traces
    saved/       runs on disk, and carrying on from one
    panels/      what a run's models and summaries show as tables, for everyone or under any filter
    project.py   `Project`: one run, step by step, in one process
    parallel/    one run in blocks of households, on several processes
    calibration/ moving coefficients until the summaries of a run meet their targets
    estimation/  fitting the models' coefficients to what a survey's people chose
    dashboard/   many saved runs beside a base, for everyone or a part of the population
    validation/  a saved base run beside data that no calibration or estimation used
    exploring/   what is looked at before a calibration or an estimation, and what to doubt after one
    diary/       one household of a saved run: its people's day, every choice behind it, and what each was made from

The modules beside project.py are the commands, one each: launch.py (`choicegraph run` and `choicegraph.run`),
side_by_side.py (several runs at once), study.py (`choicegraph study`) with study_results.py and study_page.py (what its
runs say, and the page of it), calibrating.py (`choicegraph calibrate` and `choicegraph.Calibration`) and estimating.py
(`choicegraph.Estimation`), compile_kernels.py, benchmark.py (`choicegraph benchmark`), compare.py with compare_runs.py (which runs,
and `choicegraph.compare`) and compare_benefits.py (who gains), prune.py (`choicegraph prune`), status.py,
data_check.py (`choicegraph check --data`), validate.py (`choicegraph validate`), reuse.py (the steps that a scenario takes from the run it starts from), new.py, own_files.py (`copy`) and
agent_skills.py. They may use every layer.
"""
