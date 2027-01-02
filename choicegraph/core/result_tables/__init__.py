"""What each model and each summary of a run shows as a table, for everyone or under any filter.

    tables_shown.py    what is shown: a table for every model that chooses, and every summary of the project
    filter_reach.py    whom a filter reaches: a household's persons, tours and trips, and never the other way
    day_tables.py  which tables hold the people, their tours and trips, and the zones
    index.py     a run's rows, ready to be counted under any filter; index_files.py keeps them in the run's folder
    choice_sets.py  which options the choosers of a model had, by group, worked out again from the run
    results_only_runs.py      the tables that a run leaves when it keeps no rows, for everyone and for each saved segment

The numbers are those of core.tables.summaries. How index.py gets them fast: run_columns.py and columns.py read a run's columns,
row_codes.py makes a code for each row of a panel, and counting.py (with counting_kernel.py) adds them up. filter_choices.py and value_names.py say what a filter
can be on, and what the codes stand for. core.compare_results puts many runs beside a base with these.
"""
