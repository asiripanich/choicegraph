"""A shapefile of zones, as the scripts that read MTC's shapes take it."""

import struct


def shapefile(zones: dict[int, list[list[tuple[float, float]]]]) -> tuple[bytes, bytes]:
    """The .shp and the .dbf of these zones, each with its outlines."""
    shapes, rows = b"\0" * 100, b""
    for n, (zone, rings) in enumerate(zones.items(), start=1):
        points = [xy for ring in rings for xy in ring]
        begins = [sum(map(len, rings[:k])) for k in range(len(rings))]
        shape = struct.pack(f"<I4dII{len(rings)}I", 5, 0, 0, 0, 0, len(rings), len(points), *begins)
        shape += b"".join(struct.pack("<2d", *xy) for xy in points)
        shapes += struct.pack(">II", n, len(shape) // 2) + shape
        rows += f" abcd{zone:>6}".encode()
    column = lambda name, wide: name.ljust(16, b"\0") + bytes([wide]) + b"\0" * 15
    columns = column(b"COUNTY", 4) + column(b"TAZ1454", 6) + b"\r"
    return shapes, struct.pack("<4xIHH20x", len(zones), 32 + len(columns), 11) + columns + rows
