"""od and start_end: SANDAG's cross-border models, tour_od_choice (each tour's origin and
destination chosen together) and tour_scheduling_probabilistic (start and end drawn
from a table)."""

import numpy as np
import polars as pl
import pytest

import choicegraph
from choicegraph.errors import DataError, SpecError

ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [poe, bonus, x, size]}
  households:
    key: household_id
    links: {home_zone: {to: zones}}
  persons:
    key: person_id
    links: {household: {to: households}}
  tours:
    key: tour_id
    attrs: [tour_type, purpose_id, start, end, duration]
    links: {person: {to: persons}, origin: {to: zones}, destination: {to: zones}}
"""

ZONES = {
    "zone_id": [1, 2, 3, 4, 5, 6],
    "poe": [1, 1, 0, 0, 0, 0],
    "bonus": [0.0, 0.7, 0, 0, 0, 0],
    "x": [0.0, 4.0, 1.0, 2.0, 3.0, 5.0],
    "size": [0.0, 2.0, 5.0, 1.0, 3.0, 0.0],
}

# the origin's own pull, distance and the destination's size; a zone with no size is closed
OD = """
model: tour_od_choice
type: mnl
unit: tours
alternatives_from: zones
od: {orig: chooser.origin}
alternatives: [zone]
utilities:
  - orig.bonus
  - -0.6 * abs(orig.x - dest.x)
  - log(1 + dest.size)
availability:
  zone: dest.size > 0
"""

DATA = """
import polars as pl

def build(world, **_):
    world.add("zones", pl.DataFrame(ZONES))
    n = 3000
    world.add("households", pl.DataFrame({"household_id": list(range(1, n + 1))}))
    world.add("persons", pl.DataFrame({"person_id": list(range(1, n + 1))}))
    world.link("persons.household", list(range(1, n + 1)), list(range(1, n + 1)))
    # one tour per household, and household 1 has a second
    tours = list(range(1, n + 2))
    world.add("tours", pl.DataFrame({"tour_id": tours, "tour_type": ["work"] * (n + 1),
        "purpose_id": [t % 2 for t in tours], "start": [0] * (n + 1), "end": [0] * (n + 1),
        "duration": [0] * (n + 1)}))
    world.link("tours.person", tours, list(range(1, n + 1)) + [1])
"""

PROBS = "purpose_id,1_1,1_3,2_5,4_4\n0,0.5,0.5,0,0\n1,0.1,0,0.6,0.3\n"

SCHEDULE = """
model: tour_scheduling_probabilistic
unit: tours
probabilities: {table: probs.csv, match: [purpose_id]}
"""

STEPS = """
  - model: models/schedule.yaml
    kind: activitysim.start_end
  - model: models/od.yaml
    kind: activitysim.od
    with: {with_}
"""


def make(
    tmp_path, od=OD, with_="{origins: poe, home: home_zone}", probs=PROBS, seed=1, sample=None, sampler=OD, extra=""
):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(f"seed: {seed}\ndata: data.py:build\nrun: [travel]\n{extra}")
    (tmp_path / "data.py").write_text(f"ZONES = {ZONES!r}\n" + DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    if sample:
        od += f"sample: {{size: {sample}, spec: od_sample.yaml}}\n"
        (pkg / "models" / "od_sample.yaml").write_text(sampler.replace("tour_od_choice", "tour_od_choice_sample"))
    (pkg / "models" / "od.yaml").write_text(od)
    (pkg / "models" / "probs.csv").write_text(probs)
    (pkg / "models" / "schedule.yaml").write_text(SCHEDULE)
    (pkg / "package.yaml").write_text("package: travel\nsteps:" + STEPS.format(with_=with_))
    return tmp_path


def run(proj):
    cg = choicegraph.open(proj)
    cg.simulate()
    return cg, cg.view("tours").sort("tour_id")


def expected() -> dict[tuple[int, int], float]:
    z = ZONES
    U = {}
    for i, o in enumerate(z["zone_id"]):
        if not z["poe"][i]:
            continue
        for j, d in enumerate(z["zone_id"]):
            if z["size"][j] > 0:
                U[(o, d)] = z["bonus"][i] - 0.6 * abs(z["x"][i] - z["x"][j]) + np.log1p(z["size"][j])
    total = sum(np.exp(u) for u in U.values())
    return {k: float(np.exp(u) / total) for k, u in U.items()}


def shares(tours: pl.DataFrame) -> dict[tuple[int, int], float]:
    n = tours.height
    counts = tours.group_by("origin", "destination").len()
    return {(o, d): c / n for o, d, c in counts.iter_rows()}


def test_each_tour_chooses_among_all_origin_destination_pairs(tmp_path):
    cg, tours = run(make(tmp_path))
    exp, got = expected(), shares(tours)
    assert set(got) <= set(exp)  # only the ports of entry, only open zones
    n = tours.height
    chi2 = sum((got.get(k, 0) - p) ** 2 / p for k, p in exp.items()) * n
    assert chi2 < 30  # 7 degrees of freedom
    # logged as ActivitySim's od_id
    log = cg.log.view("tour_od_choice", name="od").sort("key")
    first = tours.row(0, named=True)
    assert log["od"][0] == f"{first['origin']}_{first['destination']}"
    # each household moves to its tour's origin; household 1's first tour decides
    hh = cg.view("households").sort("household_id")
    tour_of = dict(zip(tours["tour_id"].to_list(), tours["origin"].to_list()))
    assert hh["home_zone"][0] == tour_of[1]
    assert hh["home_zone"][1:].to_list() == [tour_of[t] for t in range(2, tours.height)]


def test_a_sample_of_pairs_is_drawn_from_every_origin_at_once(tmp_path):
    _, tours = run(make(tmp_path, sample=4))
    exp, got = expected(), shares(tours)
    assert set(got) <= set(exp)
    # sampled with the same utilities and corrected, the shares stay near the full logit
    assert sum(abs(got.get(k, 0) - p) for k, p in exp.items()) / 2 < 0.05


MODE = """
model: mode
unit: tours
od: {orig: chooser.origin, dest: chooser.destination}
prepare: {derived: {origin: 1, destination: 1}}
alternatives: [car]
utilities: [0.1 * dest.x]
availability:
  car: chooser.purpose_id == 0 or orig.bonus > 0
"""


@pytest.mark.parametrize("closed_by, sample", [("availability", None), ("availability", 4), ("mode", None)])
def test_a_tour_with_nothing_open_from_one_origin_takes_a_pair_of_another(tmp_path, closed_by, sample):
    # from zone 1, whose bonus is 0, a tour of purpose 1 can go nowhere: no zone is open to it, or no mode goes there
    if closed_by == "mode":
        od = OD.replace("  - orig.bonus\n", "  - orig.bonus\n  - logsum.mode\n") + "logsums: {mode: mode.yaml}\n"
    else:
        od = OD.replace("dest.size > 0", "dest.size > 0 and (chooser.purpose_id == 0 or orig.bonus > 0)")
    proj = make(tmp_path, od=od, sample=sample, sampler=od)
    (proj / "packages" / "travel" / "models" / "mode.yaml").write_text(MODE)
    _, tours = run(proj)
    one, zero = (tours.filter(pl.col("purpose_id") == k) for k in (1, 0))
    assert set(one["origin"]) == {2} and set(zero["origin"]) == {1, 2}
    if closed_by == "availability":
        exp = {k: p for k, p in expected().items() if k[0] == 2}
        got, total = shares(one), sum(exp.values())
        assert sum(abs(got.get(k, 0) - p / total) for k, p in exp.items()) / 2 < 0.06


@pytest.mark.parametrize("sample", [None, 4])
@pytest.mark.parametrize("method", ["eet", "monte_carlo"])
def test_a_tour_with_no_open_pair_from_any_origin_stops_the_run(tmp_path, sample, method):
    shut = OD.replace("dest.size > 0", "dest.size > 0 and chooser.tour_id != 7")
    od = shut if sample is None else OD.partition("availability:")[0]  # shut in the sample's spec alone
    with pytest.raises(DataError, match=r"1 tours have no available pair, e\.g\. \[7\]"):
        run(make(tmp_path, od=od, sample=sample, sampler=shut, extra=f"method: {method}\n"))


@pytest.mark.parametrize("method", ["eet", "monte_carlo"])
@pytest.mark.parametrize("sample", [None, 4])
def test_any_chunk_size_gives_the_same_pairs(tmp_path, method, sample):
    def pairs(name, chunk):
        root = make(tmp_path / name, sample=sample, extra=f"method: {method}\n")
        (root / "local.yaml").write_text(f"chunk_mb: {chunk}\n")
        cg, tours = run(root)
        log = cg.log.frame.filter(pl.col("model") == "tour_od_choice").sort("key")
        return tours.select("tour_id", "origin", "destination"), log.select("key", "option", "prob", "logsum")

    whole, small = pairs("whole", "null"), pairs("small", 0.02)  # 0.02 MB: many small chunks
    assert small[0].equals(whole[0]) and small[1].equals(whole[1])


def test_start_and_end_are_drawn_from_the_tours_row_of_the_table(tmp_path):
    _, tours = run(make(tmp_path))
    assert (tours["duration"] == tours["end"] - tours["start"]).all()
    zero = tours.filter(pl.col("purpose_id") == 0)
    one = tours.filter(pl.col("purpose_id") == 1)
    assert set(zip(zero["start"], zero["end"])) <= {(1, 1), (1, 3)}
    assert set(zip(one["start"], one["end"])) <= {(1, 1), (2, 5), (4, 4)}
    share = (one["start"] == 2).mean()
    assert abs(share - 0.6) < 0.04  # 1500 tours


def test_errors_name_what_is_wrong(tmp_path):
    with pytest.raises(SpecError, match="with: takes origins"):
        run(make(tmp_path / "a", with_="{home: home_zone}"))
    with pytest.raises(SpecError, match="'nope' is not a zones column"):
        run(make(tmp_path / "b", with_="{origins: nope}"))
    with pytest.raises(SpecError, match="must name a households link"):
        run(make(tmp_path / "c", with_="{origins: poe, home: nope}"))
    with pytest.raises(SpecError, match="from od: {orig: chooser.x}"):
        run(make(tmp_path / "d", od=OD.replace("od: {orig: chooser.origin}", "od: {orig: 1}")))
    with pytest.raises(SpecError, match="named <start>_<end>"):
        run(make(tmp_path / "e", probs=PROBS.replace("1_3", "late")))


def test_a_poisson_sample_is_refused(tmp_path):
    proj = make(tmp_path, sample=4)
    path = proj / "packages" / "travel" / "models" / "od.yaml"
    path.write_text(path.read_text().replace("spec: od_sample.yaml}", "spec: od_sample.yaml, method: poisson}"))
    with pytest.raises(SpecError, match="draws its origin and destination pairs with replacement"):
        run(proj)


def test_a_pair_is_keyed_by_its_two_zone_ids():
    from choicegraph.extensions.activitysim.od import _pair_keys

    o, d = np.array([1, 1, 2, 2, 4_000_000_000]), np.array([2, 3, 1, 3, 7])
    keys = _pair_keys(o, d, "m")
    assert len(set(keys.tolist())) == 5 and keys[0] == (1 << 32) + 2
    assert (_pair_keys(o[::-1], d[::-1], "m") == keys[::-1]).all()  # a pair's key ignores the others
    with pytest.raises(SpecError, match="between 0 and 2"):
        _pair_keys(np.array([-1]), np.array([2]), "m")
    with pytest.raises(SpecError, match="whole numbers"):
        _pair_keys(np.array(["a"]), np.array(["b"]), "m")
