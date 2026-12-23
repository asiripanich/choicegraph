"""cg.model(name) on a destination model (every zone, in chunks), on a model that reads another
model's logsum (changing that model's coefficients), and on a choice among entities with shadow prices."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from citydata import CITY, copy_city
from choicegraph import coef_edit
from dataclasses import replace

from choicegraph.core import call
from choicegraph.core.call import ModelCall
from choicegraph.data import DataError
from choicegraph.spec import SpecError


DEST = """
model: tour_destination
unit: tours
alternatives: [zone]
alternatives_from: zones
logsums: {tour_mode: tour_mode.yaml}
utilities:
  - p.b_ls * logsum.tour_mode
  - p.b_cbd * dest.is_cbd
coefficients: tour_destination.csv
"""


def project(tmp_path, spec=DEST):
    proj = tmp_path / "proj"
    copy_city(proj)
    pkg = proj / "packages" / "travel"
    (pkg / "models" / "tour_destination.yaml").write_text(spec)
    (pkg / "models" / "tour_destination.csv").write_text("name,index,value,note\nb_ls,*,1.0,\nb_cbd,*,0.3,\n")
    text = (pkg / "package.yaml").read_text()
    (pkg / "package.yaml").write_text(
        text.replace(
            "  - model: models/tour_mode.yaml",
            "  - model: models/tour_destination.yaml\n  - model: models/tour_mode.yaml",
        )
    )
    y = (proj / "project.yaml").read_text()
    (proj / "project.yaml").write_text(y)
    return proj


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    return project(tmp_path_factory.mktemp("dest"))


@pytest.fixture()
def stopped(made):
    cg = choicegraph.open(made, options={"households": 60})
    cg.run_until("tour_destination")
    return cg


def test_a_destination_call_gives_what_the_run_logged(made, stopped):
    ran = choicegraph.open(made, options={"households": 60})
    ran.run_package("travel")
    logged = ran.log.choices("tour_destination")
    m = stopped.model("tour_destination")
    assert m._streamed and len(m.alternatives) == 25
    got = m.probabilities().join(logged, left_on=["key", "alternative"], right_on=["key", "option"])
    assert got.height == logged.height
    assert np.allclose(got["prob"], got["prob_right"], rtol=0, atol=1e-12)
    ls = m.logsums().join(logged, on="key")
    assert np.allclose(ls["logsum"], ls["logsum_right"], rtol=0, atol=1e-12)


def test_chunks_give_the_same_results_as_one_piece(stopped, monkeypatch):
    whole = stopped.model("tour_destination")
    want = {"p": whole.probabilities(), "l": whole.logsums(), "s": whole.shares(by="period")}
    monkeypatch.setattr(stopped, "_step_chunk_mb", lambda step: 0.0005)  # a few choosers a chunk
    small = stopped.model("tour_destination")
    assert len(small._pieces(small._prepared[1])) > 3
    assert small.probabilities().sort("key", "alternative").equals(want["p"].sort("key", "alternative"))
    assert small.logsums().equals(want["l"])
    got = small.shares(by="period")
    assert got.select("period", "alternative").equals(want["s"].select("period", "alternative"))
    assert np.allclose(got["weight"], want["s"]["weight"]) and np.allclose(got["share"], want["s"]["share"])
    assert small.kept_mb == 0.0


def test_a_table_too_big_for_one_frame_asks_for_choosers_but_logsums_and_shares_stream(stopped, monkeypatch):
    m = stopped.model("tour_destination")
    everyone = m.utilities()
    monkeypatch.setattr(call, "MAX_CELLS", 100)
    with pytest.raises(DataError, match=r"ask for some choosers with keys="):
        m.utilities()
    with pytest.raises(DataError, match="ask for some choosers"):
        m.probabilities()
    pair = everyone["key"].unique().sort()[:2].to_list()
    some = m.utilities(keys=pair)
    assert some.equals(everyone.filter(pl.col("key").is_in(pair)))
    assert m.probabilities(keys=pair["key" == 0 :][0])["key"].n_unique() == 1  # one key is enough
    assert m.logsums().height == m.choosers.height and m.shares()["share"].sum() == pytest.approx(1.0)
    with pytest.raises(DataError, match="no chooser with key -5"):
        m.utilities(keys=[-5])


def test_terms_of_a_destination_chooser_add_up_to_its_utility(stopped):
    m = stopped.model("tour_destination")
    key = int(m.choosers["tour_id"][3])
    t = m.terms(key)
    summed = t.filter(pl.col("term") != "= utility").group_by("alternative").agg(pl.col("value").sum())
    u = m.utilities(keys=[key]).join(summed, on="alternative")
    assert np.allclose(u["utility"], u["value"], atol=1e-12)


def test_every_zone_is_the_default_and_the_run_sample_is_asked_for(tmp_path):
    sampled = DEST.replace("logsums:", "sample: {size: 3, spec: dest_sample.yaml}\nlogsums:")
    sample = "model: dest_sample\nunit: tours\nalternatives: [zone]\nalternatives_from: zones\n"
    sample += "utilities:\n  - p.b_cbd * dest.is_cbd\ncoefficients: tour_destination.csv\n"
    proj = project(tmp_path, sampled)
    (proj / "packages" / "travel" / "models" / "dest_sample.yaml").write_text(sample)
    y = proj / "project.yaml"
    y.write_text(y.read_text() + "\nmethod: monte_carlo\n")  # a sample of three draws (eet takes a Poisson sample)
    cg = choicegraph.open(proj, options={"households": 60})
    cg.run_until("tour_destination")
    default, every = cg.model("tour_destination"), cg.model("tour_destination", sample="all")
    assert default._streamed and default.spec.sample is None
    assert default.probabilities().equals(every.probabilities())
    run = cg.model("tour_destination", sample="run")
    assert not run._streamed and run.spec.sample is not None
    assert run.utilities().height == 3 * run.choosers.height  # three draws a chooser


def test_a_logsum_models_coefficients_change_by_prefix(made, stopped, tmp_path):
    m = stopped.model("tour_destination")
    sub = m.coefficients(of="logsum.tour_mode")
    assert sub.height > 1 and m.coefficients().height == 2
    new = m.with_coefficients({"b_cbd": 0.5, "logsum.tour_mode.asc[low/train]": 0.9})
    got = new.coefficients(of="logsum.tour_mode")
    assert (
        got.filter((pl.col("name") == "asc") & (pl.col("index") == "low") & (pl.col("alt") == "train"))["value"][0]
        == 0.9
    )
    assert new.coefficients().filter(pl.col("name") == "b_cbd")["value"][0] == 0.5
    assert not m.logsums().equals(new.logsums())  # both changes reach the logsum
    assert m.coefficients(of="logsum.tour_mode").equals(sub)  # the call it came from is unchanged

    # the same as a project whose CSVs hold those values
    other = project(tmp_path)
    models = other / "packages" / "travel" / "models"
    alts = m.compiled.submodels["tour_mode"].spec.alternative_names
    coef_edit.write_csv(got, alts, models / "tour_mode.csv")
    (models / "tour_destination.csv").write_text("name,index,value,note\nb_ls,*,1.0,\nb_cbd,*,0.5,\n")
    fresh = choicegraph.open(other, options={"households": 60})
    fresh.run_until("tour_destination")
    assert new.logsums().equals(fresh.model("tour_destination").logsums())
    assert new.probabilities().equals(fresh.model("tour_destination").probabilities())


def test_changing_only_the_logsum_model_moves_the_destination_choice(stopped):
    m = stopped.model("tour_destination")
    new = m.with_coefficients({"logsum.tour_mode.asc[*/train]": 2.0})
    a, b = m.shares(), new.shares()
    assert a["alternative"].to_list() == b["alternative"].to_list()
    assert not np.allclose(a["share"], b["share"]) and b["share"].sum() == pytest.approx(1.0)


def test_sub_model_names_and_coefficients_are_checked(stopped):
    m = stopped.model("tour_destination")
    with pytest.raises(SpecError, match=r"did you mean 'logsum.tour_mode'"):
        m.with_coefficients({"logsum.tour_mod.asc[low/train]": 1.0})
    with pytest.raises(SpecError, match="no sample model"):
        m.with_coefficients({"sample.b_cbd": 1.0})
    with pytest.raises(SpecError, match="no coefficient 'asx'.*did you mean 'asc'"):
        m.with_coefficients({"logsum.tour_mode.asx[low/train]": 1.0})
    with pytest.raises(SpecError, match="no sub-model"):
        m.coefficients(of="logsum.nope")
    with pytest.raises(SpecError, match="is not name or name"):
        m.with_coefficients({"logsum.tour_mode.": 1.0})


def test_a_table_of_changes_reaches_the_logsum_model_too(stopped):
    m = stopped.model("tour_destination")
    table = pl.DataFrame({"name": ["logsum.tour_mode.asc", "b_cbd"], "index": ["low/train", ""], "value": [0.9, 0.5]})
    same = m.with_coefficients({"b_cbd": 0.5, "logsum.tour_mode.asc[low/train]": 0.9})
    assert m.with_coefficients(table).logsums().equals(same.logsums())


@pytest.fixture(scope="module")
def city():
    """The city stopped before households that move choose a zone."""
    cg = choicegraph.open(CITY, options={"households": 150, "firms": 60})
    cg.run_until("residential_location")
    return cg


def test_a_choice_among_entities_gives_what_the_run_logged():
    cg = choicegraph.open(CITY, options={"households": 150, "firms": 60})
    cg.run_until("residential_location")
    m = cg.model("residential_location")
    assert m.entity is not None and not m._streamed
    got = m.probabilities()
    assert np.allclose(got.group_by("key").agg(pl.col("prob").sum())["prob"], 1.0)
    firms = choicegraph.open(CITY, options={"households": 150, "firms": 60})
    firms.run_until("firm_location")
    f = firms.model("firm_location")  # shadow prices holding demand to the floorspace
    P = f.probabilities()
    firms.run_until("household_move")
    logged = firms.log.choices("firm_location")
    both = P.join(logged, left_on=["key", "alternative"], right_on=["key", "option"])
    assert both.height == logged.height and logged.height > 0
    assert np.allclose(both["prob"], both["prob_right"], rtol=0, atol=1e-9)
    ls = f.logsums().join(logged, on="key")
    assert np.allclose(ls["logsum"], ls["logsum_right"], rtol=0, atol=1e-9)


def test_shadow_prices_among_entities_are_found_as_a_run_finds_them():
    """With dwellings short in the popular zones the balance bites, and the call sees the same prices."""
    cg = choicegraph.open(CITY, options={"households": 400, "firms": 60})
    cg.run_until("residential_location")
    zones = cg.view("zones").select("zone_id")
    movers = cg.model("residential_location").choosers.height
    tight = zones.with_columns(vacant_dwellings=pl.lit(np.ceil(movers / zones.height * 1.3)))
    cg._extra["zones"] = tight  # the column the python step wrote, tighter
    m = cg.model("residential_location")
    demand = lambda c: c.shares(weight=None).join(tight, left_on="alternative", right_on="zone_id")  # noqa: E731
    free = ModelCall(m.project, m.package, m.step, m.spec, m.compiled, replace(m.entity, shadow_pricing=None))
    assert (demand(free)["weight"] > demand(free)["vacant_dwellings"] * 1.01).any()  # without it, a zone is over
    held = demand(m)
    assert (held["weight"] <= held["vacant_dwellings"] * 1.01 + 1e-9).all()  # with it, none is
    P = m.probabilities()
    cg.finish()  # the rest of the run: residential_location is its last model
    logged = cg.log.choices("residential_location")
    both = P.join(logged, left_on=["key", "alternative"], right_on=["key", "option"])
    assert both.height == logged.height > 0
    assert np.allclose(both["prob"], both["prob_right"], rtol=0, atol=1e-9)


def test_a_choice_among_entities_changes_by_coefficient_and_has_no_sample(city):
    m = city.model("residential_location")
    new = m.with_coefficients({"access": 1.5})
    assert not np.allclose(m.probabilities()["prob"], new.probabilities()["prob"])
    with pytest.raises(SpecError, match="destination model"):
        city.model("residential_location", sample="all")


def test_the_sample_models_coefficients_change_what_is_drawn(tmp_path):
    sampled = DEST.replace("logsums:", "sample: {size: 3, spec: dest_sample.yaml}\nlogsums:")
    sample = "model: dest_sample\nunit: tours\nalternatives: [zone]\nalternatives_from: zones\n"
    sample += "utilities:\n  - p.b_cbd * dest.is_cbd\ncoefficients: tour_destination.csv\n"
    proj = project(tmp_path, sampled)
    (proj / "packages" / "travel" / "models" / "dest_sample.yaml").write_text(sample)
    y = proj / "project.yaml"
    y.write_text(y.read_text() + "\nmethod: monte_carlo\n")  # a sample of three draws (eet takes a Poisson sample)
    cg = choicegraph.open(proj, options={"households": 60})
    cg.run_until("tour_destination")
    run = cg.model("tour_destination", sample="run")
    assert run.coefficients(of="sample")["name"].to_list() == ["b_ls", "b_cbd"]
    new = run.with_coefficients({"sample.b_cbd": 6.0})
    assert new.coefficients()["value"].to_list() == run.coefficients()["value"].to_list()  # its own are unchanged
    assert not new.utilities()["alternative"].equals(run.utilities()["alternative"])  # other zones are drawn
