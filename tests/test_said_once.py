"""What a model's file need not say: its name and its CSV, which are its own; the one alternative that stands for every row
of a table; and the spec of its sample, which is the model's own without its logsums."""

from pathlib import Path

import numpy as np
import pytest
import yaml

import choicegraph
from choicegraph import SpecError
from choicegraph._yaml import with_names
from choicegraph.core.check.graph import describe
from choicegraph.core.choices.models import load_model, specs_of
from choicegraph.core.settings import coefficient_rows
from choicegraph.core.settings.project_settings import ProjectDecl
from choicegraph.engine import SAMPLE_KEY, compile_model
from choicegraph.random_draws import RandomStreams
from choicegraph.spec import own_sample, parse_spec
from choicegraph.spec_files import load_sample_spec, load_spec
from citydata import PACKAGES, copy_city
from projects import write_project
from toy_data import build_context
from toy_models import PLACE, PLACE_OD, mode_model, place_sampler

NAMES = ("model", "coefficients")


@pytest.fixture(scope="module")
def ctx():
    return build_context(n_tours=500)


# ---------------------------------------------------------------- a model's name and its CSV
def test_a_project_whose_specs_do_not_say_their_names_makes_the_same_choices(tmp_path):
    said, unsaid = (copy_city(tmp_path / name, *PACKAGES) for name in ("said", "unsaid"))
    changed = 0
    for spec in unsaid.rglob("models/*.yaml"):
        lines = spec.read_text().splitlines(keepends=True)
        kept = [line for line in lines if not line.startswith(tuple(f"{name}: " for name in NAMES))]
        changed += len(lines) - len(kept)
        spec.write_text("".join(kept))
    assert changed == 2 * 5 and describe(unsaid).problems == describe(said).problems == []
    logs = []
    for root in (said, unsaid):
        project = choicegraph.open(root)
        project.simulate()
        logs.append(project.log.frame)
    assert logs[0].height > 0 and logs[0].equals(logs[1])


UTILITIES = ["p.asc[alt]", "p.b_cost * cost"]


@pytest.mark.parametrize(
    "raw, added",
    [
        ({"unit": "tours", "utilities": UTILITIES}, {"model": "walk", "coefficients": "walk.csv"}),
        ({"unit": "tours", "utilities": UTILITIES, "coefficients": "all.csv"}, {"model": "walk"}),
        ({"unit": "tours", "utilities": UTILITIES, "model": "bike"}, {"coefficients": "walk.csv"}),
        ({"unit": "tours", "utilities": ["alt.size", 0]}, {"model": "walk"}),  # no coefficient, so no CSV is asked for
        ({"unit": "tours", "utilities": [0], "nests": {"a": ["x"]}}, {"model": "walk", "coefficients": "walk.csv"}),
        ({"unit": "trips", "probabilities": {"table": "t.csv", "match": ["ptype"]}}, {"model": "walk"}),
        ({"chooser": "firms", "utility": ["p.b * price"]}, {"model": "walk", "coefficients": "walk.csv"}),
        ({"type": "ext.joint", "interactions": [{"coef": "b"}]}, {"model": "walk", "coefficients": "walk.csv"}),
        ({"with": {"at": "p.b"}, "unit": "tours", "utilities": [0]}, {"model": "walk"}),  # with: is the step's
        ({"use": "accessibility", "with": {"n": 1}}, {}),  # a step's settings alone
        ({"summaries": {"unit": {"by": "p.b"}}}, {}),  # another kind of file
    ],
)
def test_a_spec_has_its_files_names_and_no_other_file_does(raw, added):
    assert with_names(raw, Path("models/walk.yaml")) == raw | added


def test_the_same_text_under_two_names_is_two_models(tmp_path):
    for name in ("walk", "bike"):
        (tmp_path / f"{name}.yaml").write_text("unit: tours\nalternatives: [a, b]\nutilities:\n  - p.asc[alt]\n")
    models = [load_spec(tmp_path / f"{name}.yaml") for name in ("walk", "bike")]
    assert [(m.name, Path(m.coefficients).name) for m in models] == [("walk", "walk.csv"), ("bike", "bike.csv")]


def test_a_coefficients_file_that_is_not_there_says_what_it_would_hold(tmp_path):
    root = copy_city(tmp_path / "city")
    models = root / "packages/travel/models"
    (models / "tour_mode.csv").unlink()
    (problem,) = [p for p in describe(root).problems if "not found" in p]
    assert "tour_mode.csv not found; it holds the values of p.asc, p.b_bike_dist, p.b_cost and " in problem


# ---------------------------------------------------------------- the rows of a table
ZONES = {"model": "place", "unit": "tours", "od": PLACE_OD, "alternatives_from": "zones", "utilities": PLACE}


def test_the_rows_of_a_table_need_no_name_and_one_condition_is_for_them_all(ctx):
    long = parse_spec({**ZONES, "alternatives": ["zone"], "availability": {"zone": "dest.jobs > 4000"}})
    short = parse_spec({**ZONES, "availability": "dest.jobs > 4000"})
    probabilities = [compile_model(m, {"b_dist": -0.3}).bind(ctx).probabilities() for m in (long, short)]
    assert (probabilities[0] == 0).any() and np.array_equal(*probabilities)
    with pytest.raises(SpecError, match="alternatives must be a list of names"):  # its rows have no name of their own
        parse_spec({**ZONES, "alternatives_from": {"grid": {"start": "5..6"}}, "utilities": [0]})


def test_one_condition_for_every_alternative_is_the_same_as_one_for_each():
    raw = {"model": "m", "unit": "tours", "alternatives": ["a", "b"], "sets": {"both": ["a", "b"]}, "utilities": [0]}
    for rules in ("hh.cars > 0", {"a": "hh.cars > 0", "b": "hh.cars > 0"}, {"for alt in both": "hh.cars > 0"}):
        assert [a.available.source for a in parse_spec({**raw, "availability": rules}).alternatives] == [
            "hh.cars > 0"
        ] * 2


# ---------------------------------------------------------------- the spec of a sample
LOGSUM = "p.theta * logsum.mode"
COEFFICIENTS = {"b_dist": -0.3, "theta": 0.6, "calib_near": 9.0, "calib_far": -9.0}


def sampled(utilities, **sample) -> dict:
    return {**ZONES, "utilities": utilities, "logsums": {"mode": "mode.yaml"}, "sample": {"size": 3, **sample}}


def draws(ctx, raw, sampler=None):
    spec = parse_spec(raw)
    sampler = sampler or compile_model(own_sample(spec), COEFFICIENTS)
    model = compile_model(spec, COEFFICIENTS, {"mode": mode_model(), SAMPLE_KEY: sampler})
    bound = model.bind(ctx, draws=RandomStreams(5).step("s"))
    return bound.drawn, bound.picks, bound.probabilities()


@pytest.mark.parametrize(
    "more, sample",
    [
        (["p.calib_near * (od.dist < 2)", "p.calib_far * (od.dist > 9)"], {"leave_out": ["calib_*"]}),
        (["p.calib_near * (od.dist < 2)"], {"leave_out": "calib_near"}),
    ],
)
def test_a_sample_is_drawn_by_the_models_own_terms_without_its_logsum(ctx, more, sample):
    raw = sampled([*PLACE, LOGSUM, *more], **sample)
    for own, written in zip(draws(ctx, raw), draws(ctx, raw, place_sampler())):
        assert np.array_equal(own, written)


def test_a_term_reads_a_logsum_through_an_attribute_too():
    raw = sampled([*PLACE, "p.theta * access"]) | {"attributes": {"access": "logsum.mode / 2"}}
    assert own_sample(parse_spec(raw)).written == tuple(PLACE)


@pytest.mark.parametrize(
    "raw, says",
    [
        (
            sampled([*PLACE, LOGSUM, "p.calib_near * od.dist"], leave_out=["calib_neer"]),
            r"place.sample.leave_out: no term reads a coefficient 'calib_neer'; did you mean 'calib_near'\?",
        ),
        (
            sampled([LOGSUM]),
            r"place.sample: no term is left to draw it with; give it a model of its own, e.g. sample: ",
        ),
        (
            sampled([*PLACE, LOGSUM]) | {"availability": "logsum.mode > -9"},
            "availability: reads logsum.mode, and a sample is drawn without it; give it a model of its own",
        ),
    ],
)
def test_a_sample_that_the_model_cannot_draw_itself_says_why(raw, says):
    with pytest.raises(SpecError, match=says):
        own_sample(parse_spec(raw))


@pytest.mark.parametrize(
    "sample, says",
    [
        ({}, r"expected size:, e.g. sample: \{size: 30\}"),
        ({"size": 3, "leave_out": 3}, r"leave_out: expected names of coefficients, e.g. \[calib_\*\]; got 3"),
        (
            {"size": 3, "spec": "s.yaml", "leave_out": ["b_dist"]},
            "leave_out: is for a sample by the model's own utility; s.yaml has a utility of its own",
        ),
        ({"size": 3, "leaveout": ["b_dist"]}, "expected size:.*leave_out, spec"),
    ],
)
def test_a_block_that_is_not_a_sample_is_refused(sample, says):
    with pytest.raises(SpecError, match=says):
        parse_spec({**ZONES, "sample": sample})


DATA = """
import polars as pl

def build(world, **_):
    world.add('zones', pl.DataFrame({'zone_id': [1, 2, 3, 4, 5], 'jobs': [1.0, 2.0, 3.0, 4.0, 5.0]}))
    world.add('persons', pl.DataFrame({'person_id': list(range(1, 401)), 'age': [20, 60] * 200}))
"""
ENTITIES = (
    "entities:\n  zones: {key: zone_id, attrs: [jobs]}\n"
    "  persons: {key: person_id, attrs: [age], links: {work_zone: {to: zones}}}\n"
)
WAY = "unit: persons\nalternatives: [walk, car]\nutilities:\n  - p.asc[alt]\n  - p.far[alt] * dest.jobs\nod: {dest: chooser.work}\n"
PLACE_YAML = """
unit: persons
alternatives_from: zones
logsums: {way: way.yaml}
prepare: {derived: {work: 0}}
filter: chooser.age < 50
utilities:
  - p.size * log(dest.jobs)
  - p.ease * logsum.way
availability: dest.jobs > 1
"""


def test_a_project_draws_a_sample_by_the_spec_itself_and_may_change_it_apart(tmp_path):
    """The choices are those with the sample's own file, and check and graph say what the sample is drawn by. The numbers
    that draw it are the model's own, so a change of them has no other name."""
    ways = {"own": "sample: {size: 2}", "written": "sample: {size: 2, spec: place_sample.yaml}"}
    chosen, said = {}, {}
    for name, sample in ways.items():
        models = {
            "way.yaml": WAY,
            "way.csv": "name,index,value,walk,car\nasc,,,,0.5\nfar,,,,0.1\n",
            "place.yaml": PLACE_YAML + sample + "\n",
            "place.csv": "name,index,value\nsize,,1\nease,,0.3\n",
        }
        if name == "written":
            less = [
                line
                for line in PLACE_YAML.splitlines()
                if not line.startswith(("logsums", "prepare", "  - p.ease", "filter"))
            ]
            models["place_sample.yaml"] = "\n".join([*less, "coefficients: place.csv", ""])
        step = "  - {model: models/place.yaml, link: work_zone}\n"
        root = write_project(tmp_path / name, DATA, ENTITIES, step, models, project="method: monte_carlo\nseed: 3\n")
        graph = describe(root)
        assert graph.problems == []
        said[name] = [line for node in graph.nodes.values() for line in node.detail if line.startswith("draws ")]
        project = choicegraph.open(root)
        project.simulate()
        chosen[name] = project.log.frame["option"].to_list()
    assert said == {
        "own": ["draws 2 zones from its own utility without its logsums"],
        "written": ["draws 2 zones from place_sample.yaml"],
    }
    assert chosen["own"] == chosen["written"] and len(chosen["own"]) == 200
    assert set(chosen["own"]) == {2, 3, 4, 5}
    root = tmp_path / "own"
    own = {cell.shown for cell in coefficient_rows.cells(ProjectDecl.load(root).load_package("travel"), "place")}
    assert own == {"size", "ease", "logsum.way.asc[car]", "logsum.way.far[car]"}
    (root / "rows.csv").write_text("name,value\nsample.size,2\n")
    with (root / "project.yaml").open("a") as f:
        f.write("coefficients: {place: rows.csv}\n")
    (problem,) = describe(root).problems
    assert "coefficients.place: place draws its sample by its own coefficients: leave sample. out" in problem


def test_the_spec_a_sample_is_drawn_by_is_kept_with_its_models(tmp_path):
    """Compiled once for every step that reads the file, as the model is."""
    (tmp_path / "place.yaml").write_text(yaml.safe_dump(sampled([*PLACE, LOGSUM])))
    model = load_spec(tmp_path / "place.yaml")
    first, again = load_sample_spec(model), load_sample_spec(load_spec(tmp_path / "place.yaml"))
    assert first.name == "place_sample" and first._parsed == again._parsed != model._parsed
    assert specs_of(load_model(tmp_path / "place.yaml"))[0].sample.drawn_by == "its own utility without its logsums"


def test_check_names_a_spec_that_only_the_child_has_and_no_step_reads(tmp_path):
    """The starters once had a file for each sample: a copy of one in a project that extends a starter is read no more.
    So is a copy with a misspelt name. One that another file names is read, or may be."""
    copy_city(tmp_path / "city")
    child = tmp_path / "child"
    models = child / "packages/travel/models"
    models.mkdir(parents=True)
    (child / "project.yaml").write_text("name: child\nextends: ../city\n")
    spec = (tmp_path / "city/packages/travel/models/tour_mode.yaml").read_text()
    for name in ("tour_mode", "tour_mod", "tour_mode_sample", "tour_mode_young"):
        (models / f"{name}.yaml").write_text(spec.replace("model: tour_mode\n", ""))
    (models / "summaries.yaml").write_text("summaries: {}\n")
    (child / "runs/base/config/packages/travel/models").mkdir(parents=True)
    (child / "runs/base/config/packages/travel/models/tour_mode.yaml").write_text(
        "sample: {spec: tour_mode_sample.yaml}"
    )
    (child / "scenarios").mkdir()
    (child / "scenarios/young.yaml").write_text("steps: {tour_mode: {spec: models/tour_mode_young.yaml}}\n")
    notes = [n for n in describe(child).notes if "no step reads this spec" in n]
    assert [n.split(":")[0] for n in notes] == [
        f"packages/travel/models/{name}.yaml" for name in ("tour_mod", "tour_mode_sample")
    ]
    assert not [n for n in describe(tmp_path / "city").notes if "no step reads" in n]


def test_check_names_a_misspelt_csv_and_a_misspelt_package_folder_of_a_child(tmp_path):
    """Both were copies that changed nothing, with no word from check. What a settings file names is read, or may be."""
    copy_city(tmp_path / "city")
    child = tmp_path / "child"
    rows = (tmp_path / "city/packages/travel/models/tour_mode.csv").read_text()
    for file in ("travel/models/tour_mod.csv", "travel/tour_mode.csv", "travel/models/young.csv", "travel/zones.csv"):
        (child / "packages" / file).parent.mkdir(parents=True, exist_ok=True)
        (child / "packages" / file).write_text("name,area\nnorth,3\n" if "zones" in file else rows)
    spec = (tmp_path / "city/packages/travel/models/tour_mode.yaml").read_text()
    (child / "packages/travel/models/old").mkdir()
    (child / "packages/travel/models/old/tour_mode.yaml").write_text(spec.replace("tour_mode.csv", "old.csv"))
    for folder in ("travl", "travel_data", "lookups"):
        (child / "packages" / folder).mkdir()
        (child / "packages" / folder / "tour_mode.csv").write_text(rows)
    (child / "project.yaml").write_text("name: child\nextends: ../city\n# packages/travel_data\n")
    (child / "scenarios").mkdir()
    (child / "scenarios/young.yaml").write_text("steps: {tour_mode: {coefficients: models/young.csv}}\n")
    notes = [n for n in describe(child).notes if "change nothing" in n or "changes nothing" in n]
    assert [n.split(":")[0] for n in notes] == [
        "packages/travl",
        "packages/travel/models/old/tour_mode.yaml",
        "packages/travel/models/tour_mod.csv",
        "packages/travel/tour_mode.csv",
    ]
    assert "did you mean 'travel'?" in notes[0]
    assert "did you mean 'tour_mode.csv'?" in notes[2]
    assert "did you mean 'models/tour_mode.yaml'?" in notes[1] and "did you mean 'models/tour_mode.csv'?" in notes[3]
    assert not [n for n in describe(tmp_path / "city").notes if "change nothing" in n]
