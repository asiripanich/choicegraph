"""The trip step kinds (stops, trip_purpose_and_destination, departures, leg_departures, allocation)
prepare and bind their choosers a chunk at a time, and what they choose does not depend on the chunk size."""

import pytest

import allocation_project as allocation
import choicegraph
import departures_project as departures
import leg_departures_project as leg_departures
import stops_project as stops
import trips_project as trips
from choicegraph.core.choices.choice import METHOD
from choicegraph.core.choices.chunks import chunked


def _run(path, mb, method="monte_carlo"):
    token = METHOD.set(method)
    try:
        with chunked(mb):
            cg = choicegraph.open(path)
            cg.simulate()
    finally:
        METHOD.reset(token)
    log = cg.log.frame.sort("model", "key")
    tables = {name: cg.view(name) for name in cg.declarations.entities}
    return log, {name: t.sort(t.columns[0]) for name, t in tables.items() if t.height}


def same_in_one_row_chunks(make, tmp_path, method="monte_carlo", **kw):
    whole = _run(make(tmp_path / "whole", **kw), None, method)
    small = _run(make(tmp_path / "small", **kw), 1e-9, method)  # a chunk of one row
    assert whole[0].height
    assert small[0].equals(whole[0])
    assert small[1].keys() == whole[1].keys()
    for name, table in whole[1].items():
        assert small[1][name].equals(table), name


@pytest.mark.parametrize("method", ["monte_carlo", "eet"])
def test_stops_choose_the_same_in_chunks_of_one_row(tmp_path, method):
    same_in_one_row_chunks(stops.make, tmp_path, method)


@pytest.mark.slow
def test_trips_trying_again_choose_the_same_in_chunks_of_one_row(tmp_path):
    same_in_one_row_chunks(trips.make, tmp_path, tries=6)


def test_departures_choose_the_same_in_chunks_of_one_row(tmp_path):
    same_in_one_row_chunks(departures.make, tmp_path)


def test_relative_departures_choose_the_same_in_chunks_of_one_row(tmp_path):
    def make(path, **kw):
        proj = departures.make(path, with_="{first_hour: 0, relative: true}", **kw)
        models = proj / "packages" / "travel" / "models"
        (models / "ts.yaml").write_text(departures.RELATIVE)
        (models / "rel.csv").write_text(departures.REL)
        return proj

    same_in_one_row_chunks(make, tmp_path)


@pytest.mark.parametrize("method", ["monte_carlo", "eet"])
def test_leg_departures_choose_the_same_in_chunks_of_one_row(tmp_path, method):
    same_in_one_row_chunks(leg_departures.make, tmp_path, method)


@pytest.mark.parametrize("method", ["monte_carlo", "eet"])
def test_allocation_chooses_the_same_in_chunks_of_one_row(tmp_path, method):
    same_in_one_row_chunks(allocation.make, tmp_path, method)
