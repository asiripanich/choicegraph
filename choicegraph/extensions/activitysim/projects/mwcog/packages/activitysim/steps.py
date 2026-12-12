"""Python steps of the MWCOG project (each is named in package.yaml with the skims it reads)."""
import numpy as np
import polars as pl

# accessibility.yaml CONSTANTS
DISPERSION_AUTO, DISPERSION_TRANSIT, DISPERSION_WALK = -0.05, -0.05, -1.00
MAX_WALK_DISTANCE, OVT_WEIGHT = 3.0, 2.0
OVT = ["WK_TRN_WK_IWAIT", "WK_TRN_WK_XWAIT", "WK_TRN_WK_WACC_EGR", "WK_TRN_WK_WAUX"]


def accessibility(step):
    """ActivitySim's compute_accessibility (MWCOG's accessibility.csv): for each zone,
    retail and total employment summed over destinations with a decay on round-trip
    auto, transit and walk time, as log(1 + sum). Writes auPkRetail ... nmTotal on zones
    for this year. As in MWCOG's file, the peak transit trip home reads the outbound
    (origin to destination) skim in the PM period."""
    zones = step.table("zones").sort("zone_id")
    s = step.skims
    pos = s.positions(zones["zone_id"].to_numpy())
    m = lambda name, period: np.asarray(s.matrix(name, period), dtype=float)[np.ix_(pos, pos)]
    retail, total = zones["RETEMP"].cast(pl.Float64).to_numpy(), zones["TOTEMP"].cast(pl.Float64).to_numpy()
    out = {"zone_id": zones["zone_id"]}

    def put(retail_col, total_col, decay):
        out[retail_col], out[total_col] = np.log1p(decay @ retail), np.log1p(decay @ total)

    put("auPkRetail", "auPkTotal", np.exp((m("SOV_TIME", "AM") + m("SOV_TIME", "PM").T) * DISPERSION_AUTO))
    put("auOpRetail", "auOpTotal", np.exp((m("SOV_TIME", "MD") + m("SOV_TIME", "MD").T) * DISPERSION_AUTO))
    transit = lambda period: m("WK_TRN_WK_TOTIVT", period) + OVT_WEIGHT * sum(m(n, period) for n in OVT)
    for cols, od, do in ((("trPkRetail", "trPkTotal"), transit("AM"), transit("PM")),
                         (("trOpRetail", "trOpTotal"), transit("MD"), transit("MD").T)):
        put(*cols, ((od > 0) & (do > 0)) * np.exp((od + do) * DISPERSION_TRANSIT))
    nm = m("DISTWALK", "MD") + m("DISTWALK", "MD").T
    put("nmRetail", "nmTotal", (nm <= MAX_WALK_DISTANCE) * np.exp(nm * DISPERSION_WALK))
    step.attach("zones", pl.DataFrame(out))
