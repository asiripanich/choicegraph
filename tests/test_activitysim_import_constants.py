"""The importer keeps the numbers of a model yaml's CONSTANTS named: constants.yaml and `c.name` in the specs."""

import ast

import yaml

from choicegraph.extensions.activitysim.importer.annotate import State, translate_rows
from choicegraph.extensions.activitysim.importer.configs import Configs
from choicegraph.extensions.activitysim.importer.constants import NamedFloat, NamedTable
from choicegraph.extensions.activitysim.importer.translate_expressions import Translator


def _configs(tmp_path, **files):
    """A configs folder with these model yamls: name -> its CONSTANTS."""
    folder = tmp_path / "configs"
    folder.mkdir(exist_ok=True)
    for name, constants in files.items():
        (folder / f"{name}.yaml").write_text(yaml.dump({"CONSTANTS": constants}))
    return Configs([folder])


def _text(constants: dict, expr: str) -> str:
    return ast.unparse(Translator(constants).translate(expr))


def test_a_name_with_one_value_is_one_constant_and_a_name_that_disagrees_is_one_per_model(tmp_path):
    cfgs = _configs(
        tmp_path,
        tour_mode_choice={"costPerMile": 18.29, "walkThresh": 1.5},
        trip_mode_choice={"costPerMile": 18.29, "walkThresh": 1.0, "onlyHere": 3},
    )
    tour = cfgs.yaml("tour_mode_choice")["CONSTANTS"]
    trip = cfgs.yaml("trip_mode_choice")["CONSTANTS"]
    assert tour["costPerMile"].cname == trip["costPerMile"].cname == "costPerMile"
    assert tour["walkThresh"].cname == "walkThresh_tour_mode_choice"
    assert trip["walkThresh"].cname == "walkThresh_trip_mode_choice"
    assert trip["onlyHere"].cname == "onlyHere"
    assert isinstance(tour["walkThresh"], NamedFloat) and tour["walkThresh"] == 1.5  # still a number to the importer


def test_text_and_flags_are_not_constants(tmp_path):
    cfgs = _configs(
        tmp_path,
        m={"mixed": [1, "A"], "label": "x", "flag": True, "nested": {"a": {"b": 1}}, "I_MODE_MAP": {"A": 1, "B": 2}},
    )
    got = cfgs.yaml("m")["CONSTANTS"]
    assert not any(hasattr(v, "cname") for v in got.values())  # text, a flag, a nested table, a recoding, a mixed list
    assert not cfgs.constants.declared


def test_a_list_that_a_row_asks_with_in_keeps_its_name(tmp_path):
    cfgs = _configs(tmp_path, m={"AUTO": [1, 2], "ACTIVE": ["walk", "bike"], "UNREAD": [7]})
    constants = cfgs.yaml("m")["CONSTANTS"]
    assert _text(constants, "df.mode in AUTO") == "chooser.mode in c.AUTO"
    assert _text(constants, "df.mode.isin(ACTIVE)") == "chooser.mode in c.ACTIVE"
    assert _text(constants, "~df.mode.isin(ACTIVE)") == "not chooser.mode in c.ACTIVE"
    assert _text(constants, "df.mode.isin([1, 2])") == "chooser.mode == 1 or chooser.mode == 2"
    assert cfgs.constants.read == {"AUTO", "ACTIVE"}


def test_a_list_of_the_global_configs_keeps_its_name_in_an_annotate_row(tmp_path):
    folder = tmp_path / "configs"
    folder.mkdir()
    (folder / "constants.yaml").write_text("HHT_FAMILY: [1, 2, 3]\nPTYPE_FULL: 1\n")
    cfgs = Configs([folder])
    assert _text(cfgs.yaml("constants"), "df.HHT.isin(HHT_FAMILY)") == "chooser.HHT in c.HHT_FAMILY"
    assert _text(cfgs.yaml("constants"), "df.ptype == PTYPE_FULL") == "chooser.ptype == 1"


def test_a_constant_is_read_as_c_name_and_a_code_it_is_compared_with_stays_a_number(tmp_path):
    cfgs = _configs(tmp_path, m={"costPerMile": 18.29, "ID_MARIN": 7, "LIMIT": 3})
    constants = cfgs.yaml("m")["CONSTANTS"]
    assert _text(constants, "costPerMile * od_skims['DIST']") == "c.costPerMile * od.DIST"
    assert _text(constants, "county == ID_MARIN") == "chooser.county == 7"
    assert _text(constants, "ID_MARIN != county") == "7 != chooser.county"
    assert _text(constants, "age >= LIMIT") == "chooser.age >= c.LIMIT"
    book = cfgs.constants
    assert book.read == {"costPerMile", "LIMIT"}
    assert "ID_MARIN" in book.why


def test_a_table_read_by_a_column_is_indexed_and_one_read_by_a_computed_value_is_written_out(tmp_path):
    cfgs = _configs(tmp_path, m={"WAIT": {1: 5.5, 2: 9.5, 3: 13.3}})
    constants = cfgs.yaml("m")["CONSTANTS"]
    assert isinstance(constants["WAIT"], NamedTable)
    assert _text(constants, "df.area.map(WAIT)") == "c.WAIT[chooser.area]"
    assert _text(constants, "WAIT[df.area]") == "c.WAIT[chooser.area]"
    computed = _text(constants, "(df.area + 1).map({k: v for k, v in WAIT.items()})")
    third = "where(chooser.area + 1 == 3, 13.3, 0 / 0)"  # blank for a key the table does not have
    assert computed == f"where(chooser.area + 1 == 1, 5.5, where(chooser.area + 1 == 2, 9.5, {third}))"
    assert "WAIT" in cfgs.constants.read


def test_a_table_that_may_lack_a_key_is_written_out(tmp_path):
    """c.WAIT[chooser.area] stops the run at an area that the table does not have, which the row gives a value."""
    wait = "where(chooser.area == 1, 5.5, where(chooser.area == 2, 9.5, 0 / 0))"
    or_0 = "where(chooser.area == 1, 5.5, where(chooser.area == 2, 9.5, 0))"
    for asim, ours in {
        "df.area.map(WAIT).fillna(0)": or_0,
        "df.area.map(WAIT).isna()": f"isnull({wait})",
        "np.where(df.area.map(WAIT).isna(), 0, df.area.map(WAIT))": or_0,
        "np.where(df.area.map(WAIT).notna(), df.area.map(WAIT), 5)": f"where(not isnull({wait}), {wait}, 5)",
        "np.where(df.area.map(WAIT).isna(), 5, df.area.map(WAIT) * 2)": f"where(isnull({wait}), 5, {wait} * 2)",
        "(df.area.map(WAIT) * 2).fillna(0)": f"where(isnull({wait} * 2), 0, {wait} * 2)",
        "np.where(_wait.notna(), _wait, 5)": f"where(not isnull({wait}), {wait}, 5)",
        "np.where(_none, 5, _wait * 2)": f"where(isnull({wait}), 5, {wait} * 2)",
    }.items():
        cfgs = _configs(tmp_path, m={"WAIT": {1: 5.5, 2: 9.5}})
        translator = Translator(cfgs.yaml("m")["CONSTANTS"])
        for temporary, text in (("_wait", "@df.area.map(WAIT)"), ("_none", "@_wait.isna()")):  # what earlier rows made
            translator.made[temporary] = translator.translate(text)
        assert ast.unparse(translator.translate(f"@{asim}")) == ours, asim
        assert "WAIT" in cfgs.constants.why, asim


def test_a_table_keeps_its_name_where_a_row_asks_for_the_blanks_of_something_else(tmp_path):
    cfgs = _configs(tmp_path, m={"WAIT": {1: 5.5, 2: 9.5}})
    got = _text(cfgs.yaml("m")["CONSTANTS"], "@df.hours.fillna(0) * df.area.map(WAIT)")
    assert got == "where(isnull(chooser.hours), 0, chooser.hours) * c.WAIT[chooser.area]"


def test_a_preprocessors_row_gives_a_value_to_the_keys_that_a_table_lacks(tmp_path):
    cfgs = _configs(tmp_path, m={"WAIT": {1: 5.5}})
    state = State(constants=cfgs.yaml("m")["CONSTANTS"], columns={"persons": set(), "households": {"cars"}})
    got = translate_rows([("wait", "(households.cars.map(WAIT) * 2).fillna(0)")], "persons", state).derived["wait"]
    assert got == "where(isnull({0} * 2), 0, {0} * 2)".format("where(household.cars == 1, 5.5, None)")


def test_constants_yaml_has_the_names_the_written_files_read_and_the_report_says_the_rest(tmp_path):
    cfgs = _configs(
        tmp_path,
        tour_mode_choice={"costPerMile": 18.29, "walkThresh": 1.5, "WAIT": {1: 5.5, 2: 9.5}, "unread": 4},
        trip_mode_choice={"costPerMile": 18.29, "walkThresh": 1.0},
    )
    tour = cfgs.yaml("tour_mode_choice")["CONSTANTS"]
    trip = cfgs.yaml("trip_mode_choice")["CONSTANTS"]
    out = tmp_path / "out"
    out.mkdir()
    (out / "spec.yaml").write_text(
        "utilities:\n  - p.b * c.costPerMile * c.walkThresh_tour_mode_choice * c.WAIT[chooser.area]\n"
    )
    _text(tour, "costPerMile + walkThresh + WAIT[df.area]")
    _text(trip, "walkThresh")  # read by a translator, but no written file keeps it
    summary = cfgs.constants.finish(out)
    written = yaml.safe_load((out / "constants.yaml").read_text())
    assert written == {"costPerMile": 18.29, "walkThresh_tour_mode_choice": 1.5, "WAIT": {1: 5.5, 2: 9.5}}
    renamed = [(c, n, s) for c, n, s, _ in summary.made if c != n]
    assert renamed == [("walkThresh_tour_mode_choice", "walkThresh", "tour_mode_choice")]
    assert {name for name, _stem, _why in summary.inlined} == {"walkThresh_trip_mode_choice", "unread"}
    report = "\n".join(summary.markdown())
    assert "walkThresh_tour_mode_choice" in report and "no imported model reads it" in report
