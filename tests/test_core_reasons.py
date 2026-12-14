"""log: reasons: whose reasons the choice log keeps (all, a household sample, chosen households, none)."""

import shutil
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core import reasons as R
from choicegraph.core.reasons import Reasons, parse_reasons
from choicegraph.spec import SpecError

URBAN = Path(__file__).resolve().parents[1] / "examples" / "urban"
SMALL = {"households": 200, "firms": 100}


def run(root=URBAN, **options):
    cg = choicegraph.open(root, **SMALL, **options)
    cg.simulate(years="2026")
    return cg


def explained(cg, model):
    return set(cg.log.reasons.filter(pl.col("model") == model)["key"].to_list())


def households_of(cg, entity, keys):
    """The household each of these persons or tours belongs to, in 2026."""
    snap = cg.world.snapshot(2026)
    persons = snap.table("persons").select("person_id", "household")
    if entity == "tours":
        rows = snap.table("tours").select("tour_id", "person").filter(pl.col("tour_id").is_in(list(keys)))
        rows = rows.join(persons, left_on="person", right_on="person_id")
    else:
        rows = persons.filter(pl.col("person_id").is_in(list(keys)))
    return set(rows["household"].to_list())


@pytest.mark.parametrize(
    "value, want",
    [
        (None, Reasons("auto")),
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
    ],
)
def test_parse_reasons(value, want):
    assert parse_reasons(value, "x") == want


@pytest.mark.parametrize("value", ["0%", "150%", "some", 1, {"households": ["a"]}, {"households": []}, {}, "{x"])
def test_parse_reasons_rejects(value):
    with pytest.raises(SpecError, match="reasons"):
        parse_reasons(value, "x")


def test_none_keeps_choices_but_no_reasons():
    cg = run(**{"log.reasons": "none"})
    assert cg.log.frame.height > 0
    assert cg.log.reasons.height == 0
    q = cg.log.where(model="tour_mode", year=2026)
    assert "no reasons were kept" in q.explain().text


def test_sample_keeps_whole_households():
    cg = run(**{"log.reasons": "20%"})
    ids = cg.world.snapshot(2026).table("households")["hh_id"].to_numpy().astype(np.int64)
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
    q = cg.log.where(model="tour_mode", year=2026)
    kept = cg.log.reasons.filter((pl.col("model") == "tour_mode") & (pl.col("year") == 2026))["key"].n_unique()
    assert f"(from the {kept:,} of {q.frame.height:,} choices whose reasons were kept)" in q.explain().text


def test_sample_does_not_follow_the_seed():
    a = R.SAMPLE_STREAM.uniform(np.arange(1, 50, dtype=np.int64))
    assert R.SAMPLE_STREAM.uniform(np.arange(1, 50, dtype=np.int64)).tolist() == a.tolist()
    assert R.SAMPLE_STREAM.key == R._key("log.reasons")


def test_household_ids_keep_everything_linked_to_them():
    cg = run(**{"log.reasons": {"households": [7, 8]}})
    assert explained(cg, "household_move") <= {7, 8}
    tours = explained(cg, "tour_mode")
    assert tours and households_of(cg, "tours", tours) <= {7, 8}
    all_tours = set(cg.log.frame.filter(pl.col("model") == "tour_mode")["key"].to_list())
    assert households_of(cg, "tours", all_tours - tours).isdisjoint({7, 8})
    assert explained(cg, "firm_relocation") == set()  # firms have no link to households


def test_model_reasons_win_over_project_and_option_wins_over_both(tmp_path):
    root = tmp_path / "urban"
    shutil.copytree(URBAN, root, ignore=shutil.ignore_patterns("__pycache__"))
    (root / "project.yaml").write_text((root / "project.yaml").read_text() + "log:\n  reasons: all\n")
    spec = root / "packages" / "travel" / "models" / "tour_mode.yaml"
    spec.write_text(
        spec.read_text().replace("coefficients: tour_mode.csv\n", "coefficients: tour_mode.csv\nreasons: none\n")
    )
    cg = run(root)
    assert explained(cg, "tour_mode") == set()
    assert explained(cg, "household_move")  # project.yaml's all
    cg = run(root, **{"log.reasons": "all"})
    assert explained(cg, "tour_mode")


def test_log_block_only_takes_reasons(tmp_path):
    root = tmp_path / "urban"
    shutil.copytree(URBAN, root, ignore=shutil.ignore_patterns("__pycache__"))
    (root / "project.yaml").write_text((root / "project.yaml").read_text() + "log:\n  explain: yes\n")
    with pytest.raises(SpecError, match="log: takes reasons"):
        choicegraph.open(root, **SMALL)


def test_auto_explains_small_runs_and_samples_big_ones(monkeypatch):
    cg = choicegraph.open(URBAN, **SMALL)
    assert R.resolve_auto(R.AUTO, cg.world, 2025) == Reasons("all")
    monkeypatch.setattr(R, "AUTO_ALL", 100)
    assert R.resolve_auto(R.AUTO, cg.world, 2025) == Reasons("sample", R.AUTO_SHARE)
