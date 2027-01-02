"""The scenario dashboard: many saved runs beside a base, for everyone or for one part of the population.

    run_to_count.py    a saved run, open to be counted under any filter (core.result_tables.index)
    results_screen.py     the runs that can stand beside a base, and what each says under some filters
    rows.py      a panel's rows with every run beside the base: the changes, the ranges, and which are clear
    range_over_runs.py    one row in every run behind it, each seed and each draw, and what moves it; what a study takes as uncertain
    could_choose.py     what the people of one run could choose, beside what they chose
    shadow_pricing.py     the shadow pricing of one model in several runs: whether it settled, and each zone beside its target
    where_it_changed.py     where a run differs from its base, zone by zone or by larger areas
    network.py   what the roads and the transit lines carry in a run, and in another beside it
    where_users_live.py     where the people live who use one road or one transit line of a run
    separate_process.py     the long work of who gains and of where_users_live.py, in a process of its own; in a browser tab, in place
    row_kinds.py     what a panel's rows are, for whoever puts them in words: zones, hours, or bins and their unit
    studies.py   a study as one entry: the project as it is and each scenario, with the ranges over its draws

`choicegraph ui` shows it (its Results screen), and `choicegraph compare A,B --segment NAME` prints and saves it.
"""
