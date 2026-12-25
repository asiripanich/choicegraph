"""The ActivitySim importer: an ActivitySim spec CSV becomes one list of terms and
a coefficient CSV with a column per alternative."""

import ast

import polars as pl
import pytest

from choicegraph.data import DataContext
from choicegraph.engine import compile_model
from choicegraph.extensions.activitysim.importer import cdap, segments as asim_segments, spec as imp, ties
from choicegraph.extensions.activitysim.importer.coefficients import Coefficients
from choicegraph.extensions.activitysim.importer.configs import Configs
from choicegraph.extensions.activitysim.importer.periods import Periods
from choicegraph.extensions.activitysim.importer.translator import ImportError_, Translator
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
        imp.read_spec(tmp_path / "s.csv"), _coefficients(coefs, template), model="m", unit="tours", **extra
    )


def _coefficients(coefs, template=None):
    if isinstance(coefs, Coefficients):
        return coefs
    return Coefficients(dict(coefs), template or {}, "chooser.purpose" if template else None)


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
    got = imp.import_spec(imp.read_spec(tmp_path / "s.csv"), coefs, model="m", unit="tours")
    assert got.yaml["availability"] == {"car": "not (chooser.age > 20 and chooser.purpose == 'work')"}
    condition = "chooser.age > 20 and chooser.purpose == 'work'"
    assert got.unavailable == [imp.Unavailable("util_x", "car", "coef_x", ("work",), condition)]
    assert any("coef_x" in t for t in got.yaml["utilities"])  # still a term for the other segment

    everywhere = {"coef_x": {"work": -999.0, "school": -999.0}, "coef_ivt": template["coef_ivt"]}
    coefs = _coefficients({"coef_ivt": -0.1}, everywhere)
    got = imp.import_spec(imp.read_spec(tmp_path / "s.csv"), coefs, model="m", unit="tours")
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
    got = imp.import_spec(imp.read_spec(tmp_path / "s.csv"), Coefficients(COEFS), model="m", unit="tours")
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
        got = imp.import_spec(imp.read_spec(tmp_path / f"{seg}.csv"), Coefficients(COEFS), model="m", unit="tours")
        specs[seg], tables[seg] = got.yaml, got.coefficients
    specs["a"]["utilities"].append("0.5 * (chooser.age > 3)")
    utilities, table, _ = asim_segments.merge(specs, tables, "chooser.purpose")
    fixed = table.filter(pl.col("name") == "fixed_0_5")
    assert fixed["index"].to_list() == ["a", "b"] and fixed["value"].to_list() == [0.5, 0.0]
    assert any(u.startswith("p.fixed_0_5[purpose]") for u in utilities)


def test_isna_and_notna_are_isnull():
    assert _t("df.parking_hourly.isna()") == "isnull(chooser.parking_hourly)"
    assert _t("df.parking_hourly.notna()") == "not isnull(chooser.parking_hourly)"


def test_pandas_eval_precedence_joins_whole_comparisons():
    """Without @ a row is pandas.eval's: `ptype == 1 & x` is `(ptype == 1) & x`, not `ptype == (1 and x)`."""
    assert _t("ptype == 1 & work_from_home") == "chooser.ptype == 1 and chooser.work_from_home"
    with pytest.raises(ImportError_, match="work on their bits"):  # an @ row keeps Python's: 1 & x comes first
        _t("@df.ptype == 1 & df.work_from_home")


def test_df_get_reads_the_column_or_gives_the_default():
    assert _t("@df.get('umich_worker', default=0)", **{"has:umich_worker": True}) == "chooser.umich_worker"
    assert _t("@df.get('umich_worker', default=0)") == "0"


def test_a_preprocessor_identity_row_is_not_a_column(tmp_path):
    (tmp_path / "p.csv").write_text("Description,Target,Expression\nsame,ptype,df.ptype\nnew,old,df.age >= 65\n")
    made = imp.import_preprocessor(tmp_path / "p.csv", Translator({}))
    assert "ptype" not in made.attributes and "old" in made.attributes and made.skipped == []


TABLE = {  # chooser columns, blanks as None
    "id": [1, 2, 3, 4],
    "age": [4, 17, 34, 65],
    "income": [12999.0, 55500.0, -4500.0, 99999.0],
    "cars": [0, 1, 2, 3],
    "workers": [0, 1, 1, 2],
    "dist": [None, 2.7, 10.0, 0.4],
    "county": [1, 2, 7, 3],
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
        ("df.cars * 2", [0, 2, 4, 6]),  # the column, not the constant of the same name
    ],
)
def test_an_expression_is_worth_what_it_is_in_pandas(asim, pandas):
    assert _values(asim) == pytest.approx(pandas)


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
    ],
)
def test_an_expression_that_would_change_its_meaning_is_refused(asim):
    with pytest.raises(ImportError_):
        _t("@" + asim)


def test_a_row_reads_a_column_as_it_was_when_the_row_ran(tmp_path):
    rows = "Description,Target,Expression\n,x,df.age * 2\n,y,x + 1\n,x,df.age * 100\n"
    (tmp_path / "p.csv").write_text(rows)
    made = imp.import_preprocessor(tmp_path / "p.csv", Translator({}))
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
        got = imp.import_spec(imp.read_spec(tmp_path / f"{seg}.csv"), Coefficients(COEFS), model="m", unit="tours")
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
    got = imp.import_spec(imp.read_spec(tmp_path / "s.csv"), coefs, model="m", unit="tours", nests=nests)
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
    (tmp_path / "network_los.yaml").write_text("zone_system: 1\n")
    with pytest.raises(ImportError_, match="has no skim_time_periods"):
        Periods.read(Configs([tmp_path])).expression("start")
