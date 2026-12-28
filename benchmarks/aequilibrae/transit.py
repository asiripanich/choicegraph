"""MTC's 2015 transit network (Travel Model One) as the tables of the AequilibraE extension's transit steps.

    python benchmarks/aequilibrae/transit.py CACHE_DIR OUT_DIR

Downloads the transit line files and the walk support links from the same fixed commit of
github.com/BayAreaMetro/TM1_2015_Base_Network as network.py (whose road links it also reads), into
CACHE_DIR unless they are there, and stops if a file isn't the one recorded here. The files are
read only as data. That repository states no licence, so they are never copied into this one.
Writes OUT_DIR/transit_segments.parquet (one row for each piece of a line between two nodes; a bus's piece
on a road names the road's link, so its time can follow the road assignment) and
OUT_DIR/walk_links.parquet (where people walk: streets, and the paths into stations).

The rules come from MTC's own scripts (BayAreaMetro/travel-model-one, model-files/scripts/skims):
line types by mode number (TransitSkims.job), the minutes a bus takes on a street (PrepHwyNet.job)
and the streets people walk on.
"""

import re
import sys
from pathlib import Path

import numpy as np
import polars as pl
from network import COMMIT, SHA256, fetch, read_dbf

SOURCE = f"https://raw.githubusercontent.com/BayAreaMetro/TM1_2015_Base_Network/{COMMIT}/trn"
# the files transit_lines/Transit_Lines.block reads (SONOMA_Intercity.tpl is not one), and the walk support links
TRANSIT_SHA256 = {
    "transit_lines/AC_LOCAL.tpl": "204dffc13467d2e3aa5685154de61d18de86a4f94f82fb790ae02bea9362e99c",
    "transit_lines/AC_TransBay.tpl": "cce616415167c76d97115041bd76d15d800547287724d09c8e451b9d1b343963",
    "transit_lines/CALTRAIN.tpl": "897e2b6e70a20f7370b5f61dc5818b2a5c5337d779e9690c2daeb334b02cad7e",
    "transit_lines/CALTRAIN_Shuttle.tpl": "6608cd20a4369b03205333cc1ac1ee02b967a8bfb0aae60c78da3bf32146930e",
    "transit_lines/CCCTA_EXP.tpl": "aee0f37b4b44d754aadd276ef791522b21d030aa31a417525bccafad855dc83e",
    "transit_lines/CCCTA_local.tpl": "456ca5b71971e3f0679431ceb862cdfcaf29d0278444fa33fcaf2298595dffc8",
    "transit_lines/Dbx.tpl": "3585cfb78651085521d0a057dbd4787d4a12311daa66b15ce093d7aed9dbc92d",
    "transit_lines/Emery.tpl": "759079857aaa08ac3f485ec0154f8540c61ede568cb08ad699e83ef84b3c3604",
    "transit_lines/FAIRFIELD.tpl": "508d66bbc61426fba896b40f790401f6df0e0c0c187fdb47e0e924eb4b94071e",
    "transit_lines/Ferry.tpl": "e9db0af7841ce0b47641bf5752dbb25ad40d376086f0b9848da963fa3a8d5dc6",
    "transit_lines/Ggt_Express.tpl": "e02b2925361a13dd50472544edd54a6d6a32c2423a5273732a826d754bdbe5ce",
    "transit_lines/Ggt_Local.tpl": "f7084a9dba63151ecb6a4f8873e3d57394b48482603ba88b3768752afe958088",
    "transit_lines/Muni_CableCars.tpl": "8b7237c92ac04a93e29f23e25e14f6c5fa1720cfc44a5c28d5fabecb093d09f5",
    "transit_lines/Muni_Local.tpl": "257900ce124d087a8c8ec8fef83b2c8e03df0e5b6a1844b46d0d602eed2cb12c",
    "transit_lines/Munimetro.tpl": "166e1a9f190a73a3b1a7813273a0455759e2ccd96296da94141d73340f105667",
    "transit_lines/Napa_Local.tpl": "975d482f5c1e2b368014eff7b04f8a963b1219daee7c5c5ede9534227a4999e6",
    "transit_lines/Petaluma.tpl": "1e10e84284254bd800c5a832c7c5dde7b86e117f4691026af97239c4510a431d",
    "transit_lines/SAM_EXP.tpl": "e0fdd0be88cd2cdb7607bd1f3c84b29a3e43155221bcfd3d47932a9a179ea293",
    "transit_lines/SANTA_ROSA.tpl": "1e62805d31fc7cf2959298db824fb623d117428ca0afdc8837472bb5a693522b",
    "transit_lines/SCVTA_EXP.tpl": "ab58b7f62cf8a5d40a1f37371796c901f36743afca2a92c366854f1562208075",
    "transit_lines/SCVTA_LRT.tpl": "1425c8bc95a283a928a8f13b2fdbd89150382c29fdd6b1f6eb3ea0b9631884d5",
    "transit_lines/SCVTA_Limited.tpl": "6f73f72ab1210b77bb2fb4a4919759716a6025792a01a937e12a3a78b96af05d",
    "transit_lines/SOLTRANS_Link.tpl": "9996a5a57c3592ca0c65fbfeefdf0ed64efa8a594e23a6c6526fe4297a6a9e92",
    "transit_lines/SOLTRANS_Local.tpl": "1bc6d44eff0c88f879dafef871ccf0113aa142c8c828ebf2f0517085e721c07c",
    "transit_lines/SONOMA_Local.tpl": "49c1da55aec96e270a100a0fc564020246d0f3d1020522d0aa7a33b7237153e4",
    "transit_lines/STANFORD_Shuttle.tpl": "8810eab6e549b036ace92cc102d40a3149be02c73d966b1622c108cddd2eb8ed",
    "transit_lines/SamTrans_Local.tpl": "0a8def36c391f42abcd5c3cea7f5b3cf7bb934d4a129a31ed2abc4591e780583",
    "transit_lines/San_Leandro_Links.tpl": "bbaa779ee33c07d8d8373eb5395fb87622194b6dcb83e4ea8cc7b312186033a0",
    "transit_lines/Tridelta.tpl": "b8568d653094acd19d9d4bce505ab260fc01ad679b1169b0c4f705bc927f8064",
    "transit_lines/Unioncty.tpl": "1ff887b38a3710a18164310b989c29c7457db26b9feabfabb2ff32a73944625e",
    "transit_lines/Vacaville.tpl": "6270fa457496d136d57e11dfce02aad4327e7b69c998dc6790aa48e5c5cb7b57",
    "transit_lines/WESTCAT.tpl": "8c3b76a8e084b3412a09eb9d5292fa8ee18a9933226d2ed8ccd69404b706cef6",
    "transit_lines/WHEELS_Local.tpl": "5d72469fc93dd7ae3b8f02e2417cb15d833e18fe904e3b8f2b04a38fa064d9e4",
    "transit_lines/Wheels_ACE_Shuttles.tpl": "ee38e2714c2723272168500450d17a52c25561cde96df9f1fc9e23334b3fc644",
    "transit_lines/ace.tpl": "1e192e4e4d8c451eb7b2da1cd47ef053d3a1bec4008ac406f79f342edab68880",
    "transit_lines/american_canyon.tpl": "ca187552ce35c438020bc4d5ea7578062e358f283c7554248ef8826588ba5330",
    "transit_lines/amtrak.tpl": "edce3da1268ca83a66a66fef5d5d5ed13967eaab0cb4a068de4c0e7ad1f7ca80",
    "transit_lines/menlopark_midday.tpl": "396438438752805ee7e9b4ee73da22819c44a1d04856c06a30a86ec2fc89d9d9",
    "transit_lines/palo_alto.tpl": "415371a17e41a24ebe4373f2140ece3bda0f38e06328d74d365ddce5ef646dc7",
    "transit_lines/westberkeley.tpl": "f93216150276e4f6940b4c6f7af9816a47151c0bc6472bcab8df22c8117aaeca",
    "transit_lines/BART.TPL": "9e5598cb5f7b9e431bf14aa3a633c9a985fc59c3f8bee24ab9b8b06794b0e41e",
    "transit_lines/SCVTA_Local.TPL": "3ef948fc3c3788df8f64f1981b9c1c5e8b0c032088b61a99cef1b5f947e06878",
    "transit_lines/SCVTA_Shuttle.TPL": "0518f5e397f8318c06774bb75d37ccc9c50bbb0a29832bb93c8cd5cf11afba75",
    "transit_lines/bus_links.link": "ca4ecd0aca5c284cda1e85311f0225679e6482caa3e3b9687ba918f1bfa28eaf",
    "transit_support/FERRY_neti_access_links.dat": "ab8783898612e5f78c49a030f9ce99a4b01f61af09c31c32fb97dd0200885253",
    "transit_support/commuter_rail_neti_access_links.dat": "e2fab0bf69e05c88e2ab041fa214e17807310954d3240775ebb882edcaba470f",
    "transit_support/express_bus_neti_access_links.dat": "45390fec7fab576fad431590c877a7ffd683571ff9cf5632d62cb4f9bcb08a8c",
    "transit_support/heavy_rail_neti_access_links.dat": "d90fb8c5a62443507bae24fe4bf0d659adc200466c9a10fc6396b53df924aaa0",
    "transit_support/light_rail_neti_access_links.dat": "9e8e905cb6f050aace735bbf843893de3b9d20b53650937a0b48d4e57cf16af5",
    "transit_support/FERRY_neti_xfer_links.dat": "87a42e9c4fa215f49e6b748ee69192b5ffe98d23e8df4837e149571c173e9ac1",
    "transit_support/commuter_rail_neti_xfer_links.dat": "ff04415627e5fe1e834234d6a62af7e346acbdbc4fa577f26c902260ab4143f9",
    "transit_support/express_bus_neti_xfer_links.dat": "fefc2a7b1c9a0fbcc6f82ee411bd2fd2cf7834515aee452789c38a7633e1da75",
    "transit_support/heavy_rail_neti_xfer_links.dat": "fa6f434511e4f10b2c5a5e1d5df313391576b14c8ed088317577076337842ecd",
    "transit_support/light_rail_neti_xfer_links.dat": "b9bdf40749b7be4e0e710b2d4d8aa453b99168ca4e1d76fd7958a047108e0f60",
    "transit_support/FERRY.zac": "c095f215e15a7daca7bb27cad010707b2dafefc0983a7fd0bd9f11fc3f4cc526",
    "transit_support/commuter_rail.zac": "7e33f2187f39ac1bb63712889d85302872fcfcefb86197d3fe34cc105319bc64",
    "transit_support/heavy_rail.zac": "4bb39b203e9309a7df191e1e50af21583f1898de2015ff532df216c81e933981",
    "transit_support/light_rail.zac": "e17cd8dcfd6b97fe469bd438fb41f5477d57d877a53c1301ee00e887e565b460",
    "transit_support/WALK_access.sup": "c890da6a0e0c2c025d831ad7549841f4bc2eeda0e8cae5e070e1c39434b9a45c",
}
PERIODS = ("EA", "AM", "MD", "PM", "EV")  # FREQ[1] to FREQ[5]: the minutes between vehicles in each
# TransitSkims.job's line-haul modes, by mode number
TYPES = ((10, 79, "local"), (80, 99, "express"), (100, 109, "ferry"), (110, 119, "light_rail"))
TYPES += ((120, 129, "heavy_rail"), (130, 139, "commuter_rail"))
# PrepHwyNet.job: a bus is slower than a car by these minutes a mile, by area type, except on freeways
DELAY = {0: 2.46, 1: 2.46, 2: 1.74, 3: 1.74, 4: 1.14, 5: 0.08}
FREEWAYS = (1, 2, 3, 8)  # facility types: freeway-to-freeway connectors, freeways, expressways, managed lanes
NO_WALKING = (1, 2, 3, 5, 8)  # the same and ramps
METERS_A_MILE = 1609.344
STRAIGHT = 15.0  # miles an hour of a bus between two nodes that no link joins


# whose lines the modes with the most of them are, as the line files are named
OPERATORS = {
    **dict.fromkeys((21, 110), ("Muni", "")),
    24: ("SamTrans", ""),
    **dict.fromkeys((27, 28, 81, 111), ("VTA", "VTA|LRT")),
    **dict.fromkeys((30, 84), ("AC Transit", "AC")),
    **dict.fromkeys((70, 87, 88), ("Golden Gate Transit", "GG")),
    120: ("BART", ""),
    130: ("Caltrain", ""),
}


COLOURS = r"^(BLUE|GREEN|ORANGE|RED|YELLOW)"  # the lines of BART


def line_name(line: str, mode: int) -> str:
    """A line as a map names it: `AC Transit 1 back` for 30_1AC back, `BART Yellow W` for 120_YELLOWW."""
    if mode not in OPERATORS:
        return line
    operator, tag = OPERATORS[mode]
    code = line.partition("_")[2] or line
    code = re.sub(COLOURS, lambda colour: f"{colour[0].title()} ", re.sub(tag, "", code) if tag else code)
    return f"{operator} {re.sub(' +', ' ', code).strip()}"


def records(text: str) -> list[dict]:
    """The LINE and LINK records of a Cube line file: each a dict of KEY -> value, with N, the
    nodes, as a list of (node, access) where access is 1 boarding only, 2 alighting only, 0 both.
    ACCESS sets the node before it; ACCESS_C sets that node and every later one until the next
    ACCESS_C (Golden Gate Transit, for one, only picks riders up in San Francisco going north and
    only lets them off going south, so it carries no trips within the city)."""
    text = "\n".join(line.split(";", 1)[0] for line in text.splitlines())
    text = re.sub(r'"[^"]*"', lambda m: m.group(0).replace(",", "\x01").replace(" ", "\x02"), text)
    text = re.sub(r"\s*=\s*", "=", text)
    out: list[dict] = []
    going = 0
    for token in re.split(r"[,\s]+", text):
        if not token:
            continue
        upper = token.upper()
        if upper in ("LINE", "LINK"):
            out.append({"kind": upper, "N": []})
            going = 0  # the ACCESS_C in force
            continue
        if not out:
            continue
        rec = out[-1]
        if "=" in token:
            key, _, value = token.partition("=")
            key = key.upper()
            if key == "N":
                rec["N"].append([int(value), going])
            elif key == "NODES":  # a-b, or a, b
                rec["NODES"] = [int(x) for x in value.split("-") if x]
            elif key in ("ACCESS", "ACCESS_C"):
                if rec["N"]:
                    rec["N"][-1][1] = int(value)
                if key == "ACCESS_C":
                    going = int(value)
            else:
                rec[key] = value.strip('"').replace("\x01", ",").replace("\x02", " ")
        elif re.fullmatch(r"-?\d+", token) and rec["kind"] == "LINE" and rec["N"]:
            rec["N"].append([int(token), going])
        elif re.fullmatch(r"\d+", token) and rec["kind"] == "LINK" and len(rec.get("NODES", ())) == 1:
            rec["NODES"].append(int(token))
    return out


def link_records(texts: list[str]) -> dict[tuple[int, int], tuple[float, float]]:
    """(from, to) -> (minutes or nan, miles) of the transit-only links the line files code."""
    links = {}
    for text in texts:
        for rec in records(text):
            if rec["kind"] != "LINK":
                continue
            if len(rec.get("NODES", ())) != 2:
                raise SystemExit(f"a link record without two nodes: {rec}")
            a, b = rec["NODES"]
            miles = float(rec.get("DIST", "nan")) / 100
            minutes = float(rec["TIME"]) if "TIME" in rec else miles / float(rec["SPEED"]) * 60
            links[(a, b)] = (minutes, miles)
            if rec.get("ONEWAY", "Y").upper()[0] not in ("Y", "T"):
                links.setdefault((b, a), (minutes, miles))
    return links


def line_type(mode: int) -> str:
    for low, high, name in TYPES:
        if low <= mode <= high:
            return name
    raise SystemExit(f"mode {mode} is not a line-haul mode")


def segments(texts: list[str], roads: pl.DataFrame, xy: dict[int, tuple[float, float]]) -> pl.DataFrame:
    """One row for each piece of each line between two nodes, in the line's order. A piece on a link
    the network has only the other way takes that link's time; one on no link (9 pieces of MTC's
    lines) takes the straight line at STRAIGHT miles an hour. A line's RUNTIME is left out, as MTC's skims
    leave it out (TransitSkims.job: useruntime = n). A piece on a road that congests names that road's link
    (road_link, network.py's link_id) and the minutes a bus adds to a car's time on it (delay), so that its
    time follows the road assignment."""
    coded = link_records(texts)
    road = {
        (a, b): (t, d, (i, delay) if not fixed else None)
        for i, a, b, t, d, delay, fixed in zip(
            roads["link_id"].to_list(),
            roads["A"].to_list(),
            roads["B"].to_list(),
            roads["bus_time"].to_list(),
            roads["DISTANCE"].to_list(),
            roads["bus_delay"].to_list(),
            (roads["TSIN"] == 1).to_list(),
            strict=True,
        )
    }
    rows, missing = [], set()
    for text in texts:
        for rec in records(text):
            if rec["kind"] != "LINE":
                continue
            mode = int(rec["MODE"])
            headways = [float(rec.get(f"FREQ[{i}]", 0)) for i in range(1, 6)]
            nodes = [n for n in rec["N"] if n[0] > 0 or -n[0] in xy]  # a line passes 1 node the network lost
            directions = [nodes] if rec.get("ONEWAY", "T").upper()[0] in ("T", "Y") else [nodes, nodes[::-1]]
            for d, stops in enumerate(directions):
                name = rec["NAME"] if d == 0 else f"{rec['NAME']} back"
                pieces = []
                for (a, a_access), (b, b_access) in zip(stops, stops[1:], strict=False):
                    pair = (abs(a), abs(b))
                    back = pair[::-1]
                    found = coded.get(pair) or road.get(pair) or coded.get(back) or road.get(back)
                    if found is None:
                        missing.add(pair)
                        miles = straight(xy, *pair)
                        found = (miles / STRAIGHT * 60, miles)
                    minutes, miles = found[:2]
                    on_road = found[2] if len(found) > 2 and found[2] is not None else (None, 0.0)
                    board = a > 0 and a_access != 2 if d == 0 else a > 0 and a_access != 1
                    alight = b > 0 and b_access != 1 if d == 0 else b > 0 and b_access != 2
                    pieces.append([pair[0], pair[1], bool(board), bool(alight), minutes, miles, *on_road])
                for seq, p in enumerate(pieces):
                    rows.append([name, line_type(mode), mode, seq, *p, *headways])
    if missing:
        print(f"{len(missing)} pieces of lines are on no road or transit link, such as {sorted(missing)[:3]}")
    columns = ["line", "type", "mode", "seq", "from_node", "to_node", "board", "alight", "minutes", "distance"]
    columns += ["road_link", "delay", *(f"headway_{p}" for p in PERIODS)]
    df = pl.DataFrame(rows, schema=columns, orient="row").with_columns(pl.col("road_link").cast(pl.Int64))
    names = {line: line_name(line, mode) for line, mode in df.select("line", "mode").unique().iter_rows()}
    named = pl.col("line").replace_strict(names, return_dtype=pl.String).alias("name")
    return df.select(pl.int_range(1, pl.len() + 1).alias("segment_id"), pl.all(), named)


def coordinates(nodes: pl.DataFrame) -> dict[int, tuple[float, float]]:
    return {n: (x, y) for n, x, y in zip(nodes["N"].to_list(), nodes["X"].to_list(), nodes["Y"].to_list(), strict=True)}


def straight(xy: dict[int, tuple[float, float]], a: int, b: int) -> float:
    """Miles between two nodes as the crow flies (the nodes' X and Y are in meters)."""
    (xa, ya), (xb, yb) = xy[a], xy[b]
    return float(np.hypot(xa - xb, ya - yb)) / METERS_A_MILE


def walk_links(files: dict[str, Path], roads: pl.DataFrame, nodes: pl.DataFrame) -> pl.DataFrame:
    """Both directions of every street people may walk on, and the paths between streets and stations."""
    xy = coordinates(nodes)
    streets = roads.filter(~pl.col("FT").is_in(NO_WALKING)).select(
        pl.col("A").cast(pl.Int64).alias("from_node"),
        pl.col("B").cast(pl.Int64).alias("to_node"),
        pl.col("DISTANCE").alias("distance"),
    )
    extra = []
    for name, path in files.items():
        text = path.read_text(errors="replace")
        if name.endswith("neti_access_links.dat") or name.endswith("neti_xfer_links.dat"):
            for line in text.splitlines():
                parts = line.split(";", 1)[0].split()
                if len(parts) >= 2:
                    a, b = int(parts[0]), int(parts[1])
                    known = a in xy and b in xy
                    extra.append((a, b, float(parts[2]) if len(parts) > 2 else straight(xy, a, b) if known else 0.0))
        elif name.endswith(".zac"):
            for a, b in re.findall(r"link=\s*(\d+)\s*-\s*(\d+)", text, flags=re.I):
                known = int(a) in xy and int(b) in xy
                extra.append((int(a), int(b), straight(xy, int(a), int(b)) if known else 0.0))
        elif name.endswith("WALK_access.sup"):
            for a, b, dist in re.findall(r"nodes=\s*(\d+)\s*-\s*(\d+)\s+dist=\s*(\d+)", text, flags=re.I):
                extra.append((int(a), int(b), float(dist) / 100))
    gone = [(a, b) for a, b, _ in extra if a not in xy or b not in xy]
    if gone:  # stations of other years
        print(f"{len(gone)} support links name nodes the network does not have, such as {gone[:3]}; left out")
    extra = [(a, b, d) for a, b, d in extra if a in xy and b in xy]
    paths = pl.DataFrame(extra, schema=["from_node", "to_node", "distance"], orient="row")
    both = pl.concat(
        [
            streets,
            paths,
            paths.select("to_node", "from_node", "distance").rename({"to_node": "from_node", "from_node": "to_node"}),
        ]
    )
    both = both.group_by("from_node", "to_node").agg(pl.col("distance").min()).sort("from_node", "to_node")
    return both.select(pl.int_range(1, pl.len() + 1).alias("walk_id"), pl.all())


def bus_times(raw: pl.DataFrame) -> pl.DataFrame:
    """The road links with the minutes a bus takes on each when the roads are empty (PrepHwyNet.job)."""
    free = pl.when(pl.col("TSIN") == 1).then("OT").otherwise(pl.col("DISTANCE") / pl.col("FFS") * 60)
    delay = pl.when(pl.col("FT").is_in(FREEWAYS)).then(0.0).otherwise(pl.col("AT").replace_strict(DELAY, default=0.0))
    per_mile = pl.when(pl.col("BRT") == 1).then(delay * 0.5).otherwise(delay)
    raw = raw.with_columns(pl.col("A", "B", "FT", "AT", "BRT").cast(pl.Int64))
    raw = raw.with_columns(pl.int_range(1, pl.len() + 1).alias("link_id"))  # as network.py numbers the links
    return raw.with_columns((per_mile * pl.col("DISTANCE")).alias("bus_delay")).with_columns(
        (free + pl.col("bus_delay")).alias("bus_time")
    )


def build(cache: Path, out: Path) -> dict[str, Path]:
    """The two tables in `out` (transit_segments.parquet and walk_links.parquet), from the files in `cache`."""
    road_files = fetch(cache, SOURCE.rsplit("/", 1)[0] + "/shapefile", SHA256)
    files = fetch(cache / "trn", SOURCE, TRANSIT_SHA256)
    roads = bus_times(read_dbf(road_files["freeflow_links.dbf"]))
    nodes = read_dbf(road_files["freeflow_nodes.dbf"]).with_columns(pl.col("N").cast(pl.Int64))
    texts = [p.read_text(errors="replace") for n, p in files.items() if n.startswith("transit_lines/")]
    pieces = segments(texts, roads, coordinates(nodes))
    walks = walk_links({n: p for n, p in files.items() if n.startswith("transit_support/")}, roads, nodes)
    out.mkdir(parents=True, exist_ok=True)
    made = {"transit_segments": out / "transit_segments.parquet", "walk_links": out / "walk_links.parquet"}
    pieces.write_parquet(made["transit_segments"])
    walks.write_parquet(made["walk_links"])
    lines = pieces.group_by("type").agg(pl.col("line").n_unique().alias("lines"), pl.len().alias("pieces"))
    print(", ".join(f"{t} {n} lines" for t, n in lines.sort("type").select("type", "lines").iter_rows()))
    print(f"{walks.height:,} walk links")
    return made


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
