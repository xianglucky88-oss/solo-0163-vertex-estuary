"""核对固定种子和标签目录的一致性。"""
def encode_seeds(graph, catalog, seeds):
    return {graph.index.id(name): catalog.encode(label) for name, label in seeds.items()}

