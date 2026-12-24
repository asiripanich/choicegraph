"""The activitysim.stops kind: each stop's zone, one stop at a time (trip_destination)."""

import polars as pl
import pytest

import choicegraph
from choicegraph.core.lint.graph import describe
from choicegraph.errors import SpecError

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [open]}
  trips:
    key: trip_id
    attrs: [tour, outbound, trip_num, trip_count, failed]
    links: {origin: {to: zones}, destination: {to: zones}}
"""

# every stop goes to the zone after the one it starts from, when that zone is open
SPEC = """
model: trip_destination
unit: trips
alternatives_from: zones
filter: chooser.trip_num < chooser.trip_count
alternatives: [zone]
utilities:
  - p.b * (alt.zone_id == chooser.origin + 1)
availability:
  zone: alt.zone_id == chooser.origin + 1 and dest.open
coefficients: coef.csv
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3, 4, 5, 6],
                                     "open": [True, True, OPEN3, True, True, True]}))
    # tour 1 leaves zone 1 for zone 6 with two stops; tour 2 leaves zone 4 for zone 6 with one
    ids = [11, 12, 13, 21, 22]
    world.add("trips", pl.DataFrame({"trip_id": ids, "tour": [1, 1, 1, 2, 2], "outbound": [True] * 5,
                                     "trip_num": [1, 2, 3, 1, 2], "trip_count": [3, 3, 3, 2, 2]FAILED}))
    world.link("trips.origin", ids, [1, 6, 6, 4, 6])
    world.link("trips.destination", ids, [6, 6, 6, 6, 6])
"""

STEP = "{round: trip_num, leg: [tour, outbound], next: origin}"


def make(tmp_path, open3=True, with_=STEP, attrs="[tour, outbound, trip_num, trip_count, failed]"):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("seed: 3\ndata: data.py:build\nrun: [travel]\n")
    failed = ', "failed": [False] * 5' if "failed" in attrs else ""
    (tmp_path / "data.py").write_text(DATA.replace("OPEN3", str(open3)).replace("FAILED", failed))
    (pkg / "entities.yaml").write_text(ENTITIES.replace("[tour, outbound, trip_num, trip_count, failed]", attrs))
    (pkg / "package.yaml").write_text(
        "package: travel\nsteps:\n  - model: models/td.yaml\n    kind: activitysim.stops\n"
        f"    link: destination\n    with: {with_}\n"
    )
    (pkg / "models" / "td.yaml").write_text(SPEC)
    (pkg / "models" / "coef.csv").write_text("name,index,value,note\nb,*,1.0,\n")
    return tmp_path


def trips(cg):
    return cg.view("trips").sort("trip_id").select("trip_id", "origin", "destination", "failed")


def test_each_stop_starts_where_the_one_before_ended(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.simulate()
    t = trips(cg)
    assert t["origin"].to_list() == [1, 2, 3, 4, 5]
    assert t["destination"].to_list() == [2, 3, 6, 5, 6]  # last trips keep the tour's end
    assert not t["failed"].any()
    log = cg.log.frame.filter(pl.col("model") == "trip_destination")
    assert sorted(log["option"].to_list()) == [2, 3, 5]  # one logged choice per stop


def test_a_stop_with_no_zone_fails_and_the_next_trip_starts_where_it_started(tmp_path):
    cg = choicegraph.open(make(tmp_path, open3=False))
    cg.simulate()
    t = trips(cg)
    # trip 12 starts in zone 2 and can only go to zone 3, which is closed
    assert t["origin"].to_list() == [1, 2, 2, 4, 5]
    assert t["destination"].to_list() == [2, 6, 6, 5, 6]
    assert t["failed"].to_list() == [False, True, False, False, False]


def test_no_stops_at_all(tmp_path):
    project = make(tmp_path)  # every trip is the last of its leg, as in a sample of one household
    data = project / "data.py"
    data.write_text(data.read_text().replace("[3, 3, 3, 2, 2]", "[1, 2, 3, 1, 2]"))
    cg = choicegraph.open(project)
    cg.simulate()
    assert trips(cg)["destination"].to_list() == [6] * 5
    assert cg.log.count() == 0


def test_failed_stops_need_a_failed_column(tmp_path):
    with pytest.raises(SpecError, match="declare trips.failed"):
        choicegraph.open(make(tmp_path, open3=False, attrs="[tour, outbound, trip_num, trip_count]")).simulate()


def test_with_names_round_leg_and_next(tmp_path):
    with pytest.raises(SpecError, match="with: takes round"):
        choicegraph.open(make(tmp_path, with_="{round: trip_num}")).simulate()


def test_lint_says_which_columns_the_settings_name_are_not_there(tmp_path):
    root = make(tmp_path, with_="{round: trip_nm, leg: [tour, half], next: origin}")
    package = root / "packages" / "travel" / "package.yaml"
    assert [p.partition("with: ")[2] for p in describe(root).problems] == [
        "names trips.half, which trips does not declare and no step makes",
        "names trips.trip_nm, which trips does not declare and no step makes",
    ]
    made = "steps:\n  - python: steps.halves\n    reads: [trips]\n    writes: [trips.half, trips.trip_nm]\n"
    package.write_text(package.read_text().replace("steps:\n", made))
    (package.parent / "steps.py").write_text("def halves(step):\n    pass\n")
    assert not describe(root).problems


def test_stops_keep_the_margin_of_error_term_choices(tmp_path):
    root = make(tmp_path)
    (root / "project.yaml").write_text((root / "project.yaml").read_text().rstrip("\n") + "\nmethod: eet\n")
    cg = choicegraph.open(root)
    cg.simulate()
    log = cg.log.frame.filter(pl.col("model") == "trip_destination")
    assert log.height and log["margin"].null_count() == 0


def test_a_derived_column_that_reads_the_origin_is_worked_out_again_for_each_round(tmp_path):
    root = make(tmp_path)
    pkg = root / "packages" / "travel"
    entities = pkg / "entities.yaml"
    entities.write_text(
        entities.read_text()
        .replace("attrs: [open]", "attrs: [open, base]")
        .replace("    links:", "    derived: {origin_base: origin.base}\n    links:")
    )
    data = root / "data.py"
    data.write_text(
        data.read_text().replace(
            '"open": [True, True, True, True, True, True]',
            '"open": [True, True, True, True, True, True], "base": [True, False, True, True, True, True]',
        )
    )
    spec = pkg / "models" / "td.yaml"
    spec.write_text(spec.read_text().replace("and dest.open", "and dest.open and chooser.origin_base"))
    cg = choicegraph.open(root)
    cg.simulate()
    t = trips(cg)
    # trip 11 goes to zone 2, a zone with no base: trip 12 starts there, so it finds none
    # (read from its first origin, zone 6, it would have gone on to zone 3)
    assert t["origin"].to_list() == [1, 2, 2, 4, 5]
    assert t["failed"].to_list() == [False, True, False, False, False]


def test_a_derived_column_that_the_spec_does_not_read_is_left_alone(tmp_path):
    root = make(tmp_path)
    entities = root / "packages" / "travel" / "entities.yaml"
    entities.write_text(
        entities.read_text()
        .replace("trip_count, failed]", "trip_count, failed, note]")
        .replace("    links:", "    derived: {origin_note: origin.open + note}\n    links:")
    )
    data = root / "data.py"
    data.write_text(data.read_text().replace('"failed": [False] * 5', '"failed": [False] * 5, "note": [0] * 5'))
    cg = choicegraph.open(root)
    cg.simulate()
    assert trips(cg)["origin"].to_list() == [1, 2, 3, 4, 5]
