"""Compiled destination x mode path (Numba).

Produces the same OD matrices as the NumPy reference path

    tours  = dest.bind(ctx).branch(weight, into="dest_zone")
    totals = mode.bind(ctx with tours).aggregate(weight, by=[orig, dest, mode, period])

but in one parallel pass that never holds anything of size
rows x zones x modes in memory.

How it gets its speed: the parsed specs let us sort every utility term by
what it varies with.

* od      : depends only on origin, destination and period (skims, zone
            attributes). Evaluated once per run on the zone grid, and summed
            with its coefficient once per origin, period and coefficient group,
            then reused by every segment in that origin.
* segment : depends only on the chooser row (hh, person, chooser columns).
            Evaluated once per row; constant across destinations.
* mixed   : a product of an od factor and a segment factor, such as
            cost / income. Stored as the two factors and multiplied in the loop.

Terms that mix the two in any other way (min(od.dist, hh.x), say), nests
deeper than one level, or availability conditions that mix the two raise
FusedSpecError: use the NumPy path for those models.

Shadow pricing runs in two passes. Mode logsums do not change between shadow
price iterations, so pass one runs the kernel once and stores each row's
destination utilities without shadow prices (rows x zones, float32 optional).
Each iteration is then only a softmax and a sum (_attractions_kernel). The
final run adds the converged prices inside the kernel to build OD matrices.
"""
from __future__ import annotations

import ast
import functools
from dataclasses import dataclass

import numpy as np
from numba import njit, prange

from .data import DataContext
from .engine import _BINOPS, _CMPOPS, _FUNCS, BoundModel, CompiledModel
from .shadow import ShadowPrices
from .spec import Ref, SpecError

OD_NS = {"od", "dest", "orig"}
SEG, OD, MIXED = 0, 1, 2


class FusedSpecError(SpecError):
    """The model pair uses a feature the compiled kernel does not support."""


# ---------------------------------------------------------------- term sorting
def _refs(node) -> set[Ref]:
    """Data references, including those used to index a parameter. A parameter
    with constant indices is fixed for the whole run, so it counts as neither
    od nor segment."""
    return {Ref(n.value.id, n.attr) for n in ast.walk(node)
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id != "p"}


def _side(node) -> str:
    """'od', 'seg', 'none' (constant) or 'both'."""
    ns = {r.ns for r in _refs(node)}
    if not ns:
        return "none"
    if ns <= OD_NS:
        return "od"
    if not ns & OD_NS:
        return "seg"
    return "both"


def _factors(node, num, den):
    """Flatten a product/quotient chain into numerator and denominator factors."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        _factors(node.left, num, den)
        _factors(node.right, num, den)
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        _factors(node.left, num, den)
        _factors(node.right, den, num)
    else:
        num.append(node)


def _product(num, den):
    node = ast.Constant(1.0)
    for f in num:
        node = ast.BinOp(node, ast.Mult(), f)
    for f in den:
        node = ast.BinOp(node, ast.Div(), f)
    return node


def split_term(node, where: str):
    """Return (kind, od_factor_node | None, seg_factor_node | None)."""
    side = _side(node)
    if side in ("none", "seg"):
        return SEG, None, node
    if side == "od":
        return OD, node, None
    num, den = [], []
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        num.append(ast.Constant(-1.0))
        node = node.operand
    _factors(node, num, den)
    groups = {"od": ([], []), "seg": ([], [])}
    for bucket, factors in ((0, num), (1, den)):
        for f in factors:
            s = _side(f)
            if s == "both":
                raise FusedSpecError(f"{where}: term {ast.unparse(node)!r} mixes skims and chooser data "
                                     f"in a way that is not a simple product")
            groups["od" if s == "od" else "seg"][bucket].append(f)
    return MIXED, _product(*groups["od"]), _product(*groups["seg"])


def _conjuncts(node):
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
        out = []
        for v in node.values:
            out += _conjuncts(v)
        return out
    return [node]


@dataclass
class _TermTable:
    alt: list
    coef: list
    kind: list
    od: list
    seg: list

    def arrays(self):
        return (np.array(self.alt, np.int64), np.array(self.coef, np.int64), np.array(self.kind, np.int64),
                np.array(self.od, np.int64), np.array(self.seg, np.int64))


# ---------------------------------------------------------------- compile
@dataclass
class FusedDestinationMode:
    dest: CompiledModel
    mode: CompiledModel
    logsum_coef: str
    od_nodes: list
    seg_nodes: list
    mode_terms: _TermTable
    dest_terms: _TermTable
    avail_od: list          # per mode: list of od condition nodes
    avail_seg: list         # per mode: list of segment condition nodes
    nest_of: np.ndarray
    nest_scales: list

    def summary(self) -> dict:
        kinds = np.array(self.mode_terms.kind + self.dest_terms.kind)
        return {"od": int((kinds == OD).sum()), "segment": int((kinds == SEG).sum()),
                "mixed": int((kinds == MIXED).sum()), "od_factors": len(self.od_nodes)}

    def explain_terms(self) -> list[tuple]:
        """(model, alternative, coefficient key, kind) for every term, for inspection."""
        names = {0: "segment", 1: "od", 2: "mixed"}
        out = []
        for j, alt in enumerate(self.mode.spec.alternatives):
            for t, k in zip(alt.terms, [k for a, k in zip(self.mode_terms.alt, self.mode_terms.kind) if a == j]):
                out.append((self.mode.spec.name, alt.name, t.coef, names[k]))
        return out

    def run(self, ctx: DataContext, weight: str, shadow: ShadowPrices | None = None) -> dict[tuple, np.ndarray]:
        """OD matrices keyed (mode, period), zones in skim order. With shadow
        prices, they are added to each destination utility inside the kernel."""
        a = self._prepare(ctx, weight)
        sp, sp_seg = self._shadow_arrays(a, shadow)
        out = np.zeros((a["P"], a["J"], a["Z"], a["Z"]))
        _kernel(*a["args"], sp, sp_seg, False, np.zeros((1, 1)), out)
        names, periods = self.mode.spec.alternative_names, a["periods"]
        return {(names[j], periods[p]): out[p, j] for p in range(a["P"]) for j in range(a["J"])}

    def destination_utilities(self, ctx: DataContext, weight: str, dtype=np.float64) -> "DestinationUtilities":
        """Pass one of shadow pricing: every row's destination utilities without
        shadow prices, kept in memory (rows x zones; dtype=np.float32 halves it)."""
        a = self._prepare(ctx, weight)
        V = np.full((a["n"], a["Z"]), -np.inf, dtype=dtype)
        sp, sp_seg = self._shadow_arrays(a, None)
        _kernel(*a["args"], sp, sp_seg, True, V, np.zeros((1, 1, 1, 1)))
        labels = a["pre"].shadow_segments().astype(str) if self.dest.spec.shadow_price else \
            np.full(a["n"], "*", dtype=object).astype(str)
        return DestinationUtilities(V, a["w"], labels, a["zone_ids"], a["pre"])

    def _shadow_arrays(self, a: dict, shadow: ShadowPrices | None):
        if shadow is None:
            return np.zeros((1, a["Z"])), np.zeros(a["n"], dtype=np.int64)
        if self.dest.spec.shadow_price is None:
            raise SpecError(f"{self.dest.spec.name}: shadow prices given but the spec has no shadow_price block")
        codes = shadow.segment_codes(a["pre"].shadow_segments())
        return np.ascontiguousarray(shadow.aligned(a["zone_ids"]), dtype=np.float64), codes

    def _prepare(self, ctx: DataContext, weight: str) -> dict:
        dspec, mspec = self.dest.spec, self.mode.spec
        choosers = ctx.table(dspec.choosers)
        pre = BoundModel(self.dest, ctx, choosers, build=False)
        if dspec.filter is not None:
            import polars as pl
            choosers = choosers.filter(pl.Series(np.asarray(pre._eval(dspec.filter.tree, False), bool)))
            pre = BoundModel(self.dest, ctx, choosers, build=False)
        mb = BoundModel(self.mode, ctx, choosers, build=False)
        owners = {"mode": (self.mode, mb), "dest": (self.dest, pre)}
        n = choosers.height
        skims = ctx.skims
        zone_ids = skims.zone_ids
        periods = skims.periods()
        Z, P = len(zone_ids), len(periods)

        # od factors on the zone grid: [factor, period, origin, destination]
        od_vals = np.empty((max(len(self.od_nodes), 1), P, Z, Z))
        for f, (node, owner) in enumerate(self.od_nodes):
            for p, per in enumerate(periods):
                od_vals[f, p] = np.broadcast_to(_eval_grid(node, ctx, per, zone_ids, owners[owner][0]), (Z, Z))
        seg_vals = np.empty((max(len(self.seg_nodes), 1), n))
        for f, (node, owner) in enumerate(self.seg_nodes):
            seg_vals[f] = np.broadcast_to(np.asarray(owners[owner][1]._eval(node, False), dtype=float), (n,))

        J = len(mspec.alternatives)
        avail_od = np.ones((J, P, Z, Z), dtype=np.bool_)
        avail_seg = np.ones((J, n), dtype=np.bool_)
        for j in range(J):
            for node in self.avail_od[j]:
                for p, per in enumerate(periods):
                    avail_od[j, p] &= np.broadcast_to(
                        np.asarray(_eval_grid(node, ctx, per, zone_ids, self.mode), bool), (Z, Z))
            for node in self.avail_seg[j]:
                avail_seg[j] &= np.broadcast_to(np.asarray(mb._eval(node, False), bool), (n,))

        # coefficient groups: rows with identical effective coefficients share od sums
        m_names, d_names = self.mode.coef_names, self.dest.coef_names
        both = np.hstack([mb._coefficient_matrix(), pre._coefficient_matrix()])
        uniq, grp = np.unique(both, axis=0, return_inverse=True)
        grp = grp.ravel().astype(np.int64)
        beta_m, beta_d = uniq[:, :len(m_names)], uniq[:, len(m_names):]
        mu = beta_m[:, [m_names.index(k) for k in self.nest_scales]].reshape(len(uniq), -1)
        theta = beta_d[:, d_names.index(self.logsum_coef)]

        orig_pos = skims.positions(pre._od("orig"))
        per_raw = pre._od("period")
        per_idx = np.array([periods.index(str(x)) for x in per_raw.labels], dtype=np.int64)[per_raw.codes]
        w = pre._weights(weight)

        order = np.lexsort((per_idx, grp, orig_pos))
        starts = np.flatnonzero(np.r_[True, np.diff(orig_pos[order]) != 0]) if n else np.zeros(0, np.int64)
        starts = np.r_[starts, n].astype(np.int64)

        args = (order.astype(np.int64), starts, orig_pos.astype(np.int64), per_idx, grp, w,
                od_vals, seg_vals, avail_od, avail_seg,
                *self.mode_terms.arrays(), beta_m, self.nest_of, mu,
                *self.dest_terms.arrays()[1:], beta_d, theta)
        return {"args": args, "n": n, "Z": Z, "P": P, "J": J, "periods": periods, "zone_ids": zone_ids,
                "w": w, "pre": pre}


@dataclass
class DestinationUtilities:
    """Destination utilities without shadow prices, from one kernel pass.
    Zones are in skim order (zone_ids)."""
    V: np.ndarray                 # (rows, zones), -inf where no mode is available
    w: np.ndarray                 # row weights
    segments: np.ndarray          # shadow price segment label per row
    zone_ids: np.ndarray
    bound: BoundModel             # the destination model bound to these rows (not built)

    @property
    def nbytes(self) -> int:
        return self.V.nbytes

    def shadow_totals(self) -> dict:
        segs = sorted(set(self.segments.tolist()))
        return {s: float(self.w[self.segments == s].sum()) for s in segs}

    def attraction_matrix(self, prices: ShadowPrices) -> np.ndarray:
        """Sum of weight x P(zone) by the prices' segments, zones in prices' order."""
        codes = prices.segment_codes(self.segments)
        sp = np.ascontiguousarray(prices.aligned(self.zone_ids), dtype=np.float64)
        A = _attractions_kernel(self.V, sp, codes, self.w, len(prices.segments))
        if np.array_equal(prices.zone_ids, self.zone_ids):
            return A
        pos = {z: i for i, z in enumerate(self.zone_ids.tolist())}
        return A[:, [pos[z] for z in prices.zone_ids.tolist()]]

    def logsums(self, prices: ShadowPrices | None = None, shadow: bool = True) -> np.ndarray:
        """Destination logsum per row; shadow=False strips the prices but keeps
        zones with a zero target unavailable."""
        if prices is None:
            sp, codes = np.zeros((1, self.V.shape[1])), np.zeros(len(self.w), dtype=np.int64)
        else:
            codes = prices.segment_codes(self.segments)
            sp = np.ascontiguousarray(prices.aligned(self.zone_ids), dtype=np.float64)
            if not shadow:
                sp = np.where(np.isfinite(sp), 0.0, -np.inf)
        return _logsums_kernel(self.V, sp, codes)


def compile_fused(dest: CompiledModel, mode: CompiledModel) -> FusedDestinationMode:
    dspec, mspec = dest.spec, mode.spec
    if not dspec.alternatives_from:
        raise FusedSpecError(f"{dspec.name}: needs alternatives_from (one alternative per zone)")
    if dspec.alternatives[0].available is not None:
        raise FusedSpecError(f"{dspec.name}: destination availability is not supported by the kernel")
    if mspec.alternatives_from:
        raise FusedSpecError(f"{mspec.name}: mode model must have named alternatives")
    if any(r.ns == "do" for r in mspec.requires()):
        raise FusedSpecError(f"{mspec.name}: return-leg skims (do.) are not supported by the kernel")
    names = mspec.alternative_names
    alt_index = {a: j for j, a in enumerate(names)}
    nest_of = np.full(len(names), -1, dtype=np.int64)
    scales = []
    for k, nest in enumerate(mspec.nests):
        if any(m not in alt_index for m in nest.members):
            raise FusedSpecError(f"{mspec.name}: nests deeper than one level are not supported by the kernel")
        for m in nest.members:
            nest_of[alt_index[m]] = k
        scales.append(nest.scale)

    od_nodes, seg_nodes = [], []          # (node, owner) with owner "mode" or "dest"
    od_key, seg_key = {}, {}

    def store(node, owner, nodes, keys):
        has_params = any(isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "p"
                         for n in ast.walk(node))
        key = (owner if has_params else "shared", ast.unparse(node))
        if key not in keys:
            keys[key] = len(nodes)
            nodes.append((node, owner))
        return keys[key]

    def add(table, alt, coef, names_, node, where, owner):
        kind, od_node, seg_node = split_term(node, where)
        table.alt.append(alt)
        table.coef.append(names_.index(coef) if coef else -1)
        table.kind.append(kind)
        table.od.append(store(od_node, owner, od_nodes, od_key) if od_node is not None else -1)
        table.seg.append(store(seg_node, owner, seg_nodes, seg_key) if seg_node is not None else -1)

    mterms = _TermTable([], [], [], [], [])
    avail_od, avail_seg = [], []
    for j, alt in enumerate(mspec.alternatives):
        for t in alt.terms:
            if any(r.ns == "logsum" for r in _refs(t.expr.tree)):
                raise FusedSpecError(f"{mspec.name}.{alt.name}: logsum terms are not supported in the mode model")
            add(mterms, j, t.coef, mode.coef_names, t.expr.tree, f"{mspec.name}.{alt.name}", "mode")
        a_od, a_seg = [], []
        for c in (_conjuncts(alt.available.tree) if alt.available else []):
            s = _side(c)
            if s == "both":
                raise FusedSpecError(f"{mspec.name}.{alt.name}: availability condition {ast.unparse(c)!r} "
                                     f"mixes skims and chooser data")
            (a_od if s == "od" else a_seg).append(c)
        avail_od.append(a_od)
        avail_seg.append(a_seg)

    dterms = _TermTable([], [], [], [], [])
    logsum_coef = None
    for t in dspec.alternatives[0].terms:
        refs = _refs(t.expr.tree)
        if any(r.ns == "logsum" for r in refs):
            if refs != {Ref("logsum", mspec.name)} or ast.unparse(t.expr.tree) != f"1.0 * logsum.{mspec.name}":
                raise FusedSpecError(f"{dspec.name}: the logsum term must be 'coef * logsum.{mspec.name}'")
            logsum_coef = t.coef
            continue
        add(dterms, 0, t.coef, dest.coef_names, t.expr.tree, dspec.name, "dest")
    if logsum_coef is None:
        raise FusedSpecError(f"{dspec.name}: no 'coef * logsum.{mspec.name}' term found")

    return FusedDestinationMode(dest, mode, logsum_coef, od_nodes, seg_nodes, mterms, dterms,
                                avail_od, avail_seg, nest_of, scales)


def _eval_grid(node, ctx: DataContext, period: str, zone_ids, model: CompiledModel):
    """Evaluate an od-only expression on the full origin x destination grid.
    Parameters inside it must have constant indices (fixed for the run)."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Subscript) or (isinstance(node, ast.Attribute) and node.value.id == "p"):
        sub = node if isinstance(node, ast.Subscript) else None
        name = (sub.value if sub else node).attr
        elts = [] if sub is None else (sub.slice.elts if isinstance(sub.slice, ast.Tuple) else [sub.slice])
        if any(not isinstance(e, ast.Constant) for e in elts) or (sub is None and model.spec.segment_by):
            raise FusedSpecError(f"parameter {ast.unparse(node)!r} varies by chooser inside a zone-level term")
        return model.parameter(name, tuple(str(e.value) for e in elts))
    if isinstance(node, ast.Attribute):
        ns, name = node.value.id, node.attr
        if ns == "od":
            return np.asarray(ctx.skims.matrix(name, period), dtype=float)
        if ns == "dest":
            return ctx.zone_values(name, zone_ids)[None, :]
        if ns == "orig":
            return ctx.zone_values(name, zone_ids)[:, None]
    ev = lambda n: _eval_grid(n, ctx, period, zone_ids, model)
    if isinstance(node, ast.BinOp):
        return _BINOPS[type(node.op)](ev(node.left), ev(node.right))
    if isinstance(node, ast.UnaryOp):
        v = ev(node.operand)
        return np.logical_not(v) if isinstance(node.op, ast.Not) else (-v if isinstance(node.op, ast.USub) else v)
    if isinstance(node, ast.BoolOp):
        f = np.logical_and if isinstance(node.op, ast.And) else np.logical_or
        return functools.reduce(f, [np.asarray(ev(v)) for v in node.values])  # operands may differ in shape
    if isinstance(node, ast.Compare):
        left, result = ev(node.left), True
        for op, comp in zip(node.ops, node.comparators):
            right = ev(comp)
            result = np.logical_and(result, _CMPOPS[type(op)](left, right))
            left = right
        return result
    if isinstance(node, ast.Call):
        return _FUNCS[node.func.id](*[ev(a) for a in node.args])
    raise FusedSpecError(f"cannot evaluate {ast.unparse(node)!r} on the zone grid")


# ---------------------------------------------------------------- kernel
@njit(parallel=True, cache=True, fastmath=False)
def _kernel(order, starts, orig, per, grp, w, od_vals, seg_vals, avail_od, avail_seg,
            m_alt, m_coef, m_kind, m_od, m_seg, beta_m, nest_of, mu,
            d_coef, d_kind, d_od, d_seg, beta_d, theta,
            sp, sp_seg, store_V, V_out, out):
    J, P, Z = avail_od.shape[0], avail_od.shape[1], avail_od.shape[2]
    n_nests = mu.shape[1]
    n_blocks = starts.shape[0] - 1
    for b in prange(n_blocks):
        o = orig[order[starts[b]]]
        base_m = np.zeros((Z, J))
        base_d = np.zeros(Z)
        U = np.empty(J)
        pj = np.empty((Z, J))
        ls = np.empty(Z)
        V = np.empty(Z)
        segc = np.empty(J)
        iv = np.empty(n_nests)
        cur_g, cur_p = -1, -1
        for idx in range(starts[b], starts[b + 1]):
            s = order[idx]
            g, p = grp[s], per[s]
            if g != cur_g or p != cur_p:
                # od-only sums: once per origin, coefficient group and period
                base_m[:, :] = 0.0
                base_d[:] = 0.0
                for t in range(m_alt.shape[0]):
                    if m_kind[t] == 1:
                        bt = beta_m[g, m_coef[t]] if m_coef[t] >= 0 else 1.0
                        for d in range(Z):
                            base_m[d, m_alt[t]] += bt * od_vals[m_od[t], p, o, d]
                for t in range(d_coef.shape[0]):
                    if d_kind[t] == 1:
                        bt = beta_d[g, d_coef[t]] if d_coef[t] >= 0 else 1.0
                        for d in range(Z):
                            base_d[d] += bt * od_vals[d_od[t], p, o, d]
                cur_g, cur_p = g, p
            # segment-only parts: constant across destinations
            segc[:] = 0.0
            for t in range(m_alt.shape[0]):
                if m_kind[t] == 0:
                    bt = beta_m[g, m_coef[t]] if m_coef[t] >= 0 else 1.0
                    segc[m_alt[t]] += bt * seg_vals[m_seg[t], s]
            dsegc = 0.0
            for t in range(d_coef.shape[0]):
                if d_kind[t] == 0:
                    bt = beta_d[g, d_coef[t]] if d_coef[t] >= 0 else 1.0
                    dsegc += bt * seg_vals[d_seg[t], s]
            # mode utilities, logsum and conditional probabilities per destination
            for d in range(Z):
                for j in range(J):
                    U[j] = base_m[d, j] + segc[j]
                for t in range(m_alt.shape[0]):
                    if m_kind[t] == 2:
                        bt = beta_m[g, m_coef[t]] if m_coef[t] >= 0 else 1.0
                        U[m_alt[t]] += bt * od_vals[m_od[t], p, o, d] * seg_vals[m_seg[t], s]
                for j in range(J):
                    if not (avail_od[j, p, o, d] and avail_seg[j, s]):
                        U[j] = -np.inf
                # one-level nested logit (MNL when there are no nests)
                for k in range(n_nests):
                    mk = mu[g, k]
                    mx = -np.inf
                    for j in range(J):
                        if nest_of[j] == k and U[j] / mk > mx:
                            mx = U[j] / mk
                    if mx == -np.inf:
                        iv[k] = -np.inf
                    else:
                        acc = 0.0
                        for j in range(J):
                            if nest_of[j] == k:
                                acc += np.exp(U[j] / mk - mx)
                        iv[k] = mk * (mx + np.log(acc))
                mx = -np.inf
                for j in range(J):
                    if nest_of[j] < 0 and U[j] > mx:
                        mx = U[j]
                for k in range(n_nests):
                    if iv[k] > mx:
                        mx = iv[k]
                if mx == -np.inf:
                    ls[d] = -np.inf
                    for j in range(J):
                        pj[d, j] = 0.0
                    continue
                acc = 0.0
                for j in range(J):
                    if nest_of[j] < 0:
                        acc += np.exp(U[j] - mx)
                for k in range(n_nests):
                    acc += np.exp(iv[k] - mx)
                root = mx + np.log(acc)
                ls[d] = root
                for j in range(J):
                    k = nest_of[j]
                    if U[j] == -np.inf:
                        pj[d, j] = 0.0
                    elif k < 0:
                        pj[d, j] = np.exp(U[j] - root)
                    else:
                        pj[d, j] = np.exp(iv[k] - root) * np.exp((U[j] - iv[k]) / mu[g, k])
            # destination utilities and probabilities
            mx = -np.inf
            for d in range(Z):
                if ls[d] == -np.inf:
                    V[d] = -np.inf
                    continue
                v = base_d[d] + dsegc + theta[g] * ls[d]
                for t in range(d_coef.shape[0]):
                    if d_kind[t] == 2:
                        bt = beta_d[g, d_coef[t]] if d_coef[t] >= 0 else 1.0
                        v += bt * od_vals[d_od[t], p, o, d] * seg_vals[d_seg[t], s]
                if store_V:
                    V_out[s, d] = v               # pass one: no shadow price, no OD totals
                else:
                    v += sp[sp_seg[s], d]
                V[d] = v
                if v > mx:
                    mx = v
            if store_V or mx == -np.inf:
                continue
            acc = 0.0
            for d in range(Z):
                if V[d] > -np.inf:
                    acc += np.exp(V[d] - mx)
            for d in range(Z):
                if V[d] == -np.inf:
                    continue
                share = w[s] * np.exp(V[d] - mx) / acc
                for j in range(J):
                    out[p, j, o, d] += share * pj[d, j]


@njit(parallel=True, cache=True)
def _attractions_kernel(V, sp, seg, w, n_seg):
    """Shadow price iteration: softmax of V + sp per row, summed into
    attractions by segment and zone."""
    n, Z = V.shape
    n_chunks = max(1, min(n, 256))
    partial = np.zeros((n_chunks, n_seg, Z))
    for c in prange(n_chunks):
        lo, hi = c * n // n_chunks, (c + 1) * n // n_chunks
        u = np.empty(Z)
        for s in range(lo, hi):
            g = seg[s]
            mx = -np.inf
            for d in range(Z):
                u[d] = V[s, d] + sp[g, d]
                if u[d] > mx:
                    mx = u[d]
            if mx == -np.inf or w[s] == 0.0:
                continue
            acc = 0.0
            for d in range(Z):
                if u[d] > -np.inf:
                    acc += np.exp(u[d] - mx)
            for d in range(Z):
                if u[d] > -np.inf:
                    partial[c, g, d] += w[s] * np.exp(u[d] - mx) / acc
    return partial.sum(axis=0)


@njit(parallel=True, cache=True)
def _logsums_kernel(V, sp, seg):
    n, Z = V.shape
    out = np.empty(n)
    for s in prange(n):
        g = seg[s]
        mx = -np.inf
        for d in range(Z):
            u = V[s, d] + sp[g, d]
            if u > mx:
                mx = u
        if mx == -np.inf:
            out[s] = -np.inf
            continue
        acc = 0.0
        for d in range(Z):
            u = V[s, d] + sp[g, d]
            if u > -np.inf:
                acc += np.exp(u - mx)
        out[s] = mx + np.log(acc)
    return out
