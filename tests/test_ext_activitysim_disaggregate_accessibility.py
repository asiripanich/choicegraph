"""Disaggregate accessibility: a made-up population in each origin zone, its location
logsums, and their mean onto the project's households (ActivitySim's
initialize_proto_population, compute_disaggregate_accessibility and the merge)."""

import itertools

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.core.check.graph import describe
from choicegraph.core.status import status
from choicegraph.core.steps.block_processes import Team
from choicegraph.errors import SpecError
from choicegraph.extensions.activitysim import disaggregate_accessibility
from projects import write_project

DIST = np.array([[1.0, 2.0, 4.0], [2.0, 1.0, 3.0], [4.0, 3.0, 1.0]])
JOBS = np.array([10.0, 20.0, 40.0])
SHOPS = np.array([5.0, 1.0, 1.0])

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [jobs, shops, pop]}
  households:
    key: household_id
    attrs: [income, cars, work_access, shop_access, other_access]
    links: {home_zone: {to: zones}}
  persons:
    key: person_id
    attrs: [works]
    links: {household: {to: households, back: members}, workplace_zone_id: {to: zones}}
    derived: {home: household.home_zone, income: household.income}
  tours:
    key: tour_id
    attrs: [tour_type]
    links: {person: {to: persons}}
    derived: {home: person.home}
"""

WORK = """
model: work_place
unit: persons
filter: chooser.works == 1
alternatives_from: zones
od: {orig: chooser.home, period: MD}
alternatives: [zone]
utilities:
  - log(dest.jobs)
  - p.b_dist * od.DIST
  - p.b_inc * chooser.income * od.DIST
coefficients: coef.csv
sample: {size: 2, spec: work_sample.yaml}
"""

WORK_SAMPLE = """
model: work_sample
unit: persons
alternatives_from: zones
od: {orig: chooser.home, period: MD}
alternatives: [zone]
utilities:
  - log(dest.jobs)
  - p.b_dist * od.DIST
coefficients: coef.csv
"""

SHOP = """
model: shop_place
unit: tours
alternatives_from: zones
od: {orig: chooser.home, period: MD}
alternatives: [zone]
utilities:
  - log(dest.shops)
  - p.b_dist * od.DIST
coefficients: coef.csv
"""

DATA = """
import itertools

import numpy as np
import polars as pl
from choicegraph.data import Skims

def build(world, **_):
    d = np.array({dist})
    world.use_skims(Skims([11, 12, 13], {{("DIST", "MD"): d}}), "zones")
    world.add("zones", pl.DataFrame({{"zone_id": [11, 12, 13], "jobs": {jobs}, "shops": {shops}, "pop": {pop}}}))
    hh = pl.DataFrame({{"household_id": [1, 2, 3, 4], "income": [1, 1, 2, 1], "cars": [0, 1, 0, 3]}})
    hh = hh.with_columns(work_access=pl.lit(None), shop_access=pl.lit(None), other_access=pl.lit(None))
    world.add("households", hh)
    world.link("households.home_zone", [1, 2, 3, 4], [11, 12, 13, 11])
"""

# made-up households: one worker on their own (income 1), and a worker with a partner
# who does not work (income 2); both without a car, and one more with a car
TEMPLATES = {
    "households": "household_id,income,cars\n1,1,0\n2,2,0\n3,1,1\n",
    "persons": "person_id,household,works\n1,1,1\n2,2,1\n3,2,0\n4,3,1\n",
    "tours": "tour_id,person,tour_type\n1,1,shopping\n2,3,shopping\n3,4,other\n",
}

STEP = """\
  - use: activitysim.disaggregate_accessibility
    with:
      templates: {{households: models/hh.csv, persons: models/per.csv, tours: models/tours.csv}}
      origins: {{link: households.home_zone, size: {size}, weight: pop}}
      destinations: 0
      columns:
        work_access: {{step: work_place}}
        shop_access: {{step: shop_place, where: {{tour_type: shopping}}}}
        other_access: {{step: shop_place, where: {{cars: 1}}}}   # a column of the household
      merge_on: [cars]
      nearest: {{skim: DIST, period: MD}}
  - model: models/work_place.yaml
    link: workplace_zone_id
  - model: models/shop_place.yaml
"""


def make(tmp_path, size=0, pop=(1, 1, 1), step=STEP, templates=TEMPLATES):
    data = DATA.format(dist=DIST.tolist(), jobs=JOBS.tolist(), shops=SHOPS.tolist(), pop=list(pop))
    models = {
        "work_place.yaml": WORK,
        "work_sample.yaml": WORK_SAMPLE,
        "shop_place.yaml": SHOP,
        "coef.csv": "name,value\nb_dist,-0.5\nb_inc,0.2\n",
        "hh.csv": templates["households"],
        "per.csv": templates["persons"],
        "tours.csv": templates["tours"],
    }
    return write_project(tmp_path, data, ENTITIES, step.format(size=size), models, package="activitysim")


def logsum(utility) -> np.ndarray:
    return np.log(np.exp(utility).sum(axis=1))


def work(income) -> np.ndarray:  # each origin zone's work logsum
    return logsum(np.log(JOBS) - 0.5 * DIST + 0.2 * income * DIST)


def shop() -> np.ndarray:
    return logsum(np.log(SHOPS) - 0.5 * DIST)


def run_step(tmp_path, **kw):
    cg = choicegraph.open(make(tmp_path, **kw))
    pkg = cg.declarations.packages["activitysim"]
    step = pkg.steps[0]
    disaggregate_accessibility.accessibility(choicegraph.core.steps.step_context.StepContext(cg, pkg, step, "micro"))
    return cg, cg.view("households").sort("household_id")


def test_each_household_takes_the_mean_over_the_made_up_persons_of_its_zone(tmp_path):
    cg, hh = run_step(tmp_path)
    w1, w2, s = work(1), work(2), shop()
    # carless group: made-up households 1 (one person) and 2 (two persons), so 1:2
    carless = (w1 + 2 * w2) / 3
    assert hh["work_access"].to_list() == pytest.approx([carless[0], w1[1], carless[2], None], nan_ok=True)
    assert hh["shop_access"][0] == pytest.approx(s[0])  # both carless households shop from zone 11
    other = hh["other_access"].to_list()
    assert other[0] is None and other[2] is None  # only the household with a car has one
    assert other[1] == pytest.approx(s[1])
    assert hh["work_access"][3] is None  # no made-up household has 3 cars
    assert not cg.log.frame.height  # nothing was chosen or logged


class InTurn(Team):
    """The processes of a shared phase, one after another in this one: it keeps the size of each one's share."""

    size = 2

    def shares(self, what, rows, fn):
        cuts = [rows * k // self.size for k in range(self.size + 1)]
        self.took = [b - a for a, b in itertools.pairwise(cuts)]
        return [fn(slice(a, b)) for a, b in itertools.pairwise(cuts)]


def test_processes_that_take_a_share_of_the_origins_each_give_the_same(tmp_path, monkeypatch):
    """Drawn samples too, since a made-up tour has the key that it has among them all."""
    step = STEP.replace("destinations: 0", "destinations: 2").replace("step: shop_place", "step: work_place")
    step = step.replace("tour_type: shopping", "cars: 0")
    alone = run_step(tmp_path / "alone", step=step, pop=(1, 0, 1))[1]
    team = InTurn()
    monkeypatch.setattr(choicegraph.core.steps.step_context.StepContext, "team", team)
    monkeypatch.setattr(disaggregate_accessibility, "CELLS", 3)
    shared = run_step(tmp_path / "shared", step=step, pop=(1, 0, 1))[1]
    assert team.took == [1, 1] and shared["work_access"].is_not_null().to_list() == [True, True, True, False]
    assert shared.equals(alone)
    team.size = 4  # more than there are origins: each works out all
    team.took = None
    assert run_step(tmp_path / "more", step=step, pop=(1, 0, 1))[1].equals(alone) and team.took is None


@pytest.mark.parametrize("cars", ["1", "1.0"])
def test_where_finds_a_code_in_a_column_of_floats(tmp_path, cars):
    floats = "household_id,income,cars\n1,1,0.0\n2,2,0.0\n3,1,1.0\n"
    step = STEP.replace("{{cars: 1}}", f"{{{{cars: {cars}}}}}")
    _, hh = run_step(tmp_path, step=step, templates={**TEMPLATES, "households": floats})
    assert hh["other_access"].to_list() == [None, pytest.approx(shop()[1]), None, None]


def test_origins_skip_zones_without_weight_and_the_rest_take_the_nearest(tmp_path):
    _, hh = run_step(tmp_path, pop=(0, 0, 5))  # only zone 13 is an origin
    w1, w2 = work(1), work(2)
    carless13 = (w1[2] + 2 * w2[2]) / 3
    assert hh["work_access"].to_list()[:3] == pytest.approx([carless13, w1[2], carless13])


def test_origin_sample_draws_size_zones_by_weight(tmp_path):
    cg, _ = run_step(tmp_path, size=2, pop=(0, 3, 5))  # two zones with weight: both, whatever the draw
    pkg = cg.declarations.packages["activitysim"]
    ctx = choicegraph.core.steps.step_context.StepContext(cg, pkg, pkg.steps[0], "micro")
    dis = pkg.module("disaggregate_accessibility")
    zones = cg.view("zones")
    assert dis._origins(ctx, zones, "zone_id", {"size": 2, "weight": "pop"}, "x").tolist() == [12, 13]
    drawn = dis._origins(ctx, zones, "zone_id", {"size": 1, "weight": "pop"}, "x")
    assert drawn.tolist() in ([12], [13])
    assert dis._origins(ctx, zones, "zone_id", {"size": 2}, "x").tolist() in ([11, 12], [11, 13], [12, 13])


def test_an_edit_to_a_column_that_only_a_named_steps_model_reads_makes_the_step_stale(tmp_path):
    proj = make(tmp_path / "proj")
    entities, spec = (proj / "packages" / "activitysim" / f for f in ("entities.yaml", "models/work_place.yaml"))
    entities.write_text(entities.read_text().replace("household.income}", "household.income, pull: 2 * income}"))
    spec.write_text(spec.read_text().replace("chooser.income", "chooser.pull"))
    cg = choicegraph.open(proj)
    cg.simulate()
    cg.save(tmp_path / "run")
    assert status(tmp_path / "run", proj).stale == []
    entities.write_text(entities.read_text().replace("2 * income", "3 * income"))
    why = {s.step: s.reason for s in status(tmp_path / "run", proj).stale}
    assert why == dict.fromkeys(("disaggregate_accessibility", "work_place"), "declarations changed: persons")


def test_an_edit_to_the_coefficients_of_a_named_steps_model_makes_the_step_stale(tmp_path):
    """The step runs before work_place and shop_place do, with their models."""
    proj = make(tmp_path / "proj")
    models = proj / "packages" / "activitysim" / "models"
    models.joinpath("shop_place.csv").write_text(models.joinpath("coef.csv").read_text())
    shop = models / "shop_place.yaml"
    shop.write_text(shop.read_text().replace("coef.csv", "shop_place.csv"))
    cg = choicegraph.open(proj)
    cg.run_until("work_place", save=tmp_path / "ck")
    models.joinpath("shop_place.csv").write_text("name,index,value\nb_dist,,-0.7\n")
    why = {s.step: s.reason for s in status(tmp_path / "ck", proj).stale}
    assert why["disaggregate_accessibility"] == "coefficients changed: shop_place.csv"
    with pytest.raises(SpecError, match="shop_place.csv changed, read by activitysim.disaggregate_accessibility"):
        choicegraph.resume(tmp_path / "ck")


def test_a_destination_call_computes_the_sample_or_every_zone(tmp_path):
    cg = choicegraph.open(make(tmp_path))
    cg.world.add("persons", pl.DataFrame({"person_id": [1, 2], "works": [1, 0]}))
    cg.world.link("persons.household", [1, 2], [1, 1])
    every = cg.model("work_place", sample="all")
    full = every.logsums()
    assert full["key"].to_list() == [1]  # the filter keeps the worker
    assert full["logsum"][0] == pytest.approx(work(1)[0])
    probs = every.probabilities()
    assert probs["prob"].sum() == pytest.approx(1.0) and probs["alternative"].n_unique() > 2  # all zones
    drawn = cg.model("work_place", sample=2)  # two draws, with the sampling correction
    sampled = drawn.logsums()["logsum"][0]
    assert sampled != pytest.approx(full["logsum"][0])
    assert drawn.probabilities()["prob"].sum() == pytest.approx(1.0)
    assert drawn.utilities().height == 2 and drawn.shares().height <= 2  # two draws, one chooser
    own = cg.model("work_place", sample="run")  # the spec's own size: 2
    assert own.logsums()["logsum"][0] == pytest.approx(sampled)
    with pytest.raises(SpecError, match="needs the spec's sample"):
        cg.model("shop_place", sample=3)


def test_a_where_that_nothing_meets_is_said(tmp_path):
    step = STEP.replace("tour_type: shopping", "tour_type: shoping")
    with pytest.warns(UserWarning, match="shop_access: where: none of the tours .* has tour_type shoping"):
        _, households = run_step(tmp_path, step=step)
    assert households["shop_access"].null_count() == households.height


def test_check_names_the_step_that_is_not_there(tmp_path):
    step = STEP.replace("step: shop_place,", "step: nowhere,", 1)
    problems = describe(make(tmp_path, step=step)).problems
    assert any("columns: shop_access: step 'nowhere' is not a model step of the project" in p for p in problems)


@pytest.mark.parametrize(
    ("change", "match"),
    [
        (lambda s, t: (s.replace("other_access", "other"), t), "must declare"),
        (lambda s, t: (s.replace("step: shop_place,", "step: nowhere,"), t), "not a model step"),
        (lambda s, t: (s.replace("merge_on: [cars]", "merge_on: [bikes]"), t), "no columns"),
        (lambda s, t: (s.replace("nearest: {{skim: DIST, period: MD}}", "nearest: {{}}"), t), "names the skim"),
        (lambda s, t: (s.replace("link: households.home_zone", "link: home"), t), "names a link"),
        (lambda s, t: (s, {**t, "persons": t["persons"].replace("works", "hours")}), "does not declare"),
        (lambda s, t: (s, {**t, "tours": t["tours"].replace("1,1,shop", "1,9,shop")}), "has no template for"),
        (lambda s, t: (s, {**t, "households": t["households"] + "1,1,0\n"}), "repeats keys"),
    ],
)
def test_errors_name_the_setting(tmp_path, change, match):
    step, templates = change(STEP, TEMPLATES)
    with pytest.raises(SpecError, match=match):
        run_step(tmp_path, step=step, templates=templates)


def test_python_steps_take_with_but_not_kind(tmp_path):
    from choicegraph.core.steps.package_files import load_package

    pkg = tmp_path / "p"
    pkg.mkdir()
    (pkg / "package.yaml").write_text(
        "package: p\nsteps:\n  - python: m.f\n    reads: []\n    writes: []\n    with: {a: 1}\n"
    )
    assert load_package(pkg).steps[0].options["with"] == {"a": 1}
    (pkg / "package.yaml").write_text(
        "package: p\nsteps:\n  - python: m.f\n    reads: []\n    writes: []\n    kind: x\n"
    )
    with pytest.raises(SpecError, match="kind: is for model steps"):
        load_package(pkg)


def test_a_column_of_a_step_that_chooses_for_none_of_the_template_is_said(tmp_path):
    root = make(tmp_path)
    spec = root / "packages" / "activitysim" / "models" / "work_place.yaml"
    spec.write_text(spec.read_text().replace("chooser.works == 1", "chooser.works == 9"))
    with pytest.warns(UserWarning, match="work_access: work_place chooses for none of the persons of the templates"):
        choicegraph.open(root).simulate()
