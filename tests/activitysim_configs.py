"""A small ActivitySim configs folder, to import: cars of a household and free parking at work, with one row that can't be converted."""

from pathlib import Path

SETTINGS = """
inherit_settings: true
models:
  - initialize_landuse
  - initialize_households
  - auto_ownership_simulate
  - free_parking
  - write_tables
input_table_list:
  - tablename: households
    filename: households.csv
    index_col: household_id
    rename_columns: {HHID: household_id, VEHICL: auto_ownership, TAZ: home_zone_id}
    keep_columns: [home_zone_id, income, auto_ownership]
  - tablename: persons
    filename: persons.csv
    index_col: person_id
    rename_columns: {PERID: person_id}
    keep_columns: [household_id, age]
  - tablename: land_use
    filename: land_use.csv
    index_col: zone_id
    rename_columns: {TAZ: zone_id}
    keep_columns: [TOTHH, county_id]
"""
AUTO_YAML = "SPEC: auto_ownership.csv\nCOEFFICIENTS: auto_ownership_coefficients.csv\n"
AUTO_SPEC = """Label,Description,Expression,cars0,cars1,cars2
util_income,income,income / 1000,,coef_inc1,coef_inc2
util_hh,zone households,TOTHH,,coef_zone,coef_zone
util_asc,constant,1,,coef_asc1,coef_asc2
"""
AUTO_COEFS = "coefficient_name,value\ncoef_inc1,0.1\ncoef_inc2,0.2\ncoef_zone,0.01\ncoef_asc1,-1\ncoef_asc2,-2\n"
FREE_YAML = (
    "SPEC: free_parking.csv\nCOEFFICIENTS: free_parking_coefficients.csv\n"
    "preprocessor:\n  SPEC: free_parking_pre\n  DF: persons\n  TABLES: [land_use]\n"
)
ANNOTATE_YAML = (
    "annotate_tables:\n  - tablename: households\n    annotate: {SPEC: annotate_households, DF: households}\n"
)
ANNOTATE = 'Description,Target,Expression\n,income_k,"(households.income / 1000).clip(lower=0)"\n'
FREE_PRE = 'Description,Target,Expression\n,county,"reindex(land_use.county_id, persons.workplace_zone_id)"\n'
FREE_SPEC = """Label,Description,Expression,free,pay
util_age,age,@df.age > 60,coef_age,0
util_county,county,@df.county == 3,coef_county,0
util_bad,not translatable,@df.age.rank(),coef_rank,0
"""
FREE_COEFS = "coefficient_name,value\ncoef_age,0.5\ncoef_rank,0.1\ncoef_county,0.3\n"


def make_configs(folder: Path) -> Path:
    folder.mkdir(parents=True)
    for name, text in {
        "settings.yaml": SETTINGS,
        "auto_ownership.yaml": AUTO_YAML,
        "auto_ownership.csv": AUTO_SPEC,
        "auto_ownership_coefficients.csv": AUTO_COEFS,
        "free_parking.yaml": FREE_YAML,
        "free_parking.csv": FREE_SPEC,
        "free_parking_coefficients.csv": FREE_COEFS,
        "free_parking_pre.csv": FREE_PRE,
        "initialize_households.yaml": ANNOTATE_YAML,
        "annotate_households.csv": ANNOTATE,
        "network_los.yaml": "taz_skims:\n  omx: skims.omx\n",
    }.items():
        (folder / name).write_text(text)
    return folder
