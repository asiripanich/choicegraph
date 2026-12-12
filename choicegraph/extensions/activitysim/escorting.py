"""ActivitySim's school escorting participants: who might be escorted to school, and by whom.

A project lists it as a python step after mandatory tour scheduling, before the three
school escorting choices:

    - python: escorting.participants
      description: the children to escort and the adults who could take them, for the year

As ActivitySim's determine_escorting_participants, for each household:

- children to escort: students under 16 with a mandatory day (cdap_activity M), up to 3,
  youngest first (then by person id), linked as households.child1, child2, child3;
- chauffeurs: the household's adults over 18, up to 2, ranked by
  100 * ptype + 10 * (1 for a man, 2 for a woman) + 1 if over 25, highest first (then by
  person id), linked as households.chauf1, chauf2.

Only households with a child to escort get links. The links last for the year, since
next year's tours and day patterns pick them again. The person columns read are the
project's: is_student, age, cdap_activity, ptype and sex.
"""

from __future__ import annotations

import polars as pl

from choicegraph.spec import SpecError

ESCORTEE_AGE = 16  # escorted children are younger
CHAUFFEUR_AGE = 18  # chauffeurs are older
CHILDREN, CHAUFFEURS = 3, 2
READS = ("is_student", "age", "cdap_activity", "ptype", "sex")


def participants(ctx) -> None:
    p = ctx.table("persons")
    missing = [c for c in READS if c not in p.columns]
    if missing:
        raise SpecError(f"escorting.participants reads persons columns {missing}; declare them in the project")
    hh = "household"
    p = p.select("person_id", hh, *READS).filter(pl.col(hh).is_not_null())
    children = p.filter(pl.col("is_student") & (pl.col("age") < ESCORTEE_AGE) & (pl.col("cdap_activity") == "M"))
    homes = children[hh].unique().implode()
    adults = p.filter(pl.col(hh).is_in(homes) & (pl.col("age") > CHAUFFEUR_AGE))
    adults = adults.with_columns(
        (
            100 * pl.col("ptype")
            + 10 * pl.when(pl.col("sex") == 1).then(1).otherwise(2)
            + (pl.col("age") > 25).cast(pl.Int64)
        ).alias("_weight")
    ).sort(["_weight", "person_id"], descending=[True, False])
    ranked = {"child": children.sort(["age", "person_id"]), "chauf": adults}
    for role, n in (("child", CHILDREN), ("chauf", CHAUFFEURS)):
        df = ranked[role].with_columns(pl.int_range(pl.len()).over(hh).alias("_rank"))
        for k in range(n):
            got = df.filter(pl.col("_rank") == k)
            name = f"households.{role}{k + 1}"
            if got.height:
                ctx.world.link(name, got[hh].to_numpy(), got["person_id"].to_numpy(), ctx.year)
                ctx.world.unlink(name, got[hh].to_numpy(), ctx.year + 1)
