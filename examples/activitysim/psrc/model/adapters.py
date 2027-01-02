"""The two zone system of network_los.yaml (zone_system: 2): the first run writes the skim stores, one between large
zones (TAZs) and one for the pairs of small zones (MAZs) that the maz_to_maz tables list (docs/two-zone.md)."""

from __future__ import annotations

from choicegraph.two_zone_skims import write_two_zone_store


def write_skims(world, table, *, inputs_dir, skims_dir, zone_skims, ignore_skims, pair_skims):
    """The land use as it is; and the skim stores, when they are not made yet or a file changed."""
    write_two_zone_store(
        skims_dir / "skims",
        table["zone_id"].to_numpy(),
        table["TAZ"].to_numpy(),
        sorted(p for pattern in zone_skims for p in inputs_dir.glob(pattern)),
        {inputs_dir / name: names for name, names in pair_skims.items()},
        ignore=ignore_skims,
    )
    return table
