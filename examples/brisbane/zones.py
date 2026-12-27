"""The zones: the census's smallest areas (SA1) joined into about 2,100, and what each has to go to.

The survey gives every home and every trip end by SA1 (about 400 residents each). The region has 8,131 of them, more than a
model needs. So the SA1s of a suburb (SA2) are cut in two, along the longer side, until each piece has at most `MOST_AREAS` SA1s
and `MOST_PLACES` shops, offices and other places. A city centre so keeps its small zones.

Residents are the Bureau of Statistics' estimate for June 2025. What draws people is counted in places on the map: there is no
open count of jobs by zone yet."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import polars as pl
import pyarrow.parquet as pq
import shapely

COUNCILS = "Brisbane", "Gold Coast", "Ipswich", "Logan", "Moreton Bay", "Noosa", "Redland", "Sunshine Coast"
MOST_AREAS, MOST_PLACES = 6, 250
METRES = 7856  # GDA2020 / MGA zone 56
POST_OFFICE = 502_985, 6_961_700  # Brisbane's General Post Office

# what a place on the map is, by the start of its Overture category; the first that fits
KINDS = {
    "schools": ["education>place_of_learning>school", "education>place_of_learning>preschool", "health_care>childcare"],
    "colleges": ["education>place_of_learning>college_university", "education>place_of_learning>vocational"],
    "shops": ["shopping", "travel_and_transportation>fueling_station"],
    "food": ["food_and_drink"],
    "health": ["health_care"],
    "personal": ["lifestyle_services", "services_and_business>financial_service", "community_and_government"],
    "leisure": ["sports_and_recreation", "arts_and_entertainment", "cultural_and_historic", "geographic_entities"],
    "offices": ["services_and_business", "education", "travel_and_transportation", "lodging"],
}


def areas(outlines: gpd.GeoDataFrame, names: pd.DataFrame) -> gpd.GeoDataFrame:
    """The region's SA1s: code, SA2, council, outline in metres. `names` is the survey's own list of areas."""
    councils = names.dropna(subset="LGA").astype({"Sa1_code21": int}).set_index("Sa1_code21")["LGA"]
    councils = councils.str.replace(r" \(.*", "", regex=True)
    sa1 = outlines.to_crs(METRES)
    sa1 = sa1.assign(sa1=sa1["sa1_code_2021"].astype(int), sa2=sa1["sa2_code_2021"].astype(int))
    sa1["council"] = sa1["sa1"].map(councils)
    sa1 = sa1[sa1["council"].isin(COUNCILS)].sort_values("sa1").reset_index(drop=True)
    return sa1[["sa1", "sa2", "sa2_name_2021", "council", "geometry"]].rename(columns={"sa2_name_2021": "suburb"})


def places(path: Path) -> gpd.GeoDataFrame:
    """The places on the map: where, and of which of KINDS. Closed and doubtful ones are left out."""
    t = pq.read_table(path).to_pandas()
    t = t[(t["confidence"] >= 0.5) & ~t["operating_status"].isin(["permanently_closed", "temporarily_closed"])]
    known = t["taxonomy"].map(lambda x: ">".join(x["hierarchy"]) if x and x["hierarchy"] is not None else "")
    kind = pd.Series("", index=t.index)
    for name, starts in KINDS.items():
        kind[(kind == "") & known.str.startswith(tuple(starts))] = name
    x, y = (t["bbox"].map(lambda b, k=k: b[k]) for k in ("xmin", "ymin"))
    out = gpd.GeoDataFrame({"kind": kind}, geometry=gpd.points_from_xy(x, y), crs=4326).to_crs(METRES)
    return out[out["kind"] != ""]


def residents(book: Path) -> pd.Series:
    """How many people live in each SA1, by its code: the newest year of the Bureau's estimates."""
    t = pl.read_excel(book, sheet_id=1, has_header=False, infer_schema_length=0)
    head = t.with_row_index().filter(pl.col("column_0") == "SA1").row(0)
    newest = (
        max((str(v), i) for i, v in enumerate(head) if str(v)[:2] == "20")[1] - 1
    )  # "2025p", without the row number
    t = t.select(
        sa1=pl.col("column_0").cast(pl.Int64, strict=False), people=pl.nth(newest).cast(pl.Int64, strict=False)
    )
    return t.drop_nulls().to_pandas().set_index("sa1")["people"]


def cut(x: np.ndarray, y: np.ndarray, busy: np.ndarray) -> np.ndarray:
    """A piece number for each SA1 of one suburb."""
    piece, todo = np.zeros(len(x), int), [np.arange(len(x))]
    made = 0
    while todo:
        rows = todo.pop()
        if len(rows) > 1 and (len(rows) > MOST_AREAS or busy[rows].sum() > MOST_PLACES):
            along = x if np.ptp(x[rows]) > np.ptp(y[rows]) else y
            rows = rows[np.argsort(along[rows], kind="stable")]
            load = np.cumsum(1 / len(rows) + busy[rows] / max(busy[rows].sum(), 1))  # homes and places count alike
            at = int(np.clip(np.searchsorted(load, load[-1] / 2) + 1, 1, len(rows) - 1))
            todo += [rows[at:], rows[:at]]
        else:
            made += 1
            piece[rows] = made
    return piece


def make(
    outlines: gpd.GeoDataFrame, names: pd.DataFrame, map_places: Path, book: Path
) -> tuple[pl.DataFrame, pl.DataFrame, gpd.GeoDataFrame]:
    """The zones, which zone each SA1 is in, and the zones' outlines."""
    sa1, spots = areas(outlines, names), places(map_places)
    at = gpd.sjoin(spots, sa1[["sa1", "geometry"]], predicate="within")
    counts = at.groupby(["sa1", "kind"]).size().unstack(fill_value=0).reindex(columns=list(KINDS), fill_value=0)
    sa1 = sa1.join(counts, on="sa1").fillna(dict.fromkeys(KINDS, 0))
    inside = sa1.representative_point()
    sa1["x"], sa1["y"], sa1["all_places"] = inside.x, inside.y, sa1[list(KINDS)].sum(axis=1)
    pieces = [
        pd.Series(cut(g.x.to_numpy(), g.y.to_numpy(), g.all_places.to_numpy()), g.index) for _, g in sa1.groupby("sa2")
    ]
    sa1["zone_id"] = pd.factorize(sa1["sa2"] * 1000 + pd.concat(pieces).reindex(sa1.index), sort=True)[0] + 1
    sa1["residents"], sa1["km2"] = sa1["sa1"].map(residents(book)).fillna(0), sa1.area / 1e6
    total = dict.fromkeys((*KINDS, "all_places", "residents", "km2"), "sum")
    zones = sa1.groupby("zone_id").agg({"sa2": "first", "suburb": "first", "council": "first", **total})
    # a zone's middle is that of its homes and places, not of its outline: much of a large zone is bush
    weight = 20 + sa1["all_places"]
    for c in "xy":
        zones[c] = (sa1[c] * weight).groupby(sa1["zone_id"]).sum() / weight.groupby(sa1["zone_id"]).sum()
    zones["km_to_city"] = np.hypot(zones["x"] - POST_OFFICE[0], zones["y"] - POST_OFFICE[1]) / 1000
    zones = zones.astype(dict.fromkeys((*KINDS, "all_places", "residents"), "int64")).reset_index()
    shape = sa1[["zone_id", "geometry"]].dissolve("zone_id").reset_index()
    return pl.from_pandas(zones), pl.from_pandas(sa1[["sa1", "zone_id", "x", "y"]]), shape


def to_map(outlines: gpd.GeoDataFrame, file: Path) -> None:
    """The zones' outlines as GeoJSON, in degrees, for the maps of `choicegraph ui` (map: in project/project.yaml). They lose the
    bends of less than 20 metres, a border the same ones for both its zones."""
    lines = gpd.GeoSeries(shapely.coverage_simplify(outlines.geometry.to_numpy(), 20), crs=outlines.crs)
    outlines.set_geometry(lines).to_crs(4326).to_file(file, driver="GeoJSON", COORDINATE_PRECISION=5)
