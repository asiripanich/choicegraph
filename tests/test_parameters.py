"""`parameters:`: which coefficients may change (core.settings.parameters), read the same for calibration and estimation."""

import polars as pl
import pytest

from choicegraph import SpecError
from choicegraph.core.settings import parameters

TABLE = pl.DataFrame(
    {
        "name": ["asc", "asc", "asc", "asc", "b_cost", "wtp_ivt", "asc"],
        "index": ["low", "*", "*", "high", "", "", "*"],
        "value": [0.1, -0.2, -2.5, -3.0, -0.8, 1.5, -999.0],
        "alt": ["train", "train", "bike", "bike", "", "bus", "ferry"],
    }
)
ASC = {"rows": {"tour_mode": "asc[*/train|bike]"}, "group": "alt", "name": "asc"}


def _groups(*entries, extra_keys=()):
    found = parameters.parse(list(entries), "estimation.yaml: parameters", extra_keys)
    return parameters.groups(found, {"tour_mode": TABLE})


def test_row_patterns_pick_cells_and_group_splits_them_into_numbers():
    found, notes = _groups(ASC)
    assert notes == []
    assert [(g.name, [(c.index, c.alt, c.value) for c in g.cells]) for g in found] == [
        ("asc {train}", [("low", "train", 0.1), ("*", "train", -0.2)]),
        ("asc {bike}", [("*", "bike", -2.5), ("high", "bike", -3.0)]),
    ]
    one, _ = _groups({"rows": {"tour_mode": ["b_cost", "wtp_ivt[bus]"]}})
    assert len(one) == 1 and [c.name for c in one[0].cells] == ["b_cost", "wtp_ivt"]
    each, _ = _groups({**ASC, "group": "each"})
    assert [len(g.cells) for g in each] == [1, 1, 1, 1]
    by_name, _ = _groups({"rows": {"tour_mode": "asc"}, "group": "name"})  # a tie: cells of one name
    assert len(by_name) == 1 and len(by_name[0].cells) == 4  # the -999 cell is left out
    regex, _ = _groups({"rows": {"tour_mode": {"re": r"^asc\[.*/(train|bike)\]$"}}, "group": "alt", "name": "asc"})
    assert [g.cells for g in regex] == [g.cells for g in found]


def test_a_cell_that_switches_an_alternative_off_is_never_picked_up():
    found, notes = _groups({"rows": {"tour_mode": "asc[*/ferry|bike]"}, "group": "alt"})
    assert [c.alt for g in found for c in g.cells] == ["bike", "bike"]
    assert "leaves out 1 cells at -999" in notes[0]
    with pytest.raises(SpecError, match="switches an alternative off; nothing can change"):
        _groups({"rows": {"tour_mode": "asc[*/ferry]"}})


def test_shifts_add_and_ties_set_and_a_shift_at_0_changes_nothing():
    found, _ = _groups(ASC)
    shifted = parameters.rows(found, [0.5, 0.0])["tour_mode"]
    assert shifted.to_dicts() == [
        {"name": "asc", "index": "low/train", "value": 0.6},
        {"name": "asc", "index": "*/train", "value": 0.3},
    ]
    every = parameters.rows(found, [0.5, 0.0], every=True)["tour_mode"]
    assert every.height == 4
    tied = parameters.rows(found, [0.5, -1.0], add=False)["tour_mode"]
    assert tied["value"].to_list() == [0.5, 0.5, -1.0, -1.0]
    with pytest.raises(ValueError):
        parameters.rows(found, [0.5])  # a value for every group


def test_rows_are_written_with_the_index_of_the_file_and_the_digits_of_a_small_value():
    table = pl.DataFrame(
        {
            "name": ["asc", "b_len", "b_far"],
            "index": ["low|mid", "*", ""],
            "value": [0.1, 0.2, 1e-12],
            "alt": ["bus", "", ""],
        }
    )
    every = parameters.parse([{"rows": {"m": ["asc", "b_len", "b_far"]}, "group": "each"}], "here")
    found, _ = parameters.groups(every, {"m": table})
    got = parameters.rows(found, [1 / 3, 0.5, 3.21e-12], add=False)["m"]
    assert got.rows() == [("asc", "low|mid/bus", 0.3333333333), ("b_len", "*", 0.5), ("b_far", "", 3.21e-12)]


def test_a_code_is_picked_however_it_is_written():
    table = pl.DataFrame({"name": ["b", "b", "c"], "index": ["1.0", "2", "true"], "value": 1.0, "alt": ""})
    for text, index in {"b[1]": ["1.0"], "b[1.0]": ["1.0"], "b[2.0|1]": ["1.0", "2"], "c[True]": ["true"]}.items():
        found = parameters.parse([{"rows": {"m": text}}], "here")
        assert [c.index for c in parameters.groups(found, {"m": table})[0][0].cells] == index


def test_the_row_of_a_lone_star_is_picked_by_stars_for_all_its_keys():
    """asc[*/*/bus] for asc read by purpose, period and alternative, whose rows are asc,* and asc,work/*."""
    rows = [("asc", "*", 0.1, "bus"), ("asc", "work/*", 0.2, "bus"), ("b", "*", 0.3, ""), ("b", "work/am", 0.4, "")]
    cells = parameters.Cells("m", pl.DataFrame(rows, schema=["name", "index", "value", "alt"], orient="row"))

    def picked(text: str) -> list[float]:
        return [c.value for c in cells.pick(parameters.Pattern(text), "here")]

    assert picked("asc[*/*/bus]") == [0.1, 0.2] and picked("asc[work/*/bus]") == [0.2]
    assert picked("b[*/*]") == [0.3, 0.4] and picked("b[*]") == [0.3] and picked("b[work/*]") == [0.4]


def test_bounds_and_keep_sign_cut_how_far_a_number_may_move():
    # train's cells are 0.1 and -0.2, bike's -2.5 and -3.0
    found, _ = _groups({**ASC, "move": [-2, 2], "bounds": [-3.5, 0.5]})
    assert [(round(g.lo, 6), round(g.hi, 6)) for g in found] == [(-2.0, 0.4), (-0.5, 2.0)]
    signed, notes = _groups({**ASC, "move": [-2, 2], "keep_sign": True})
    assert [(round(g.lo, 6), round(g.hi, 6)) for g in signed] == [(-0.1, 0.2), (-2.0, 2.0)] and notes == []
    open_end, _ = _groups({**ASC, "bounds": [None, 0.5]})
    assert [(g.lo, round(g.hi, 6)) for g in open_end] == [(-5.0, 0.4), (-5.0, 3.0)]
    with pytest.raises(SpecError, match=r"tour_mode: asc\[low/train\] is 0.1 in its file, outside bounds: \[-5, 0\]"):
        _groups({**ASC, "bounds": [-5, 0]})
    _, notes = _groups({"rows": {"tour_mode": "asc[low/train]"}, "bounds": [0.1, 0.1 + 1e-9]})
    assert "cannot move" in notes[0]


def test_a_cell_that_a_calibration_left_at_a_bound_can_be_calibrated_again():
    """A shift is written to six places, so the coefficient that it takes to 0 may end a little over it."""

    def found(value: float) -> parameters.Group:
        table = pl.DataFrame({"name": ["km"], "index": [""], "value": [value], "alt": [""]})
        entry = {"rows": {"m": "km"}, "bounds": [None, 0]}
        return parameters.groups(parameters.parse([entry], "here"), {"m": table})[0][0]

    first = found(-0.07291672234)
    left = parameters.rows([first], [first.hi])["m"]["value"].item()
    assert 0 < left < 1e-6
    assert found(left).hi == 0  # it may only go down from here
    with pytest.raises(SpecError, match="outside bounds"):
        found(2e-6)


def test_the_table_lists_a_row_for_each_cell_and_a_line_for_each_group():
    found, _ = _groups({**ASC, "move": [-2, 2], "bounds": [-3.5, 0.5]})
    table = parameters.table(found, lambda c: "models/tour_mode.csv")
    assert table.columns[:4] == ["group", "grouped", "model", "file"] and table.height == 4
    first = table.row(0, named=True)
    assert (first["grouped"], first["value"], first["move_highest"], first["bound_highest"]) == ("alt", 0.1, 0.4, 0.5)
    assert parameters.table_lines(found)[0] == (
        "asc {train}: 2 cells of tour_mode, now -0.2 to 0.1; may move -2 to +0.4, bounds [-3.5, 0.5]"
    )


def test_a_mistake_in_the_block_is_named_where_it_is():
    for change, problem in [
        ({"move": [1, 2]}, r"move: is \[lowest, highest\] around 0"),
        ({"move": [0, None]}, r"\[0\]: move: is \[lowest, highest\], how far"),
        ({"bounds": [2, 1]}, "bounds: the lowest is below the highest"),
        ({"keep_sign": "yes"}, "keep_sign: is true or false"),
        ({"group": "zone"}, "group: is one .* or one or more of name, index, alt"),
        ({"per": "alt"}, "unknown key 'per'"),
        ({"nmae": "x"}, "did you mean 'name'"),
        ({"rows": {"tour_mode": "asc[low"}}, "is not a row pattern"),
        ({"rows": {"tour_mode": {"re": "asc[("}}}, "is not a regular expression"),
        ({"rows": {}}, "needs rows:"),
    ]:
        with pytest.raises(SpecError, match=problem):
            parameters.parse([{"rows": {"tour_mode": "asc"}, **change}], "estimation.yaml: parameters")
    with pytest.raises(SpecError, match=r"estimation.yaml: parameters\[1\]: unknown key 'link'"):
        parameters.parse([{"rows": {"m": "a"}}, {"rows": {"m": "a"}, "link": "x"}], "estimation.yaml: parameters")
    with pytest.raises(SpecError, match="needs parameters:"):
        parameters.parse(None, "estimation.yaml: parameters")
    kept = parameters.parse([{"rows": {"m": "a"}, "link": "x"}], "calibration.yaml: parameters", ("link",))
    assert kept[0].extra == {"link": "x"}  # a caller may allow keys of its own


def test_a_pattern_that_picks_nothing_or_a_cell_in_two_groups_is_an_error():
    for entries, problem in [
        ([{"rows": {"tour_mode": "asc[*/trian]"}}], r"no cell of its coefficients file; asc has asc\[\*/train\], asc"),
        ([{"rows": {"tour_mode": "asc[low,train]"}}], r"asc has asc\[low/train\], .* its keys joined by /: name"),
        ([{"rows": {"tour_mode": "b_cots"}}], "coefficients like it: b_cost"),
        ([{"rows": {"tour_mode": {"re": "^asc.*tram"}}}], "An expression is searched for in a cell written"),
        ([{"rows": {"tour_mod": "asc"}}], "the run has no model tour_mod .*closest: tour_mode"),
        ([{"rows": {"tour_mode": "asc"}}, {"rows": {"tour_mode": "asc[low/train]"}, "name": "b"}], "is in two groups"),
        (
            [
                {"rows": {"tour_mode": "b_cost"}, "name": "b"},
                {"rows": {"tour_mode": "wtp_ivt"}, "name": "b"},
            ],
            "two entries of parameters: make a group called",
        ),
    ]:
        with pytest.raises(SpecError, match=problem):
            _groups(*entries)


def test_cells_that_stay_are_in_no_group():
    """An estimation's fixed: (a calibration has none): neither bounds: nor how far the others may move counts them."""
    entry = parameters.parse(
        [{**ASC, "rows": {"tour_mode": "asc"}, "bounds": [-2.7, 1]}], "estimation.yaml: parameters"
    )
    tables = {"tour_mode": TABLE}
    with pytest.raises(SpecError, match=r"asc\[high/bike\] is -3 in its file, outside bounds"):
        parameters.groups(entry, tables)
    stay = {c for c in parameters.cells("tour_mode", TABLE) if c.index == "high"}
    found, _ = parameters.groups(entry, tables, stay)
    assert [[c.value for c in g.cells] for g in found] == [[0.1, -0.2], [-2.5]]
    assert found[1].lo == pytest.approx(-0.2)
    assert parameters.groups(entry, tables, set(parameters.cells("tour_mode", TABLE)))[0] == []


def test_a_star_in_brackets_is_the_csvs_own_star_row():
    found, _ = _groups({"rows": {"tour_mode": "asc[[*]/train]"}})
    assert [c.written for c in found[0].cells] == ["asc[*/train]"]
