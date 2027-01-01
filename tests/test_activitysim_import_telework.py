"""The import of telework_arrangement and telework_duration: who works at home for some hours of the day, and for how long."""

from pathlib import Path

import polars as pl
import pytest
import yaml

import choicegraph as cg
from choicegraph.cli import main as cli
from choicegraph.extensions.activitysim.importer.project import import_project

FILES = {
    "settings.yaml": """
models: [initialize_landuse, initialize_households, telework_arrangement, telework_duration]
input_table_list:
  - {tablename: households, filename: households.csv, index_col: household_id, keep_columns: [home_zone_id, income]}
  - {tablename: persons, filename: persons.csv, index_col: person_id, keep_columns: [household_id, ptype, is_worker]}
  - {tablename: land_use, filename: land_use.csv, index_col: zone_id, keep_columns: [TOTHH]}
""",
    "network_los.yaml": "taz_skims:\n  omx: skims.omx\n",
    "telework_arrangement.yaml": "SPEC: arrangement.csv\nCOEFFICIENTS: arrangement_coefs.csv\nLOGIT_TYPE: MNL\n",
    "arrangement.csv": "Label,Description,Expression,has_in_home,no_in_home\nutil_asc,,1,coef_asc,\nutil_ft,,ptype == 1,coef_ft,\n",
    "arrangement_coefs.csv": "coefficient_name,value\ncoef_asc,0.5\ncoef_ft,0.3\n",
    "telework_duration.yaml": "PROBS_SPEC: probs.csv\nPROBS_JOIN_COLS: [ptype]\nALTS: alts.csv\n",
    "probs.csv": "ptype,short,long\n1,0,2\n2,1,0\n",
    "alts.csv": "alt,duration_hours\nshort,4\nlong,8.5\n",
}
LOGIT = {
    "telework_duration.yaml": "CHOICE_MODEL: LOGIT\nSPEC: duration.csv\nCOEFFICIENTS: duration_coefs.csv\nALTS: alts.csv\n",
    "duration.csv": "Label,Description,Expression,short,long\nutil_income,,income > 100,,coef_income\n",
    "duration_coefs.csv": "coefficient_name,value\ncoef_income,0.4\n",
}


def imported(tmp_path: Path, **given: str) -> tuple[Path, dict, dict]:
    """The project, its specs by name, and the derived columns of its persons."""
    configs = tmp_path / "configs"
    configs.mkdir()
    for name, text in {**FILES, **given}.items():
        (configs / name).write_text(text)
    out = tmp_path / "out"
    import_project([configs], out, name="small")
    folder = out / "packages/activitysim"
    specs = {n: folder / f"models/telework_{n}.yaml" for n in ("arrangement", "duration")}
    entities = yaml.safe_load((folder / "entities.yaml").read_text())["entities"]
    made = {n: yaml.safe_load(path.read_text()) for n, path in specs.items() if path.exists()}
    return out, made, entities["persons"].get("derived") or {}


def test_a_worker_draws_the_hours_of_a_range_from_the_table_of_shares(tmp_path):
    out, specs, _ = imported(tmp_path)
    assert specs["arrangement"]["filter"] == "chooser.is_worker"
    assert specs["duration"]["filter"] == "chooser.has_in_home_work_activity"
    assert specs["duration"]["probabilities"] == {"table": "probs.csv", "match": ["ptype"]}
    data = tmp_path / "data"
    data.mkdir()
    n = 60
    pl.DataFrame({"household_id": range(n), "home_zone_id": [1] * n, "income": [50] * n}).write_csv(
        data / "households.csv"
    )
    persons = pl.DataFrame({"person_id": range(n), "household_id": range(n), "ptype": [1, 2, 3] * (n // 3)})
    persons.with_columns(is_worker=pl.col("ptype") < 3).write_csv(data / "persons.csv")
    pl.DataFrame({"zone_id": [1], "TOTHH": [n]}).write_csv(data / "land_use.csv")
    settings = out / "project.yaml"
    settings.write_text("".join(x for x in settings.read_text().splitlines(True) if not x.startswith("skims")))
    assert cli(["check", str(out)]) == 0
    assert not cli(["run", str(out), "--inputs-dir", str(data), "--no-compile"])
    got = cg.load(out / "runs/base").world.snapshot().table("persons")
    seen = got.group_by("ptype", "has_in_home_work_activity", "telework_duration_category", "telework_duration_hours")
    rows = {tuple(row[:4]) for row in seen.len().iter_rows()}
    assert rows == {(1, True, "long", 8.5), (2, True, "short", 4.0), (3, False, None, 0.0)} | {
        (ptype, False, None, 0.0) for ptype in (1, 2)
    }


def test_a_logit_chooses_the_duration_and_the_settings_name_the_filter_and_the_alternative(tmp_path):
    arrangement = FILES["telework_arrangement.yaml"]
    setting = "HAS_IN_HOME_WORK_ACTIVITY_ALT: 1\nCHOOSER_FILTER_COLUMN_NAME: can_telework\n"
    spec = FILES["arrangement.csv"].replace("has_in_home,no_in_home", "commute,home")
    given = {**LOGIT, "telework_arrangement.yaml": arrangement + setting, "arrangement.csv": spec}
    _, specs, derived = imported(tmp_path, **given)
    assert specs["arrangement"]["filter"] == "chooser.can_telework"
    assert specs["arrangement"]["alternatives"] == ["commute", "has_in_home"]  # the name that the column is true for
    assert specs["duration"]["alternatives"] == ["short", "long"]
    assert specs["duration"]["filter"] == "chooser.has_in_home_work_activity"
    assert specs["duration"]["utilities"] == ["p.coef_income[alt] * (household.income > 100)"]
    assert "telework_duration_category == 'long', 8.5" in " ".join(derived["telework_duration_hours"].split())


def test_the_table_of_shares_may_go_by_a_column_of_the_household_or_by_none(tmp_path):
    given = FILES["telework_duration.yaml"].replace("ptype", "income")
    _, specs, _ = imported(tmp_path, **{"telework_duration.yaml": given, "probs.csv": "income,short,long\n50,1,1\n"})
    assert specs["duration"]["prepare"] == {"derived": {"income": "household.income"}}
    (tmp_path / "one").mkdir()
    alone = {"telework_duration.yaml": "PROBS_SPEC: probs.csv\nALTS: alts.csv\n", "probs.csv": "short,long\n1,3\n"}
    _, specs, _ = imported(tmp_path / "one", **alone)
    assert specs["duration"]["probabilities"] == {"table": "probs.csv"}


@pytest.mark.parametrize(
    "text, said",
    [
        ("ALTS: alts.csv\n", "PROBS_SPEC names no table of shares"),
        (
            "PROBS_SPEC: probs.csv\nPROBS_JOIN_COLS: [ptype]\nALTS: none.csv\n",
            "telework_duration_hours is not made, as none.csv",
        ),
    ],
)
def test_a_file_that_is_missing_is_a_line_of_the_report(tmp_path, text, said):
    out, _, _ = imported(tmp_path, **{"telework_duration.yaml": text})
    assert said in (out / "import_report.md").read_text()
