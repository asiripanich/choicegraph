"""The import of park and ride: the choice of a lot, and the tour mode choice that goes through it."""

import numpy as np
import polars as pl
import pytest
import yaml

import choicegraph as cg
from choicegraph.cli import main as cli
from choicegraph.extensions.activitysim.importer.project import import_project
from choicegraph.omx import write_omx

FILES = {
    "settings.yaml": """
models: [initialize_landuse, initialize_households, workplace_location, mandatory_tour_frequency,
  park_and_ride_lot_choice, tour_mode_choice_simulate, atwork_subtour_frequency, atwork_subtour_mode_choice]
use_shadow_pricing: false
input_table_list:
  - {tablename: households, filename: households.csv, index_col: household_id,
     keep_columns: [home_zone_id, income, auto_ownership, hhsize, num_workers]}
  - {tablename: persons, filename: persons.csv, index_col: person_id, keep_columns: [household_id, age, is_worker, is_university,
     free_parking_at_work, cdap_activity]}
  - {tablename: land_use, filename: land_use.csv, index_col: zone_id, keep_columns: [JOBS, density_index, spaces, fee, age, near_rail]}
""",
    "initialize_households.yaml": """
annotate_tables:
  - {tablename: persons, annotate: {SPEC: annotate_persons, DF: persons, TABLES: [households]}}
""",
    "annotate_persons.csv": 'Description,Target,Expression\n,home_zone_id,"reindex(households.home_zone_id, persons.household_id)"\n',
    "network_los.yaml": """
taz_skims: {omx: skims.omx}
skim_time_periods: {time_window: 1440, period_minutes: 60, periods: [0, 12, 24], labels: [AM, PM]}
""",
    "destination_choice_size_terms.csv": "model_selector,segment,JOBS\nworkplace,work,1\n",
    "workplace_location.yaml": """
SPEC: workplace_location.csv
COEFFICIENTS: workplace_location_coefs.csv
SAMPLE_SIZE: 0
LOGSUM_SETTINGS: tour_mode_choice.yaml
LOGSUM_PREPROCESSOR: nontour_preprocessor
LOGSUM_TOUR_PURPOSE: work
CHOOSER_ORIG_COL_NAME: home_zone_id
ALT_DEST_COL_NAME: alt_dest
IN_PERIOD: 17
OUT_PERIOD: 8
DEST_CHOICE_COLUMN_NAME: workplace_zone_id
CHOOSER_TABLE_NAME: persons_merged
MODEL_SELECTOR: workplace
CHOOSER_FILTER_COLUMN_NAME: is_worker
CHOOSER_SEGMENT_COLUMN_NAME: segment
SEGMENT_IDS: {work: 1}
SIMULATE_CHOOSER_COLUMNS: [home_zone_id, income]
""",
    "workplace_location.csv": """Label,Description,Expression,work
util_logsum,,mode_choice_logsum,coef_logsum
util_size,,@df['size_term'].apply(np.log1p),1
""",
    "workplace_location_coefs.csv": "coefficient_name,value,constrain\ncoef_logsum,0.5,F\n",
    "tour_mode_choice.yaml": """
SPEC: tour_mode_choice.csv
COEFFICIENTS: tour_mode_choice_coefs.csv
COEFFICIENT_TEMPLATE: tour_mode_choice_template.csv
LOGIT_TYPE: MNL
include_pnr_for_logsums: True
run_atwork_pnr_lot_choice: True
LOGSUM_CHOOSER_COLUMNS: [home_zone_id, income]
""",
    "tour_mode_choice.csv": """Label,Description,Expression,DRIVE,PNR
util_drive,,@odt_skims['TIME'] + dot_skims['TIME'],coef_time,
util_no_lot,,@df.pnr_zone_id < 0,,-999
util_ride,,"@np.where(df.pnr_zone_id > -1, olt_skims['TIME'] + ldt_skims['RAIL'] + dlt_skims['RAIL'] + lot_skims['TIME'], 0)",,coef_time
util_walk,,"@reindex(land_use.fee, df.pnr_zone_id).fillna(0)",,coef_fee
""",
    "tour_mode_choice_coefs.csv": "coefficient_name,value,constrain\ncoef_time,-0.02,F\ncoef_fee,-0.3,F\n",
    "tour_mode_choice_template.csv": "coefficient_name,work,atwork\ncoef_time,coef_time,coef_time\ncoef_fee,coef_fee,coef_fee\n",
    "park_and_ride_lot_choice.yaml": """
SPEC: lots.csv
COEFFICIENTS: lots_coefs.csv
LANDUSE_PNR_SPACES_COLUMN: spaces
TRANSIT_SKIMS_FOR_ELIGIBILITY: [RAIL__AM, RAIL__PM]
CHOOSER_FILTER_EXPR: auto_ownership > 0 and grown
ITERATE_WITH_TOUR_MODE_CHOICE: True
MAX_ITERATIONS: 4
PARK_AND_RIDE_MODES: [PNR]
ALLOW_ZERO_PROBS: True
CONSTANTS: {years: 18}
preprocessor: {SPEC: lots_tours, DF: choosers, TABLES: [land_use]}
alts_preprocessor: {SPEC: lots_alts, DF: lots, TABLES: [land_use]}
""",
    "lots.csv": """Label,Description,Expression,coefficient
util_no_rail,,@ldt_skims['RAIL'] == 0,coef_none
util_full,,@df.pnr_lot_full,coef_none
util_time,,@olt_skims['TIME'] + lot_skims['TIME'],coef_time
util_from,,"@ol_skims['DIST'] + ld_skims['DIST'].clip(upper=3)",coef_time
util_size,,@df.log_spaces,coef_size
util_age,,@(df.age - df.age_chooser) / 100,coef_time
""",
    "lots_coefs.csv": "coefficient_name,value,constrain\ncoef_none,-999,T\ncoef_time,-0.1,F\ncoef_size,0.3,F\n",
    "lots_tours.csv": "Description,Target,Expression\n,grown,df.age >= years\n",
    "lots_alts.csv": "Description,Target,Expression\n,log_spaces,np.log(df.spaces)\n",
    "mandatory_tour_frequency.yaml": "SPEC: mtf.csv\nCOEFFICIENTS: mtf_coefs.csv\n",
    "mtf.csv": "Label,Description,Expression,work1,work2,school1,school2,work_and_school\nutil_a,,1,0,coef_two,-999,-999,-999\n",
    "mtf_coefs.csv": "coefficient_name,value,constrain\ncoef_two,-1,F\n",
    "mandatory_tour_frequency_alternatives.csv": "alt,work,school\nwork1,1,0\nwork2,2,0\nschool1,0,1\nschool2,0,2\nwork_and_school,1,1\n",
    "atwork_subtour_frequency.yaml": "SPEC: awf.csv\nCOEFFICIENTS: awf_coefs.csv\n",
    "awf.csv": "Label,Description,Expression,no_subtours,eat,business1,maint,business2,eat_business\nutil_a,,1,0,coef_eat,coef_eat,coef_eat,coef_eat,coef_eat\n",
    "awf_coefs.csv": "coefficient_name,value,constrain\ncoef_eat,-1,F\n",
    "atwork_subtour_frequency_alternatives.csv": "alt,eat,business,maint\nno_subtours,0,0,0\neat,1,0,0\nbusiness1,0,1,0\nmaint,0,0,1\nbusiness2,0,2,0\neat_business,1,1,0\n",
}


def imported(tmp_path, **changes):
    """The project, and its specs, settings files and entities by name. changes: a file of the configs (no suffix) with
    these settings on top, or with another text."""
    configs = tmp_path / "configs"
    configs.mkdir()
    for name, text in FILES.items():
        given = changes.pop(name.split(".")[0], None)
        if isinstance(given, dict):
            text = yaml.safe_dump({k: v for k, v in {**yaml.safe_load(text), **given}.items() if v is not None})
        (configs / name).write_text(text if given is None or isinstance(given, dict) else given)
    assert not changes
    out = tmp_path / "out"
    import_project([configs], out, name="small")
    folder = out / "packages/activitysim"
    made = {path.stem: yaml.safe_load(path.read_text()) for path in folder.rglob("*.yaml")}
    return out, made


def lot_steps(made):
    return [s if isinstance(s, str) else next(iter(s)) for s in made["package"]["steps"]["models"] if "park" in str(s)]


def test_the_lot_choice_comes_over_with_no_row_left(tmp_path):
    out, made = imported(tmp_path)
    assert cli(["lint", str(out)]) == 0
    report = (out / "import_report.md").read_text()
    assert "(0 not); 0 models not imported" in report
    spec = made["park_and_ride_lot_choice"]
    assert spec["od"]["via"] == "alt" and spec["alternatives_from"] == "zones" and spec["allow_zero_probs"]
    assert spec["filter"] == "dest.park_and_ride_access > 0 and chooser.auto_ownership > 0 and grown"
    assert spec["availability"] == "alt.spaces > 0 and not (vd.RAIL == 0) and not (alt.pnr_lot_full)"
    assert spec["utilities"] == [
        "p.coef_time * (ov.TIME + vo.TIME)",
        "p.coef_time * (ov.DIST + min(vd.DIST, 3))",
        "p.coef_size * log_spaces",
        "p.coef_time * ((alt.age - chooser.age) / 100)",  # the land use has an age too, so the tour's is age_chooser
    ]
    assert spec["attributes"] == {"grown": "chooser.age >= c.years", "log_spaces": "log(alt.spaces)"}


def test_the_mode_choice_goes_through_the_lot(tmp_path):
    _, made = imported(tmp_path)
    mode = made["tour_mode_choice"]
    assert mode["od"]["via"] == "chooser.pnr_zone" and mode["logsum_via"] == "park_and_ride_lot_choice.yaml"
    assert mode["availability"] == {"PNR": "not (isnull(chooser.pnr_zone))"}
    assert [u.split(" * ", 1)[1] for u in mode["utilities"][1:]] == [
        "where(not isnull(chooser.pnr_zone), ov.TIME + vd.RAIL + dv.RAIL + vo.TIME, 0)",
        "where(isnull(via.fee), 0, via.fee)",
    ]
    lots = {"modes": ["PNR"], "spaces": "spaces", "full": "pnr_lot_full", "max_iterations": 4}
    assert mode["with"] == {"pnr": lots}
    assert made["entities"]["entities"]["zones"]["derived"]["pnr_lot_full"] == "0"


def test_the_zones_with_transit_from_a_lot_are_found_first(tmp_path):
    _, made = imported(tmp_path)
    assert lot_steps(made) == [
        "park_and_ride_destinations",
        "park_and_ride_lot_choice",
        "atwork_park_and_ride_lot_choice",
    ]
    assert made["package"]["steps"]["models"][0] == "park_and_ride_destinations"
    screen = made["park_and_ride_destinations"]["utilities"]
    assert screen == ["where(dest.spaces > 0 and (do.RAIL__AM > 0 or do.RAIL__PM > 0), 1, 0)"]


def test_a_column_of_the_land_use_can_say_who_may_ride(tmp_path):
    lots = {"LANDUSE_COL_FOR_PNR_ELIGIBLE_DEST": "near_rail", "CHOOSER_FILTER_EXPR": None, "ALLOW_ZERO_PROBS": None}
    out, made = imported(tmp_path, park_and_ride_lot_choice=lots)
    assert made["park_and_ride_lot_choice"]["filter"] == "dest.near_rail"
    assert "park_and_ride_destinations" not in made and "allow_zero_probs" not in made["park_and_ride_lot_choice"]
    assert cli(["lint", str(out)]) == 0


def test_the_logsums_the_subtours_and_the_rounds_are_settings(tmp_path):
    mode = {"include_pnr_for_logsums": None, "run_atwork_pnr_lot_choice": None}
    lots = {"ITERATE_WITH_TOUR_MODE_CHOICE": False}
    out, made = imported(tmp_path, tour_mode_choice=mode, park_and_ride_lot_choice=lots)
    assert "logsum_via" not in made["tour_mode_choice"] and "with" not in made["tour_mode_choice"]
    assert lot_steps(made) == ["park_and_ride_destinations", "park_and_ride_lot_choice"]
    assert made["workplace_location"]["prepare"]["derived"]["pnr_zone"] == "None"  # a logsum reads no lot
    assert cli(["lint", str(out)]) == 0


@pytest.mark.parametrize(
    "lots, why",
    [
        ({"PARK_AND_RIDE_MODES": None}, "ITERATE_WITH_TOUR_MODE_CHOICE needs PARK_AND_RIDE_MODES"),
        ({"LANDUSE_PNR_SPACES_COLUMN": "bays"}, "not imported: land_use has no column bays"),
    ],
)
def test_a_setting_that_cannot_be_followed_is_said(tmp_path, lots, why):
    out, _ = imported(tmp_path, park_and_ride_lot_choice=lots)
    assert why in (out / "import_report.md").read_text()


def test_the_imported_project_runs(tmp_path):
    """Six zones in a row, all homes in 1: 2 and 3 are lots, and 6 has jobs but no railway."""
    models = yaml.safe_load(FILES["settings.yaml"])["models"][
        :-2
    ]  # without the subtours, which get no destination here
    mode = {"run_atwork_pnr_lot_choice": None}
    tables = {"tables": [{"tablename": "tours"}]}
    out, _ = imported(tmp_path, settings={"models": models, "output_tables": tables}, tour_mode_choice=mode)
    data = tmp_path / "data"
    data.mkdir()
    zones, n = np.arange(1, 7), 400
    land = {"zone_id": zones, "JOBS": [0, 0, 0, 0, 300, 300], "density_index": 1, "spaces": [0, 40, 400, 0, 0, 0]}
    pl.DataFrame({**land, "fee": 1.5, "age": 20, "near_rail": True}).write_csv(data / "land_use.csv")
    ids = np.arange(1, n + 1)
    homes = {"household_id": ids, "home_zone_id": 1, "income": 50, "auto_ownership": ids % 3, "hhsize": 1}
    pl.DataFrame({**homes, "num_workers": 1}).write_csv(data / "households.csv")
    people = {"person_id": ids, "household_id": ids, "age": 30 - 15 * (ids % 5 == 0), "is_worker": True}
    more = {"school_zone_id": 4, "is_university": False, "free_parking_at_work": False, "cdap_activity": "M"}
    pl.DataFrame({**people, **more}).write_csv(data / "persons.csv")
    apart = np.abs(zones[:, None] - zones[None, :]).astype(float)
    rail = np.where(apart == 0, 0, 3 * apart)
    rail[:, 5] = rail[5, :] = 0
    names = {"TIME": 30 * apart, "RAIL": rail}
    mats = {f"{name}__{p}": m for name, m in names.items() for p in ("AM", "PM")}
    write_omx(data / "skims.omx", zones, {**mats, "DIST": apart}.items())
    where = ["--inputs-dir", str(data), "--skims-dir", str(data)]
    assert not cli(["run", str(out), *where, "--no-compile"])
    world = cg.load(out / "runs/base").world.snapshot()
    people = world.table("persons").select("household", person="person_id", grown=pl.col("age") >= 18)
    tours = world.table("tours").filter(pl.col("tour_type") == "work").join(people, on="person")
    could = pl.col("grown") & (pl.col("household") % 3 > 0)  # a car and a licence
    assert set(tours.filter(~could | (pl.col("destination") == 6))["pnr_zone"]) == {None}
    rides = tours.filter(pl.col("tour_mode") == "PNR")
    assert rides["pnr_zone"].null_count() == 0 and set(rides["pnr_zone"]) == {2, 3}
    at = dict(rides["pnr_zone"].value_counts().iter_rows())
    assert at[2] == 40 < at[3]  # it was full, so the rest went on to the next
    final = pl.read_parquet(out / "runs/base/outputs/activitysim/final_tours.parquet").sort("tour_id")
    lots = world.table("tours").sort("tour_id")["pnr_zone"]
    assert final["pnr_zone_id"].to_list() == lots.fill_null(-1).to_list()  # as ActivitySim's own file has it
    # who has a car sees the lots in the logsums, and works more often where the railway goes
    share = tours.group_by(could.alias("could")).agg((pl.col("destination") == 5).mean()).sort("could")["destination"]
    assert share[1] > share[0] + 0.15
