"""Python steps of the MTC project (each is named in package.yaml with what it reads and writes)."""
import numpy as np
import polars as pl

# accessibility.yaml CONSTANTS, and TRANSIT_SCALE_FACTOR from constants.yaml
DISPERSION_AUTO, DISPERSION_TRANSIT, DISPERSION_WALK = -0.05, -0.05, -1.00
MAX_WALK_DISTANCE, OVT_WEIGHT, TRANSIT_SCALE = 3.0, 2.0, 100.0
OVT = ["WLK_TRN_WLK_IWAIT", "WLK_TRN_WLK_XWAIT", "WLK_TRN_WLK_WACC", "WLK_TRN_WLK_WAUX", "WLK_TRN_WLK_WEGR"]


def accessibility(step):
    """ActivitySim's compute_accessibility (accessibility.csv): for each zone, retail and
    total employment summed over destinations with a decay on round-trip auto, transit and
    walk time, as log(1 + sum). Writes auPkRetail ... nmTotal on zones for this year."""
    zones = step.table("zones").sort("zone_id")
    s = step.skims
    pos = s.positions(zones["zone_id"].to_numpy())
    m = lambda name, period: np.asarray(s.matrix(name, period), dtype=float)[np.ix_(pos, pos)]
    retail, total = zones["RETEMPN"].cast(pl.Float64).to_numpy(), zones["TOTEMP"].cast(pl.Float64).to_numpy()
    out = {"zone_id": zones["zone_id"]}

    def put(retail_col, total_col, decay):
        out[retail_col], out[total_col] = np.log1p(decay @ retail), np.log1p(decay @ total)

    put("auPkRetail", "auPkTotal", np.exp((m("SOVTOLL_TIME", "AM") + m("SOVTOLL_TIME", "PM").T) * DISPERSION_AUTO))
    put("auOpRetail", "auOpTotal", np.exp((m("SOVTOLL_TIME", "MD") + m("SOVTOLL_TIME", "MD").T) * DISPERSION_AUTO))
    for cols, go, back in ((("trPkRetail", "trPkTotal"), "AM", "PM"), (("trOpRetail", "trOpTotal"), "MD", "MD")):
        od = (m("WLK_TRN_WLK_IVT", go) + OVT_WEIGHT * sum(m(n, go) for n in OVT)) / TRANSIT_SCALE
        do = ((m("WLK_TRN_WLK_IVT", back) + OVT_WEIGHT * sum(m(n, back) for n in OVT)) / TRANSIT_SCALE).T
        ok = (od > 0) & (do > 0)
        put(*cols, ok * np.exp(np.clip(od + do, 0, None) * DISPERSION_TRANSIT))
    nm = m("DISTWALK", "MD") + m("DISTWALK", "MD").T
    put("nmRetail", "nmTotal", (nm <= MAX_WALK_DISTANCE) * np.exp(nm * DISPERSION_WALK))
    step.attach("zones", pl.DataFrame(out))
