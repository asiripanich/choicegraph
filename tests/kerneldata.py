"""What the tests of the compiled kernels share: the source of a kernel run as plain Python, a model of named alternatives
and one over a table with the data each reads, both ways to bind a model, and a reference evaluator of a utility plan."""

import sys
import types
from collections.abc import Callable

import numpy as np
import polars as pl

from choicegraph.data import DataContext, Skims
from choicegraph.destination_sampling import Drawn
from choicegraph.engine import BoundModel, CompiledModel, compile_model
from choicegraph.expressions import OPERATIONS
from choicegraph.kernels.utility_plan import UtilityPlan, plan_utilities, reads_a_column, utility_inputs
from choicegraph.spec import parse_spec
from toy_data import build_context
from toy_models import OD


def run_plain(text: str, function: str) -> Callable:
    """The function of a kernel's source, as Python: nothing is compiled."""
    fake = types.ModuleType("numba")
    fake.njit = lambda **options: lambda f: f
    real, sys.modules["numba"] = sys.modules["numba"], fake
    try:
        scope: dict = {}
        exec(compile(text, "<kernel>", "exec"), scope)
    finally:
        sys.modules["numba"] = real
    return scope[function]


def bind_tours(model: CompiledModel, ctx: DataContext, terms: bool, drawn: np.ndarray | None = None) -> BoundModel:
    """The model on every tour, computed with or without term values, on all rows or the rows `drawn`."""
    return BoundModel(model, ctx, ctx.table("tours"), sample=held(drawn), terms=terms)


def bind_both(model: CompiledModel, ctx: DataContext, drawn: np.ndarray | None = None) -> tuple[BoundModel, BoundModel]:
    """(the NumPy bind, the kernel's) of one model: terms are kept, or promised never to be asked."""
    return bind_tours(model, ctx, True, drawn), bind_tours(model, ctx, False, drawn)


def assert_same_bind(numpy_: BoundModel, kernel: BoundModel) -> None:
    """Both compute the same utilities where an alternative is available, and the same probabilities."""
    assert (kernel.avail == numpy_.avail).all()
    got, want = kernel._accumulate()[0][kernel.avail], numpy_._accumulate()[0][numpy_.avail]
    assert np.allclose(got, want, rtol=1e-12, atol=1e-12, equal_nan=True)
    assert np.allclose(kernel.fixed[kernel.avail], numpy_.fixed[numpy_.avail], rtol=1e-12, atol=1e-12, equal_nan=True)
    assert np.allclose(kernel.probabilities(), numpy_.probabilities(), rtol=1e-12, atol=1e-14)


# ------------------------------------------------------------------ named alternatives, and their logsum


def named_context() -> DataContext:
    """120 tours with a return period, a number x and a skim `asym` that is not symmetric."""
    base = build_context(n_tours=120)
    zone_ids = base.skims.zone_ids
    mats = dict(base.skims._m)
    rng = np.random.default_rng(5)
    for period in ("AM", "IP"):
        mats[("asym", period)] = rng.uniform(1, 30, (len(zone_ids), len(zone_ids)))
    tours = base.table("tours").with_columns(
        back_period=pl.Series(rng.choice(["AM", "IP"], base.table("tours").height)).cast(pl.Categorical),
        x=pl.Series(rng.uniform(-2, 2, base.table("tours").height)),
    )
    return DataContext({**base.tables, "tours": tours}, base.ids, base.relations, Skims(zone_ids, mats), base.zones)


def every_pair(ctx, n):
    zone_ids = ctx.table("zones")["zone_id"].to_numpy()[::-1].copy()  # not the skims' order
    pair = np.arange(n * len(zone_ids))
    return zone_ids, pair // len(zone_ids), pair % len(zone_ids)


def numpy_logsums(model, ctx, tours, zone_ids, row, zone):
    pairs = tours[row].with_columns(pl.Series("dest_zone", zone_ids[zone]))
    return model.bind(ctx, pairs, apply_filter=False).logsums()


A_Z = {"alternatives": ["a", "z"], "attributes": {"a": {"is_a": 1}, "z": {"is_z": 1}}}  # a term for one: is_a * ...


def named_model(utilities, coefficients=None, **extra):
    spec = parse_spec({"model": "m", "unit": "tours", "od": OD, "utilities": utilities, **extra})
    return compile_model(spec, {"b": 0.1} if coefficients is None else coefficients)


# ------------------------------------------------------------------ one alternative for each row of a table
TABLE_OD = {
    "orig": "chooser.home_zone",
    "period": "chooser.period",
    "back_period": "chooser.back_period",
    "primary": "chooser.primary",
    "via": "chooser.via",
}

COEFS = {"b": 0.3, "c": -0.2, "size": 0.7}


def table_context() -> DataContext:
    """40 tours with every zone and period a leg may read, some missing, and a table `kinds` to choose from."""
    base = build_context(n_tours=40)
    zone_ids = base.skims.zone_ids
    rng = np.random.default_rng(11)
    mats = dict(base.skims._m)
    for period in ("AM", "IP"):  # not symmetric: the direction of a leg shows
        mats[("asym", period)] = rng.uniform(1, 30, (len(zone_ids), len(zone_ids)))
    n = base.table("tours").height
    via = rng.choice(zone_ids, n).astype(float)
    via[rng.random(n) < 0.3] = np.nan  # tours with no park and ride lot
    tours = base.table("tours").with_columns(
        back_period=pl.Series(rng.choice(["AM", "IP"], n)).cast(pl.Categorical),
        x=pl.Series(rng.uniform(-2, 2, n)),
        primary=pl.Series(rng.choice(zone_ids, n)),
        via=pl.Series(via),
        dest_zone=pl.Series(rng.choice(zone_ids, n)),
        flag=pl.Series(rng.random(n) < 0.5),
        kind=pl.Series(rng.choice(["a", "b"], n)),
    )
    kinds = pl.DataFrame(
        {
            "kind_id": np.arange(1, 7),
            "price": rng.uniform(1, 9, 6),
            "cat": ["a", "b", "a", "c", "b", "a"],
            "weight": rng.uniform(0, 3, 6),
        }
    )
    tables = {**base.tables, "tours": tours, "kinds": kinds}
    return DataContext(tables, {**base.ids, "kinds": "kind_id"}, base.relations, Skims(zone_ids, mats), base.zones)


def table_spec(utilities, table="zones", availability=None, od=None, **extra):
    raw = {
        "model": "m",
        "unit": "tours",
        "od": TABLE_OD if od is None else od,
        "alternatives_from": table,
        "alternatives": ["alt"],
        "utilities": utilities,
    } | extra
    if availability is not None:
        raw["availability"] = {"alt": availability}
    return parse_spec(raw)


def table_model(utilities, **kw):
    return compile_model(table_spec(utilities, **kw), COEFS)


def held(drawn):
    """A sample of the rows `drawn` that corrects no utility: each drawn once, with probability 1."""
    return None if drawn is None else Drawn(drawn, np.ones(drawn.shape, np.int64), np.ones(drawn.shape))


def drawn_rows(n, table_rows, width=4, seed=3):
    """Rows of the table each chooser drew; the first is row 0, which no model here makes unavailable."""
    drawn = np.random.default_rng(seed).integers(0, table_rows, (n, width))
    drawn[:, 0] = 0
    return drawn


# values of each kind, and legs of each kind
CASES = {
    "row": ["p.b * chooser.x", "p.c * (chooser.purpose == 'work')", "p.b * orig.jobs * hh.income_k"],
    "alt": ["p.b * dest.jobs", "log(1 + dest.parking_cost)", "p.c * alt.is_cbd"],
    "mixed": ["p.b * (chooser.x * dest.jobs)", "p.c * where(chooser.x > 0, dest.jobs, -alt.jobs)"],
    "fixed": ["log(dest.jobs)", "chooser.x * alt.parking_cost"],
    "outbound": ["p.b * od.dist", "p.c * od.car_time * chooser.x"],
    "return": ["p.b * do.asym", "p.c * od_back.asym", "p.b * do_out.asym"],
    "detour": ["p.b * (od.dist + dp.dist)", "p.c * dp.asym"],
    "via": ["p.b * (ov.asym + vd.asym)", "p.c * (dv.asym + vo.asym)"],
    "functions": [
        "p.b * clip(od.dist, 2, 9)",
        "p.c * min(dest.jobs / 1000, od.car_time, 4)",
        "p.b * abs(chooser.x - od.dist)",
    ],
    "text": [
        "p.b * (chooser.kind == 'a') * od.dist",
        "p.c * (alt.is_cbd in [1, 0])",
        "p.b * (chooser.purpose in ['work', 'other'])",
    ],
    "parameter inside": ["log(1 + p.size * dest.jobs * chooser.x ** 2)"],
}


# ------------------------------------------------------------------ the reference evaluator of a plan of utilities
TABLES: list = [[]]  # the tables of the plan being evaluated


def _cell(v, atoms):
    """Python source of value v for chooser i, alternative row t and coefficients row g."""
    if v[0] == "const":
        return "np.nan" if v[1] != v[1] else repr(float(v[1]))
    if v[0] == "table":  # a sub-expression read from its table: worked out here from its own values
        return _cell(TABLES[-1][v[1]], atoms)
    if v[0] in atoms:
        return atoms[v[0]].format(v[1])
    scalar = OPERATIONS[v[0]].scalar
    assert scalar is not None
    return scalar([_cell(c, atoms) for c in v[1:]])


def evaluate(plan: UtilityPlan, data, coefs, n: int, columns: int):
    """(linear, fixed, available) as the engine's `_accumulate` makes them, from the plan and
    its arrays alone. Only an available alternative's terms are worked out, as a kernel
    would, so the other cells are left at 0."""
    atoms = {"row": "R[i, {}]", "alt": "A[t, {}]", "coef": "B[g, {}]", "skim": "K({})"}
    TABLES.append(plan.tables)
    part_of = np.empty(n, dtype=int)
    for p, part in enumerate(data.parts):
        part_of[part.rows] = p
    env = {"np": np, "R": data.row_values, "A": data.alt_values, "B": coefs.coefs}

    def skim(k):
        leg = plan.legs[k]
        i, t = env["i"], env["t"]
        at = [data.alt_pos[t] if end == "alt" else data.ends[i, plan.ends.index(end)] for end in (leg.frm, leg.to)]
        if min(at) < 0:
            return np.nan  # an end with no zone
        matrix = data.parts[part_of[i]].skims[k]
        return float(matrix[at[1], at[0]] if reads_a_column(leg) else matrix[at[0], at[1]])  # given transposed

    env["K"] = skim
    code = lambda v: compile(_cell(v, atoms), "<cell>", "eval")
    available = None if plan.available is None else code(plan.available)
    terms = [(coef, code(v)) for coef, v in plan.terms]
    linear, fixed = np.zeros((n, columns)), np.zeros((n, columns))
    avail = np.ones((n, columns), dtype=bool)
    for i in range(n):
        for c in range(columns):
            env.update(i=i, g=coefs.group[i], t=c if data.drawn is None else data.drawn[i, c])
            if available is not None:
                avail[i, c] = eval(available, env) != 0.0
            if not avail[i, c]:
                continue
            for coef, source in terms:
                value = eval(source, env)
                if coef is None:
                    fixed[i, c] += value
                else:
                    linear[i, c] += value * coefs.coefs[coefs.group[i], coef]
    return linear, fixed, avail


def same_as_engine(model, ctx, drawn=None):
    """(plan, bind) of a model whose plan, evaluated, gives the three arrays of the engine."""
    plan = plan_utilities(model.spec)
    bound = bind_tours(model, ctx, True, drawn)
    inputs = utility_inputs(plan, bound)
    linear, fixed, avail = evaluate(plan, inputs.data, inputs.coefs, bound.n, bound.J)
    assert (avail == bound.avail).all()
    assert np.allclose(fixed[avail], bound.fixed[avail], rtol=1e-12, atol=1e-12, equal_nan=True)
    assert np.allclose(linear[avail], bound._accumulate()[0][avail], rtol=1e-12, atol=1e-12, equal_nan=True)
    return plan, bound
