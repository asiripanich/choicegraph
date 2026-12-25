"""A tiny project of the kind activitysim.generation: a frequency choice that makes tour rows."""

from projects import write_project

ALTS = "  mtf_alts: {key: row, attrs: [alt, work, school]}\n"  # the counts table

ENTITIES = (
    """
entities:
  persons: {key: person_id, attrs: [worker]}
  tours:   {key: tour_id, attrs: [tour_type, tour_category, tour_num, tour_count, tour_type_num, tour_type_count, label], links: {person: {to: persons}}}
"""
    + ALTS
)

SPEC = """
model: mandatory_tour_frequency
unit: persons
alternatives: [none, work1, work_and_school]
attributes:
  work1: {is_work1: 1}
  work_and_school: {is_work_and_school: 1}
utilities:
  - is_work1 * p.b_work * chooser.worker
  - is_work_and_school * p.b_both * chooser.worker
coefficients: coef.csv
files: {mtf_alts: counts.csv}
"""

COUNTS = "alt,work,school\nnone,0,0\nwork1,1,0\nwork_and_school,1,1\n"

WITH = (
    "{makes: tours, link: person, counts: mtf_alts, types: [work, school], "
    "columns: {type: tour_type, num: tour_num, count: tour_count, type_num: tour_type_num, "
    "type_count: tour_type_count}, set: {tour_category: mandatory}}"
)

DATA = """
import polars as pl

def build(world, **_):
    world.add("persons", pl.DataFrame({"person_id": [1, 2, 3, 4], "worker": [1, 1, 1, 0]}))
"""


def make(tmp_path, with_=WITH):
    steps = f"  - model: models/mtf.yaml\n    kind: activitysim.generation\n    with: {with_}\n"
    models = {
        "mtf.yaml": SPEC,
        "coef.csv": "name,index,value,note\nb_work,*,3.0,\nb_both,*,2.0,\n",
        "counts.csv": COUNTS,
    }
    return write_project(tmp_path, DATA, ENTITIES, steps, models, project="seed: 1\n")
