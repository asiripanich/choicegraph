"""YAML vs Python specs: same parsed spec, same results."""
from pathlib import Path

import numpy as np

from choicegraph import compile_model, load_spec
from choicegraph.dsl import load_python_spec
from toy_data import build_context

HERE = Path(__file__).parent
ctx = build_context()

for name in ("tour_mode", "work_destination"):
    y = load_spec(HERE / f"specs/{name}.yaml")
    p = load_python_spec(HERE / f"specs_py/{name}.py")
    same_terms = [[t.source for t in a.terms] for a in y.alternatives] == \
                 [[t.source for t in a.terms] for a in p.alternatives]
    print(f"{name}: identical terms={same_terms}, identical requires={y.requires() == p.requires()}")

mode_y, mode_p = compile_model(load_spec(HERE / "specs/tour_mode.yaml")), \
    compile_model(load_python_spec(HERE / "specs_py/tour_mode.py"))
dest_y = compile_model(load_spec(HERE / "specs/work_destination.yaml"), submodels={"tour_mode": mode_y})
dest_p = compile_model(load_python_spec(HERE / "specs_py/work_destination.py"), submodels={"tour_mode": mode_p})

for label, a, b in (("tour_mode", mode_y, mode_p), ("work_destination", dest_y, dest_p)):
    diff = np.abs(a.bind(ctx).probabilities() - b.bind(ctx).probabilities()).max()
    print(f"{label}: max probability difference = {diff:.1e}")

sub = load_python_spec(HERE / "specs_py/pt_submodes.py")
print(f"pt_submodes: {len(sub.alternatives)} alternatives from one function: {sub.alternative_names}")
