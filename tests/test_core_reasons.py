"""save: reasons: whose reasons the choice log keeps (all, a household sample, chosen households, none)."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.choices import reasons as R
from choicegraph.core.choices.reasons import Reasons, parse_reasons
from choicegraph.errors import SpecError
from citydata import CITY, copy_city

SMALL = {"households": 200, "firms": 100}


def run(root=CITY, **options):
    cg = choicegraph.open(root, options={**SMALL, **options})
    cg.simulate()
    return cg


def explained(cg, model):
    return set(cg.log.reasons.filter(pl.col("model") == model)["key"].to_list())


def households_of(cg, entity, keys):
    """The household each of these persons or tours belongs to."""
    snap = cg.world.snapshot()
    persons = snap.table("persons").select("person_id", "household")
    if entity == "tours":
        rows = snap.table("tours").select("tour_id", "person").filter(pl.col("tour_id").is_in(list(keys)))
        rows = rows.join(persons, left_on="person", right_on="person_id")
    else:
        rows = persons.filter(pl.col("person_id").is_in(list(keys)))
    return set(rows["household"].to_list())


def test_parse_reasons():
    for value, want in (
        (None, Reasons("none")),
        ("all", Reasons("all")),
        (True, Reasons("all")),
        ("none", Reasons("none")),
        (False, Reasons("none")),
        ("1%", Reasons("sample", 0.01)),
        (" 0.5 % ", Reasons("sample", 0.005)),
        ("100%", Reasons("all")),
        ({"households": [3, 4]}, Reasons("ids", ids={"households": (3, 4)})),
        ({"households": 3}, Reasons("ids", ids={"households": (3,)})),
        ("{households: [3]}", Reasons("ids", ids={"households": (3,)})),  # as --option gives it
    ):
        assert parse_reasons(value, "x") == want, value


def test_parse_reasons_rejects():
    for value in ("0%", "150%", "some", 1, {"households": ["a"]}, {"households": []}, {}, "{x"):
        with pytest.raises(SpecError, match="reasons"):
            parse_reasons(value, "x")


def test_a_run_keeps_no_reasons_unless_it_asks(tmp_path):
    root = copy_city(tmp_path / "city", "travel", "landuse", "housing")
    text = (root / "project.yaml").read_text()
    assert "save:\n  reasons: all" in text  # the example keeps reasons for its tutorials
    (root / "project.yaml").write_text(text.replace("save:\n  reasons: all", "# no save:"))
    cg = run(root)
    assert cg.log.frame.height > 0
    assert cg.log.reasons.height == 0
    why = cg.log.where(model="tour_mode", key=cg.log.frame.filter(model="tour_mode")["key"][0]).explain().text
    assert "no reasons were kept" in why and "run with --option save.reasons=all" in why
    why = cg.log.where(model="household_move", key=7).explain().text
    assert '--option save.reasons="{households: [7]}"' in why  # the households asked about
    again = run(root, **{"save.reasons": "all"})
    assert again.log.reasons.height > 0
    assert again.log.frame.sort("model", "key").equals(cg.log.frame.sort("model", "key"))  # same choices


def test_sample_keeps_whole_households():
    cg = run(**{"save.reasons": "20%"})
    ids = cg.world.snapshot().table("households")["hh_id"].to_numpy().astype(np.int64)
    sampled = set(ids[R.SAMPLE_STREAM.uniform(ids)[:, 0] < 0.2].tolist())
    assert 0 < len(sampled) < len(ids)
    moved = explained(cg, "household_move")
    assert moved and moved <= sampled
    tours = explained(cg, "tour_mode")
    assert tours and households_of(cg, "tours", tours) <= sampled
    # every tour of a sampled household is explained, not a sample of its tours
    all_tours = set(cg.log.frame.filter(pl.col("model") == "tour_mode")["key"].to_list())
    missed = all_tours - tours
    assert not households_of(cg, "tours", missed) & sampled
    survivors = explained(cg, "survival")
    assert households_of(cg, "persons", survivors) <= sampled
    q = cg.log.where(model="tour_mode")
    kept = cg.log.reasons.filter(pl.col("model") == "tour_mode")["key"].n_unique()
    assert f"from the {kept:,} of {q.frame.height:,} choices whose reasons were kept" in q.explain().text


def test_household_ids_keep_everything_linked_to_them():
    cg = run(**{"save.reasons": {"households": [7, 8]}})
    assert explained(cg, "household_move") <= {7, 8}
    tours = explained(cg, "tour_mode")
    assert tours and households_of(cg, "tours", tours) <= {7, 8}
    all_tours = set(cg.log.frame.filter(pl.col("model") == "tour_mode")["key"].to_list())
    assert households_of(cg, "tours", all_tours - tours).isdisjoint({7, 8})
    assert explained(cg, "firm_relocation") == set()  # firms have no link to households


def test_model_reasons_win_over_project_and_option_wins_over_both(tmp_path):
    root = copy_city(tmp_path / "city", "travel", "landuse", "housing")
    spec = root / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(
        spec.read_text().replace("coefficients: tour_mode.csv\n", "coefficients: tour_mode.csv\nreasons: none\n")
    )
    cg = run(root)
    assert explained(cg, "tour_mode") == set()
    assert explained(cg, "household_move")  # project.yaml's all
    cg = run(root, **{"save.reasons": "all"})
    assert explained(cg, "tour_mode")


def test_log_block_only_takes_reasons(tmp_path):
    root = copy_city(tmp_path / "city", "travel", "landuse", "housing")
    (root / "project.yaml").write_text(
        (root / "project.yaml").read_text().replace("  reasons: all ", "  explain: yes ", 1)
    )
    with pytest.raises(SpecError, match="save: takes reasons"):
        choicegraph.open(root, options=SMALL)
