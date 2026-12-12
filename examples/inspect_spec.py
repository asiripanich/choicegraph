"""Show what the parser made of a spec: terms, parameters, data needed, warnings.

    python inspect_spec.py specs_v2/user_draft.yaml
"""
import sys

from choicegraph import SpecError, load_spec


def main(path: str) -> int:
    try:
        m = load_spec(path)
    except SpecError as exc:
        print(f"does not load: {exc}")
        return 1
    print(f"{m.name}: format {m.format}, {m.kind}, {len(m.alternatives)} alternatives, unit {m.choosers}")
    for a in m.alternatives:
        print(f"\n  {a.name}" + (f"   (available if {a.available.source})" if a.available else ""))
        for t in a.terms:
            coef = t.coef or "(fixed at 1)"
            print(f"    {coef:<34} x  {t.expr.source}")
    for n in m.nests:
        print(f"\n  nest {n.name}: scale {n.scale}, members {list(n.members)}")
    products = [k for k in m.effective_keys() if any(c in k for c in "*/")]
    print(f"\n  effective coefficients: {len(m.effective)}, of which products of parameters: "
          + (", ".join(products) or "none"))
    print(f"  parameters for the coefficients file ({len(m.parameter_names())}): {sorted(m.parameter_names())}")
    print(f"  data the data layer must provide ({len(m.requires())}): {sorted(map(str, m.requires()))}")
    for note in m.notes:
        print(f"  warning: {note}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
