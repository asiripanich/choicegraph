"""The scenario dashboard: many saved runs beside a base, for everyone or for one part of the population.

    opened.py    a saved run, open to be counted under any filter (core.panels.index)
    board.py     the runs that can stand beside a base, and what each says under some filters
    rows.py      a panel's rows with every run beside the base: the changes, the ranges, and which are clear
    about.py     what a panel's rows are, for whoever puts them in words: zones, hours, or bins and their unit
    studies.py   a study as one entry: the project as it is and each scenario, with the ranges over its draws

`choicegraph ui` shows it (its Compare screen), and `choicegraph compare A,B --segment NAME` prints and saves it.
"""
