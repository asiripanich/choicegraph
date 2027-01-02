"""A small network for the tests of Network: what an assignment writes into a run's folder, made up here, and the files that say
where the nodes are and what the roads and lines are called.

    zone 1 ... 11 === 12 ==> 13 ... 14, which the file of nodes does not have
"""

from pathlib import Path

import polars as pl

from choicegraph.core.compare_results import where_users_live

PERIODS = ("AM", "PM")
# link: from, to, the volume in the morning and in the evening, how full it is then
LINKS = {
    1: (11, 12, (900.0, 300.0), (0.95, 0.3)),
    2: (12, 11, (200.0, 800.0), (0.2, 1.1)),
    3: (12, 13, (500.0, 400.0), (0.75, 0.6)),
    4: (13, 14, (50.0, 50.0), (0.1, 0.1)),
    9: (1, 11, (70.0, 70.0), (0.0, 0.0)),  # joins a zone to the roads
}
# segment: line, type, from, to, who gets on and who is on it in the morning; in the evening half as many
SEGMENTS = {
    1: ("b1", "bus", 11, 12, 30.0, 30.0),
    2: ("b1", "bus", 12, 13, 10.0, 25.0),
    3: ("b2", "bus", 11, 12, 8.0, 8.0),
    4: ("r", "rail", 12, 13, 100.0, 100.0),
}
NODES = {1: (0.00, 0.00), 11: (0.01, 0.01), 12: (0.02, 0.01), 13: (0.03, 0.02)}  # in degrees
NAMES = {1: "Main Street east", 2: "Main Street west", 3: "Main Street east"}


def assigned(run: Path, scale: float = 1.0, transit: bool = True) -> None:
    """Put the network into the folder of a run, its volumes and riders times this."""
    folder = run / "outputs" / "roads"
    folder.mkdir(parents=True, exist_ok=True)
    links = [
        (link, a, b, period, 2.0 + at, volume[at] * scale, full[at] * scale, 1.5)
        for link, (a, b, volume, full) in LINKS.items()
        for at, period in enumerate(PERIODS)
    ]
    columns = ["link_id", "from_node", "to_node", "period", "time", "volume", "volume_to_capacity", "distance"]
    pl.DataFrame(links, schema=columns, orient="row").write_parquet(folder / "links.parquet")
    if not transit:
        return
    pieces = [
        (segment, line, kind, period, a, b, 3.0, 1.0, on * scale / (1 + at), load * scale / (1 + at))
        for segment, (line, kind, a, b, on, load) in SEGMENTS.items()
        for at, period in enumerate(PERIODS)
    ]
    columns = ["segment_id", "line", "type", "period", "from_node", "to_node", "minutes", "distance"]
    schema = [*columns, "boardings", "load"]
    pl.DataFrame(pieces, schema=schema, orient="row").write_parquet(folder / "transit.parquet")


# who uses them: low income people's share of each road and each line, the rest have a high income; and of every link and line a quarter shops
LOW = {1: 0.5, 2: 0.1, 3: 0.3, 4: 0.0, 9: 0.2}
LOW_RIDERS = {"b1": 0.6, "b2": 0.5, "r": 0.1}
SAMPLED = 0.1  # trips of the run for each vehicle; a rider is one


def used(run: Path, scale: float = 1.0) -> None:
    """Who makes the trips of `assigned`."""
    folder = run / "outputs" / "roads"

    def split(low: float) -> dict[tuple[str, str], float]:
        return {
            ("income", "1"): low,
            ("income", "2"): 1 - low,
            ("purpose", "work"): 0.75,
            ("purpose", "shopping"): 0.25,
        }

    links = [
        (link, period, *group, share * volume[at] * scale, share * volume[at] * SAMPLED)
        for link, (_, _, volume, _) in LINKS.items()
        for at, period in enumerate(PERIODS)
        for group, share in split(LOW[link]).items()
    ]
    columns = ["link_id", "period", "by", "value", "vehicles", "sampled"]
    pl.DataFrame(links, schema=columns, orient="row").write_parquet(folder / "road_users.parquet")
    pieces = [
        (
            segment,
            period,
            *group,
            share * on * scale / (1 + at),
            share * load * scale / (1 + at),
            share * load / (1 + at),
        )
        for segment, (line, _, _, _, on, load) in SEGMENTS.items()
        for at, period in enumerate(PERIODS)
        for group, share in split(LOW_RIDERS[line]).items()
    ]
    columns = ["segment_id", "period", "by", "value", "boardings", "load", "sampled"]
    pl.DataFrame(pieces, schema=columns, orient="row").write_parquet(folder / "transit_users.parquet")


def places(root: Path, more: str = "") -> None:
    """Give the project the places of the nodes. more: what else `map:` says."""
    (root / "inputs").mkdir(exist_ok=True)
    rows = [(node, lon, lat) for node, (lon, lat) in NODES.items()]
    pl.DataFrame(rows, schema=["node", "lon", "lat"], orient="row").write_csv(root / "inputs" / "nodes.csv")
    with (root / "project.yaml").open("a", encoding="utf-8") as project:
        project.write(f"map: {{nodes: inputs/nodes.csv{more}}}\n")


def followed(monkeypatch, zones: tuple[int, int, int] = (1, 2, 3)) -> None:
    """As if the runs could tell where those live who use a road or a line: in the morning 45 trips of 10 vehicles or riders each, 20 of
    them from the first of the zones; in the evening too few. AequilibraE does it in test_ext_aequilibrae."""
    of = {
        "AM": [(zones[0], "1", 200.0, 20.0), (zones[1], "2", 100.0, 10.0), (zones[2], "1", 150.0, 15.0)],
        "PM": [(zones[0], "1", 60.0, 6.0)],
    }

    def users(run, used, period, given_up=None):
        return pl.DataFrame(of[period], schema=["zone", "income", "amount", "sampled"], orient="row")

    monkeypatch.setattr(where_users_live, "can", lambda run, table: True)
    monkeypatch.setattr(where_users_live, "users", users)
