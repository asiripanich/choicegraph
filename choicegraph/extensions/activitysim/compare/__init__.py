"""Holding a project against a finished ActivitySim run, model by model (`choicegraph compare activitysim`).

A count of two whole runs can not tell a fault from chance, nor say where it is. Here every step of the project starts
from ActivitySim's own tables, as they stood just before ActivitySim's step, and draws ActivitySim's own random numbers.
Equal probabilities then give equal choices: a choice that differs is a difference in that model.

    activitysim_run.py         the run, read from its output folder: the tables before and after every step
    set_tables.py      the project's tables set to those of the run
    activitysim_draws.py       ActivitySim's random numbers, as the streams the project's steps ask
    check_choices.py       what one model would choose with them, beside what ActivitySim chose
    choices.py     ActivitySim's choices in the options of the project's models
    check_steps.py       one ActivitySim step: the project's steps run whole, their choices compared
    check_written_tables.py     the rows and columns those steps wrote
    columns.py     the columns that both sides work out
    known_faults.py       faults of ActivitySim's that a difference can be traced to
    comparison_results.py       what a comparison finds
    comparison.py  all steps in turn (`compare`)
    report.py      what is printed and written
"""
