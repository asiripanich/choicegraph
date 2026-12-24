"""Joint choices over group members."""

import itertools
import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]


from choicegraph import DataError, SpecError
from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.rng import RandomStreams
from choicegraph.spec import parse_spec
from choicegraph.extensions.activitysim.joint import compile_joint
from choicegraph.extensions.activitysim.joint_spec import parse_joint_spec


def coefs(**kv):
    return pl.DataFrame({"name": list(kv), "index": [""] * len(kv), "value": [float(v) for v in kv.values()]})


MEMBERS = pl.DataFrame(
    {
        "person_id": [1, 2, 3, 4, 5, 6, 7, 8, 9],
        "household_id": [10, 10, 20, 20, 20, 30, 30, 30, 30],
        "rank": [1, 2, 1, 2, 3, 1, 2, 3, 4],
        "ptype": [1, 2, 1, 1, 3, 1, 2, 3, 3],
        "x": [0.5, -0.2, 0.1, 0.3, -0.4, 0.0, 0.2, 0.7, -0.1],
        "adult": [True, True, True, True, False, True, True, False, False],
    }
)


def member_model(alts=("M", "N", "H")):
    terms = {"M": "p.b_m * chooser.x", "N": "p.asc_n"}  # the others have utility 0
    spec = parse_spec(
        {
            "model": "mem",
            "unit": "persons",
            "alternatives": list(alts),
            "attributes": {a: {f"is_{a.lower()}": 1} for a in terms if a in alts},
            "utilities": [f"is_{a.lower()} * {terms[a]}" for a in terms if a in alts] or [0],
        }
    )
    return compile_model(spec, coefficients=coefs(b_m=1.5, asc_n=-0.3))


def ctx(df=MEMBERS):
    return DataContext(tables={"persons": df}, ids={"persons": "person_id"}, relations={})


def joint(**extra):
    raw = {
        "model": "j",
        "type": "activitysim.joint",
        "group": "household_id",
        "member": "person_id",
        "order": "rank",
        "member_type": "ptype",
        "member_alternatives": ["M", "N", "H"],
        "member_model": "mem",
        **extra,
    }
    return parse_joint_spec(raw)


def test_alternatives_are_member_combinations_and_member_terms_add_up():
    b = compile_joint(joint(), member_model()).bind(ctx(), MEMBERS)
    assert sorted(b.classes) == [2, 3, 4]
    assert len(b.alternative_labels(3)) == 27 and b.alternative_labels(2)[:3] == ["MM", "MN", "MH"]
    Um = b.member_utilities
    U = b.utilities(2)[0]
    for j, (a1, a2) in enumerate(itertools.product(range(3), repeat=2)):
        assert U[j] == pytest.approx(Um[0, a1] + Um[1, a2])
    P = b.probabilities(4)
    assert P.shape == (1, 81) and P.sum() == pytest.approx(1.0)


def test_interaction_rules_by_member_type_and_all_members():
    sp = joint(
        interactions=[{"alt": "H", "types": [1, 2], "coef": "c12"}, {"alt": "M", "all_members": 3, "coef": "call3"}],
        coefficients=None,
    )
    j = compile_joint(sp, member_model(), coefficients=coefs(c12=0.8, call3=-0.6))
    b = j.bind(ctx(), MEMBERS)
    base = compile_joint(joint(), member_model()).bind(ctx(), MEMBERS)
    d2 = b.utilities(2)[0] - base.utilities(2)[0]  # household 10: types (1, 2)
    labels = b.alternative_labels(2)
    assert d2[labels.index("HH")] == pytest.approx(0.8) and d2[labels.index("HM")] == 0
    d3 = b.utilities(3)[0] - base.utilities(3)[0]  # household 20: types (1, 1, 3): no pair (1,2)
    l3 = b.alternative_labels(3)
    assert d3[l3.index("MMM")] == pytest.approx(-0.6) and np.count_nonzero(d3) == 1
    d4 = b.utilities(4)[0] - base.utilities(4)[0]  # 4 members: all_members: 3 does not apply
    l4 = b.alternative_labels(4)
    assert d4[l4.index("HHMM")] == pytest.approx(0.8)  # members 1 (type 1) and 2 (type 2) at H
    assert d4[l4.index("MMMM")] == 0


def test_unavailable_rule_and_min_group():
    sp = joint(interactions=[{"alt": "M", "types": [3], "coef": "no"}], interactions_min_group=3)
    b = compile_joint(sp, member_model(), coefficients=coefs(no=-999)).bind(ctx(), MEMBERS)
    assert np.isfinite(b.utilities(2)).all()  # group of 2: no interaction terms
    l3 = b.alternative_labels(3)
    assert not np.isfinite(b.utilities(3)[0][l3.index("MMM")])  # member 5 (type 3) cannot take M
    assert b.member_probabilities().filter(pl.col("person_id") == 5)["M"][0] == 0


def test_each_set_of_members_adds_the_rule_of_its_types():
    rules = [("H", [1, 3]), ("M", [1, 2]), ("M", [3]), ("N", [3, 1, 3]), ("H", [1, 1]), ("M", [1, 3]), ("H", [3, 3])]
    values = {f"c{i}": -999.0 if i == 2 else 0.1 * (i + 1) for i in range(len(rules))}
    sp = joint(interactions=[{"alt": a, "types": t, "coef": f"c{i}"} for i, (a, t) in enumerate(rules)])
    b = compile_joint(sp, member_model(), coefficients=coefs(**values)).bind(ctx(), MEMBERS)
    base = compile_joint(joint(), member_model()).bind(ctx(), MEMBERS)
    for s, c in b.classes.items():
        types = MEMBERS["ptype"].to_numpy()[c["rows"]]
        want = base.utilities(s).copy()
        for g, j in np.ndindex(want.shape):
            takes = [sp.member_alternatives[a] for a in c["alts"][j]]
            for i, (alt, names) in enumerate(rules):
                sets = itertools.combinations(range(s), len(names))
                hits = sum(
                    sorted(types[g, m] for m in S) == sorted(names) and {takes[m] for m in S} == {alt} for S in sets
                )
                if hits:
                    want[g, j] += -np.inf if values[f"c{i}"] == -999 else hits * values[f"c{i}"]
        assert b.utilities(s) == pytest.approx(want)
    blank = MEMBERS.with_columns(ptype=pl.when(pl.col("person_id") != 4).then("ptype"))
    with pytest.raises(DataError, match="j: 1 members have no ptype"):
        compile_joint(sp, member_model(), coefficients=coefs(**values)).bind(ctx(blank), blank).utilities(3)


def test_overflow_members_use_the_overflow_model():
    sp = joint(max_members=2, overflow_model="mem")
    mm = member_model()
    b = compile_joint(sp, mm, overflow=mm).bind(ctx(), MEMBERS)
    assert sorted(b.classes) == [2] and b.overflow_members["person_id"].to_list() == [5, 8, 9]
    mp = b.member_probabilities().filter(pl.col("person_id") == 9)
    alone = mm.bind(ctx(), MEMBERS).probabilities()[8]
    assert mp.select("M", "N", "H").to_numpy()[0] == pytest.approx(alone)
    members, groups = b.choose(RandomStreams(3).step("j"))
    assert members.height == 9 and groups.height == 3
    with pytest.raises(Exception, match="no overflow_model"):
        compile_joint(joint(max_members=2), mm).bind(ctx(), MEMBERS)


def test_constraint_equals_repeat_until_valid():
    """A logit over the valid combinations = independent member draws, rejected until valid."""
    alts = ("participate", "not_participate")
    rule = (
        "where(group.kind == 'mixed', n('participate', member.adult) > 0 and "
        "n('participate') > n('participate', member.adult), n('participate') > 1)"
    )
    df = MEMBERS.with_columns(
        kind=pl.when(pl.col("household_id") == 30).then(pl.lit("mixed")).otherwise(pl.lit("adults"))
    )
    sp = parse_joint_spec(
        {
            "model": "jp",
            "type": "activitysim.joint",
            "group": "household_id",
            "member": "person_id",
            "order": "rank",
            "member_alternatives": list(alts),
            "member_model": "mem",
            "constraint": rule,
        }
    )
    mm = member_model(alts)
    b = compile_joint(sp, mm).bind(ctx(df), df)
    p = mm.bind(ctx(df), df).probabilities()[:, 0]  # independent participation probabilities
    rng = np.random.default_rng(0)
    for s, gi in ((2, 0), (4, 0)):
        rows = b.classes[s]["rows"][gi]
        mixed = s == 4
        adult = df["adult"].to_numpy()[rows]
        draws = rng.random((200_000, s)) < p[rows]
        n, na = draws.sum(1), (draws & adult).sum(1)
        ok = ((na > 0) & (n > na)) if mixed else (n > 1)
        kept = draws[ok]
        emp = np.array([((kept == (np.array(a) == 0)).all(1)).mean() for a in b.classes[s]["alts"]])
        assert emp == pytest.approx(b.probabilities(s)[gi], abs=0.004)
    # invalid combinations have probability zero
    l2 = b.alternative_labels(2)
    assert b.probabilities(2)[0][l2.index("participate,not_participate")] == 0


def test_choose_is_reproducible_and_keyed_on_group():
    j = compile_joint(joint(), member_model())
    a, ga = j.bind(ctx(), MEMBERS).choose(RandomStreams(7).step("j"))
    b, gb = j.bind(ctx(), MEMBERS.reverse()).choose(RandomStreams(7).step("j"))
    assert a.equals(b) and ga.equals(gb)
    sub = MEMBERS.filter(pl.col("household_id") != 20)
    c, _ = j.bind(ctx(sub), sub).choose(RandomStreams(7).step("j"))
    assert c["j"].to_list() == a.filter(pl.col("household_id") != 20)["j"].to_list()


def test_spec_errors():
    with pytest.raises(SpecError):
        joint(constraint="__import__('os')")
    with pytest.raises(SpecError, match=r"j\.constraint: member\.<col> only inside n\(\)"):
        joint(constraint="n('M') > member.adult")
    with pytest.raises(SpecError, match=r"j\.group_option\.requires\.constraint: unknown name 'n'"):
        joint(group_option={"label": "J", "member_model": "mem", "requires": "n > 1"})
    with pytest.raises(SpecError, match=r"n\(\) takes a member alternative and an optional member"):
        joint(constraint="n('M', 2) > 1")
    with pytest.raises(SpecError):
        compile_joint(joint(member_alternatives=["A", "B"]), member_model())
    with pytest.raises(SpecError, match="too many"):
        compile_joint(joint(max_members=11), member_model())


def option_joint(**opt):
    return joint(
        interactions=[{"alt": "M", "all_members": 3, "coef": "call3"}],
        group_option={
            "label": "J",
            "requires": "n('M') + n('N') >= 2",
            "terms": [{"when": "n('M', member.adult) + n('N', member.adult) == 0", "coef": "p.c_noadult"}],
            **opt,
        },
    )


def test_group_option_doubles_the_alternatives_and_adds_its_terms():
    cf = coefs(call3=-0.6, c_noadult=0.7)
    b = compile_joint(option_joint(skip_all_members=True), member_model(), coefficients=cf).bind(ctx(), MEMBERS)
    base = compile_joint(joint(), member_model()).bind(ctx(), MEMBERS)
    l2 = b.alternative_labels(2)
    assert len(l2) == 18 and l2[9:12] == ["MMJ", "MNJ", "MHJ"]
    u2 = b.utilities(2)[0]
    assert not np.isfinite(u2[l2.index("HMJ")])  # requires two members out
    assert u2[l2.index("MNJ")] == pytest.approx(u2[l2.index("MN")])
    l3, u3, b3 = b.alternative_labels(3), b.utilities(3)[0], base.utilities(3)[0]
    assert u3[l3.index("MMM")] - b3[l3.index("MMM")] == pytest.approx(-0.6)
    assert u3[l3.index("MMMJ")] - b3[l3.index("MMM")] == pytest.approx(0)  # all_members skips the option
    l4, u4 = b.alternative_labels(4), b.utilities(4)[0]
    assert u4[l4.index("HHMNJ")] - u4[l4.index("HHMN")] == pytest.approx(0.7)  # only children out
    assert u4[l4.index("MHMNJ")] == pytest.approx(u4[l4.index("MHMN")])
    keep = compile_joint(option_joint(), member_model(), coefficients=cf).bind(ctx(), MEMBERS)
    u3k = keep.utilities(3)[0]
    assert u3k[l3.index("MMMJ")] - b3[l3.index("MMM")] == pytest.approx(-0.6)
    members, groups = b.choose(RandomStreams(3).step("j"))
    assert groups["option"].dtype == pl.Boolean and members.height == 9


def test_group_option_member_model_adds_member_terms():
    mm = member_model()
    sp = joint(group_option={"label": "J", "member_model": "mem"})
    b = compile_joint(sp, mm, option=mm).bind(ctx(), MEMBERS)
    l2, u2, um = b.alternative_labels(2), b.utilities(2)[0], b.member_utilities
    assert u2[l2.index("MNJ")] - u2[l2.index("MN")] == pytest.approx(um[0, 0] + um[1, 1])
    ex = b.explain(10).filter(pl.col("alternative") == "MNJ")
    assert ex.filter(pl.col("term") == "J: member 1 (M)")["value"][0] == pytest.approx(um[0, 0])
    total = ex.filter(~pl.col("term").str.starts_with("="))["value"].sum()
    assert total == pytest.approx(ex.filter(pl.col("term") == "= utility")["value"][0])


def test_group_option_errors():
    mm = member_model()
    with pytest.raises(SpecError, match="label"):
        joint(group_option={"terms": [{"when": "n('M') > 1", "coef": "c"}]})
    with pytest.raises(SpecError, match="skip_all_members"):
        joint(group_option={"label": "J", "member_model": "mem", "skip": True})
    with pytest.raises(SpecError, match="true or false"):
        joint(group_option={"label": "J", "member_model": "mem", "skip_all_members": "yes"})
    with pytest.raises(SpecError, match="adds nothing"):
        joint(group_option={"label": "J"})
    with pytest.raises(SpecError, match="go together"):
        compile_joint(joint(group_option={"label": "J", "member_model": "mem"}), mm)
    sp = joint(group_option={"label": "J", "member_model": "mem", "terms": [{"when": "n('M') > 1", "coef": "c"}]})
    with pytest.raises(SpecError, match="missing"):
        compile_joint(sp, mm, option=mm)


def test_check_lists_the_member_columns_the_count_expressions_read():
    # describe gives a step only the derived columns it declares reading, so member.<col> in a
    # group option's terms must count, or the step is run without it (SANDAG's cdap_adult)
    from choicegraph.extensions.activitysim.joint import JointModel

    model = JointModel(option_joint(), member_model().spec)
    assert model.spec.expression_reads() == {"adult"}
    _, problems, reads = model.check({"household_id", "rank", "ptype", "adult"}, "person_id")
    assert problems == [] and {"adult", "ptype", "household_id"} <= reads
    _, problems, _ = model.check({"household_id", "rank", "ptype"}, "person_id")
    assert problems == ["reads persons.adult, which persons does not declare"]
