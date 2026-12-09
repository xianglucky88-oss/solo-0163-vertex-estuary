"""在同一图上独立求解多组标注轮次。"""
def rounds(graph, catalog, seed_versions, options):
    from .solve import diffuse

    return tuple(diffuse(graph, catalog, seeds, options) for seeds in seed_versions)

