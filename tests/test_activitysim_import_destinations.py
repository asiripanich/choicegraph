"""The importer's destination models: which rows of an ActivitySim spec become a term, a rule of availability: or a row of
the report. No row is left out without a word."""

import shutil

import pytest
import yaml

from choicegraph import SpecError
from choicegraph.cli import main as cli
from choicegraph.extensions.activitysim.importer import location, shadow, spec as imp
from choicegraph.extensions.activitysim.importer.coefficients import Coefficients
from choicegraph.extensions.activitysim.importer.configs import Configs, read_table
from choicegraph.extensions.activitysim.importer.project import import_project
from choicegraph.extensions.activitysim.importer.translator import ImportError_
from mtcdata import asim_configs

SIZES = """model_selector,segment,JOBS,SHOPS,PUPILS
workplace,low,1,0.5,0
workplace,high,1,0,0
atwork,atwork,0.7,0.3,0
trip,work,1,0,0
trip,school,0,0,1
"""
SIZE = "log(1 + p.size_JOBS[segment] * dest.JOBS + p.size_SHOPS[segment] * dest.SHOPS)"
SOME_JOBS = "where(chooser.segment == 1, dest.JOBS + dest.SHOPS, dest.JOBS) > 0"
YML = {"CHOOSER_SEGMENT_COLUMN_NAME": "segment", "SEGMENT_IDS": {"low": 1, "high": 2}}


def rewritten(
    folder, rows, selector="workplace", yml=YML, columns="low,high", then=location.destination, sizes=SIZES, **more
):
    (folder / "destination_choice_size_terms.csv").write_text(sizes)
    (folder / "settings.yaml").write_text("models: []\n")
    (folder / "s.csv").write_text(f"Label,Description,Expression,{columns}\n" + "\n".join(rows) + "\n")
    got = imp.import_spec(read_table(folder / "s.csv"), Coefficients(), model="m", unit="persons", **more)
    corrected = then(got, yml, Configs([folder]), **({"selector": selector} if selector else {}))
    return got, corrected


STANDARD = [  # the rows of ActivitySim's own workplace_location.csv
    "size,,@(df['size_term'] * df['shadow_price_size_term_adjustment']).apply(np.log1p),1,1",
    "price,,@df['shadow_price_utility_adjustment'],1,1",
    "none,,@df['size_term']==0,-999,-999",
    'sample,,"@np.minimum(np.log(df.pick_count/df.prob), 60)",1,1',
]


def test_the_rows_of_activitysims_own_specs(tmp_path):
    got, corrected = rewritten(tmp_path, STANDARD)
    assert got.yaml["utilities"] == [SIZE]
    assert got.yaml["availability"] == {"zone": SOME_JOBS}
    assert corrected and got.skipped == [] and got.unavailable == []
    weights = got.coefficients.filter(got.coefficients["name"] == "size_SHOPS").rows()
    assert weights == [("size_SHOPS", "1", 0.5), ("size_SHOPS", "2", 0.0)]


@pytest.mark.parametrize(
    "given, some_jobs",
    [
        ("high,1,0,0", "where(chooser.segment == 1, dest.JOBS + dest.SHOPS, 0) > 0"),
        ("low,1,0.5,0", "where(chooser.segment == 1, 0, dest.JOBS) > 0"),
    ],
)
def test_a_segment_whose_weights_are_all_0_has_no_zone_to_go_to(tmp_path, given, some_jobs):
    sizes = SIZES.replace(given, given.split(",")[0] + ",0,0,0")
    got, _ = rewritten(tmp_path, STANDARD, sizes=sizes)
    assert got.yaml["availability"] == {"zone": some_jobs}


def test_the_size_term_keeps_its_coefficient_wherever_it_is_read(tmp_path):
    rows = [
        "size,,@df['size_term'].apply(np.log1p),0.6,0.4",
        "large,,@df['size_term'] > 5000,0.4,0.4",
        "by_type,,\"@np.where(df.tour_type == 'eat', np.log1p(df.size_term), 0)\",0.7,0.7",
    ]
    got, corrected = rewritten(tmp_path, rows)
    total = SIZE.removeprefix("log(1 + ").removesuffix(")")
    assert got.yaml["utilities"] == [
        f"p.size[segment] * {SIZE}",
        f"0.4 * (({total}) > 5000)",
        f"0.7 * where(chooser.tour_type == 'eat', {SIZE}, 0)",
    ]
    assert not corrected and got.skipped == []


def test_a_999_row_is_a_rule_of_availability_for_the_segments_that_have_it(tmp_path):
    rows = [
        *STANDARD,
        "far,,@df.DIST > 60,-999,-999",
        "near,,@df.DIST > 9,-999,",
        "eat,,@(df.a == 1) & (df.size_term == 0),-999,-999",
    ]
    got, _ = rewritten(tmp_path, rows, names={"DIST": "od.DIST"})
    rules = "not (od.DIST > 60) and not ((od.DIST > 9) and (chooser.segment == 1))"
    assert got.yaml["availability"] == {"zone": f"{SOME_JOBS} and {rules}"}
    assert [(u.label, u.alternative) for u in got.unavailable] == [("far", "zone"), ("near", "zone")]


@pytest.mark.parametrize(
    "row, why",
    [
        ("@df['shadow_price_utility_adjustment'],0.5,0.5", "shadow price"),
        ('"@np.minimum(np.log(df.pick_count/df.prob), 60)",0.5,1', "draws of the sample"),
        ("@df['size_term'] < 100,-999,-999", "availability: cannot"),
    ],
)
def test_a_row_the_engine_has_no_place_for_is_reported(tmp_path, row, why):
    got, _ = rewritten(tmp_path, [STANDARD[0], f"odd,,{row}"])
    assert [label for label, *_ in got.skipped] == ["odd"] and why in got.skipped[0][2]


def test_a_size_term_that_the_configs_do_not_have_stops_the_model(tmp_path):
    with pytest.raises(ImportError_, match="no size terms for the selector 'jobs'"):
        rewritten(tmp_path, STANDARD, selector="jobs")


def test_the_size_term_of_a_trip_is_by_its_purpose(tmp_path):
    rows = [
        'size,,"@np.log1p(size_terms.get(df.dest_taz, df.purpose))",1,1',
        'none,,"@size_terms.get(df.dest_taz, df.purpose) == 0",-999,-999',
    ]
    got, _ = rewritten(tmp_path, rows, selector=None, yml={}, columns="work,school", then=location.trip_destination)
    assert got.yaml["utilities"] == ["log(1 + p.size_JOBS[purpose] * dest.JOBS + p.size_PUPILS[purpose] * dest.PUPILS)"]
    assert got.yaml["availability"] == {"zone": "where(chooser.purpose == 'work', dest.JOBS, dest.PUPILS) > 0"}
    assert got.skipped == []


def priced(folder, rows=STANDARD, yml=None, **given):
    """The shadow_pricing: block of a spec for configs whose shadow_pricing.yaml has the settings given."""
    got, _ = rewritten(folder, rows)
    (folder / "settings.yaml").write_text("models: []\nuse_shadow_pricing: True\n")
    (folder / "shadow_pricing.yaml").write_text(yaml.safe_dump(given))
    return shadow.block(got, yml or {**YML, "MODEL_SELECTOR": "workplace"}, Configs([folder]))


def test_shadow_prices_of_ctramp_and_daysim_hold_a_zone_to_its_size_term(tmp_path):
    size = SIZE.removeprefix("log(1 + ").removesuffix(")")
    want = {"max_iterations": 5, "max_iterations_saved": 1, "segment": "chooser.segment", "supply": size}
    assert priced(tmp_path) == {"method": "ctramp", **want}  # with no settings, ActivitySim's defaults
    given = {"DAMPING_FACTOR": 0.7, "DAYSIM_PERCENT_TOLERANCE": 4, "TARGET_THRESHOLD": 9, "PERCENT_TOLERANCE": 5}
    got = priced(tmp_path, LOAD_SAVED_SHADOW_PRICES=False, MAX_ITERATIONS=8, **given)
    del want["max_iterations_saved"]  # what a method does not read, and what is the default, is left out
    assert got == {"method": "ctramp", **want, "max_iterations": 8, "damping": 0.7}
    got = priced(tmp_path, SHADOW_PRICE_METHOD="daysim", LOAD_SAVED_SHADOW_PRICES=False, **given)
    assert got == {"method": "daysim", **want, "daysim_percent_tolerance": 4}


@pytest.mark.parametrize(
    "columns, supply",
    [
        (("JOBS", "JOBS"), "dest.JOBS"),
        (("JOBS", "SHOPS"), "where(chooser.segment == 1, dest.JOBS, dest.SHOPS)"),
    ],
)
def test_shadow_prices_by_simulation_hold_a_zone_to_the_column_of_the_segment(tmp_path, columns, supply):
    targets = dict(zip(("low", "high"), columns, strict=True))
    got = priced(tmp_path, SHADOW_PRICE_METHOD="simulation", TARGET_THRESHOLD=9, workplace_segmentation_targets=targets)
    want = {"max_iterations": 5, "target_threshold": 9, "segment": "chooser.segment", "supply": supply}
    assert got == {"method": "simulation", **want}


def test_a_model_without_shadow_prices_has_no_block(tmp_path):
    assert priced(tmp_path, shadow_pricing_models={"school": "school_location"}) is None
    got, _ = rewritten(tmp_path, STANDARD)  # settings.yaml says nothing of them
    assert shadow.block(got, {**YML, "MODEL_SELECTOR": "workplace"}, Configs([tmp_path])) is None


@pytest.mark.parametrize(
    "size, given, why",
    [
        (1, {"SHADOW_PRICE_METHOD": "simulation"}, "workplace_segmentation_targets has no column for .* low, high"),
        (1, {"SHADOW_PRICE_METHOD": "other"}, "'other' is not one of"),
        (0.6, {}, "ctramp method needs .* a coefficient of 1"),
    ],
)
def test_shadow_prices_that_a_block_cannot_say_are_an_error(tmp_path, size, given, why):
    row = f"size,,@df['size_term'].apply(np.log1p),{size},{size}"
    with pytest.raises(ImportError_, match=why):
        priced(tmp_path, [row], **given)


@pytest.mark.slow  # the whole of prototype_mtc is imported
def test_the_report_says_what_the_import_leaves_out(tmp_path):
    """MTC's configs with what a region may change: a coefficient, a distance limit and settings the import does not read."""
    configs = shutil.copytree(asim_configs("prototype_mtc"), tmp_path / "configs")

    def edit(name, *pairs):
        text = (configs / name).read_text()
        for old, new in pairs:
            assert old in text, old
            text = text.replace(old, new)
        (configs / name).write_text(text)

    edit("settings.yaml", ("use_shadow_pricing: False", "use_shadow_pricing: True\nhh_ids: some.csv"))
    edit("trip_scheduling.yaml", ("FAILFIX: choose_most_initial", "FAILFIX: drop_and_cleanup\nlogic_version: 2"))
    edit("workplace_location.yaml", ("MODEL_SELECTOR: workplace", "MODEL_SELECTOR: workplace\nMY_OWN_SETTING: 3"))
    none = "util_no_attractions,"
    edit("workplace_location.csv", (none, f"util_far,No work beyond 60 miles,@_DIST > 60,-999\n{none}"))
    size = "@(df['size_term'] * df['shadow_price_size_term_adjustment']).apply(np.log1p)"
    edit("school_location.csv", (f"{size},1,1,1", f"{size},0.9,0.9,0.9"))
    report = import_project([configs], tmp_path / "out")
    notes = "\n".join(report.notes)
    assert "workplace_location: the import does not read `MY_OWN_SETTING: 3`" in notes
    assert "settings.yaml: the import does not read `hh_ids: some.csv`" in notes
    assert "trip_scheduling: the import does not read `FAILFIX: drop_and_cleanup`, `logic_version: 2`" in notes
    assert "ActivitySim's `ctramp` compares each zone's choosers with its size term as it is" in notes
    assert "ActivitySim starts from the shadow prices saved in its data folder" in notes
    assert "school_location: shadow_pricing.yaml: the ctramp method needs a spec with the size term" in notes
    assert "(method `ctramp`), and school_location runs without shadow prices" in notes
    spec = yaml.safe_load((tmp_path / "out/packages/activitysim/models/workplace_location.yaml").read_text())
    assert spec["availability"]["zone"].endswith("and not (od.DIST > 60)")
    assert spec["shadow_pricing"]["method"] == "ctramp"
    assert "| workplace_location | workplace_location.csv | util_far | zone |" in report.markdown()


def test_import_refuses_a_folder_that_holds_files_and_a_folder_with_no_models(tmp_path, capsys):
    out = tmp_path / "out"
    out.mkdir()
    (out / "mine.yaml").write_text("edited: true\n")
    assert cli(["import", "activitysim", str(asim_configs("prototype_mtc")), str(out)]) == 2
    assert "is not empty: give a new folder name" in capsys.readouterr().err
    above = asim_configs("prototype_mtc").parent
    with pytest.raises(SpecError, match="there is no settings.yaml in .*such as .*prototype_arc"):
        import_project([above], tmp_path / "new")
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs/settings.yaml").write_text("households_sample_size: 5\n")
    with pytest.raises(SpecError, match="settings.yaml lists no models"):
        import_project([tmp_path / "configs"], tmp_path / "new")
    assert not (tmp_path / "new").exists()
