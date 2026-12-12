"""Who lives with whom: the household moves every household event is made of.

Marriage, cohabitation, separation, leaving home and joining a group household
all come down to a few moves on the persons.household and persons.partner
links. The kinds in this extension choose who moves; these functions move
them and keep the tables consistent (partner links both ways, every person in
one household, no household left without members):

    form(step, persons, groups)     # each group starts a new household
    join(step, persons, households) # each person moves into an existing one
    couple(step, a, b)              # a[i] and b[i] become partners
    uncouple(step, a)               # a[i] and their partners stop being partners
    children(step, parents, under)  # (child, parent) pairs of children who live with a parent
    drop_empty(step)                # end the households nobody lives in any more

Each takes the step context and acts in the step's year. A new household
starts as a copy of the household its first member came from, attributes and
links, so a project that declares columns on households (income, a home zone)
needs no code of its own; a later step can move it or work its columns out.
"""
from __future__ import annotations

import numpy as np
import polars as pl

PERSONS, HOUSEHOLDS = "persons", "households"


def _keys(step, entity: str) -> str:
    return step.project.declarations.entities[entity].key


def persons(step) -> pl.DataFrame:
    """The persons alive in the step's year, with their links and derived columns."""
    return step.world.snapshot(step.year).table(PERSONS)


def form(step, people, groups=None) -> np.ndarray:
    """Start one new household per distinct group and move each person into
    their group's. Returns the new household keys, in the order of np.unique(groups)."""
    people = np.asarray(people, np.int64)
    if not people.size:
        return np.empty(0, np.int64)
    groups = np.arange(people.size) if groups is None else np.asarray(groups)
    uniq, first, inv = np.unique(groups, return_index=True, return_inverse=True)
    world, year, decl = step.world, step.year, step.project.declarations
    pk, hk = _keys(step, PERSONS), _keys(step, HOUSEHOLDS)
    home = (pl.DataFrame({pk: people[first]})
            .join(persons(step).select(pk, "household"), on=pk, how="left")["household"])
    if home.null_count():
        raise ValueError("demography.form: everyone who starts a household must live in one now")
    new = world.new_keys(HOUSEHOLDS, len(uniq))
    e = decl.entities[HOUSEHOLDS]
    old = world.snapshot(year).table(HOUSEHOLDS)
    links = [link for link in decl.one_links(HOUSEHOLDS) if link.name in old.columns]
    copy = (pl.DataFrame({"_old": home.to_numpy(), "_new": new})
            .join(old.select(hk, "weight", *e.attrs, *[link.name for link in links]),
                  left_on="_old", right_on=hk, how="left"))
    world.add(HOUSEHOLDS, copy.select(pl.col("_new").alias(hk), "weight", *e.attrs), year)
    for link in links:
        has = copy.filter(pl.col(link.name).is_not_null())
        if has.height:
            world.link(link.id, has["_new"].to_numpy(), has[link.name].to_numpy(), year)
    world.link(f"{PERSONS}.household", people, new[inv], year)
    return new


def join(step, people, households) -> None:
    """Move each person into an existing household."""
    people = np.asarray(people, np.int64)
    if people.size:
        step.world.link(f"{PERSONS}.household", people, np.asarray(households, np.int64), step.year)


def couple(step, a, b) -> None:
    """a[i] and b[i] become partners (the link is set both ways)."""
    a, b = np.asarray(a, np.int64), np.asarray(b, np.int64)
    if a.size:
        step.world.link(f"{PERSONS}.partner", np.concatenate([a, b]), np.concatenate([b, a]), step.year)


def partners(step, people) -> np.ndarray:
    """Each person's current partner (-1 for none)."""
    pk = _keys(step, PERSONS)
    p = (pl.DataFrame({pk: np.asarray(people, np.int64)})
         .join(persons(step).select(pk, "partner"), on=pk, how="left")["partner"])
    return p.fill_null(-1).to_numpy().astype(np.int64)


def uncouple(step, people) -> np.ndarray:
    """End the partnerships of these people (both directions). Returns their former partners."""
    people = np.asarray(people, np.int64)
    other = partners(step, people)
    has = other >= 0
    if has.any():
        step.world.unlink(f"{PERSONS}.partner", np.concatenate([people[has], other[has]]), step.year)
    return other


def children(step, parents, under: float) -> pl.DataFrame:
    """Children younger than `under` who live in the household of a parent in `parents`
    (by the mother or father link): columns child, parent. A child with both parents
    in `parents` is listed once, with the mother."""
    pk = _keys(step, PERSONS)
    p = persons(step)
    parents = pl.DataFrame({"parent": np.asarray(parents, np.int64)}).join(
        p.select(pl.col(pk).alias("parent"), pl.col("household").alias("_home")), on="parent", how="left")
    kids = p.filter(pl.col("age") < under).select(pk, "household", "mother", "father")
    out = []
    for col in ("mother", "father"):
        out.append(kids.join(parents, left_on=col, right_on="parent", how="inner")
                   .filter(pl.col("household") == pl.col("_home"))
                   .select(pl.col(pk).alias("child"), pl.col(col).alias("parent")))
    return pl.concat(out).unique("child", keep="first", maintain_order=True)


def drop_empty(step) -> np.ndarray:
    """End every household that nobody lives in. Returns their keys."""
    hk = _keys(step, HOUSEHOLDS)
    snap = step.world.snapshot(step.year)
    lived = snap.table(PERSONS)["household"].drop_nulls().unique().implode()
    empty = snap.table(HOUSEHOLDS).filter(~pl.col(hk).is_in(lived))[hk].to_numpy()
    if empty.size:
        step.world.remove(HOUSEHOLDS, empty, step.year)
    return empty
