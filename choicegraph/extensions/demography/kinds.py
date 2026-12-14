"""The demography kinds: a choice, then the household moves it implies.

couple     a two-sided match (a choice among persons with match:); each pair
           becomes partners and shares one household
           with: household: new | chooser | alternative   where the couple lives
                 children_under: 18                       children who come along
separate   a choice by one partner of each couple; each alternative says who
           moves out, and the children stay with the partner who stays
           with: outcomes: {together: none, she_leaves: chooser, he_leaves: partner}
move_out   a choice; those who choose a moving alternative each start a
           household of their own
           with: moves: [leave]

Every option is the project's to write in its step; none has a default.
"""

from __future__ import annotations

import numpy as np

from ...core.choice import EntityChoice, run_match, run_named
from ...spec import SpecError
from . import households as hh

_HOUSEHOLD = ("new", "chooser", "alternative")
_OUTCOMES = ("none", "chooser", "partner")


def _options(step, model, need: dict) -> dict:
    opts = dict(step.step.options.get("with") or {})
    where = f"{model.name}: with:"
    unknown = set(opts) - set(need)
    missing = set(need) - set(opts)
    if unknown or missing:
        raise SpecError(
            f"{where} {'unknown ' + str(sorted(unknown)) if unknown else ''}"
            f"{'; ' if unknown and missing else ''}{'missing ' + str(sorted(missing)) if missing else ''}"
            f" (this kind takes {sorted(need)})"
        )
    for k, check in need.items():
        problem = check(opts[k])
        if problem:
            raise SpecError(f"{where} {k}: {problem}")
    if step.mode != "micro":
        raise SpecError(f"{model.name}: household events move people, which needs micro mode")
    return opts


def _number(v):
    return None if isinstance(v, (int, float)) and not isinstance(v, bool) else "write a number of years"


def couple(step, model, compiled):
    if not (isinstance(model, EntityChoice) and model.match is not None):
        raise SpecError(f"{model.name}: the couple kind runs a choice among persons with match:")
    opts = _options(
        step,
        model,
        {"household": lambda v: None if v in _HOUSEHOLD else f"one of {list(_HOUSEHOLD)}", "children_under": _number},
    )
    result = run_match(
        model,
        compiled,
        step.snapshot,
        step.table(model.chooser),
        step.table(model.alternatives),
        step.world,
        year=step.year,
        streams=step.project.streams,
        kind=step.mode,
        table=step.table,
    )
    a, b = result.keys, result.options
    if not a.size:
        return result
    kids = hh.children(step, np.concatenate([a, b]), opts["children_under"])
    side = {int(x): i for i, x in enumerate(a)} | {int(x): i for i, x in enumerate(b)}
    pair = np.array([side[int(p)] for p in kids["parent"]], np.int64)
    child = kids["child"].to_numpy()
    if opts["household"] == "new":
        hh.form(step, np.concatenate([a, b, child]), np.concatenate([np.arange(a.size), np.arange(b.size), pair]))
    else:
        stay, move = (a, b) if opts["household"] == "chooser" else (b, a)
        p = hh.persons(step)
        home = dict(zip(p[_key(step)].to_list(), p["household"].to_list()))
        moving_kids = np.isin(kids["parent"].to_numpy(), move)
        hh.join(
            step,
            np.concatenate([move, child[moving_kids]]),
            [home[int(s)] for s in np.concatenate([stay, stay[pair[moving_kids]]])],
        )
    hh.couple(step, a, b)
    hh.drop_empty(step)
    return result


def separate(step, model, compiled):
    opts = _options(step, model, {"outcomes": lambda v: _outcomes(v, model)})
    choosers = step.table(model.choosers)
    result = _named(step, model, compiled, choosers)
    if not result.keys.size:
        return result
    who = np.array([opts["outcomes"][label] for label in result.labels])[result.options]
    keys = result.keys
    other = hh.partners(step, keys)
    if (other < 0).any():
        raise SpecError(f"{model.name}: choosers without a partner; filter them to people in a couple")
    if np.isin(keys, other).any():
        raise SpecError(
            f"{model.name}: both partners of a couple choose; filter the choosers to one partner of each couple"
        )
    split = who != "none"
    leaver = np.where(who == "chooser", keys, other)[split]
    hh.uncouple(step, keys[split])
    hh.form(step, leaver)  # the children stay where they live
    hh.drop_empty(step)
    return result


def move_out(step, model, compiled):
    opts = _options(step, model, {"moves": lambda v: _labels(v, model)})
    result = _named(step, model, compiled, step.table(model.choosers))
    moves = np.isin(np.asarray(result.labels, dtype=object), opts["moves"])[result.options]
    hh.form(step, result.keys[moves])
    hh.drop_empty(step)
    return result


def _moves(model, options) -> dict[str, list[str]]:
    """Who lives where, and households that start or end, for lint and the graph."""
    return {hh.PERSONS: ["household"], hh.HOUSEHOLDS: ["*"]}


def _pairs(model, options) -> dict[str, list[str]]:
    return {**_moves(model, options), hh.PERSONS: ["household", "partner"]}


def _family(model, options) -> dict[str, list[str]]:
    return {hh.PERSONS: ["household", "partner", "mother", "father", "age"]}


couple.writes, couple.reads = _pairs, _family  # type: ignore[attr-defined]  # function attributes, read by core.graph via getattr
separate.writes, separate.reads = _pairs, _family  # type: ignore[attr-defined]  # function attributes, read by core.graph via getattr
move_out.writes = _moves  # type: ignore[attr-defined]  # function attribute, read by core.graph via getattr


def _named(step, model, compiled, choosers):
    data = step.snapshot.context(model.choosers, choosers=choosers, table=step.table)
    return run_named(
        compiled,
        data,
        choosers,
        year=step.year,
        streams=step.project.streams,
        kind=step.mode,
    )


def _key(step) -> str:
    return step.project.declarations.entities["persons"].key


def _alternatives(model) -> list[str]:
    return [str(a.name) for a in model.alternatives]


def _outcomes(v, model):
    if not isinstance(v, dict):
        return "a mapping of each alternative to none, chooser or partner"
    bad = {k: o for k, o in v.items() if o not in _OUTCOMES}
    if bad:
        return f"{bad}: each outcome is one of {list(_OUTCOMES)}"
    if sorted(map(str, v)) != sorted(_alternatives(model)):
        return f"name every alternative of the model once ({_alternatives(model)})"
    return None


def _labels(v, model):
    if not isinstance(v, list) or not v:
        return "a list of the alternatives that move out"
    unknown = sorted(set(map(str, v)) - set(_alternatives(model)))
    return f"{unknown} are not alternatives of the model ({_alternatives(model)})" if unknown else None
