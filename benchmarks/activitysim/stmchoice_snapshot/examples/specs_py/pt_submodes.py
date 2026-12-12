"""Where Python earns its keep: generated alternatives.

Four PT sub-modes with the same utility shape, built in a loop. In YAML this
is four near-identical blocks that must be kept in step by hand. Parse-only
example: the toy data has no sub-mode skims.
"""
from stmchoice.dsl import alternative, chooser, coef, hh, model, nest, skim

PT_SUBMODES = ["bus", "train", "ferry", "light_rail"]


def pt_utility(mode):
    return (
        coef["asc_" + mode]
        + coef.b_ivt * skim[mode + "_ivt"]
        + coef.b_wait * skim[mode + "_wait"]
        + coef.b_cost * skim[mode + "_fare"] / hh.income_k
    )


spec = model(
    "pt_submode",
    choosers="tours",
    od=dict(orig=chooser.home_zone, dest=chooser.dest_zone, period=chooser.period),
    alternatives={
        mode: alternative(pt_utility(mode), available=skim[mode + "_ivt"] < 999)
        for mode in PT_SUBMODES
    },
    nests=dict(rail=nest(coef.mu_rail, ["train", "light_rail"])),
)
