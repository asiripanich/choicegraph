"""Convert ActivitySim's school escorting configs into the three choicegraph specs.

    python benchmarks/activitysim/scripts/asim_school_escorting.py CONFIGS_DIR OUT_DIR [--source NAME]

CONFIGS_DIR holds school_escorting.yaml, its three specs and coefficient files and its
two preprocessors (prototype_mtc_extended's configs_extended/configs, or SANDAG ABM3's
configs/resident with --source "SANDAG ABM3"). OUT_DIR gets
school_escorting_{outbound,inbound,outbound_cond}.yaml and .csv.

Each stage's preprocessor becomes the spec's prepare: derived block (the outbound one
twice, since ActivitySim runs it for the outbound and outbound_cond stages):

- the participants are households links: chauf_id1 -> chauf1, child_id1 -> child1, so
  reindex(persons.age, df.chauf_id1) is chauf1.age;
- the first school or mandatory tour's start and end are persons columns of the project
  (school_tour_start, mandatory_tour1_end ...);
- skim_dict.lookup(o, d, ('SOV_TIME', 'AM')) is skim('SOV_TIME', 'AM', o, d); the fillna
  that gives the lookup a zone is dropped, since a missing zone already gives null and
  every lookup sits inside np.where(location > 0, ..., 0);
- an earlier stage's choice is the households link school_escorting_outbound / school_escorting_inbound, so
  df.chauf1_outbound is school_escorting_outbound.chauf1;
- child 1's school tour period times the minutes in it wraps around as an int8, as in
  ActivitySim (see _int8);
- a target assigned more than once gets one column per assignment (name_1, name_2, ...,
  the last keeps the name), and a leading underscore is dropped where no other target
  has that name.

Preprocessor formulas run in Polars, where a comparison with null is null; ActivitySim's
pandas gives False (NaN != x gives True). So each comparison that is not a where()'s
whole test is written where(a < b, True, False), and != as not where(a == b, ...).
Zone ids are the same on both sides (ActivitySim keeps the input zone ids here), so
"location > 0" stays as it is.

Specs: chauf % 2 == 1 (no % in specs) becomes the chauf values it picks out of 0..4,
coef_unavail rows become availability:, and an earlier stage's alternative columns
(bundle1_outbound ...) become prepare columns read through the link.
"""

from __future__ import annotations

import argparse
import ast
import re
from pathlib import Path

import polars as pl
import yaml

from choicegraph.extensions.activitysim.importer import spec as imp
from choicegraph.extensions.activitysim.importer.coefficients import Coefficients
from choicegraph.extensions.activitysim.importer.translator import Translator, call

STAGES = ("outbound", "inbound", "outbound_cond")
ALT_COLS = ["bundle1", "bundle2", "bundle3", "chauf1", "chauf2", "chauf3", "nbund1", "nbund2", "nbundles"]
ALT_COLS += ["nrs1", "npe1", "nrs2", "npe2"]
HOUSEHOLD = {"auto_ownership", "income", "num_workers"}  # households columns the specs read
LINKS = {f"chauf_id{i}": f"chauf{i}" for i in (1, 2)} | {f"child_id{i}": f"child{i}" for i in (1, 2, 3)}
TOUR_RE = re.compile(
    r"reindex\(tours\[\(tours\.(tour_type|tour_category) == '(school|mandatory)'\) & \(tours\.tour_num == (\d)\)\]"
    r"\.set_index\('person_id'\)\.(start|end), (df\.\w+)\)"
)
# choicegraph's addition to the inbound availability, which ActivitySim's configs lack: a chauffeur can't
# pure-escort a child whose school ends before the end of the child she ride-shares (see INBOUND_NOTE).
INBOUND_ESCORT_RULE = "".join(
    f" and not ((alt.chauf{i} == {ride} and alt.chauf{j} == {pure})"
    f" and chooser.pref_depart_time_school{j} < chooser.pref_depart_time_school{i})"
    for ride, pure in ((1, 2), (3, 4))
    for i in (1, 2, 3)
    for j in (1, 2, 3)
    if i != j
)
INBOUND_NOTE = [
    "choicegraph addition, not in ActivitySim's prototype_mtc_extended: the last 12 clauses of alt: keep a chauffeur's",
    "pure escort from ending before her ride share (same chauffeur, a child whose school ends earlier). The ride share",
    "stretches her work tour to the later school end, so the pure escort would sit inside it and non-mandatory",
    "scheduling would find no window for it (household 2612751 on full MTC). Strictly earlier: a pure escort that ends",
    "in the same hour as the ride share can still be the zero-length tour at that hour.",
]
FILLNA_RE = re.compile(r"\.fillna\(persons\[persons\.\w+ > 0\]\.\w+\.mode\(\)\[0\]\)")
SKIM_RE = re.compile(r"skim_dict\.lookup\(([^,]+), ([^,]+), \('(\w+)', '(\w+)'\)\)")
MOD_RE = re.compile(r"\b(?:df\.)?(chauf\d) % 2 == ([01])")


def _tour_column(m: re.Match) -> str:
    kind, n, end, who = m.group(2), m.group(3), m.group(4), m.group(5)
    if kind == "school" and n != "1":
        raise ValueError(f"no persons column for school tour {n}")
    col = f"school_tour_{end}" if kind == "school" else f"mandatory_tour{n}_{end}"
    return f"reindex(persons.{col}, {who})"


class _Translator(Translator):
    """The importer's translation, plus skim('NAME', 'PERIOD', o, d) calls."""

    def visit_Call(self, node):
        if isinstance(node.func, ast.Name) and node.func.id == "skim":
            return call("skim", *node.args[:2], *[self.visit(a) for a in node.args[2:]])
        return super().visit_Call(node)


class _Bare(ast.NodeTransformer):
    """chooser.x -> x: in a prepare block the chooser's columns are bare names."""

    def visit_Attribute(self, node):
        if isinstance(node.value, ast.Name) and node.value.id == "chooser":
            return ast.Name(node.attr, ast.Load())
        self.generic_visit(node)
        return node


class _Nulls(ast.NodeTransformer):
    """Polars comparisons give null for null, pandas gives False (True for !=): write each
    comparison as where(a < b, True, False), unless it is a where()'s whole test, where
    null and False both take the else branch."""

    def visit_Call(self, node):
        if isinstance(node.func, ast.Name) and node.func.id == "where":
            test = node.args[0]
            if isinstance(test, ast.Compare) and not isinstance(test.ops[0], ast.NotEq):
                node.args = [test] + [self.visit(a) for a in node.args[1:]]
                return node
        self.generic_visit(node)
        return node

    def visit_Compare(self, node):
        if len(node.ops) == 1 and isinstance(node.ops[0], ast.NotEq):
            eq = ast.Compare(node.left, [ast.Eq()], node.comparators)
            return ast.UnaryOp(ast.Not(), call("where", eq, ast.Constant(True), ast.Constant(False)))
        return call("where", node, ast.Constant(True), ast.Constant(False))


def preprocessor(csv: Path, constants: dict) -> dict[str, str]:
    """The preprocessor as prepare: derived formulas, in order."""
    rows = []
    for r in pl.read_csv(csv, infer_schema=False, truncate_ragged_lines=True).iter_rows(named=True):
        desc, target, expr = ((r.get(k) or "").strip() for k in ("Description", "Target", "Expression"))
        if not desc.startswith("#") and target and expr:
            rows.append((target, expr))
    targets = [t for t, _ in rows]
    name = {t: t.lstrip("_") for t in targets}
    for t in set(targets):
        if [u for u in set(targets) if name[u] == name[t]] != [t]:
            raise SystemExit(f"{csv.name}: {t} and another target share a name without the underscore")
    flags = {f"reindex:persons:{k}": v for k, v in LINKS.items()}
    flags |= {f"reindex:persons:df.{k}": v for k, v in LINKS.items()}
    translator = _Translator(constants, flags=flags)
    temps = translator.made
    temps.update({k: ast.Name(v, ast.Load()) for k, v in LINKS.items()})
    temps["home_zone_id"] = ast.Name("home_zone_id", ast.Load())
    for stage in ("outbound", "inbound"):
        for c in ALT_COLS:
            temps[f"{c}_{stage}"] = ast.Attribute(ast.Name(f"escort_{stage}", ast.Load()), c, ast.Load())
    seen: dict[str, int] = {}
    derived: dict[str, str] = {}
    for target, expr in rows:
        text = SKIM_RE.sub(r"skim('\3', '\4', \1, \2)", FILLNA_RE.sub("", TOUR_RE.sub(_tour_column, expr)))
        tree = ast.parse(" ".join(text.split()), mode="eval").body
        tree = _Bare().visit(translator.visit(tree))
        seen[target] = seen.get(target, 0) + 1
        if isinstance(tree, ast.Name) and tree.id in derived:  # an alias (the fillna'd _valid_ zones)
            temps[target] = tree
            continue
        last = seen[target] == targets.count(target)
        out = name[target] if last else f"{name[target]}_{seen[target]}"
        tree = _Nulls().visit(tree)
        derived[out] = ast.unparse(ast.fix_missing_locations(tree))
        temps[target] = ast.Name(out, ast.Load())
    return _int8(derived, constants["mins_per_time_bin"])


def _int8(derived: dict[str, str], minutes: int) -> dict[str, str]:
    """ActivitySim keeps tour starts and ends (hours, or ABM3's half hours) as int8.
    reindex() onto the choosers turns them into floats only where a chooser has no such
    tour, and every chooser has a first child with a school tour, so child 1's period stays
    int8 and period * minutes wraps around (8 * 60 = 480 reads -32). Reproduced as
    ((period * minutes + 128) % 256) - 128."""
    hours = [n for n, f in derived.items() if f in ("child1.school_tour_start", "child1.school_tour_end")]
    out = {}
    for n, f in derived.items():
        for h in hours:
            f = re.sub(rf"\b{h} \* {minutes}\b", f"(({h} * {minutes} + 128) % 256 - 128)", f)
        out[n] = f
    return out


def _reached(texts, formulas: dict[str, str]) -> set[str]:
    words = lambda s: set(re.findall(r"[A-Za-z_]\w*", s))  # noqa: E731
    frontier = set().union(*(set(re.findall(r"chooser\.(\w+)", t)) for t in texts)) & set(formulas)
    keep: set[str] = set()
    while frontier:
        keep |= frontier
        frontier = set().union(*(words(formulas[n]) for n in frontier)) & set(formulas) - keep
    return keep


def stage_spec(cfg: Path, stage: str, settings: dict, out: Path, source: str) -> None:
    constants = settings.get("CONSTANTS", {})
    pre = settings[f"preprocessor_{stage}"]["SPEC"]
    derived = preprocessor(cfg / f"{pre}.csv", constants)
    prev = {f"{c}_{s}": f"escort_{s}.{c}" for s in ("outbound", "inbound") for c in ALT_COLS}
    spec_csv = cfg / settings[f"{stage.upper()}_SPEC"]
    coefs = Coefficients.read(cfg / settings[f"{stage.upper()}_COEFFICIENTS"])
    raw = pl.read_csv(spec_csv, infer_schema=False, truncate_ragged_lines=True)
    tmp = out / f".{stage}_spec.csv"
    raw.with_columns(pl.col("Expression").map_elements(_spec_text, return_dtype=pl.String)).write_csv(tmp)
    model = f"school_escorting_{stage}"
    try:
        got = imp.import_spec(
            tmp,
            coefs,
            model=model,
            unit="households",
            constants=constants,
            names={c: f"alt.{c}" for c in ALT_COLS} | {k: f"chooser.{v}" for k, v in LINKS.items()},
            alternatives_from="escort_alts",
        )
    finally:
        tmp.unlink()
    if got.skipped:
        raise SystemExit(f"{model}: rows not converted: {got.skipped}")
    spec = got.yaml
    if stage == "inbound":
        spec["availability"]["alt"] += INBOUND_ESCORT_RULE
    texts = [str(t) for t in spec["utilities"]]
    texts += list((spec.get("availability") or {}).values())
    formulas = derived | prev
    keep = _reached(texts, formulas)
    missing = (
        set().union(*(set(re.findall(r"chooser\.(\w+)", t)) for t in texts))
        - set(formulas)
        - HOUSEHOLD
        - set(LINKS.values())
    )
    if missing:
        raise SystemExit(f"{model}: spec reads columns no preprocessor row makes: {sorted(missing)}")
    head = [
        f"ActivitySim's school escorting, {stage} stage: {source}'s {spec_csv.name}, with",
        f"{pre}.csv as the prepare: block. Made by benchmarks/activitysim/scripts/asim_school_escorting.py,",
        "whose docstring says how the preprocessor is translated. A household with children to escort",
        "picks one of escort_alts' bundles: which children go together, and whether a chauffeur takes",
        "them on the way to their own tour (ride share, odd chauf) or as a trip of its own (pure",
        "escort, even chauf). ActivitySim's coef_unavail terms are the availability: conditions.",
    ]
    if stage == "inbound":
        head += INBOUND_NOTE
    body = {"model": model, "type": "mnl", "unit": "households", "alternatives_from": "escort_alts"}
    body["coefficients"] = f"{model}.csv"
    body["prepare"] = {"derived": {k: v for k, v in formulas.items() if k in keep}}
    body |= {k: v for k, v in spec.items() if k not in body}
    (out / f"{model}.yaml").write_text("".join(f"# {h}\n" for h in head) + imp.dump_yaml(body))
    got.coefficients.sort("name").write_csv(out / f"{model}.csv")
    print(f"{model}: {got.rows} rows, {len(keep)} prepare columns")


def _spec_text(expr: str) -> str:
    def mod(m):
        vals = [v for v in range(5) if v % 2 == int(m.group(2))]  # chauf is 0..4
        return "(" + " | ".join(f"({m.group(1)} == {v})" for v in vals) + ")"

    return MOD_RE.sub(mod, expr)


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    a.add_argument("configs")
    a.add_argument("out")
    a.add_argument("--source", default="prototype_mtc_extended", help="the example the configs are from")
    o = a.parse_args(argv)
    cfg, out = Path(o.configs), Path(o.out)
    settings = yaml.safe_load((cfg / "school_escorting.yaml").read_text())
    for stage in STAGES:
        stage_spec(cfg, stage, settings, out, o.source)


if __name__ == "__main__":
    main()
