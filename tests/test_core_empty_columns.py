"""Columns and tables with nothing in them yet, as tiny samples leave them."""

import polars as pl

import choicegraph

ENTITIES = """
entities:
  persons: {key: person_id, attrs: [kind]}
  tours: {key: tour_id, attrs: [category]}
"""

MODEL = """
model: {name}
unit: {unit}
filter: chooser.{column} {op} 'joint'
alternatives: [go, stay]
utilities:
  go: [p.asc]
  stay: [p.asc]
coefficients: coef.csv
"""

# nobody's kind is known, and no tours are ever added
DATA = """
import polars as pl

def build(world, year, **_):
    world.add("persons", pl.DataFrame({"person_id": [1, 2], "kind": [None, None]}), year)
"""

MODELS = {
    "unknown_is_not_joint": ("persons", "kind", "!="),
    "unknown_is_joint": ("persons", "kind", "=="),
    "joint_tours": ("tours", "category", "=="),
}


def test_filters_compare_text_with_columns_that_have_no_values(tmp_path):
    pkg = tmp_path / "packages" / "travel"
    (pkg / "models").mkdir(parents=True)
    (tmp_path / "project.yaml").write_text(
        "packages: [travel]\nbase_year: 2025\ndata: data.py:build\nrun: {base: [travel]}\n"
    )
    (tmp_path / "data.py").write_text(DATA)
    (pkg / "entities.yaml").write_text(ENTITIES)
    # joint_tours writes its (no) choices back to the category column of the table never added to
    columns = {name: "category" if unit == "tours" else name for name, (unit, _, _) in MODELS.items()}
    steps = "".join(f"  - model: models/{name}.yaml\n    as: {column}\n" for name, column in columns.items())
    (pkg / "package.yaml").write_text("package: travel\nsteps:\n" + steps)
    for name, (unit, column, op) in MODELS.items():
        (pkg / "models" / f"{name}.yaml").write_text(MODEL.format(name=name, unit=unit, column=column, op=op))
    (pkg / "models" / "coef.csv").write_text("name,value\nasc,0\n")

    cg = choicegraph.open(tmp_path)
    cg.simulate()
    drawn = dict(cg.log.frame.group_by("model").agg(pl.len()).iter_rows())
    assert drawn == {"unknown_is_not_joint": 2}
