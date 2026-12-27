"""The ActivitySim importer: an ActivitySim spec CSV becomes one list of terms and
a coefficient CSV with a column per alternative."""

import ast

import numpy as np
import polars as pl
import pytest
import yaml

from choicegraph.core.tables.expr import to_polars
from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.extensions.activitysim.importer import cdap, escorting, segments as asim_segments, spec as imp, ties
from choicegraph.extensions.activitysim.importer.coefficients import Coefficients
from choicegraph.extensions.activitysim.importer.configs import (
    Configs,
    cut_rows,
    expression_rows,
    header,
    read_numbers,
    read_table,
)
from choicegraph.extensions.activitysim.importer.periods import Periods
from choicegraph.extensions.activitysim.importer.translator import CALLS, ImportError_, Translator
from choicegraph.extensions.activitysim.importer.vehicles import Fleet
from choicegraph.no_alternative import BlankUtilities
from choicegraph.spec import parse_spec

SPEC = """Label,Description,Expression,car,bus,walk
util_ivt,time,time,coef_ivt,coef_ivt,coef_ivt
util_asc,constant,1,,coef_asc_bus,coef_asc_walk
util_young,young,age < 25,,-0.5,-0.5
util_cars,cars,cars,coef_ivt,2 * coef_cars,
util_off,never,age > 90,,,-999
util_zero,nothing,age,0,0,0
"""
COEFS = {"coef_ivt": -0.1, "coef_asc_bus": 0.4, "coef_asc_walk": 0.6, "coef_cars": -0.3}


def _import(tmp_path, coefs=COEFS, template=None, **extra):
    (tmp_path / "s.csv").write_text(SPEC)
    return imp.import_spec(
        read_table(tmp_path / "s.csv"), _coefficients(coefs, template), model="m", unit="tours", **extra
    )


def _coefficients(coefs, template=None):
    if isinstance(coefs, Coefficients):
        return coefs
    return Coefficients(dict(coefs), template or {}, "chooser.purpose" if template else None)


def test_a_column_of_numbers_may_be_whole_in_a_hundred_rows_before_one_that_is_not(tmp_path):
    (tmp_path / "fleet.csv").write_text("age,range\n" + "1,300\n" * 100 + "NA,212.5\n")
    assert read_numbers(tmp_path / "fleet.csv")["range"].to_list() == [300.0] * 100 + [212.5]


def test_a_row_is_a_term_and_its_cells_a_csv_row(tmp_path):
    got = _import(tmp_path)
    assert got.yaml["utilities"] == [
        "p.coef_ivt * chooser.time",
        "p.asc[alt]",
        "p.young[alt] * (chooser.age < 25)",
        "p.coef_ivt_2[alt] * chooser.cars",  # car's part of util_cars: coef_ivt is also a plain term
        "p.coef_cars[alt] * (2 * chooser.cars)",  # bus's part, with its factor
    ]
    assert got.coefficients.columns == ["name", "index", "value", "car", "bus", "walk"]
    rows = {r["name"]: [r[c] for c in ("value", "car", "bus", "walk")] for r in got.coefficients.iter_rows(named=True)}
    assert rows == {
        "coef_ivt": [-0.1, None, None, None],
        "asc": [None, None, 0.4, 0.6],
        "young": [None, None, -0.5, -0.5],
        "coef_ivt_2": [None, -0.1, None, None],
        "coef_cars": [None, None, -0.3, None],
    }
    assert got.yaml["availability"] == {"walk": "not (chooser.age > 90)"}
    assert compile_model(parse_spec(got.yaml), got.coefficients)


@pytest.mark.parametrize("segments", [("work", "school")])
def test_segments_share_a_term_and_get_a_row_each(tmp_path, segments):
    specs, tables = {}, {}
    for seg, ivt in zip(segments, (-0.1, -0.2), strict=True):
        got = _import(tmp_path, {**COEFS, "coef_ivt": ivt})
        specs[seg], tables[seg] = got.yaml, got.coefficients
    utilities, table, _ = asim_segments.merge(specs, tables, "chooser.purpose")
    assert utilities[:2] == ["p.coef_ivt[purpose] * chooser.time", "p.asc[purpose, alt]"]
    ivt = table.filter(pl.col("name") == "coef_ivt")
    assert ivt["index"].to_list() == list(segments) and ivt["value"].to_list() == [-0.1, -0.2]
    keys = asim_segments.segment_key("chooser.purpose", list(segments))
    merged = parse_spec({**specs["work"], "keys": keys, "utilities": utilities})
    assert compile_model(merged, table)


def test_a_segment_that_is_a_whole_number_is_a_number():
    key = asim_segments.segment_key("chooser.ptype", ["1", "2", "other"])
    assert key == {"ptype": {"from": "chooser.ptype", "values": [1, 2, "other"]}}


def test_alternatives_are_renamed_everywhere(tmp_path):
    got = _import(tmp_path, nests=_nests(0.7))
    got.rename_alternatives({"walk": "foot", "bus": 2})
    assert got.yaml["alternatives"] == ["car", 2, "foot"]
    assert got.yaml["availability"] == {"foot": "not (chooser.age > 90)"}
    assert got.yaml["nests"] == {"motor": ["car", "2"]}
    assert got.coefficients.columns == ["name", "index", "value", "car", "2", "foot"]


def test_a_coefficient_template_becomes_a_key(tmp_path):
    template = {"coef_ivt": {"work": "coef_ivt", "school": -0.3}}
    got = _import(tmp_path, template=template)
    assert got.yaml["keys"] == {"purpose": {"from": "chooser.purpose", "values": ["school", "work"]}}
    assert got.yaml["utilities"][0] == "p.coef_ivt[purpose] * chooser.time"
    ivt = got.coefficients.filter(pl.col("name") == "coef_ivt")
    assert dict(zip(ivt["index"], ivt["value"], strict=True)) == {"school": -0.3, "work": -0.1}
    assert compile_model(parse_spec(got.yaml), got.coefficients)


def test_a_models_coefficient_files(tmp_path):
    (tmp_path / "c.csv").write_text("coefficient_name,value,constrain\n# old,1,F\ncoef_ivt,-0.1,F\n coef_no ,-999,T\n")
    (tmp_path / "t.csv").write_text(
        "coefficient_name,work,school,shop\ncoef_ivt,,,-0.3\ncoef_x,coef_no,-1,coef_ivt\ncoef_no,,,\n"
    )
    coefs = Coefficients.read(tmp_path / "c.csv", tmp_path / "t.csv", "chooser.purpose")
    assert coefs.segments == ["school", "shop", "work"]
    assert [coefs.value("coef_ivt", s) for s in coefs.segments] == [-0.1, -0.3, -0.1]  # a blank cell: its own name
    assert coefs.unavailable("coef_x") == ("work",) and coefs.unavailable("coef_ivt") == ()
    reads = {name: ast.unparse(tree) for name, tree in coefs.expressions().items()}
    assert reads["coef_ivt"] == "where(chooser.purpose == 'shop', -0.3, -0.1)" and reads["coef_no"] == "-999.0"
    assert coefs.unavailable("coef_no") is None  # the template has it
    (tmp_path / "t2.csv").write_text("coefficient_name,work,school\ncoef_ivt,,\n")  # and here not
    assert Coefficients.read(tmp_path / "c.csv", tmp_path / "t2.csv", "chooser.purpose").unavailable("coef_no") is None
    assert "coef_none" not in coefs and "coef_x" in coefs
    alone = Coefficients.read(tmp_path / "c.csv")
    assert alone.segments == [] and alone.unavailable("coef_no") is None and alone.unavailable(-1000.0) is None


def test_a_cell_that_names_no_coefficient_is_an_error(tmp_path):
    for template in (None, {"coef_ivt": {"work": -0.2}}):
        with pytest.raises(ImportError_, match="coefficient 'coef_cars' not in the coefficients file"):
            _import(tmp_path, {k: v for k, v in COEFS.items() if k != "coef_cars"}, template)


def _nests(inner):
    return {
        "name": "root",
        "coefficient": 1.0,
        "alternatives": [{"name": "motor", "coefficient": inner, "alternatives": ["car", "bus"]}, "walk"],
    }


def test_a_nest_is_its_members_and_a_mu_row(tmp_path):
    got = _import(tmp_path, nests=_nests(0.7))
    assert got.yaml["nests"] == {"motor": ["car", "bus"]}
    mu = got.coefficients.filter(pl.col("name") == "mu")
    assert dict(zip(mu["index"], mu["value"], strict=True)) == {"motor": 0.7}


def test_a_nest_scale_that_differs_by_segment_is_refused(tmp_path):
    template = {"coef_motor": {"work": 0.7, "school": 0.5}}
    with pytest.raises(NotImplementedError, match="differs by segment"):
        _import(tmp_path, nests=_nests("coef_motor"), template=template)


def test_a_coefficient_that_is_unavailable_in_some_segments_becomes_availability(tmp_path):
    (tmp_path / "s.csv").write_text(
        "Label,Description,Expression,car,bus\nutil_x,x,age > 20,coef_x,0\nutil_ivt,t,time,coef_ivt,coef_ivt\n"
    )
    template = {"coef_x": {"work": -999.0, "school": -0.5}, "coef_ivt": {"work": "coef_ivt", "school": "coef_ivt"}}
    coefs = _coefficients({"coef_ivt": -0.1}, template)
    got = imp.import_spec(read_table(tmp_path / "s.csv"), coefs, model="m", unit="tours")
    assert got.yaml["availability"] == {"car": "not (chooser.age > 20 and chooser.purpose == 'work')"}
    condition = "chooser.age > 20 and chooser.purpose == 'work'"
    assert got.unavailable == [imp.Unavailable("util_x", "car", "coef_x", ("work",), condition)]
    assert any("coef_x" in t for t in got.yaml["utilities"])  # still a term for the other segment

    everywhere = {"coef_x": {"work": -999.0, "school": -999.0}, "coef_ivt": template["coef_ivt"]}
    coefs = _coefficients({"coef_ivt": -0.1}, everywhere)
    got = imp.import_spec(read_table(tmp_path / "s.csv"), coefs, model="m", unit="tours")
    assert got.yaml["availability"] == {"car": "not (chooser.age > 20)"}
    assert got.unavailable == [imp.Unavailable("util_x", "car", "coef_x", None, "chooser.age > 20")]
    assert not any("coef_x" in t for t in got.yaml["utilities"])


# ---------------------------------------------------------------- fixed-period skims and numpy values
def _t(text, constants=None, **flags):
    return ast.unparse(Translator(constants or {}, flags=flags).translate(text))


@pytest.mark.parametrize(
    "asim, ours",
    [
        ("od_skims[('SOV_TIME', 'MD')]", "od.SOV_TIME__MD"),
        ("od_skims['SOV_TIME','MD']", "od.SOV_TIME__MD"),  # no brackets round the pair
        ("od_skims['SOV_TIME']", "od.SOV_TIME"),  # the model's own period
        ("skims[('SOV_TIME', 'AM')] + dot_skims[('SOV_TIME', 'PM')]", "od.SOV_TIME__AM + do.SOV_TIME__PM"),
        ("dp_skims[('DIST', 'MD')]", "dp.DIST__MD"),
        ("dpt_skims['DIST']", "dp.DIST"),
        ("op_skims[('DIST', 'MD')]", "ov.DIST__MD"),
        ("pd_skims[('DIST', 'MD')]", "vd.DIST__MD"),
        ("od_skims.reverse(('SOV_TIME', 'MD'))", "do.SOV_TIME__MD"),
        ("od_skims.max(('SOV_TIME', 'MD'))", "max(od.SOV_TIME__MD, do.SOV_TIME__MD)"),
        ("od_skims.reverse('SOV_TIME')", "do.SOV_TIME"),
    ],
)
def test_a_skim_lookup_with_a_period_pair_is_the_skim_fixed_to_that_period(asim, ours):
    assert _t("@" + asim) == ours


@pytest.mark.parametrize("key", ["('A', 'MD', 'X')", "(1, 'MD')", "df.col", "('A', col)"])
def test_other_skim_keys_are_refused(key):
    with pytest.raises(ImportError_, match="not a name or a"):
        _t(f"od_skims[{key}]")


@pytest.mark.parametrize(
    "asim, ours",
    [
        ("df['size_term'].apply(np.log1p)", "log(1 + chooser.size_term)"),
        ("df.x.apply(np.sqrt)", "sqrt(chooser.x)"),
        ("2 * np.pi * (df.start / 48)", "2 * 3.141592653589793 * (chooser.start / 48)"),
        ("np.sin(2 * np.pi * df.start)", "sin(2 * 3.141592653589793 * chooser.start)"),
        ("np.absolute(df.x - 4.5)", "abs(chooser.x - 4.5)"),
        ("np.log10(df.x)", "log(chooser.x) / 2.302585092994046"),
        ("(df.a + df.b).astype(np.float32) ** 2", "(chooser.a + chooser.b) ** 2"),
    ],
)
def test_numpy_values_and_functions_of_a_column(asim, ours):
    assert _t("@" + asim) == ours


def test_a_row_with_no_coefficient_in_any_column_is_no_term_and_is_not_translated(tmp_path):
    """ActivitySim's specs keep commented-out rows as rows of blanks (trip_destination's CBD row reads a
    namespace the importer does not know): they add nothing, so nothing is reported."""
    (tmp_path / "s.csv").write_text(
        "Label,Description,Expression,car,bus\n"
        "util_ivt,time,time,coef_ivt,coef_ivt\n"
        'util_blank,nothing,"@reindex(land_use.area_type, df.dest_taz) < 2",,\n'
    )
    got = imp.import_spec(read_table(tmp_path / "s.csv"), Coefficients(COEFS), model="m", unit="tours")
    assert got.skipped == []
    assert got.yaml["utilities"] == ["p.coef_ivt * chooser.time"]


def test_pandas_eval_reads_and_not_as_a_condition():
    """cdap_fixed_relative_proportions.csv of SEMCOG has `ptype == 1 & not work_from_home`, which pandas' eval accepts."""
    assert _t("ptype == 1 & not work_from_home") == "chooser.ptype == 1 and (not chooser.work_from_home)"


def test_a_number_coefficient_is_a_coefficient_of_its_own_when_segments_merge(tmp_path):
    """SEMCOG's `0.5 * (alt.tot_tours == 1)` is a coefficient given as a value: the segments that lack it get 0."""
    specs, tables = {}, {}
    for seg, extra in (("a", "\nutil_fixed,fixed,0.5 * (age > 3),coef_ivt,,"), ("b", "")):
        (tmp_path / f"{seg}.csv").write_text(SPEC.splitlines()[0] + "\n" + SPEC.splitlines()[1] + extra + "\n")
        got = imp.import_spec(read_table(tmp_path / f"{seg}.csv"), Coefficients(COEFS), model="m", unit="tours")
        specs[seg], tables[seg] = got.yaml, got.coefficients
    specs["a"]["utilities"].append("0.5 * (chooser.age > 3)")
    utilities, table, _ = asim_segments.merge(specs, tables, "chooser.purpose")
    fixed = table.filter(pl.col("name") == "fixed_0_5")
    assert fixed["index"].to_list() == ["a", "b"] and fixed["value"].to_list() == [0.5, 0.0]
    assert any(u.startswith("p.fixed_0_5[purpose]") for u in utilities)


def _merged(**utilities: list[str]) -> tuple[list[str], dict[tuple[str, str], float]]:
    """The merged terms of segments whose coefficients a, b, a_1 and a_2 are 1, 2, 3 and 4, and the merged values."""
    table = pl.DataFrame({"name": ["a", "b", "a_1", "a_2"], "index": [""] * 4, "value": [1.0, 2.0, 3.0, 4.0]})
    specs = {segment: {"utilities": terms} for segment, terms in utilities.items()}
    got, values, _ = asim_segments.merge(specs, dict.fromkeys(specs, table), "chooser.purpose")
    return got, {(name, index): value for name, index, value in values.select("name", "index", "value").rows()}


def test_a_row_given_twice_in_one_segment_adds_twice_there():
    terms, values = _merged(work=["p.a * x", "p.b * y", "p.a * x"], shop=["p.a * x"])
    assert terms == ["p.a_1[purpose] * x", "p.b[purpose] * y", "p.a_2[purpose] * x"]
    assert (values["a_1", "work"], values["a_2", "work"]) == (1.0, 1.0)
    assert (values["a_1", "shop"], values["a_2", "shop"]) == (1.0, 0.0)


def test_the_numbered_name_of_a_merged_term_is_no_other_terms():
    terms, values = _merged(work=["p.a * x", "p.a_2 * z"], shop=["p.a * y", "p.a_1 * z"])
    assert terms == ["p.a_3[purpose] * x", "p.a_2[purpose] * z", "p.a_4[purpose] * y", "p.a_1[purpose] * z"]
    assert (values["a_2", "work"], values["a_3", "work"], values["a_4", "shop"]) == (4.0, 1.0, 1.0)


@pytest.mark.parametrize(
    "term, name, merged",
    [
        ("2e-05 * x", "fixed_2em05", "p.fixed_2em05[purpose] * x"),
        ("-1e+20 * x", "fixed_m1e20", "p.fixed_m1e20[purpose] * x"),
        ("0.5", "fixed_0_5", "p.fixed_0_5[purpose]"),
    ],
)
def test_any_number_can_be_the_coefficient_of_a_segments_term(term, name, merged):
    terms, values = _merged(work=[term], shop=["p.a"])
    assert terms == [merged, "p.a[purpose]"]
    assert values[name, "work"] == float(term.split(" ")[0]) and values[name, "shop"] == 0


@pytest.mark.parametrize("asim", ["@df.mode ==  'Walk  Local'", "mode == 'Walk  Local'", "mode ==\n 'Walk  Local'"])
def test_a_text_keeps_its_spaces(asim):
    assert _t(asim) == "chooser.mode == 'Walk  Local'"


def test_a_spec_is_written_as_pyyaml_writes_it_and_reads_back():
    """By libyaml's emitter, where PyYAML has it, which is several times as fast."""
    long = " + ".join(f"p.coef_{i} * chooser.time_{i}" for i in range(9))
    body = {"model": "m", "keys": {"a": [1, "2", None, True]}, "utilities": ["p.asc[alt]", "a: b # c", 2e-05, 0]}
    assert imp.dump_yaml(body) == yaml.dump(body, sort_keys=False, width=110)
    text = imp.dump_yaml({**body, "utilities": [long, "chooser.mode == 'Zürich  😀'"]})
    assert f"utilities:\n- |-\n  {long}\n- " in text  # a long formula is a block of its own
    assert yaml.safe_load(text)["utilities"] == [long, "chooser.mode == 'Zürich  😀'"]


def test_isna_and_notna_are_isnull():
    assert _t("df.parking_hourly.isna()") == "isnull(chooser.parking_hourly)"
    assert _t("df.parking_hourly.notna()") == "not isnull(chooser.parking_hourly)"


@pytest.mark.parametrize(
    "row, holds",
    [
        ("df.hours < 30", [0, 1, 0, 0]),
        ("df.hours != 40", [0, 1, 1, 1]),
        ("df.hours.fillna(0) < 30", [0, 1, 1, 1]),
        ("np.where(df.age > 30, df.hours, 0) < 30", [0, 1, 0, 1]),
        ("((df.hours > 30) * 1) == 0", [0, 1, 1, 1]),
        ("(df.hours > 30) == (df.age > 30)", [1, 1, 0, 1]),
        ("df.half < 15", [0, 1, 0, 0]),  # columns that the model's own preprocessor makes
        ("df.half != 20", [0, 1, 1, 1]),
        ("(df.half < 15) | (df.half * 2 > 30)", [1, 1, 0, 0]),
        ("df.short", [0, 1, 0, 0]),
        ("~df.short & (df.half.fillna(0) < 15)", [0, 0, 1, 1]),
        ("df.paid == 1", [0, 1, 1, 1]),
    ],
)
def test_a_999_row_that_compares_a_blank_closes_what_it_closes_in_pandas(tmp_path, row, holds):
    (tmp_path / "s.csv").write_text(f'Label,Description,Expression,car,bus\nutil_off,,"@{row}",,-999\n')
    given = {"blanks": {"hours"}, "chosen": {"free"}}  # free: a no where it is a blank
    given["derived"] = {"half": "chooser.hours / 2", "short": "half < 15", "paid": "chooser.free == False"}
    got = imp.import_spec(read_table(tmp_path / "s.csv"), _coefficients({}), model="m", unit="persons", **given)
    columns = {"age": [50, 20, 50, 20], "hours": [40.0, 20.0, None, None], "free": [True, False, None, None]}
    persons = pl.DataFrame({"id": range(4), **columns})
    bound = compile_model(parse_spec(got.yaml), got.coefficients).bind(
        DataContext({"persons": persons}, {"persons": "id"}, {})
    )
    assert (~bound.avail[:, 1]).tolist() == [h == 1 for h in holds]


def test_a_term_reads_a_column_of_a_preprocessor_that_asks_for_a_no_as_activitysim_does(tmp_path):
    """free is a yes or no that a model gives its choosers only: a blank here for everyone else, and False there."""
    derived = {
        "pays": "(chooser.free == False) * 1",
        "paid": "where(chooser.free == 0, 1, 0)",
        "not_free": "not chooser.free",
        "twice": "pays * 2",
    }
    rows = "".join(f"util_{name},,{name},1,\n" for name in derived)
    (tmp_path / "s.csv").write_text("Label,Description,Expression,car,bus\n" + rows)
    sheet, given = read_table(tmp_path / "s.csv"), {"chosen": {"free"}, "derived": derived}
    got = imp.import_spec(sheet, _coefficients({}), model="m", unit="persons", **given)
    persons = pl.DataFrame({"id": [1, 2, 3], "free": [True, False, None]})
    data = DataContext({"persons": persons}, {"persons": "id"}, {})
    utilities = compile_model(parse_spec(got.yaml), got.coefficients).bind(data).utilities()
    assert utilities[:, 0].tolist() == [0, 5, 5]


def test_pandas_eval_precedence_joins_whole_comparisons():
    """Without @ a row is pandas.eval's: `ptype == 1 & x` is `(ptype == 1) & x`, not `ptype == (1 and x)`."""
    assert _t("ptype == 1 & work_from_home") == "chooser.ptype == 1 and chooser.work_from_home"
    with pytest.raises(ImportError_, match="work on their bits"):  # an @ row keeps Python's: 1 & x comes first
        _t("@df.ptype == 1 & df.work_from_home")


@pytest.mark.parametrize(
    "asim, ours",
    [
        ("~(adult & ptype == 1)", "not (chooser.adult and chooser.ptype == 1)"),
        ("not (adult | ptype == 7)", "not (chooser.adult or chooser.ptype == 7)"),
        ("(adult & ptype == 5) * 2", "(chooser.adult and chooser.ptype == 5) * 2"),
        ("adult & (1 + (ptype == 1 & adult) > 1)", "chooser.adult and 1 + (chooser.ptype == 1 and chooser.adult) > 1"),
        ("adult and ptype == 1 & student", "(chooser.adult and chooser.ptype == 1) and chooser.student"),
        ("adult & not ptype == 1", "chooser.adult and (not chooser.ptype == 1)"),
        ("mode == 'P&R (x' & adult", "chooser.mode == 'P&R (x' and chooser.adult"),
    ],
)
def test_pandas_eval_joins_whole_comparisons_inside_brackets_too(asim, ours):
    """DataFrame.eval reads & and | as the words `and` and `or`, wherever they stand."""
    assert _t(asim) == ours


@pytest.mark.parametrize("asim", ["ptype and 1", "~(ptype or 2)", "not (ptype + 1)"])
def test_pandas_eval_works_out_the_words_on_the_bits_of_a_number(asim):
    with pytest.raises(ImportError_, match="works? on (their|its) bits"):
        _t(asim)


def test_a_flag_and_a_count_of_free_hours_is_whether_the_count_is_odd():
    """PSRC writes `(df.tour_type_num > 1) & tt.adjacent_window_before(...)`: True & 2 is 0 in numpy."""
    asim = "@(df.tour_type_num > 1) & tt.adjacent_window_before(df.person_id, df.start)"
    assert _t(asim) == "chooser.tour_type_num > 1 and tt.adjacent_before % 2 == 1"
    ends = "@(df.tour_type_num > 1) & tt.previous_tour_ends(df.person_id, df.start)"
    assert _t(ends) == "chooser.tour_type_num > 1 and tt.ends_at_start"


def test_a_row_that_makes_a_column_is_read_as_python_reads_it():
    """Only a spec's row without @ is pandas.eval's, where & joins whole expressions."""
    row = "(df.a > 1) & (df.b > 1) if df.c > 0 else True"
    ours = "where(chooser.c > 0, chooser.a > 1 and chooser.b > 1, True)"
    assert ast.unparse(Translator({}, on_table=True).translate(row)) == ours


def test_df_get_reads_the_column_or_gives_the_default():
    assert _t("@df.get('umich_worker', default=0)", **{"has:umich_worker": True}) == "chooser.umich_worker"
    assert _t("@df.get('umich_worker', default=0)") == "0"


def test_a_csv_of_the_configs_is_read_as_pandas_reads_it(tmp_path):
    """With comment="#": it ends a row, but not inside quotes, where it does not make the row a comment either."""
    (tmp_path / "s.csv").write_bytes(
        b'\xef\xbb\xbf# a note, "of mine\r\nLabel, Expression,car,car,\r\n\r\n'
        b'u1,x > 1,c1,c2,\r\nu2 # old,x > 2,c1\r\n"# u3, new","x == ""#""",c3 # as c1,c4\r\n'
    )
    got = read_table(tmp_path / "s.csv", "Label", "Expression")
    assert got.columns == ["Label", "Expression", "car", "car.1", "Unnamed: 4"]
    assert got.rows() == [
        ("u1", "x > 1", "c1", "c2", None),
        ("u2 ", None, None, None, None),
        ("# u3, new", 'x == "#"', "c3 ", None, None),
    ]
    assert cut_rows(tmp_path / "s.csv") == ["5", "6"] and header(tmp_path / "s.csv")[0] == "Label"
    with pytest.raises(ImportError_, match="s.csv has no column Target"):
        read_table(tmp_path / "s.csv", "Target")


def test_a_spec_with_its_columns_in_another_order_and_odd_cells(tmp_path):
    """The label second, a blank written as NA, a minus before a coefficient, and a comma too many in the header."""
    csv = tmp_path / "s.csv"
    csv.write_text("Description,Label,Expression,car,bus,\n,util_x,time,-coef_ivt,NA,\n,util_y,cars,nan,0.5,\n")
    got = imp.import_spec(read_table(csv), _coefficients(COEFS), model="m", unit="tours")
    assert got.yaml["alternatives"] == ["car", "bus", "Unnamed: 5"]  # so has ActivitySim, with a utility of 0
    assert got.yaml["utilities"] == ["p.coef_ivt[alt] * (-1 * chooser.time)", "p.y[alt] * chooser.cars"]
    assert got.remarks == [("the header", "a column without a name is one more alternative, as it is in ActivitySim")]
    csv.write_text("Label,Expression,coefficient\nutil_x,time,coef_ivt\n")  # an interaction spec, in lower case
    got = imp.import_spec(read_table(csv), _coefficients(COEFS), model="m", unit="tours")
    assert got.yaml["alternatives"] == ["alt"] and got.yaml["utilities"] == ["p.coef_ivt * chooser.time"]


def test_a_preprocessor_identity_row_is_not_a_column(tmp_path):
    (tmp_path / "p.csv").write_text("Description,Target,Expression\nsame,ptype,df.ptype\nnew,old,df.age >= 65\n")
    made = imp.import_preprocessor(expression_rows(tmp_path / "p.csv"), Translator({}))
    assert "ptype" not in made.attributes and "old" in made.attributes and made.skipped == []


TABLE = {  # chooser columns, blanks as None
    "id": [1, 2, 3, 4],
    "age": [4, 17, 34, 65],
    "income": [12999.0, 55500.0, -4500.0, 99999.0],
    "cars": [0, 1, 2, 3],
    "workers": [0, 1, 1, 2],
    "dist": [None, 2.7, 10.0, 0.4],
    "county": [1, 2, 7, 3],
    "naics": ["5617", "3MS", "-9", "722Z"],
}


@pytest.mark.parametrize(
    "asim, pandas",
    [  # what each expression is in pandas 2.2
        ("df.dist.fillna(0)", [0, 2.7, 10, 0.4]),
        ("df.dist.fillna(df.age)", [4, 2.7, 10, 0.4]),
        ("(df.income / 10000).astype(int)", [1, 5, 0, 9]),
        ("np.int32(df.income / -1000)", [-12, -55, 4, -99]),
        ("(df.income / 10000).astype('float32') * 0 + 1", [1, 1, 1, 1]),
        ("df.cars.astype(bool) * 1.0", [0, 1, 1, 1]),
        ("(df.cars > 1).astype(int) + 1", [1, 1, 2, 2]),
        ("(df.cars > 0) + (df.age > 5)", [0, 1, 1, 1]),  # flags add up to a flag
        ("(df.age > 5) & (df.cars + df.workers)", [0, 0, 1, 1]),  # the lowest bit
        ("(df.age > 5) & 2", [0, 0, 0, 0]),
        ("(df.age > 5) | 2", [1, 1, 1, 1]),
        ("df.age.between(17, 34)", [0, 1, 1, 0]),
        ("df.age.between(left=17, right=34, inclusive='left')", [0, 1, 0, 0]),
        ("df.age.between(17, 34, 'neither')", [0, 0, 0, 0]),
        ("pd.cut(df.age, bins=[0, 17, 34, 99], labels=[1, 2, 3]).astype(int)", [1, 1, 2, 3]),
        ("pd.cut(df.age, bins=[0, 17, 34, 99], labels=[1, 2, 3], right=False).astype(int)", [1, 2, 3, 3]),
        ("pd.cut(df.age, bins=AGES, labels=[1, OLD]).astype(int)", [1, 1, 2, 2]),
        ("df.county.map(FARE).fillna(-1)", [1.5, 2.5, -1, 3.5]),
        ("df.county.map({k: v for k, v in setting('fare').items()}).fillna(-1)", [1.5, 2.5, -1, 3.5]),
        ("np.fmin(df.dist, 5)", [5, 2.7, 5, 0.4]),
        ("df.county.map({1: 1.5, 2: 2.5, 3: 3.5}).fillna(-1)", [1.5, 2.5, -1, 3.5]),
        ("df.naics.replace('-9', '0000').str[0].astype(int) * 10", [50, 30, 0, 70]),
        ("df.naics.replace('-9', '0000').str[0:2].isin(['56', '3M', '00'])", [1, 1, 1, 0]),
        ("df.income.values / df.age.values", [3249.75, 55500 / 17, -4500 / 34, 99999 / 65]),
        ("pd.Series(df.cars, df.index) + 1", [1, 2, 3, 4]),
        ("np.where(np.isnan(df.dist), 0, df.dist)", [0, 2.7, 10, 0.4]),
        ("np.where(pd.notna(df.dist), df.dist, -1)", [-1, 2.7, 10, 0.4]),
        ("np.where(np.isnan(df.get('escortees', 0)), 0, df.get('escortees', 0)) + 1", [1, 1, 1, 1]),
        ("np.where(df.cars > 1, np.nan, df.cars).fillna(9)", [0, 1, 9, 9]),
        ("df.cars * 2", [0, 2, 4, 6]),  # the column, not the constant of the same name
        ("pd.cut(df.age, bins=[4, 17, 34], labels=[1, 2]).isna()", [1, 0, 0, 1]),  # outside the bins: a blank
        ("pd.cut(df.age, bins=[4, 17, 34], labels=[1, 2], include_lowest=True).isna()", [0, 0, 0, 1]),
        (  # a blank is in no bin, and a float keeps it
            "pd.cut(df.dist, bins=[-np.inf, 1, np.inf], labels=[1, 2]).astype(float).fillna(9)",
            [9, 2, 2, 1],
        ),
        ("(df.cars > 0).astype(int) + (df.age > 5)", [0, 2, 2, 2]),  # a flag made a number adds up
        ("(df.dist > 1) * 2", [0, 2, 2, 0]),  # a comparison with a blank is false
        ("(df.dist != 10) * 1", [1, 1, 0, 1]),  # and != true
        ("~(df.dist > 1) * 1", [1, 0, 0, 1]),
        ("df.dist.clip(1, None).fillna(0)", [0, 2.7, 10, 1]),
        ("np.where(df.age // df.cars > 20, 1, 0)", [1, 0, 0, 1]),  # whole numbers by 0: inf, and 0 // 0 a blank
        ("(df.cars // df.workers >= 0) * 1", [0, 1, 1, 1]),
        ("(df.age % df.cars == 0) * 1", [0, 1, 1, 0]),
        ("df.county.isin([]) * 1", [0, 0, 0, 0]),
    ],
)
def test_an_expression_is_worth_what_it_is_in_pandas(asim, pandas):
    assert _values(asim) == pytest.approx(pandas)


def test_a_number_is_never_equal_to_a_text():
    """In pandas `industry == '20'` of a column of numbers is false for every row, and != is true."""
    translator = Translator({}, kinds={"industry": "number"})
    assert ast.unparse(translator.translate("@df.industry == '20'")) == "False"
    assert translator.remarks[0].startswith("`industry` is a number, and it is compared with a text")
    assert ast.unparse(translator.translate("@df.industry != '20'")) == "True"
    assert (
        ast.unparse(translator.translate("@df.industry == 20")) == "chooser.industry == 20" and not translator.remarks
    )


def test_a_draw_is_its_mean_only_where_its_deviation_is_0():
    """MTC's waits for a taxi. The import took the mean whatever the deviations are."""
    rows = [
        ("mean", "df.density.map({k: v for k, v in WAIT.items()})"),
        ("sd", "df.density.map({k: v for k, v in WAIT_SD.items()})"),
        ("wait", "rng.lognormal_for_df(df, mu=mean, sigma=sd, broadcast=True, scale=True).clip(0, 50)"),
    ]
    means = {1: 5.5, 2: 9.5}
    got = imp.import_preprocessor(rows, Translator({"WAIT": means, "WAIT_SD": {1: 0, 2: 0.0}}))
    assert got.skipped == [] and got.attributes["wait"] == "min(max(mean, 0), 50)"
    got = imp.import_preprocessor(rows, Translator({"WAIT": means, "WAIT_SD": {1: 0, 2: 6.4}}))
    assert [target for target, *_ in got.skipped] == ["wait"] and "a random draw, with a deviation (sd)" in str(
        got.skipped
    )
    assert "wait" not in got.attributes


@pytest.mark.parametrize(
    "asim, numbered",
    [
        ("@df.home_zone_id < 10", True),
        ("@df.home_zone_id.isin([1, 2])", True),
        ("@df.home_zone_id % 2", True),
        ("@df.home_zone_id > 0", True),  # ActivitySim's first zone is 0
        ("@df.home_zone_id == df.workplace_zone_id", False),
        ("@df.workplace_zone_id > -1", False),  # whether there is one
    ],
)
def test_the_report_names_a_row_that_holds_the_number_of_a_zone(asim, numbered):
    """ActivitySim numbers the zones itself, from 0."""
    translator = Translator({}, kinds=dict.fromkeys(["home_zone_id", "workplace_zone_id"], "zone"))
    translator.translate(asim)
    assert ["the row has the number of a zone in it" in remark for remark in translator.remarks] == [True] * numbered


def test_a_number_that_outgrows_its_bits_is_said():
    translator = Translator({})
    translator.translate("@df.age.astype(np.int8) * df.cars")
    assert "works this out in 8 or 16 bits" in translator.remarks[0]
    translator.translate("@(df.age > 5).astype(np.int8) * df.cars")
    assert not translator.remarks


def test_a_row_without_an_expression_is_said():
    """MWCOG's stop_frequency files have such rows, with the expression in the Description: ActivitySim leaves them out."""
    sheet = pl.DataFrame({"Label": ["home", "blank"], "Expression": [None, None], "car": ["coef_ivt", None]})
    got = imp.import_spec(sheet, _coefficients(COEFS), model="m", unit="tours")
    [(label, remark)] = got.remarks
    assert label == "home" and "an empty Expression" in remark and got.rows == 0


def test_the_next_row_of_a_scheduling_spec_is_of_the_same_tour():
    """ActivitySim's table has a row for each start and end of a tour there, not one for each tour."""
    expression = "@(df.tour_num == 1) & (df.tour_type.shift(-1) == 'school')"
    sheet = pl.DataFrame({"Label": ["next"], "Expression": [expression], "Coefficient": ["coef_ivt"]})
    got = imp.import_spec(sheet, _coefficients(COEFS), model="m", unit="tours")
    assert got.yaml["utilities"] == ["p.coef_ivt * (chooser.tour_num == 1 and chooser.tour_type == 'school')"]
    assert "not as the type of the person's next tour" in got.remarks[0][1]


def test_another_person_of_the_household_is_a_count_less_the_person():
    asked = []
    translator = Translator({"WORKS": 1}, members=lambda cond: asked.append(ast.unparse(cond)) or "n_workers")
    got = translator.translate("@other_than(df.household_id, df.ptype == WORKS)")
    assert ast.unparse(got) == "household.n_workers - (chooser.ptype == 1) > 0" and asked == ["df.ptype == WORKS"]
    # Python reads `2 & x` first: a flag has no second bit, so it is false for everyone
    got = translator.translate("@df.sex==2 & other_than(df.household_id, df.ptype == WORKS)")
    assert ast.unparse(got) == "chooser.sex == False" and "before the comparison" in translator.remarks[0]
    with pytest.raises(ImportError_, match="other_than over df.tour_id"):
        translator.translate("@other_than(df.tour_id, df.ptype == WORKS)")


def test_a_key_that_a_map_does_not_have_stops_the_run():
    with pytest.raises(BlankUtilities, match=r"e.g. ids \[3\]"):  # county 7
        _values("df.county.map(FARE)")


def _values(asim: str) -> list[float]:
    """An @ row's value for each row of TABLE, as the engine works out what the import makes of it."""
    fare = {1: 1.5, 2: 2.5, 3: 3.5}
    text = _t("@" + asim, {"cars": 40, "FARE": fare, "setting:fare": fare, "AGES": [0, 17, 99], "OLD": 2})
    spec = {"model": "m", "unit": "rows", "alternatives": ["a", "b"], "utilities": [f"p.one * ({text})"]}
    model = compile_model(parse_spec(spec), {"one": 1.0})
    ctx = DataContext({"rows": pl.DataFrame(TABLE)}, {"rows": "id"}, {}, None, None)
    return model.bind(ctx).utilities()[:, 0].tolist()


@pytest.mark.parametrize(
    "asim",
    [
        "df.cars & 1",  # a column of numbers or of flags: the import cannot tell
        "(df.cars + 1) | (df.workers + 1)",
        "df.age.astype(str)",
        "df.dist.fillna(method='ffill')",
        "df.age.between(17, right=34, inclusive='some')",
        "pd.cut(df.age, bins=[0, 9], labels=[1], precision=2)",
        "df.cars ^ 1",
        "(df.age // 10) & (df.cars + df.workers)",  # numbers: bit by bit
        "~(df.age + 1)",
        "df.naics == ['56', '3M']",  # a list as long as the table
        "pd.Series(np.where(df.cars > 1, 1, 0)) + 1",  # numbered from 0, not by df's index
        "df.county.map(lambda x: x + 1)",
        "df.county.map({k: v + 1 for k, v in FARE.items()})",
        "max(df.age)",  # of the whole table
        "df.index % 2",
        "df.tour_type.shift(-1) == 'work'",  # the next chooser's
        "df.age == None",
    ],
)
def test_an_expression_that_would_change_its_meaning_is_refused(asim):
    with pytest.raises(ImportError_):
        _t("@" + asim)


@pytest.mark.parametrize("name", CALLS)
def test_a_keyword_that_the_import_does_not_read_is_refused(name):
    """What a call holds is read or the row is left: never dropped."""
    least = ", ".join(["df.age"] * CALLS[name][0])
    with pytest.raises(ImportError_, match=rf"{name}\(.*other=, which the import does not read"):
        _t(f"@df.dist.{name}({least}{', ' if least else ''}other=1)")


def test_a_row_reads_a_column_as_it_was_when_the_row_ran(tmp_path):
    rows = "Description,Target,Expression\n,x,df.age * 2\n,y,x + 1\n,x,df.age * 100\n"
    (tmp_path / "p.csv").write_text(rows)
    made = imp.import_preprocessor(expression_rows(tmp_path / "p.csv"), Translator({}))
    assert made.attributes == {"y": "chooser.age * 2 + 1", "x": "chooser.age * 100"}


def test_the_coefficient_of_the_top_nest_is_reported(tmp_path):
    nests = {"name": "root", "coefficient": 0.5, "alternatives": ["car", "bus", "walk"]}
    got = _import(tmp_path, nests=nests)
    assert [(label, expr) for label, expr, _ in got.skipped] == [("NESTS", "root: 0.5")]
    assert _import(tmp_path, nests={**nests, "coefficient": 1.0}).skipped == []


# ---------------------------------------------------------------- shared and fixed coefficients (ties.py)
def test_the_cells_of_one_coefficient_are_one_entry_and_numbers_and_constrained_are_fixed(tmp_path):
    coefs = Coefficients(COEFS, held=frozenset({"coef_asc_walk"}))  # `constrain T` in the coefficients file
    got = _import(tmp_path, coefs)
    found = ties.block("m", got.coefficients, got.sources)
    tied = {e["name"]: e["rows"]["m"] for e in found.entries}
    # coef_ivt is read by util_ivt (all alternatives) and util_cars (car): two rows of the CSV, one number
    assert tied["coef_ivt"] == ["coef_ivt", "coef_ivt_2"]
    assert tied["coef_asc_bus"] == ["asc[bus]"] and tied["coef_cars"] == ["coef_cars"]
    assert "coef_asc_walk" not in tied
    assert set(found.fixed) == {"asc[walk]", "young"}  # constrained, and the number -0.5 the spec writes
    assert all(e["group"] == "one" for e in found.entries)
    assert (found.names, found.free, found.held) == (3, 4, 3)
    assert ties.check("m", got.coefficients, found) == []


def test_a_segment_that_leaves_a_term_out_has_a_fixed_zero_and_segments_share_names(tmp_path):
    specs, tables, sources = {}, {}, {}
    for seg, extra in (("a", "\nutil_cars,cars,cars,coef_cars,,"), ("b", "")):
        (tmp_path / f"{seg}.csv").write_text(SPEC.splitlines()[0] + "\n" + SPEC.splitlines()[1] + extra + "\n")
        got = imp.import_spec(read_table(tmp_path / f"{seg}.csv"), Coefficients(COEFS), model="m", unit="tours")
        specs[seg], tables[seg], sources[seg] = got.yaml, got.coefficients, got.sources
    _, table, merged = asim_segments.merge(specs, tables, "chooser.purpose", sources)
    found = ties.block("m", table, merged)
    tied = {e["name"]: e["rows"]["m"] for e in found.entries}
    assert tied["coef_ivt"] == ["coef_ivt"]  # both segments: one number
    assert tied["coef_cars"] == ["coef_cars[a/car]"]
    assert found.fixed == ["coef_cars[b/car]"]  # segment b has no such term


def test_a_nest_scale_is_one_number_for_every_nest_with_the_same_path_of_coefficients(tmp_path):
    (tmp_path / "s.csv").write_text(SPEC)
    nests = {
        "name": "root",
        "coefficient": "coef_root",
        "alternatives": [
            {"name": "motor", "coefficient": "coef_m", "alternatives": ["car", "bus"]},
            {"name": "slow", "coefficient": "coef_m", "alternatives": ["walk"]},
        ],
    }
    coefs = Coefficients({**COEFS, "coef_root": 1.0, "coef_m": 0.5}, held=frozenset({"coef_root"}))
    got = imp.import_spec(read_table(tmp_path / "s.csv"), coefs, model="m", unit="tours", nests=nests)
    found = ties.block("m", got.coefficients, got.sources)
    tied = {e["name"]: e["rows"]["m"] for e in found.entries}
    assert tied["nest coef_root x coef_m"] == ["mu"]  # both nests, as every cell of mu
    assert found.names == len(found.entries)


def test_a_pattern_that_would_pick_another_cell_is_found():
    frame = pl.DataFrame({"name": ["x", "x"], "index": ["a|b", "a"], "value": [1.0, 2.0]})
    sources = ties.records([("x", "a|b", "", "first", False), ("x", "a", "", "second", False)])
    found = ties.block("m", frame, sources)
    assert ties.check("m", frame, found)  # x[a|b] reads as "a or b" and picks the second cell too
    assert "no parameters file" in ties.file("m", "m.csv", frame, sources)


def test_a_commented_out_row_of_cdaps_fixed_proportions_is_not_read(tmp_path):
    csv = tmp_path / "p.csv"
    csv.write_text("Description,Expression,M,N\nworker,ptype == 1,0.8,0.2\n#worker,ptype == 1,0.7,0.3\n")
    assert cdap.fixed_proportions(csv, {}, {})["availability"] == {
        "M": "0.8 * (chooser.ptype == 1)",
        "N": "0.2 * (chooser.ptype == 1)",
    }


def test_an_hour_is_in_the_skim_period_it_ends(tmp_path):
    (tmp_path / "network_los.yaml").write_text(
        "skim_time_periods: {periods: [0, 3, 6, 11, 24], labels: [NT, NT, AM, NT]}\n"  # neighbours with one label
    )
    periods = Periods.read(Configs([tmp_path]))
    assert [periods.label(h) for h in (0, 3, 6, 7, 11, 12, 24)] == ["NT", "NT", "NT", "AM", "AM", "NT", "NT"]
    assert periods.expression("start") == "where(start <= 6, 'NT', where(start <= 11, 'AM', 'NT'))"
    with pytest.raises(ImportError_, match="hour 25 is in no skim period"):
        periods.label(25)
    (tmp_path / "network_los.yaml").write_text("skim_time_periods: {hours: [0, 24], labels: [DAY]}\n")  # an older name
    assert Periods.read(Configs([tmp_path])).label(5) == "DAY"
    (tmp_path / "network_los.yaml").write_text("zone_system: 1\n")
    with pytest.raises(ImportError_, match="has no skim_time_periods"):
        Periods.read(Configs([tmp_path])).expression("start")


@pytest.mark.parametrize(
    ("asim", "pandas"),
    [
        ("df['vehicle_type'].str.contains('Van', na=False)", [False, True, False, False]),
        ("df.vehicle_type.str.contains('EV', na=False)", [False, True, True, False]),
        ("df['vehicle_type'].str.contains('1', na=False)", [True, False, True, False]),
        ("df['vehicle_type'].str.len() > 0", [True, True, True, False]),
    ],
)
def test_a_test_of_a_vehicles_text_is_one_of_its_columns(asim, pandas):
    """The texts are Car_1_Gas, Van_2_BEV, Car_11_PEV and a blank, for a vehicle that has no type yet."""
    parts = {"body_type": ["Car", "Van"], "age": [1, 2, 11, 12], "fuel_type": ["Gas", "BEV", "PEV"]}
    fleet = Fleet(parts, [], ["vehicle_type"], "veh_num", "non_hh_veh", "auto_ownership", [])
    rows = [("Car", 1, "Gas"), ("Van", 2, "BEV"), ("Car", 11, "PEV"), ("", None, "")]
    test = to_polars(fleet.of_row(ast.parse(asim, mode="eval").body))
    got = pl.DataFrame(rows, schema=list(parts), orient="row").select(test.fill_null(False)).to_series()
    assert got.to_list() == pandas


def test_the_minutes_of_child_1s_hours_are_kept_in_one_byte():
    columns = {"leaves": "child1.school_tour1_start", "minutes": "leaves * 60 + 5", "others": "child2.x * 60"}
    out, note = escorting.wrapped(columns, {"school_tour1_start": "..."})
    with np.errstate(over="ignore"):
        want = [int(np.int8(hour) * np.int8(60)) + 5 for hour in range(24)]
    assert want[8] == -27
    hours = pl.DataFrame({"leaves": range(24)})
    assert hours.select(to_polars(ast.parse(out["minutes"], mode="eval").body)).to_series().to_list() == want
    assert out["others"] == columns["others"] and "`leaves * 60` overflows in ActivitySim" in note


def test_a_temporary_of_the_escorting_preprocessor_is_a_column():
    """Given twice it is one for each time, and a row that only gives a column another name is left out."""
    rows = [("_t", "a + 1"), ("_t", "_t * 2"), ("b", "_t"), ("_c", "b"), ("d", "_c + _t")]
    assert escorting.as_columns(rows) == [("t_1", "a + 1"), ("t", "t_1 * 2"), ("b", "t"), ("d", "b + t")]


def test_a_bin_that_cannot_be_read_is_shown_as_it_is_written():
    with pytest.raises(ImportError_, match=r"^\w+\(.*\) is not a number, a text or a constant$") as e:
        _t("pd.cut(df.age, bins=[0, max(1, 2), 99], labels=[1, 2])")
    assert " at 0x" not in str(e.value)
