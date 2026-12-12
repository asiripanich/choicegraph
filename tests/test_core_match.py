"""Two-sided matching: a choice among entities with match: pairs choosers with alternatives."""
import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.match import stable_match
from choicegraph.spec import SpecError

ENTITIES = """
entities:
  households: {key: hh_id, attrs: [region]}
  persons:
    key: person_id
    attrs: [age, female, seeking]
    links:
      household: {to: households, dated: true}
      partner:   {to: persons, dated: true}
    derived: {region: household.region}
"""

MODEL = """
model: partner_match
chooser: persons[seeking and female]
alternatives: persons[seeking and not female]
utility:
  - p.age_gap * abs(chooser.age - age)
available: household != chooser.household
match: {MATCH}
coefficients: coef.csv
"""

DATA = '''
import polars as pl

def build(world, year, **_):
    world.add("households", pl.DataFrame({"hh_id": [1, 2, 3, 4, 5, 6], "region": [1, 1, 1, 2, 2, 2]}), year)
    world.add("persons", pl.DataFrame({
        "person_id": [10, 11, 12, 13, 14, 15, 16, 17, 18],
        "age":       [25, 26, 40, 41, 30, 30, 60, 33, 34],
        "female":    [True, False, True, False, True, False, True, False, False],
        "seeking":   [True, True, True, True, True, True, False, True, True],
    }), year)
    world.link("persons.household", [10, 11, 12, 13, 14, 15, 16, 17, 18], [1, 1, 2, 3, 4, 5, 6, 6, 4], year)
'''


def make(tmp_path, match="{}", step="    link: partner\n", coef="age_gap,-1.0\n"):
    pkg = tmp_path / "packages" / "demo"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("packages: [demo]\nbase_year: 2025\ndata: data.py:build\nseed: 3\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "models" / "partner_match.yaml").write_text(MODEL.replace("{MATCH}", match))
    (pkg / "models" / "coef.csv").write_text("name,value\n" + coef)
    (pkg / "package.yaml").write_text(f"package: demo\nsteps:\n  - model: models/partner_match.yaml\n{step}")
    return tmp_path


def _is_stable(UA, UB, partner):
    owner = {j: i for i, j in enumerate(partner) if j >= 0}
    for i in range(UA.shape[0]):
        for j in range(UA.shape[1]):
            if not (np.isfinite(UA[i, j]) and np.isfinite(UB[j, i])):
                continue
            mine = UA[i, partner[i]] if partner[i] >= 0 else -np.inf
            theirs = UB[j, owner[j]] if j in owner else -np.inf
            if UA[i, j] > mine and UB[j, i] > theirs:
                return False
    return True


def test_stable_match_leaves_no_pair_that_would_rather_have_each_other():
    rng = np.random.default_rng(0)
    for _ in range(200):
        n, m = rng.integers(1, 8, 2)
        UA, UB = rng.normal(size=(n, m)), rng.normal(size=(m, n))
        UA[rng.random((n, m)) < 0.2] = -np.inf
        UB[rng.random((m, n)) < 0.2] = -np.inf
        partner = stable_match(UA, UB)
        taken = partner[partner >= 0]
        assert len(np.unique(taken)) == len(taken)
        assert _is_stable(UA, UB, partner)


def test_proposers_get_their_best_stable_partner():
    # both proposers like reviewer 0 best; reviewer 0 prefers proposer 1
    UA = np.array([[2.0, 1.0], [2.0, 1.0]])
    UB = np.array([[0.0, 1.0], [0.0, 1.0]])
    assert stable_match(UA, UB).tolist() == [1, 0]


def test_match_pairs_each_person_once_never_within_a_household(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.run("demo", 2025)
    log = cg.log.frame.filter(pl.col("model") == "partner_match")
    women, men = log["key"].to_list(), log["option"].to_list()
    assert len(set(women)) == len(women) and len(set(men)) == len(men)
    persons = cg.world.snapshot(2025).table("persons")
    hh = dict(zip(persons["person_id"], persons["household"]))
    assert all(hh[w] != hh[m] for w, m in zip(women, men))
    assert 16 not in women                            # not seeking
    linked = persons.filter(pl.col("partner").is_not_null()).sort("person_id")
    assert dict(zip(linked["person_id"], linked["partner"])) == dict(zip(women, men))
    assert (log["prob"] > 0).all() and (log["prob"] <= 1).all()


def test_matches_are_reproducible_and_close_in_age(tmp_path):
    a = choicegraph.open(make(tmp_path / "a", coef="age_gap,-5.0\n"))
    b = choicegraph.open(make(tmp_path / "b", coef="age_gap,-5.0\n"))
    for cg in (a, b):
        cg.run("demo", 2025)
    fa, fb = (cg.log.frame.filter(pl.col("model") == "partner_match").sort("key") for cg in (a, b))
    assert fa["option"].to_list() == fb["option"].to_list()
    # with a strong age term each woman pairs with the man nearest her age outside her household
    assert dict(zip(fa["key"], fa["option"])) == {10: 17, 12: 13, 14: 15}


def test_by_splits_the_market(tmp_path):
    cg = choicegraph.open(make(tmp_path, match="{by: [region]}"))
    cg.run("demo", 2025)
    log = cg.log.frame.filter(pl.col("model") == "partner_match")
    persons = cg.world.snapshot(2025).table("persons")
    region = dict(zip(persons["person_id"], persons["region"]))
    assert len(log) and all(region[w] == region[m] for w, m in zip(log["key"], log["option"]))


def test_reply_is_the_other_sides_utility(tmp_path):
    # the women want the man nearest their age; the men, written as reply:, want the youngest woman
    cg = choicegraph.open(make(tmp_path, match="{reply: p.younger * age}", coef="age_gap,-5.0\nyounger,-5.0\n"))
    cg.run("demo", 2025)
    log = cg.log.frame.filter(pl.col("model") == "partner_match")
    # man 15 (30) is first choice of women 10 (25) and 14 (30), and keeps the younger one
    assert dict(zip(log["key"], log["option"])) == {10: 15, 12: 13, 14: 17}


def test_match_and_capacity_do_not_go_together(tmp_path):
    root = make(tmp_path)
    path = root / "packages" / "demo" / "models" / "partner_match.yaml"
    path.write_text(path.read_text() + "capacity: {supply: seeking}\n")
    with pytest.raises(SpecError, match="don't go together"):
        choicegraph.open(root).run("demo", 2025)
