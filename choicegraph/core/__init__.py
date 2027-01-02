"""A project and its run: what its files declare, the tables, the steps, and what a run leaves.

Each folder is a layer. Its modules import from the folders above it in this list, from `reporting/`, and from the
library of choice models that is the package's own folder; tests/test_layout.py checks that.

    tables/      what is worked out from tables alone: formulas, named numbers, summaries, trip matrices
    packages/    what a package of a project declares: tables, links, steps, extensions, the run order
    world/       what a run holds: its tables, its skims and its choice log
    choices/     running a choice model on rows of choosers
    steps/       the types of step a package lists, reading a package's files into them, and what a step is given
    settings/    what the project's own files set: project.yaml, local.yaml, scenarios, studies, calibrations
    editing/      changing a project's files in place, a few lines at a time, for the app and for Python
    check/        the model system as a graph: its problems, its drawings and its traces
    saved/       runs on disk, and carrying on from one
    result_tables/      what a run's models and summaries show as tables, for everyone or under any filter
    project.py   `Project`: one run, step by step, in one process
    parallel/    one run in blocks of households, on several processes
    calibration/ moving coefficients until the summaries of a run meet their targets
    estimation/  fitting the models' coefficients to what a survey's people chose
    compare_results/   many saved runs beside a base, for everyone or a part of the population
    validation/  a saved base run beside data that no calibration or estimation used
    fit_checks/   what is looked at before a calibration or an estimation, and what to doubt after one
    explain/       one household of a saved run: its people's day, every choice behind it, and what each was made from

The modules beside project.py are the commands. They may use every layer, and each is named here:

- one run: start_run.py (`choicegraph run` and `choicegraph.run`), compile_kernels.py, data_check.py (`check --data`), status.py
- several runs: several_runs.py (several at once), extra_runs.py (a few that answer one question), reused_steps.py (the steps that a
  scenario takes from the run it starts from), tune.py (how many blocks at once are best on this machine)
- a study: study.py, study_plan.py (its runs, before any is made), study_results.py and study_page.py (what they say)
- runs beside a base: compare.py, compare_runs.py (which runs, and `choicegraph.compare`), compare_many.py,
  compare_printout.py (what is printed), compare_benefits.py (who gains), change_by_part.py and change_by_part_printout.py (what each part did)
- the value that meets a goal: find.py, find_ask.py (the question), find_search.py (what to try next)
- against data: calibration_run.py (`choicegraph.Calibration`), estimation_run.py (`choicegraph.Estimation`), validate.py
- a project's folder: new.py, examples.py, copy_step_files.py (`copy`), prune.py, agent_skills.py (`skills`)
- the computer: benchmark.py

An extension's own commands, such as the ActivitySim import and comparison, may use every layer too.
"""
