"""ActivitySim annotate CSVs become derived columns of the entity."""

import pytest

from choicegraph.extensions.activitysim.importer import annotate

COLUMNS = {
    "persons": {"age", "ptype", "pemploy", "pstudent", "workplace_zone_id", "is_worker", "adult"},
    "households": {"income", "hhsize", "HHT", "home_zone_id"},
    "zones": {"area_type", "TOTHH"},
    "tours": {"tour_type", "tour_category"},
}
CONSTANTS = {
    "PTYPE_NONWORK": 4,
    "HHT_FAMILY": [1, 2, 3],
    "LOW": 1,
    "HIGH": 2,
    "setting:urban_threshold": 4,
    "setting:median": {1: 6.0, 2: 9.0},
}


def run(tmp_path, table, rows, renames=None, columns=None):
    csv = tmp_path / "a.csv"
    csv.write_text("Description,Target,Expression\n" + "\n".join(rows) + "\n")
    state = annotate.State(
        constants=CONSTANTS, columns={t: set(c) for t, c in (columns or COLUMNS).items()}, renames=renames or {}
    )
    result = annotate.Annotated()
    annotate.translate_file(str(csv), table, state, result)
    return result


def test_households_count_their_persons(tmp_path):
    got = run(
        tmp_path,
        "households",
        [
            ",_PERSON_COUNT,\"lambda query, persons, households: persons.query(query).groupby('household_id').size()\"",
            ",num_drivers,\"_PERSON_COUNT('16 <= age', persons, households)\"",
            ",num_kids,\"_PERSON_COUNT('~adult', persons, households)\"",
            ",n_workers,persons.is_worker.astype(int).groupby(persons.household_id).sum().reindex(households.index).fillna(0)",
            ",family,households.HHT.isin(HHT_FAMILY)",
            ",urban,\"reindex(land_use.area_type, households.home_zone_id) < setting('urban_threshold')\"",
            ",income_k,(households.income / 1000).clip(lower=0)",
            ',seg,"pd.cut(income_k, bins=[-np.inf, 30, np.inf], labels=[LOW, HIGH]).astype(int)"',
        ],
    )
    assert got.skipped == []
    assert got.derived == {
        "num_drivers": "count(members, 16 <= age)",
        "num_kids": "count(members, not adult)",
        "n_workers": "sum(members, is_worker)",
        "family": "HHT == 1 or HHT == 2 or HHT == 3",
        "urban": "home_zone_id.area_type < 4",
        "income_k": "max(income / 1000, 0)",
        "seg": "where(income_k <= 30, 1, 2)",
    }


def test_persons_read_their_household_and_zone(tmp_path):
    got = run(
        tmp_path,
        "persons",
        [
            ',has_non_worker,"other_than(persons.household_id, persons.ptype == PTYPE_NONWORK)"',
            ',hh_income,"reindex(households.income, persons.household_id)"',
            ',work_area,"reindex(land_use.area_type, persons.workplace_zone_id)"',
            ",dist,\"np.where(persons.workplace_zone_id>=0, skim_dict.lookup(persons.home_zone_id, persons.workplace_zone_id, 'DIST'), np.nan)\"",
            ",time,\"skim_dict.lookup(persons.home_zone_id, persons.workplace_zone_id, ('SOV_TIME', 'MD'))\"",
        ],
    )
    assert got.skipped == []
    assert got.derived["has_non_worker"] == "household.n_ptype_4 - (ptype == 4) > 0"
    assert got.aggregates == {"households": {"n_ptype_4": "count(members, ptype == 4)"}}
    assert got.derived["hh_income"] == "household.income"
    assert got.derived["work_area"] == "workplace_zone_id.area_type"
    assert (
        got.derived["dist"]
        == "where(workplace_zone_id >= 0, skim('DIST', 'MD', home_zone_id, workplace_zone_id), None)"
    )
    assert got.derived["time"] == "skim('SOV_TIME', 'MD', home_zone_id, workplace_zone_id)"
    assert got.implied == {
        "persons": {"home_zone_id": "household.home_zone_id"}
    }  # persons have no home zone of their own


def test_a_reassigned_column_reads_the_one_before_it(tmp_path):
    got = run(
        tmp_path,
        "persons",
        [
            ',pstudent,"persons.pstudent.where(persons.ptype != 6, 2)"',
            ',pstudent,"pstudent.where(persons.age > 5, 1)"',
        ],
        renames={"persons": {"pstudent": "pstudent_input"}},
    )
    assert got.derived["pstudent"] == "where(age > 5, where(ptype != 6, pstudent_input, 2), 1)"


def test_tours_are_counted_for_their_person(tmp_path):
    got = run(
        tmp_path,
        "persons",
        [
            ",_PERSON_TOUR_COUNT,\"lambda exp, persons, tours: tours.query(exp).groupby('person_id').size()\"",
            ',_Q,"lambda s: ""\'{}\'"".format(s)"',
            ",num_mand,\"_PERSON_TOUR_COUNT('tour_category==%s' % _Q('mandatory'), persons, tours).fillna(0)\"",
            ",num_work,\"tours[tours.tour_type == 'work'].groupby('person_id').size().reindex(persons.index).fillna(0)\"",
        ],
    )
    assert got.skipped == []
    assert got.derived == {
        "num_mand": "count(tours, tour_category == 'mandatory')",
        "num_work": "count(tours, tour_type == 'work')",
    }


def test_what_cannot_be_converted_is_returned_with_a_reason(tmp_path):
    got = run(tmp_path, "persons", [",x,persons.age.rank()", ",y,persons.nothing + 1", ",z,persons.age + 1"])
    assert [t for t, _e, _r in got.skipped] == ["x", "y"]
    assert "unknown column persons.nothing" in got.skipped[1][2]
    assert got.derived == {"z": "age + 1"}
    assert got.rows == 3


def test_a_lognormal_draw_is_one_standard_normal_per_household(tmp_path):
    got = run(
        tmp_path,
        "households",
        [
            ",_MU,setting('median')",
            ',vot,"rng.lognormal_for_df(df, mu=np.log(income * 0.5), sigma=0.85).clip(1, 50)"',
        ],
    )
    assert got.skipped == []
    assert got.derived["vot"] == "min(max(exp(log(income * 0.5) + 0.85 * vot_draw), 1), 50)"
    assert got.draws == {"vot_draw": "vot"}


@pytest.mark.parametrize("has", [True, False])
def test_in_columns_is_settled_when_importing(tmp_path, has):
    columns = {**COLUMNS, "tours": {"tour_type"} | ({"parent_tour_id"} if has else set())}
    got = run(tmp_path, "tours", [",x,\"1 if 'parent_tour_id' in df.columns else 0\""], columns=columns)
    assert got.derived == {"x": "1" if has else "0"}


def test_a_tour_reads_its_persons_and_households_columns_and_series_where(tmp_path):
    """tours_merged holds the person's and household's columns as the tour's own; s.where(c, x) keeps s where c."""
    got = run(
        tmp_path,
        "tours",
        [
            ",purpose,\"df.tour_type.where((df.tour_type != 'school') | ~df.pstudent, 'univ')\"",
            ",purpose,\"purpose.where(df.tour_category != 'atwork', 'atwork')\"",
            ",rich,df.income > 5",
        ],
        columns={**COLUMNS, "tours": {"tour_type", "tour_category"}},
    )
    assert got.skipped == []
    assert got.derived["rich"] == "person.household.income > 5"
    assert got.derived["purpose"].startswith("where(tour_category != 'atwork', where(")
    assert "person.pstudent" in got.derived["purpose"]


def test_a_tour_reads_counts_of_its_household_and_person_and_the_period_of_an_hour(tmp_path):
    csv = tmp_path / "a.csv"
    csv.write_text(
        "Description,Target,Expression\n"
        ",_HH_PERSON_COUNT,\"lambda exp, persons: persons.query(exp).groupby('household_id').size()\"\n"
        ",num_adult,\"reindex_i(_HH_PERSON_COUNT('age >= %s' % ADULT, persons), df.household_id)\"\n"
        ",num_work_tours,\"reindex_i(df[df.tour_type == 'work'].groupby('person_id').size(), df.person_id)\"\n"
        ",hh_work_tours,\"reindex_i(df[df.tour_type == 'work'].groupby('household_id').size(), df.person_id)\"\n"
        ",_peak,\"network_los.skim_time_period_label(df.start) == 'AM'\"\n"
        ",in_peak,_peak\n"
        ",dist,od_skims['DIST']\n"
        ",dist_md,\"od_skims[('SOV_TIME', 'MD')]\"\n"
    )
    columns = {"persons": {"age"}, "households": {"hhsize"}, "tours": {"tour_type", "start"}}
    state = annotate.State(
        constants={"ADULT": 16},
        columns=columns,
        periods=[(5, "EA"), (9, "AM"), (24, "PM")],
        skim_ends=("person.home_zone_id", "destination"),
    )
    result = annotate.Annotated()
    annotate.translate_file(str(csv), "tours", state, result)
    assert result.skipped == []
    assert result.derived["num_adult"].startswith("person.household.n_age_16")
    assert result.derived["num_work_tours"].startswith("person.n_tour_type_work")
    assert result.derived["hh_work_tours"].startswith("person.household.n_")
    assert result.derived["in_peak"] == "where(start <= 5, 'EA', where(start <= 9, 'AM', 'PM')) == 'AM'"
    assert result.derived["dist"] == "skim('DIST', 'MD', person.home_zone_id, destination)"
    assert result.derived["dist_md"] == "skim('SOV_TIME', 'MD', person.home_zone_id, destination)"
    assert result.aggregates["persons"].popitem()[1] == "count(tours, tour_type == 'work')"
