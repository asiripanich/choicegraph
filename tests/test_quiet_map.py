"""The quiet map that lies under the zones: cut out of a release of Overture Maps, here a tiny one on this disk, and kept."""

import gzip
import json
import re
import struct
import threading
from pathlib import Path

import polars as pl
import pytest

from choicegraph.core.diary import quiet
from choicegraph.errors import DataError, SpecError
from choicegraph.ui import quiet_map
from choicegraph.ui.answers import Answers
from choicegraph.ui.workspace import Workspace
from citydata import copy_city

ZONES = (10.0, 50.0, 10.5, 50.2)  # whose map is a tenth of a degree larger on each side
HERE, THERE = [9.0, 49.0, 11.0, 51.0], [100.0, -40.0, 120.0, -30.0]  # what two files say of themselves


def point(x: float, y: float) -> bytes:
    return struct.pack("<BIdd", 1, 1, x, y)


def line(*points: tuple[float, float]) -> bytes:
    return struct.pack("<BII", 1, 2, len(points)) + b"".join(struct.pack("<dd", *p) for p in points)


def area(*rings: list[tuple[float, float]]) -> bytes:
    said = b"".join(struct.pack("<I", len(r)) + b"".join(struct.pack("<dd", *p) for p in r) for r in rings)
    return struct.pack("<BII", 1, 3, len(rings)) + said


def square(x: float, y: float, side: float) -> list[tuple[float, float]]:
    return [(x, y), (x + side, y), (x + side, y + side), (x, y + side), (x, y)]


def many(kind: int, *parts: bytes) -> bytes:
    return struct.pack("<BII", 1, kind, len(parts)) + b"".join(parts)


INSIDE, OUTSIDE = (10.0, 10.1, 50.0, 50.1), (30.0, 31.0, 50.0, 50.1)  # the box of a row: xmin, xmax, ymin, ymax


def table(rows: list[dict]) -> pl.DataFrame:
    def whole(row: dict) -> dict:
        box = dict(zip(("xmin", "xmax", "ymin", "ymax"), row.get("bbox", INSIDE)))
        names, seen = {"primary": row.get("name")}, {"prominence": row.get("prominence")}
        more = {"names": names, "cartography": seen, "bbox": box}
        return {"subtype": row.get("subtype"), "class": row.get("class"), "geometry": row["geometry"], **more}

    kinds = {"xmin": pl.Float32, "xmax": pl.Float32, "ymin": pl.Float32, "ymax": pl.Float32}
    schema = {
        "subtype": pl.String,
        "class": pl.String,
        "geometry": pl.Binary,
        "names": pl.Struct({"primary": pl.String}),
        "cartography": pl.Struct({"prominence": pl.Int32}),
        "bbox": pl.Struct(kinds),
    }
    return pl.DataFrame([whole(row) for row in rows], schema=schema)


BEND = line((10.0, 50.0), (10.05, 50.000005), (10.1, 50.0), (10.1, 50.1))  # its second point is half a metre off
WORLD = {
    "divisions/type=division": [
        {"subtype": "locality", "class": "city", "name": "Middling", "prominence": 40, "geometry": point(10.2, 50.1)},
        {"subtype": "locality", "class": "city", "name": "Large", "prominence": 80, "geometry": point(10.1, 50.1)},
        {"subtype": "macrohood", "name": "Middling", "geometry": point(10.21, 50.1)},  # the same one, as another thing
        {"subtype": "locality", "class": "hamlet", "name": "Few", "geometry": point(10.1, 50.0)},
        {"subtype": "locality", "name": "Elsewhere", "geometry": point(30.5, 50.0), "bbox": OUTSIDE},
    ],
    "base/type=land_use": [
        {"subtype": "park", "class": "park", "geometry": area(square(10.0, 50.0, 0.1), square(10.02, 50.02, 0.05))},
        {"subtype": "recreation", "class": "pitch", "geometry": area(square(10.0, 50.0, 0.1))},
        {"subtype": "park", "class": "park", "geometry": area(square(10.0, 50.0, 0.0001))},  # too small to see
    ],
    "base/type=land": [
        {"subtype": "forest", "geometry": many(6, area(square(10.2, 50.0, 0.1)), area(square(10.4, 50.0, 0.1)))}
    ],
    "base/type=water": [
        {"subtype": "ocean", "geometry": area(square(10.3, -20.0, 90.0))},
        {"subtype": "stream", "class": "stream", "geometry": line((10.0, 50.0), (10.1, 50.1))},
        {"subtype": "human_made", "class": "swimming_pool", "geometry": area(square(10.0, 50.0, 0.1))},
    ],
    "transportation/type=segment": [
        {"subtype": "road", "class": "motorway", "geometry": BEND},
        {"subtype": "road", "class": "residential", "geometry": line((10.0, 50.0), (10.0, 50.1))},
        {"subtype": "road", "class": "footway", "geometry": BEND},
        {"subtype": "road", "class": "primary", "geometry": BEND, "bbox": OUTSIDE},
    ],
}


@pytest.fixture
def overture(tmp_path_factory, monkeypatch) -> list[str]:
    """Overture's store, with an older release beside the newest. It answers the files that were read, beyond their ends."""
    store, opened = tmp_path_factory.mktemp("store"), []
    for kind, rows in WORLD.items():
        for name, box in {"here": HERE, "there": THERE}.items():
            file = store / f"release/2026-12-16.0/theme={kind}/{name}.zstd.parquet"
            file.parent.mkdir(parents=True, exist_ok=True)
            table(rows).write_parquet(file, metadata={"geo": json.dumps({"columns": {"geometry": {"bbox": box}}})})

    def ask(query: str, **headers: str) -> bytes:
        if not query.startswith("?"):
            assert headers == {"Range": "bytes=-16384"}
            return (store / query).read_bytes()[-16384:]
        under = re.search(r"prefix=([^&]*)", query)[1]
        if query.endswith("&delimiter=/"):
            return "".join(f"<Prefix>{under}{day}/</Prefix>" for day in ("2026-11-18.0", "2026-12-16.0")).encode()
        return "".join(f"<Key>{under}{p.name}</Key>" for p in sorted((store / under).iterdir())).encode()

    def scan(key: str) -> pl.LazyFrame:
        opened.append(key)
        return pl.scan_parquet(store / key, hive_partitioning=False, row_index_name="row")

    monkeypatch.setattr(quiet, "_ask", ask)
    monkeypatch.setattr(quiet, "_scan", scan)
    return opened


def whole(steps: list[int]) -> list[tuple[int, int]]:
    """The points of a line that is kept as its steps."""
    x = y = 0
    return [(x := x + dx, y := y + dy) for dx, dy in zip(steps[::2], steps[1::2])]


def test_a_region_is_cut_out_of_the_newest_release(overture, tmp_path):
    file, told = tmp_path / quiet.FILE, []
    quiet.get(ZONES, file, lambda here, of: told.append((here, of)), threading.Event())
    assert told == [(n, 5) for n in range(6)]
    assert not [key for key in overture if "/there." in key]  # which says that it has another part of the world
    about = quiet.about(file)
    assert (about.release, about.streets) == ("2026-12-16.0", True)
    assert about.box == pytest.approx((9.9, 49.9, 10.6, 50.3))
    assert list(file.parent.iterdir()) == [file]

    got = json.loads(quiet.drawn(file))
    assert got["names"] == [["Large", 0, 20_000, 20_000], ["Middling", 1, 30_000, 20_000]]
    forest, other, park = got["green"]
    assert [len(area) for area in (forest, other, park)] == [1, 1, 2]
    assert whole(park[1])[0] == (12_000, 12_000)
    [[sea]] = got["water"]
    xs, ys = zip(*whole(sea))
    assert (min(xs), max(xs), min(ys), max(ys)) == (40_000, 70_000, 0, 40_000)  # from its shore to the edges of the map
    assert [whole(line) for line in got["streams"]] == [[(10_000, 10_000), (20_000, 20_000)]]
    motorways, primary, secondary, streets = got["roads"]
    assert [whole(line) for line in motorways] == [[(10_000, 10_000), (20_000, 10_000), (20_000, 20_000)]]
    assert (primary, secondary, len(streets)) == ([], [], 1)

    assert quiet.kept([tmp_path / "none", tmp_path], ZONES) == file
    assert quiet.kept([tmp_path], (10.0, 50.0, 12.0, 50.2)) is None  # a part of this region is not on it
    file.write_bytes(b"broken")
    assert quiet.kept([tmp_path], ZONES) is None
    with pytest.raises(DataError, match="is no map that choicegraph made; delete it"):
        quiet.about(file)


def test_a_large_region_has_fewer_things(overture, tmp_path, monkeypatch):
    monkeypatch.setattr(quiet, "STREETS", 10)
    monkeypatch.setattr(quiet, "STREAMS", 10)
    quiet.get(ZONES, tmp_path / quiet.FILE, lambda here, of: None, threading.Event())
    got = json.loads(quiet.drawn(tmp_path / quiet.FILE))
    assert not quiet.about(tmp_path / quiet.FILE).streets
    assert [len(lines) for lines in got["roads"]] == [1, 0, 0, 0] and not got["streams"]
    for box, why in {
        (-170, -60, 170, 70): "too large",
        (10, 50, 200, 51): "not where a map of the earth has room",
    }.items():
        with pytest.raises(DataError, match=why):
            quiet.around(box)


def test_the_app_fetches_it_once_and_says_how_it_goes(tmp_path, monkeypatch):
    base, own = copy_city(tmp_path / "base"), tmp_path / "own"
    own.mkdir()
    (own / "project.yaml").write_text("extends: ../base\n")
    answers, box = Answers(Workspace(own)), ",".join(map(str, ZONES))
    asks = lambda route="quiet": (lambda status, text: (int(status), json.loads(text)))(
        *answers.to_question(route, {"box": box})
    )
    order = lambda **more: json.loads(answers.to_order("quiet", {"box": box, **more})[1])
    ended = lambda: answers.quiet._last._thread.join(10)
    goes, may = threading.Event(), threading.Event()

    def get(box, file, told, stop) -> None:
        told(2, 5)
        goes.set()
        assert may.wait(10)
        if stop.is_set():
            raise quiet.Stopped
        raise DataError("the files of Overture Maps can't be read: no route to host")

    monkeypatch.setattr(quiet, "get", get)
    assert asks() == (200, {"here": None, "going": None, "failed": "", "can": True})
    assert asks("quiet/map") == (409, {"error": "the quiet map of this region is not here yet"})
    order()
    assert goes.wait(10)
    assert asks()[1]["going"] == {"here": 2, "of": 5, "seconds": 0} and order()["going"]  # which starts no other
    assert order(stop=True)["going"] is None
    may.set()
    ended()
    assert asks()[1]["failed"] == ""  # it was told to stop
    order()
    ended()
    assert asks()[1]["failed"].endswith("no route to host")

    def made(box, file: Path, told, stop) -> None:
        keep(file, box)

    monkeypatch.setattr(quiet, "get", made)
    order()
    ended()
    here = asks()[1]["here"]
    assert here["streets"] and here["credit"] == quiet.CREDIT and (own / quiet.FILE).is_file()
    assert asks("quiet/map") == (200, {"box": list(ZONES), "layers": {"names": []}})
    (base / quiet.FILE).parent.mkdir()
    (own / quiet.FILE).rename(base / quiet.FILE)
    assert asks()[1]["here"]  # that of the project it extends
    with pytest.raises(SpecError, match="box is four numbers"):
        quiet_map.box_of({"box": "1,2"})


def keep(file: Path, box: tuple[float, ...]) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    about = {"release": "2026-12-16.0", "box": box, "streets": True, "credit": quiet.CREDIT}
    file.write_bytes(gzip.compress(f'{json.dumps(about)}\n{{"names":[]}}'.encode()))
