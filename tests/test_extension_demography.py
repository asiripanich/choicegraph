"""The demography extension: partners match, couples split, young adults leave home."""

import shutil
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.data import DataError
from choicegraph.spec import SpecError

TOY = Path(choicegraph.__file__).parent / "extensions" / "demography" / "projects" / "toy"

# two couples with children, a lone mother with her son, and two single men
DATA = """
import polars as pl

def build(world, year, **_):
    world.add("households", pl.DataFrame({"household_id": [1, 2, 3, 4, 5]}), year)
    p = pl.DataFrame({
        "person_id":  [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
        "birth_year": [1990, 1988, 2015, 1985, 1984, 2012, 2018, 1995, 1994, 1996, 2016],
        "female":     [True, False, False, True, False, True, False, True, False, False, False],
        "household":  [1, 1, 1, 2, 2, 2, 2, 3, 4, 5, 3],
        "mother":     [None, None, 1, None, None, 4, 4, None, None, None, 8],
        "father":     [None, None, 2, None, None, 5, 5, None, None, None, None],
        "partner":    [2, 1, None, 5, 4, None, None, None, None, None, None],
    })
    world.add("persons", p.select("person_id", "birth_year", "female"), year)
    world.link("persons.household", p["person_id"], p["household"], year)
    for link in ("mother", "father", "partner"):
        has = p.filter(pl.col(link).is_not_null())
        world.link(f"persons.{link}", has["person_id"], has[link], year)
"""

MATCH = """
model: partner_match
chooser: persons[female and partnered == 0 and age >= 18]
alternatives: persons[not female and partnered == 0 and age >= 18]
utility:
  - p.asc_match
  - p.age_gap * abs(chooser.age - age)
available: household != chooser.household
match: {}
coefficients: match.csv
"""

SEPARATION = """
model: separation
unit: persons
filter: chooser.female and chooser.partnered == 1
alternatives: [together, she_leaves, he_leaves]
coefficients: coef.csv
attributes:
  she_leaves: {is_she_leaves: 1}
  he_leaves: {is_he_leaves: 1}
utilities:
  - is_she_leaves * {SHE}
  - is_he_leaves * {HE}
"""

LEAVE = """
model: leave_home
unit: persons
filter: chooser.with_parent == 1 and chooser.age >= 18
alternatives: [stay, leave]
coefficients: coef.csv
attributes:
  leave: {is_leave: 1}
utilities:
  - is_leave * p.asc
"""


def project(tmp_path, steps: str, models: dict[str, str], data: str = DATA):
    pkg = tmp_path / "packages" / "demography"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("packages: [demography]\nbase_year: 2025\ndata: data.py:build\nseed: 1\n")
    (tmp_path / "data.py").write_text(data)
    (pkg / "package.yaml").write_text("package: demography\nsteps:\n" + steps)
    (pkg / "models" / "coef.csv").write_text("name,value\nasc,20.0\n")
    (pkg / "models" / "match.csv").write_text("name,index,value\nasc_match,,5.0\nage_gap,,-0.1\n")
    for name, text in models.items():
        (pkg / "models" / f"{name}.yaml").write_text(text)
    return choicegraph.open(tmp_path)


def persons(p, year=2026):
    return p.world.snapshot(year).table("persons")


def check_world(p, year):
    """Partner links both ways, everyone in a living household, no household left empty."""
    snap = p.world.snapshot(year)
    per, hh = snap.table("persons"), snap.table("households")
    paired = per.filter(pl.col("partner").is_not_null())
    back = paired.join(
        per.select(pl.col("person_id").alias("partner"), pl.col("partner").alias("back")), on="partner", how="left"
    )
    assert (back["back"] == back["person_id"]).all()
    assert per["household"].null_count() == 0
    assert set(per["household"]) == set(hh["household_id"])
    assert (
        paired["household"]
        == back.join(per.select(pl.col("person_id").alias("partner"), pl.col("household").alias("ph")), on="partner")[
            "ph"
        ]
    ).all()


def test_couples_form_a_new_household_and_children_come_along(tmp_path):
    steps = (
        "  - use: demography.partner_match\n    spec: models/partner_match.yaml\n"
        "    with: {household: new, children_under: 18}\n"
    )
    p = project(tmp_path, steps, {"partner_match": MATCH})
    p.run("demography", 2026)
    per = persons(p).sort("person_id")
    part = dict(zip(per["person_id"], per["partner"]))
    home = dict(zip(per["person_id"], per["household"]))
    assert part[8] in (9, 10) and part[part[8]] == 8  # the lone mother pairs with a single man
    assert home[8] == home[part[8]] == home[11] > 5  # in a new household, with her son
    assert home[1] == home[2] == home[3] == 1  # couples already together don't move
    check_world(p, 2026)
    assert p.world.snapshot(2026).table("households").height == 4  # 3 and 4 or 5 ended; 7 began


def test_a_couple_can_move_into_the_choosers_home(tmp_path):
    steps = (
        "  - use: demography.partner_match\n    spec: models/partner_match.yaml\n"
        "    with: {household: chooser, children_under: 18}\n"
    )
    p = project(tmp_path, steps, {"partner_match": MATCH})
    p.run("demography", 2026)
    per = persons(p)
    home = dict(zip(per["person_id"], per["household"]))
    partner = dict(zip(per["person_id"], per["partner"]))
    assert home[partner[8]] == home[8] == home[11] == 3
    check_world(p, 2026)


@pytest.mark.parametrize("who, leaver, stayer", [("she_leaves", 4, 5), ("he_leaves", 5, 4)])
def test_the_children_stay_with_the_partner_who_stays(tmp_path, who, leaver, stayer):
    spec = SEPARATION.replace("{SHE}", "p.asc" if who == "she_leaves" else "-p.asc").replace(
        "{HE}", "p.asc" if who == "he_leaves" else "-p.asc"
    )
    steps = (
        "  - use: demography.separation\n    spec: models/separation.yaml\n"
        "    with: {outcomes: {together: none, she_leaves: chooser, he_leaves: partner}}\n"
    )
    p = project(tmp_path, steps, {"separation": spec})
    p.run("demography", 2026)
    per = persons(p)
    home = dict(zip(per["person_id"], per["household"]))
    assert per["partner"].null_count() == per.height  # both couples split
    assert home[stayer] == home[6] == home[7] == 2  # children stay at home with the stayer
    assert home[leaver] > 5 and (per["household"] == home[leaver]).sum() == 1
    check_world(p, 2026)


def test_young_adults_leave_home_to_a_household_of_their_own(tmp_path):
    data = DATA.replace("2015, 1985", "2005, 1985")  # person 3 is 20 and lives with both parents
    steps = "  - use: demography.leave_home\n    spec: models/leave_home.yaml\n    with: {moves: [leave]}\n"
    p = project(tmp_path, steps, {"leave_home": LEAVE}, data)
    p.run("demography", 2026)
    home = dict(zip(*persons(p).select("person_id", "household")))
    assert home[3] > 5 and home[1] == home[2] == 1
    check_world(p, 2026)


def test_a_kind_names_every_option_it_needs(tmp_path):
    steps = (
        "  - use: demography.partner_match\n    spec: models/partner_match.yaml\n"
        "    with: {household: elsewhere, children_under: 18}\n"
    )
    p = project(tmp_path, steps, {"partner_match": MATCH})
    with pytest.raises(SpecError, match="household: one of"):
        p.run("demography", 2026)
    steps = "  - use: demography.separation\n    spec: models/separation.yaml\n    with: {outcomes: {together: none}}\n"
    p = project(tmp_path / "b", steps, {"separation": SEPARATION.replace("{SHE}", "1").replace("{HE}", "1")})
    with pytest.raises(SpecError, match="name every alternative"):
        p.run("demography", 2026)


def test_a_match_with_overlapping_sides_is_refused(tmp_path):
    overlapping = MATCH.replace(
        "persons[female and partnered == 0 and age >= 18]", "persons[partnered == 0 and age >= 18]"
    )
    steps = (
        "  - use: demography.partner_match\n    spec: models/partner_match.yaml\n"
        "    with: {household: new, children_under: 18}\n"
    )
    p = project(tmp_path, steps, {"partner_match": overlapping})
    with pytest.raises(DataError, match="both choosers and alternatives"):
        p.run("demography", 2026)


def test_the_toy_project_runs_and_keeps_the_world_consistent(tmp_path):
    root = tmp_path / "toy"
    shutil.copytree(TOY, root)
    p = choicegraph.open(root, households=40)
    p.simulate(years=(2026, 2030), base=False)
    for year in range(2026, 2031):
        check_world(p, year)
    made = sum(p.log.view("partner_match", year=y).height for y in range(2026, 2031))
    assert made > 0
    assert np.all(p.log.view("separation", year=2030)["prob"].to_numpy() > 0)
