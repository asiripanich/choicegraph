"""ARC's spec rows through the importer's expression translator (ActivitySim 1.6.0's prototype_arc).

The configs are ActivitySim 1.6.0's, checked in under tests/data/asim_configs (or the folder in
$ACTIVITYSIM_PROTOTYPE_ARC_CONFIGS). ARC writes its fixed-period skim lookups as
od_skims[('SOV_FREE_DISTANCE', 'MD')], which the importer reads as od.SOV_FREE_DISTANCE__MD."""

from collections import Counter
from pathlib import Path

import polars as pl
import pytest
import yaml

from choicegraph.extensions.activitysim.importer.translator import ImportError_, Translator
from mtcdata import asim_configs

pytestmark = pytest.mark.slow

NOT_SPECS = (
    "annotate",
    "preprocessor",
    "write_trip",
)  # annotate and preprocessor files are read by the annotate translator
# refused one row at a time: accessibility.csv is a python-defined model, and trip_destination's rows with a name of their
# own (_x@...) are read with the rest of their file
NOT_YET = {"accessibility.csv", "trip_destination.csv", "trip_destination_sample.csv"}


def _configs() -> Path:
    return asim_configs("prototype_arc")


def _rows(configs: Path):
    constants: dict = {}
    for y in configs.glob("*.yaml"):
        try:
            constants.update((yaml.safe_load(y.read_text()) or {}).get("CONSTANTS") or {})
        except (yaml.YAMLError, AttributeError):
            continue
    for f in sorted(configs.glob("*.csv")):
        if any(k in f.name for k in NOT_SPECS):
            continue
        df = pl.read_csv(f, infer_schema=False, comment_prefix=None, truncate_ragged_lines=True)
        df = df.rename({c: c.strip() for c in df.columns})
        if "Expression" not in df.columns:
            continue
        for r in df.iter_rows(named=True):
            e = (r.get("Expression") or "").strip()
            if e and not e.startswith("#") and not (r.get(df.columns[0]) or "").strip().startswith("#"):
                yield f.name, e, constants


def test_every_spec_row_of_arc_translates_except_what_is_listed():
    refused: Counter = Counter()
    fixed = 0
    for name, expr, constants in _rows(_configs()):
        try:
            tree = Translator(constants).translate(expr)
        except (ImportError_, SyntaxError, KeyError):
            refused[name] += 1
            continue
        import ast

        fixed += "__" in ast.unparse(tree) and any(w in ast.unparse(tree) for w in ("od.", "do.", "dp.", "ov.", "vd."))
    assert set(refused) <= NOT_YET, dict(refused)
    assert fixed > 250  # the fixed-period lookups: 283 rows in ARC


def test_arc_trip_scheduling_choice_and_trip_departure_choice_are_imported(tmp_path):
    from choicegraph.extensions.activitysim.importer.project import import_project

    out = tmp_path / "arc"
    import_project([_configs()], out)
    models = out / "packages/activitysim/models"
    for name in ("trip_scheduling_choice", "trip_departure_choice"):
        assert "not_imported" not in yaml.safe_load((models / f"{name}.yaml").read_text())
    scheduling = yaml.safe_load((models / "trip_scheduling_choice.yaml").read_text())
    assert scheduling["alternatives_from"] == "schedule_alts"
    assert "main_leg" in scheduling["attributes"]
    alts = pl.read_csv(models / "trip_scheduling_choice_alternatives.csv")
    assert alts.height == 48 * 49 // 2  # every pair of periods out and back that fits ARC's longest tour (47)
    departure = yaml.safe_load((models / "trip_departure_choice.yaml").read_text())
    assert departure["alternatives_from"] == {"grid": {"stop_time_duration": "0..47"}}
    assert departure["keys"]["direction"]["values"] == ["out", "in"]
    # the MTC starter's trip_departure_choice.csv is ARC's spec, written by hand: the same numbers
    starter = Path(__file__).parents[1] / "choicegraph/extensions/activitysim/projects/mtc/packages/activitysim/models"
    assert _by_coefficient(models / "trip_departure_choice.csv") == _by_coefficient(
        starter / "trip_departure_choice.csv"
    )


def test_a_joint_tours_composition_reads_the_household_and_not_its_person(tmp_path):
    """ActivitySim merges the household alone onto a joint tour here. ARC's persons have an is_suburban of their own, which
    is never true (their annotate file has & where the households' has |)."""
    from choicegraph.extensions.activitysim.importer.project import import_project

    out = tmp_path / "arc"
    import_project([_configs()], out)
    package = out / "packages/activitysim"
    spec = yaml.safe_load((package / "models/joint_tour_composition.yaml").read_text())
    assert spec["prepare"]["derived"]["is_suburban"] == "person.household.is_suburban"
    assert "p.Residential_suburban_area_dummy[alt] * chooser.is_suburban" in spec["utilities"]
    entities = yaml.safe_load((package / "entities.yaml").read_text())["entities"]
    assert " or " in entities["households"]["derived"]["is_suburban"]
    assert " and " in entities["persons"]["derived"]["is_suburban"]


def test_arcs_at_work_destination_keeps_its_size_terms(tmp_path):
    """ARC gives the size its own coefficient for each type of at-work subtour, where MTC has one row with 1."""
    from choicegraph.extensions.activitysim.importer.project import import_project

    out = tmp_path / "arc"
    import_project([_configs()], out)
    spec = yaml.safe_load((out / "packages/activitysim/models/atwork_subtour_destination.yaml").read_text())
    size = [u for u in spec["utilities"] if "p.size_N4445 * dest.N4445" in u]
    assert [u.split(" * ")[0] for u in size] == ["0.461", "0.6904", "0.6166"]
    assert spec["availability"] == {"zone": "dest.N4445 + dest.N54 + dest.N62 + dest.N72 + dest.N81 > 0"}


def _by_coefficient(path: Path) -> list:
    """(out, in) of each coefficient, whatever it is called; the -999 row, which the import made an availability, is left out."""
    table = pl.read_csv(path).filter(pl.col("value") > -999)
    wide = table.pivot(on="index", index="name", values="value")
    return sorted((round(a, 9), round(b, 9)) for a, b in zip(wide["out"], wide["in"], strict=True))
