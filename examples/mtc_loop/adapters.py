"""The one input that is not a file as it stands: the road network, cut to the zones this run has."""

from choicegraph.extensions.aequilibrae import clip_links


def region_links(world, table):
    # the network numbers its zone centroids 1 to 1,475; a run on fewer zones keeps only those zones' centroids
    return clip_links(table, zones=world.current_skims().zone_ids.tolist(), centroids=(1, 1475))
