"""Entity derived columns that read skims: skim('NAME', 'PERIOD', orig, dest)."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.check.draw_graph import to_html, to_svg
from choicegraph.core.check.graph import describe
from choicegraph.core.tables import table_formulas as cexpr
from choicegraph.errors import SpecError
from citydata import add_step, copy_city


@pytest.fixture
def project(tmp_path):
    proj = tmp_path / "proj"
    copy_city(proj)
    ent = proj / "packages" / "travel" / "entities.yaml"
    ent.write_text(
        ent.read_text().replace(
            "      dest_zone: person.work_zone\n",
            "      dest_zone: person.work_zone\n"
            "      commute_km: skim('dist', 'AM', home_zone, dest_zone)\n"
            "      round_trip_min: skim('car_time', 'AM', home_zone, dest_zone) + skim('car_time', 'IP', dest_zone, home_zone)\n",
        )
    )
    return proj


def test_derived_columns_read_skims(project):
    cg = choicegraph.open(project, options={"households": 200})
    cg.run_package("travel")
    tours = cg.world.snapshot().table("tours")
    sk = cg.world.current_skims()
    o, d = tours["home_zone"].to_numpy(), tours["dest_zone"].to_numpy()
    assert np.allclose(tours["commute_km"].to_numpy(), sk.lookup("dist", o, d, "AM"))
    expect = sk.lookup("car_time", o, d, "AM") + sk.lookup("car_time", d, o, "IP")
    assert np.allclose(tours["round_trip_min"].to_numpy(), expect)


CONGEST = """

def congest(step):
    before, first = step.snapshot, step.table("tours")
    with step.write_skims() as w:
        for period in ("AM", "IP"):
            w.add("car_time", period, np.full((25, 25), 500.0))
    now = step.table("tours")
    step.attach("tours", now.select("tour_id", congested="round_trip_min").with_columns(first=first["round_trip_min"],
        held=before.formula("tours", "skim('car_time', 'AM', home_zone, dest_zone)")))
"""


def test_a_derived_column_follows_a_skim_version_and_a_snapshot_from_before_it_does_not(project, tmp_path):
    step = "  - python: steps.congest\n    reads: [tours]\n    writes: [skims.car_time, tours]\n"
    cg = choicegraph.open(add_step(project, step, CONGEST), run_dir=tmp_path / "run", options={"households": 50})
    cg.run_package("travel")
    tours = cg.view("tours")
    assert (tours["congested"] == 1000).all() and (tours["round_trip_min"] == 1000).all()
    assert (tours["first"] < 1000).all() and (tours["held"] < 500).all()


def test_graph_shows_skims_an_entity_reads(project):
    g = describe(project)
    assert not g.problems, g.problems
    edge = next(e for e in g.edges if e.kind == "skims" and e.dst.endswith("tours"))
    assert edge.label == "car_time@AM, car_time@IP, dist@AM"
    assert "derived from skims: car_time@AM, car_time@IP, dist@AM" in to_svg(g)
    assert "derived from skims" in to_html(g)


def test_missing_destination_gives_null():
    class Sk:
        def names(self):
            return {"dist"}

        def lookup(self, name, o, d, period):
            return (o * 10 + d).astype(float)

    df = pl.DataFrame({"o": [1, 2, 3], "d": [4, None, -1]})
    out = df.select(cexpr.to_polars(cexpr.parse("skim('dist', 'AM', o, d)"), skims=Sk()).alias("x"))["x"]
    assert out.to_list() == [14.0, None, None]


@pytest.mark.parametrize("bad", ["skim(dist, 'AM', o, d)", "skim('dist', o, d)"])
def test_skim_needs_quoted_name_and_period(bad):
    with pytest.raises(SpecError, match="in quotes"):
        cexpr.parse(bad)
