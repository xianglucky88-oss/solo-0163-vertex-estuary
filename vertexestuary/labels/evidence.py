"""按组件定位可用于推断的种子。"""
def seeded_components(graph, seeds):
    return tuple((group, tuple(v for v in group if v in seeds)) for group in graph.components)

