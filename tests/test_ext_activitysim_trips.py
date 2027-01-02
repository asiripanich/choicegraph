"""activitysim.trip_purpose_and_destination: another try for the stops that found no zone
(ActivitySim's trip_purpose_and_destination), and dropping what still fails."""

import polars as pl
import pytest

import choicegraph
from choicegraph.errors import SpecError
from trips_project import ENTITIES, PURPOSE, STEPS, make


def run(proj):
    cg = choicegraph.open(proj)
    cg.simulate()
    trips = cg.view("trips").sort("tour", ~pl.col("outbound"), "trip_num")
    return cg, trips


def test_legs_with_a_failed_stop_try_again_until_their_stops_find_zones(tmp_path):
    cg, trips = run(make(tmp_path, tries=30))  # a leg out fails 3 in 4 tries
    assert trips.height == 200 and not trips["failed"].any()  # 40 tours, 5 trips each
    stops = trips.filter(pl.col("trip_num") < pl.col("trip_count"))
    assert (stops["purpose"] == "work").all()  # only work stops find a zone
    # the first try's choices are the steps' own; the tries after it are logged apart
    assert "trip_destination.retry1" in cg.log.models and "trip_purpose.retry1" in cg.log.models


def test_what_still_fails_is_dropped_and_its_leg_numbered_again(tmp_path):
    _, trips = run(make(tmp_path, tries=1))
    assert not trips["failed"].any()
    per_leg = trips.group_by("tour", "outbound").agg(n=pl.len(), count=pl.col("trip_count").first())
    assert (per_leg["n"] == per_leg["count"]).all()
    assert trips.height < 200  # a try and a retry leave some stops with no zone
    for _, leg in trips.group_by("tour", "outbound"):
        assert leg.sort("trip_num")["trip_num"].to_list() == list(range(1, leg.height + 1))
    # each trip but the first out starts where the trip before it in the tour ended
    t = trips.with_columns(prev=pl.col("destination").shift(1).over("tour"))
    rest = t.filter(~(pl.col("outbound") & (pl.col("trip_num") == 1)))
    assert (rest["origin"] == rest["prev"]).all()
    assert (trips.filter(pl.col("outbound") & (pl.col("trip_num") == 1))["origin"] == 1).all()


def test_with_names_the_two_steps(tmp_path):
    proj = make(tmp_path, steps=STEPS.replace("purpose: purpose", "purpose: nope"))
    with pytest.raises(SpecError, match="'nope' is not a model step"):
        run(proj)
    proj = make(tmp_path / "b", steps=STEPS.replace(", max_iterations: {tries}", ", retries: 2"))
    with pytest.raises(SpecError, match="with: takes purpose: and destination:.*unknown: retries"):
        run(proj)


@pytest.mark.parametrize("kept", ["", "    as: {{is_work: work}}\n"], ids=["no column", "a flag"])
def test_the_purpose_step_has_to_keep_the_purpose_as_a_column(tmp_path, kept):
    models, use, again = STEPS.replace("    as: purpose\n", kept).partition("  - use:")
    with pytest.raises(SpecError, match="the purpose step keeps no purpose column"):
        run(make(tmp_path, steps=use + again + models))  # first, as the stops would miss the purpose too


def test_the_world_is_written_once_however_many_tries_there_are(tmp_path, monkeypatch):
    from choicegraph.core.world.run_tables import World

    def writes(tries):
        count = {"n": 0}
        for name in ("link", "update", "remove"):
            real = getattr(World, name)

            def counted(self, *a, _real=real, **k):
                count["n"] += 1
                return _real(self, *a, **k)

            monkeypatch.setattr(World, name, counted)
        run(make(tmp_path / str(tries), tries=tries))
        monkeypatch.undo()
        return count["n"]

    assert writes(2) == writes(5)  # each try used to write its purposes, zones, origins and failed flags


def test_a_try_draws_purposes_from_where_the_stops_start_now(tmp_path):
    """A purpose model that reads the origin through a derived column chooses as one that reads the origin itself."""
    found = []
    for i, reads in enumerate(("chooser.at_home", "chooser.origin == 1")):
        proj = make(tmp_path / str(i))
        pkg = proj / "packages" / "travel"
        (pkg / "entities.yaml").write_text(
            ENTITIES.replace("    links:", "    derived: {at_home: origin == 1}\n    links:")
        )
        (pkg / "models" / "purpose.yaml").write_text(PURPOSE + f"availability: {{shopping: {reads}}}\n")
        found.append(run(proj)[1].drop("at_home"))
    assert found[0].equals(found[1])
