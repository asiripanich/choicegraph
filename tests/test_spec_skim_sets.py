"""skim_sets: says which skims each alternative's od[alt] and do[alt] read."""

import shutil
from pathlib import Path

import numpy as np
import pytest

from choicegraph import SpecError
from choicegraph.cli import main
from choicegraph.core.check.graph import describe
from choicegraph.schema import problems
from choicegraph.skimstore import SkimStoreWriter
from choicegraph.spec import parse_spec

CITY = Path(__file__).resolve().parent / "data" / "city"


def _raw(skim_sets, attributes=None, **extra):
    return {
        "model": "m",
        "unit": "tours",
        "alternatives": ["WALK_LOC", "DRIVE_LOC", "car"],
        "sets": {"transit": ["WALK_LOC", "DRIVE_LOC"]},
        "skim_sets": skim_sets,
        "attributes": attributes or {"for alt in transit": {"time": "od[alt].IVT + do[alt].IVT"}},
        "utilities": ["p.b * time"],
        **extra,
    }


def _skims(spec):
    return [sorted(str(r.name) for t in a.terms for r in t.expr.refs) for a in spec.alternatives]


def test_od_and_do_read_the_alternatives_own_prefixes():
    spec = parse_spec(_raw({"WALK_LOC": "WLK_LOC_WLK", "DRIVE_LOC": {"od": "DRV_LOC_WLK", "do": "WLK_LOC_DRV"}}))
    assert _skims(spec)[:2] == [["WLK_LOC_WLK_IVT"] * 2, ["DRV_LOC_WLK_IVT", "WLK_LOC_DRV_IVT"]]


def test_a_trip_reads_the_skims_of_either_half_tour():
    time = "where(chooser.outbound, od[alt].IVT, od_back[alt].IVT)"
    spec = parse_spec(
        _raw(
            {"WALK_LOC": "WLK_LOC_WLK", "DRIVE_LOC": {"od": "DRV_LOC_WLK", "od_back": "WLK_LOC_DRV"}},
            {"for alt in transit": {"time": time}},
        )
    )
    refs = [sorted(str(r) for t in a.terms for r in t.expr.refs if r.ns != "chooser") for a in spec.alternatives]
    assert refs[0] == ["od.WLK_LOC_WLK_IVT", "od_back.WLK_LOC_WLK_IVT"]
    assert refs[1] == ["od.DRV_LOC_WLK_IVT", "od_back.WLK_LOC_DRV_IVT"]


def test_without_a_skim_set_the_prefix_is_the_alternative():
    spec = parse_spec(_raw(None))
    assert _skims(spec)[1] == ["DRIVE_LOC_IVT"] * 2


def test_a_set_entry_covers_its_alternatives_and_reaches_availability():
    spec = parse_spec(_raw({"for alt in transit": "TRN"}, availability={"for alt in transit": "od[alt].IVT > 0"}))
    assert _skims(spec)[0] == ["TRN_IVT"] * 2
    assert str(spec.alternatives[1].available.source) == "od.TRN_IVT > 0"


def test_a_skim_set_nothing_reads_is_noted():
    spec = parse_spec(_raw({"car": "SOV"}))
    assert any("skim_sets: car is never read" in n for n in spec.notes)


@pytest.mark.parametrize(
    ("skim_sets", "message"),
    [
        (["x"], "give a mapping"),
        ({"bus": "BUS"}, "'bus' is not one of the alternatives"),
        ({"for alt in rail": "R"}, "unknown set 'rail'"),
        ({"car": "a b"}, "not a skim prefix"),
        ({"car": {"back": "X"}}, "od: and do:"),
        ({"WALK_LOC": "A", "for alt in transit": "B"}, "defined more than once"),
    ],
)
def test_skim_set_errors(skim_sets, message):
    with pytest.raises(SpecError, match=message):
        parse_spec(_raw(skim_sets))


def test_schema_takes_skim_sets():
    assert problems(_raw({"car": "SOV", "DRIVE_LOC": {"od": "A", "do": "B", "od_back": "C"}}), "model") == []
    assert problems(_raw({"car": {"back": "X"}}), "model")


def test_check_checks_skim_names_against_the_stores(tmp_path, capsys):
    root = tmp_path / "city"
    shutil.copytree(CITY, root, ignore=shutil.ignore_patterns("__pycache__"))
    with (root / "project.yaml").open("a") as f:
        f.write("skims: base\n")
    assert not describe(root).problems  # no store to ask
    with SkimStoreWriter(root / "full" / "base", [1, 2]) as w:
        for name in sorted(set(_city_skims(root))):
            w.add(name, "AM", np.zeros((2, 2)))
    assert not describe(root, options={"skims_dir": "full"}).problems
    with SkimStoreWriter(root / "short" / "base", [1, 2]) as w:
        w.add("dist", "AM", np.zeros((2, 2)))
    assert main(["check", str(root), "--skims-dir", str(root / "short")]) == 1
    assert "reads skims that no store holds" in capsys.readouterr().out


def _city_skims(root):
    from choicegraph.core.choices.models import load_model
    from choicegraph.spec_expressions import SKIM_NS

    for path in root.glob("packages/*/models/*.yaml"):
        try:
            model = load_model(path)
            yield from (r.name for r in model.requires() if r.ns in SKIM_NS)
        except Exception:  # not a choice spec
            continue
