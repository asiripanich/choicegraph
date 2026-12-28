"""ActivitySim annotate CSVs become derived columns of the entity."""

import ast

import polars as pl
import pytest

from choicegraph.core.tables.expr import to_polars
from choicegraph.extensions.activitysim.importer import annotate
from choicegraph.extensions.activitysim.importer.periods import Periods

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


PERSON_COUNT = (  # as the examples have it: a household that no person counts for has 0
    ",_PERSON_COUNT,\"lambda query, persons, households: persons.query(query).groupby('household_id').size()"
    '.reindex(households.index).fillna(0).astype(np.int8)"'
)


def run(tmp_path, table, rows, renames=None, columns=None, choosers=""):
    csv = tmp_path / "a.csv"
    csv.write_text("Description,Target,Expression\n" + "\n".join(rows) + "\n")
    state = annotate.State(
        constants=CONSTANTS,
        columns={t: set(c) for t, c in (columns or COLUMNS).items()},
        renames=renames or {},
        choosers=choosers,
    )
    return annotate.translate_file(str(csv), table, state)


def test_households_count_their_persons(tmp_path):
    got = run(
        tmp_path,
        "households",
        [
            PERSON_COUNT,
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
    assert got.implied == {"home_zone_id": "household.home_zone_id"}  # persons have no home zone of their own


def test_a_person_with_no_workplace_has_none(tmp_path):
    """ActivitySim's -1 for no zone is a null here, which is not below 0."""
    got = run(tmp_path, "persons", [',no_work,"np.where(persons.workplace_zone_id < 0, 1, 0)"'])
    assert got.derived == {"no_work": "where(isnull(workplace_zone_id), 1, 0)"}


def test_a_models_preprocessor_counts_the_models_choosers_alone(tmp_path):
    got = run(
        tmp_path,
        "persons",
        [',with_worker,"other_than(persons.household_id, persons.ptype == 1)"'],
        choosers="is_worker or adult",
    )
    ((name, count),) = got.aggregates["households"].items()
    assert count == "count(members, ptype == 1 and (is_worker or adult))"
    assert got.derived == {"with_worker": f"household.{name} - (ptype == 1) > 0"}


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


@pytest.mark.parametrize(
    "asim, ours",
    [  # what a person whose household has no such tour gets: a blank, or what the row fills it with
        ("{size}.reindex(persons.household_id)", "where({n} > 0, {n}, None)"),
        ("{size}.reindex(persons.household_id).fillna(9)", "where({n} > 0, {n}, 9)"),
        ("{size}.reindex(persons.household_id).fillna(0)", "{n}"),
        ("reindex({size}, persons.household_id).fillna(-1)", "where({n} > 0, {n}, -1)"),
        ("reindex_i({size}, persons.household_id)", "{n}"),
        ("reindex_i({size}, persons.index)", None),  # by a person's id among households: another household's tours
        ("{size}.reindex(persons.household_id, fill_value=0)", None),
    ],
)
def test_a_group_with_no_rows_is_what_the_row_fills_it_with(tmp_path, asim, ours):
    size = "tours[tours.tour_type == 'shop'].groupby('household_id').size()"
    got = run(tmp_path, "persons", [f',n,"{asim.format(size=size)}"'])
    if ours is None:
        assert [target for target, *_ in got.skipped] == ["n"]
        return
    assert got.skipped == []
    [(name, count)] = got.aggregates["households"].items()
    assert count == "sum(members, n_tour_type_shop)" and got.derived["n"] == ours.format(n=f"household.{name}")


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
        ",dist_back,od_skims.reverse('DIST')\n"
        ",dist_any,od_skims.reverse(df.tour_type)\n"
    )
    columns = {"persons": {"age"}, "households": {"hhsize"}, "tours": {"tour_type", "start"}}
    state = annotate.State(
        constants={"ADULT": 16},
        columns=columns,
        periods=Periods(3, ((5, "EA"), (9, "AM"), (24, "PM"))),
        skim_ends=("person.home_zone_id", "destination"),
    )
    result = annotate.translate_file(str(csv), "tours", state)
    assert [(target, reason[:11]) for target, _, reason in result.skipped] == [("dist_any", "skim lookup")]
    assert result.derived["num_adult"].startswith("person.household.n_age_16")
    assert result.derived["num_work_tours"].startswith("person.n_tour_type_work")
    assert result.derived["hh_work_tours"].startswith("person.household.n_")
    assert result.derived["in_peak"] == "where(start <= 5, 'EA', where(start <= 9, 'AM', 'PM')) == 'AM'"
    assert result.derived["dist"] == "skim('DIST', 'MD', person.home_zone_id, destination)"
    assert result.derived["dist_md"] == "skim('SOV_TIME', 'MD', person.home_zone_id, destination)"
    assert result.derived["dist_back"] == "skim('DIST', 'MD', destination, person.home_zone_id)"
    assert result.aggregates["persons"].popitem()[1] == "count(tours, tour_type == 'work')"


def test_a_counting_lambda_that_fills_its_own_query_counts_what_the_call_names(tmp_path):
    """_PEMPLOY_CDAP_PATTERN_COUNT(PEMPLOY_FULL, 'H', households, persons) counts persons whose pemploy is
    PEMPLOY_FULL and cdap_activity is 'H', not 'the persons that match the first argument'."""
    csv = tmp_path / "a.csv"
    csv.write_text(
        "Description,Target,Expression\n"
        ",_PTYPE_COUNT,\"lambda ptype, activity, households, persons: persons.query('ptype == %s and "
        "cdap_activity==\\'%s\\'' % (ptype, activity)).groupby('household_id').size()"
        '.reindex(households.index).fillna(0)"\n'
        ",home_nonwork,\"_PTYPE_COUNT(4, 'H', households, persons).clip(0,3)\"\n"
        ",home_full,\"_PTYPE_COUNT(PEMPLOY_FULL, 'N', households, persons)\"\n"
    )
    state = annotate.State(
        constants={"PEMPLOY_FULL": 1},
        columns={"persons": {"ptype", "cdap_activity"}, "households": {"hhsize"}},
    )
    result = annotate.translate_file(str(csv), "households", state)
    assert result.skipped == []
    assert result.derived["home_nonwork"] == "min(max(count(members, ptype == 4 and cdap_activity == 'H'), 0), 3)"
    assert result.derived["home_full"] == "count(members, ptype == 1 and cdap_activity == 'N')"


def test_participants_read_their_person_tour_and_household(tmp_path):
    """joint_tour_participation's `participants` is the person merged with the tour and the household."""
    got = run(
        tmp_path,
        "joint_tour_participants",
        [
            ",person_is_full,participants.ptype == 1",
            ",tour_type_is_eat,participants.tour_type=='eat'",
            ",high_income,participants.income > 60",
        ],
        columns={**COLUMNS, "joint_tour_participants": set(), "tours": {"tour_type", "composition"}},
    )
    assert got.skipped == []
    assert got.derived["person_is_full"] == "person.ptype == 1"
    assert got.derived["tour_type_is_eat"] == "tour.tour_type == 'eat'"
    assert got.derived["high_income"] == "person.household.income > 60"


def test_a_tour_set_and_the_participants_of_joint_tours_are_counted_for_their_owner(tmp_path):
    """nmtf: persons read their household's joint tours (_JOINT_TOURS = tours[...]); a tour reads the
    joint tours its person goes on (joint_tour_participants.groupby('person_id'))."""
    csv = tmp_path / "a.csv"
    csv.write_text(
        "Description,Target,Expression\n"
        ",_JOINT_TOURS,tours[tours.tour_category=='joint']\n"
        ",num_hh_joint,\"reindex_i(_JOINT_TOURS.groupby('household_id').size(), persons.household_id)\"\n"
        ",num_hh_joint_shop,\"reindex_i(_JOINT_TOURS[_JOINT_TOURS.tour_type=='shopping'].groupby('household_id').size(), "
        'persons.household_id)"\n'
    )
    state = annotate.State(
        constants={}, columns={"persons": {"age"}, "households": set(), "tours": {"tour_type", "tour_category"}}
    )
    result = annotate.translate_file(str(csv), "persons", state)
    assert result.skipped == []
    assert result.derived["num_hh_joint"].startswith("household.n_n_")
    assert "count(tours, tour_category == 'joint' and tour_type == 'shopping')" in result.aggregates["persons"].values()

    csv.write_text(
        "Description,Target,Expression\n"
        ",_PARTICIPANTS,\"pd.merge(joint_tour_participants[['tour_id', 'person_id']], tours[['tour_type']], "
        "left_on='tour_id', right_index=True, how='left')\"\n"
        ",num_joint,\"reindex_i(joint_tour_participants.groupby('person_id').size(), joint_tours.person_id)\"\n"
        ",num_disc,\"reindex_i(_PARTICIPANTS[_PARTICIPANTS.tour_type=='othdiscr'].groupby('person_id').size(), df.person_id)\"\n"
    )
    state = annotate.State(constants={}, columns={"tours": {"tour_type"}, "persons": set(), "households": set()})
    result = annotate.translate_file(str(csv), "tours", state)
    assert result.skipped == []
    assert result.derived["num_joint"] == "person.n_joint"
    assert result.derived["num_disc"].startswith("person.n_joint_")
    assert "count(joint_tours, tour.tour_type == 'othdiscr')" in result.aggregates["persons"].values()


def test_a_column_that_starts_from_zeros_and_is_overlaid_reads_its_columns_by_subscript(tmp_path):
    """np.zeros(len(persons)) then np.where(persons['age'] >= 65, ..., x): the subscript is the column, the zeros a value."""
    got = run(
        tmp_path,
        "persons",
        [
            ",ptype,np.zeros(len(persons))",
            ",ptype,\"np.where(persons['age'] >= 65, 5, ptype)\"",
        ],
    )
    assert got.skipped == []
    assert got.derived == {"ptype": "where(age >= 65, 5, 0)"}


def test_other_than_over_df_household_id(tmp_path):
    got = run(tmp_path, "persons", [',other_adult,"other_than(df.household_id, df.adult)"'])
    assert got.skipped == []
    assert "household." in got.derived["other_adult"]


def test_the_next_mandatory_tour_by_type_and_count(tmp_path):
    """df.tour_type.shift(-1) == 'work': the next tour is of that type when the tour's type has more tours, or
    when it is the last of its type and another tour follows."""
    columns = {"tours": {"tour_type", "tour_num", "tour_count", "tour_type_num", "tour_type_count"}}
    got = run(tmp_path, "tours", [",next_work,\"df.tour_type.shift(-1) == 'work'\""], columns=columns)
    assert got.skipped == []
    assert got.derived["next_work"] == (
        "tour_type == 'work' and tour_type_num < tour_type_count or "
        "(tour_type == 'school' and tour_num < tour_count and (tour_type_num == tour_type_count))"
    )
    assert "after a person's last tour is another person's" in got.remarks[0][1]


def test_a_table_without_listed_columns_takes_the_columns_that_are_read(tmp_path):
    csv = tmp_path / "a.csv"
    csv.write_text("Description,Target,Expression\n,old,persons.age >= 65\n")
    state = annotate.State(constants={}, columns={"persons": {"person_id"}}, open={"persons"})
    result = annotate.translate_file(str(csv), "persons", state)
    assert result.skipped == []
    assert state.discovered == {"persons": ["age"]}


def test_self_reads_are_the_columns_an_expression_reads_before_it_assigns_them(tmp_path):
    """GC_Acres = where(LANDAREA == 0, 0, land_use.GC_Acres) reads the file's column; another table's column of the
    same name, and x = table.x (which changes nothing), do not."""
    from choicegraph.extensions.activitysim.importer.tables import self_reads

    csv = tmp_path / "annotate.csv"
    csv.write_text(
        "Description,Target,Expression\n"
        ',GC_Acres,"where(LANDAREA == 0, 0, land_use.GC_Acres)"\n'
        ',home_zone_id,"reindex(households.home_zone_id, persons.household_id)"\n'
        ",auto_ownership,persons.auto_ownership\n"
    )
    assert self_reads(str(csv), "land_use") == ["GC_Acres"]
    assert self_reads(str(csv), "persons") == []


def test_a_commented_out_row_is_not_read(tmp_path):
    from choicegraph.extensions.activitysim.importer.tables import identity_targets, self_reads, targets

    csv = tmp_path / "annotate.csv"
    csv.write_text(
        "Description,Target,Expression\n"
        "#old,pstudent,persons.pstudent\n"
        '#old,grade,"np.where(persons.grade > 5, 5, persons.grade)"\n'
        ',home is urban,"reindex(land_use.area_type, persons.home_zone_id) < 4"\n'
    )
    assert targets(csv) == ["home_is_urban"]
    assert identity_targets(csv) == set() and self_reads(csv, "persons") == []


def test_a_row_that_copies_its_own_column_is_no_derived_column(tmp_path):
    """ARC's `home_zone_id = households.home_zone_id`: the table has the column, and it is also a link's name."""
    got = run(tmp_path, "households", [",home_zone_id,households.home_zone_id", ",big,households.hhsize > 2"])
    assert "home_zone_id" not in got.derived and "big" in got.derived


def test_a_target_label_with_spaces_is_one_name(tmp_path):
    got = run(tmp_path, "households", [",home is urban,households.hhsize > 2"])
    assert list(got.derived) == ["home_is_urban"]


def test_a_query_reads_and_as_pandas_does(tmp_path):
    """_PERSON_COUNT('agep>=6 & agep<=15'): pandas.eval joins the two comparisons, not `6 & agep`."""
    columns = {**COLUMNS, "persons": {*COLUMNS["persons"], "agep"}}
    got = run(
        tmp_path,
        "households",
        [
            PERSON_COUNT,
            ",kids,\"_PERSON_COUNT('agep>=6 & agep<=15', persons, households)\"",
        ],
        columns=columns,
    )
    assert got.derived["kids"] == "count(members, agep >= 6 and agep <= 15)"


def test_a_row_reads_a_column_as_it_was_when_the_row_ran(tmp_path):
    """A target that the file gives twice: a row between the two, and a count of the household's persons, read the first."""
    rows = [
        ",old,persons.age * 2",
        ",one_more,old + 1",
        ',others,"other_than(persons.household_id, old > 9)"',
        ",old,7",
    ]
    got = run(tmp_path, "persons", rows)
    assert got.skipped == []
    assert got.derived["one_more"] == "age * 2 + 1" and got.derived["old"] == "7"
    assert list(got.aggregates["households"].values()) == ["count(members, age * 2 > 9)"]
    assert got.derived["others"].endswith("- (age * 2 > 9) > 0")


def test_a_column_given_again_from_a_temporary_of_itself_reads_the_first(tmp_path):
    """The project did not load: `old` read itself in a loop."""
    rows = [",old,persons.age * 2", ",_kept,old", ",old,_kept + 1", ",new,old"]
    got = run(tmp_path, "persons", rows)
    assert got.skipped == [] and got.derived == {"old": "age * 2 + 1", "new": "old"}


def test_the_table_is_what_it_was_before_the_file_and_a_plain_name_what_the_file_gave(tmp_path):
    """ActivitySim gives the table its new columns after the last row."""
    rows = [
        ",age,persons.age + 100",
        ",of_the_table,persons.age * 2",
        ",of_the_file,age * 2",
        ",new,1",
        ",none_yet,persons.new",
        ",has_new,\"'new' in persons.columns\"",
    ]
    got = run(tmp_path, "persons", rows, renames={"persons": {"age": "age_input"}})
    assert got.derived == {
        "age": "age_input + 100",
        "of_the_table": "age_input * 2",
        "of_the_file": "age * 2",
        "new": "1",
        "has_new": "False",
    }
    [(target, _, why)] = got.skipped
    assert target == "none_yet" and "a plain new reads what the file made" in why


def test_a_table_whose_columns_are_not_listed_may_have_any(tmp_path):
    csv = tmp_path / "a.csv"
    csv.write_text("Description,Target,Expression\n,x,\"'x' in persons.columns\"\n")
    state = annotate.State(constants={}, columns={"persons": set()}, open={"persons"})
    [(_, _, why)] = annotate.translate_file(str(csv), "persons", state).skipped
    assert "whether persons has a column x" in why


def test_blanks_and_types_are_kept(tmp_path):
    """PUMS leaves the school grade of someone at no school blank: fillna(0) makes it 0, not blank."""
    rows = [
        ",grade,persons.pstudent.fillna(0)",
        ",tens,(persons.age / 10).astype(int)",
        ",works,persons.pemploy.astype(bool)",
    ]
    got = run(tmp_path, "persons", rows)
    assert got.derived == {
        "grade": "where(isnull(pstudent), 0, pstudent)",
        "tens": "where(age / 10 >= 0, age / 10 // 1, -(-(age / 10) // 1))",
        "works": "pemploy != 0",
    }


ADULTS = {  # blanks as None: ActivitySim has -1 for no workplace and no school, and what pandas reads for an empty cell
    "age": [30, 8, 45, 16],
    "ptype": [1, 7, 2, 6],
    "workplace_zone_id": [2, None, 1, None],
    "school_zone_id": [None, 2, None, None],
}


def values(tmp_path, rows: list[str]) -> dict[str, list]:
    """The columns that rows (target, expression) make of ADULTS, as the project works them out."""
    got = run(tmp_path, "persons", [f",{row}" for row in rows], columns={"persons": set(ADULTS)})
    assert got.skipped == []
    table = pl.DataFrame(ADULTS)
    for name, text in got.derived.items():
        table = table.with_columns(to_polars(ast.parse(text, mode="eval").body, schema=table.schema).alias(name))
    return {name: table[name].to_list() for name in got.derived}


def test_a_comparison_with_a_blank_inside_another_is_false_too(tmp_path):
    """A count of flags, compared: it was a blank for everyone who lacks one of the zones, and so never true."""
    work, school = "(persons.workplace_zone_id > 0)", "(persons.school_zone_id > 0)"
    rows = [
        f"somewhere,({work}.astype(int) + {school}.astype(int)) > 0",
        f"nowhere,({work}.astype(int) + {school}.astype(int)) == 0",
        f'no_job,"np.where(({work} * 1) == 0, 1, 0)"',
        'not_in_2,"np.where(persons.workplace_zone_id != 2, 1, 0) == 1"',
        f'grown,"np.where({work}.astype(int) * (persons.age > 17).astype(int) == 1, 1, 0)"',
        f"not_old,~(({work} * (persons.age > 40)) > 0)",
    ]
    assert values(tmp_path, rows) == {
        "somewhere": [True, True, True, False],
        "nowhere": [False, False, False, True],
        "no_job": [0, 1, 0, 1],
        "not_in_2": [False, True, True, True],
        "grown": [1, 0, 1, 0],
        "not_old": [True, True, False, True],
    }


def test_a_test_of_many_conditions_is_false_where_the_first_is_of_a_blank(tmp_path):
    """Python reads a & b & c & d as ((a & b) & c) & d: with four conditions the first two are three levels down."""
    four = "(persons.workplace_zone_id > 0) & (persons.age > 5) & (persons.ptype < 9) & (persons.age < 99)"
    rows = [f"works,{four}", f"idle,~({four})", f'code,"np.where(~({four}), 1, 2)"']
    rows += ["adult,persons.age >= 18", f"earns,({four}) * adult"]
    assert values(tmp_path, rows) == {
        "works": [True, False, True, False],
        "idle": [False, True, False, True],
        "code": [2, 1, 2, 1],
        "adult": [True, False, True, False],
        "earns": [True, False, True, False],
    }
    flags = "((persons.workplace_zone_id > 0) * (persons.age > 5)) | (persons.ptype > 9)"  # numpy's other `and`
    got = run(tmp_path, "persons", [f",either,{flags}"], columns={"persons": set(ADULTS)})
    assert got.derived["either"] == "where((workplace_zone_id > 0) * (age > 5) or ptype > 9, True, False)"


def test_a_blank_filled_with_another_column_may_still_be_one(tmp_path):
    """np.where(a.isna(), 0, b) is a blank where b is, and np.where(a.isna(), 0, a) never."""
    rows = [
        'zone,"np.where(persons.school_zone_id.isna(), 0, persons.workplace_zone_id)"',
        'elsewhere,"np.where(zone != 2, 1, 0)"',
        "not_far,~(zone > 1)",
    ]
    assert values(tmp_path, rows) == {
        "zone": [0, None, 0, 0],
        "elsewhere": [1, 1, 1, 1],
        "not_far": [True, True, True, True],
    }
    filled = [',zone,"np.where(persons.workplace_zone_id.isna(), 0, persons.workplace_zone_id)"', ",near,~(zone > 1)"]
    assert run(tmp_path, "persons", filled).derived["near"] == "not zone > 1"


def test_flags_made_numbers_add_up_from_columns_of_their_own(tmp_path):
    """numpy adds flags as `or`, and what .astype(int) makes of them as numbers: a list of values is one flag too."""
    rows = [
        'young,"persons.ptype.isin([6, 7]).astype(int)"',
        "at_school,(persons.school_zone_id > 0).astype(int)",
        "both,young + at_school",
        'worker,"persons.ptype.isin([1, 2]).astype(int)"',
        "left,worker - (young + at_school)",
    ]
    got = values(tmp_path, rows)
    assert got["both"] == [0, 2, 0, 1] and got["left"] == [1, -2, 1, -1]


@pytest.mark.parametrize(
    "table, asim",
    [
        ("persons", "persons.groupby('household_id')['age'].mean().reindex(persons.household_id)"),
        ("tours", "reindex(tours[tours.tour_type == 'school'].set_index('person_id').start, tours.person_id)"),
    ],
)
def test_what_a_row_looks_up_may_be_a_blank(tmp_path, table, asim):
    """The mean of no rows, and the start of a tour that the person has not."""
    columns = {**COLUMNS, "persons": {"age", "household_id"}, "tours": {"tour_type", "start"}}
    got = run(tmp_path, table, [f',found,"{asim}"', ',other,"np.where(found != 7, 1, 0)"'], columns=columns)
    assert got.skipped == []
    assert got.derived["other"] == "where(not where(found == 7, True, False), 1, 0)"
