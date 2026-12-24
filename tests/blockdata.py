"""Small projects for the tests of runs in blocks (tests/test_blocks.py, tests/test_budget.py): a workplace choice with
shadow prices, and the test city with a step that writes a file."""

from choicegraph.core.parallel.block_plan import Plan
from choicegraph.core.launch import RunRequest
from choicegraph.core.project import Project, load
from choicegraph.core.settings.project_decl import ProjectDecl
from choicegraph.core.parallel.processes import Job
from citydata import copy_city

# ------------------------------------------------------------------ a tiny project with shadow prices
ENTITIES = """
entities:
  zones: {key: zone_id, attrs: [jobs1, jobs2, pull]}
  households: {key: household_id}
  persons:
    key: person_id
    attrs: [seg]
    links:
      household: {to: households}
      workplace_zone_id: {to: zones}
"""

DATA = """
import polars as pl

def build(world, households=None, **_):
    world.add("zones", pl.DataFrame({"zone_id": [1, 2, 3, 4, 5],
        "jobs1": [100.0, 150.0, 200.0, 50.0, 100.0], "jobs2": [40.0, 60.0, 100.0, 150.0, 50.0],
        "pull": [0, 0, 0, 0, 1]}))
    n = 1000
    hh = pl.DataFrame({"household_id": list(range(1, n // 2 + 1))})
    hh = world.sample("households", hh, households)
    world.add("households", hh)
    persons = pl.DataFrame({"person_id": list(range(1, n + 1)), "seg": [1] * 600 + [2] * 400,
        "household_id": [(i + 1) // 2 for i in range(1, n + 1)]})
    persons = persons.filter(pl.col("household_id").is_in(hh["household_id"].implode()))
    world.add("persons", persons.drop("household_id"))
    world.link("persons.household", persons["person_id"], persons["household_id"])
"""

TARGET = "where(chooser.seg == 1, dest.jobs1, dest.jobs2)"
SPEC = f"""
model: workplace_location
unit: persons
alternatives_from: zones
coefficients: workplace_location.csv
sample: {{size: 4, spec: workplace_location_sample.yaml}}
shadow_pricing:
  segment: chooser.seg
  supply: {TARGET}
alternatives: [zone]
utilities:
  - log(1 + {TARGET})
  - p.pull * dest.pull
availability:
  zone: {TARGET} > 0
"""
SAMPLE = SPEC.split("sample:")[0] + "alternatives: [zone]" + SPEC.split("alternatives: [zone]")[1]
SAMPLE = SAMPLE.replace("model: workplace_location\n", "model: workplace_location_sample\n").replace(
    "shadow_pricing:\n  segment: chooser.seg\n  supply: " + TARGET + "\n", ""
)


def solved(spec, solve):
    """The spec with how its shadow prices are found, "method: ctramp, max_iterations: 8", in its shadow_pricing: block."""
    lines = "".join(f"  {line}\n" for line in solve.split(", "))
    return spec.replace("shadow_pricing:\n", "shadow_pricing:\n" + lines)


def shadow_project(tmp_path, method):
    pkg = tmp_path / "packages" / "work"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text("seed: 3\ndata: data.py:build\nrun: [work]\n")
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    (pkg / "models" / "workplace_location_sample.yaml").write_text(SAMPLE)
    (pkg / "models" / "workplace_location.csv").write_text("name,index,value\npull,,1.5\n")
    if method == "expected":  # the core's method, on a step of the core's
        step = "  - model: models/workplace_location.yaml\n    link: workplace_zone_id\n"
        solve = "method: expected"
    else:
        step = "  - use: activitysim.workplace_location\n    spec: models/workplace_location.yaml\n"
        solve = f"method: {method}, max_iterations: 8, target_threshold: 0"
    (pkg / "package.yaml").write_text(f"package: work\nsteps:\n{step}")
    (pkg / "models" / "workplace_location.yaml").write_text(solved(SPEC, solve))
    return tmp_path


def whole_run(project, out, **options):
    """The run of one process, saved to out."""
    cg = Project(ProjectDecl.load(project), run_dir=out, options=options)
    cg.log._stream_to(out / "state" / "log")
    cg.simulate()
    cg.save(out)
    return load(out)


CITY_STEPS = """package: travel
description: tours, their modes, matrices, and a step that writes a file
steps:
  - python: steps.make_tours
    description: one work tour per worker
    reads: [persons]
    writes: [tours]
  - model: models/tour_mode.yaml
    as: tour_mode
  - od_matrices:
      from: tours
      mode: tour_mode
      origin: home_zone
      destination: dest_zone
      period: period
      classes: supply.yaml#classes
  - python: steps.note
    description: writes the trips of all the households to a file
    reads: [od_matrices.demand]
    writes: []
"""

NOTE = '''

def note(step):
    """Writes what it was given: a file in the run folder, once."""
    demand = step.matrices("demand")
    step.project.run_dir.mkdir(parents=True, exist_ok=True)
    with open(step.project.run_dir / "note.txt", "a") as f:
        f.write(f"{demand.total()}\\n")
'''


def city_project(tmp_path):
    project = copy_city(tmp_path / "city")
    travel = project / "packages" / "travel"
    (travel / "package.yaml").write_text(CITY_STEPS)
    (travel / "supply.yaml").write_text(
        "classes:\n  car: {modes: [drive_alone, shared_ride], occupancy: {shared_ride: 2}}\n"
    )
    with (travel / "steps.py").open("a") as f:
        f.write(NOTE)
    with (travel / "models" / "summaries.yaml").open("a") as f:
        f.write("  mode_share: {from: tours, share_of: tour_mode}\n")
    return project


# ------------------------------------------------------------------ the processes of a run in blocks
def empty_job(folder, **given):
    """A job of no project, for work that asks for none."""
    return Job(RunRequest(project="p"), Plan(graph=None), folder, run_id="run", name="run", **given)
